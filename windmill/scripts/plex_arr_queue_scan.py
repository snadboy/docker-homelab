# requirements:
# httpx>=0.27.0
# wmill>=1.0.0

"""
Morning scan of the Sonarr and Radarr activity queues.

Deployed as the Windmill script f/plex/arr_queue_scan, daily at 07:00 America/Chicago.
Read-only towards Sonarr and Radarr: it reports, it never removes, retries or imports.

A download is a problem when:
  * the app flags it (warning/error: name does not match the series, no eligible
    files, import blocked, failed download, ...), with the app's own reason;
  * it is paused, or the download client is unavailable;
  * it is unfinished more than `stuck_hours` after it was grabbed. Items still
    waiting their turn (queued) or held by a delay profile are not judged by age.
An app whose queue cannot be read is a problem too: unchecked is not healthy.

Anything found is checked again after `recheck_seconds`, and only what is still there
is reported, so an import caught mid-way does not raise an alert.

Result: one SB Notify alert, key `arr:queue`. It is refreshed each morning and resolved
when the queues are clean. A clean morning sends nothing. A problem that was not in the
previous scan is sent with `escalate`, because SB Notify keeps a dismissed alert off the
phone when it is merely re-raised.
"""

import logging
import time
from datetime import datetime, timedelta, timezone
from typing import Any

import httpx

try:
    import wmill
except ImportError:
    wmill = None

logger = logging.getLogger(__name__)
logging.basicConfig(level=logging.INFO, format="%(message)s")
logging.getLogger("httpx").setLevel(logging.WARNING)

ALERT_KEY = "arr:queue"
PAGE_SIZE = 200
MAX_LISTED = 6          # downloads named in the alert; the rest become a count
MAX_REASON = 160
NOT_JUDGED_BY_AGE = {"queued", "delay"}
APPS = {
    "Sonarr": {"var": "sonarr", "unknown": "includeUnknownSeriesItems",
               "page": "https://sonarr.swallow-spectrum.ts.net/activity/queue"},
    "Radarr": {"var": "radarr", "unknown": "includeUnknownMovieItems",
               "page": "https://radarr.swallow-spectrum.ts.net/activity/queue"},
}


def main(
    dry_run: bool = False,
    stuck_hours: int = 24,
    recheck_seconds: int = 180,
    ha_url: str = "http://192.168.86.224:8123",
) -> dict[str, Any]:
    if wmill is None:
        raise RuntimeError("Runs in Windmill: it needs the u/dschless variables")

    problems, counts = scan(stuck_hours)
    if problems and recheck_seconds:
        logger.info("%d problem(s) seen, checking again in %ds", len(problems), recheck_seconds)
        time.sleep(recheck_seconds)
        again, counts = scan(stuck_hours)
        problems = {pid: p for pid, p in again.items() if pid in problems}

    for p in problems.values():
        logger.warning("%s: %s | %s", p["app"], p["title"], p["reason"])
    logger.info("queue sizes %s, %d problem(s)", counts, len(problems))

    if not dry_run:
        previous = set((wmill.get_state() or {}).get("problems", []))
        notify(ha_url, problems, has_new=bool(set(problems) - previous))
        wmill.set_state({"problems": sorted(problems)})   # after notify: a failed send is retried as new
    return {"dry_run": dry_run, "queue_sizes": counts, "problems": list(problems.values())}


def scan(stuck_hours: int) -> tuple[dict[str, dict], dict[str, int | None]]:
    """All problems keyed by a stable id, and the queue size per app (None = unreadable)."""
    problems: dict[str, dict] = {}
    counts: dict[str, int | None] = {}
    for app, cfg in APPS.items():
        try:
            records = fetch_queue(app, cfg)
        except (httpx.HTTPError, ValueError, KeyError) as exc:
            counts[app] = None
            problems[f"{app}:unreadable"] = {
                "app": app, "title": f"{app} queue not checked",
                "reason": f"{type(exc).__name__}: {exc}"[:MAX_REASON]}
            continue
        counts[app] = len(records)
        problems.update(find_problems(app, records, stuck_hours, datetime.now(timezone.utc)))
    return problems, counts


def fetch_queue(app: str, cfg: dict) -> list[dict]:
    base = wmill.get_variable(f"u/dschless/{cfg['var']}_url").rstrip("/")
    key = wmill.get_variable(f"u/dschless/{cfg['var']}_api_key")
    records: list[dict] = []
    page = 1
    while True:
        r = httpx.get(f"{base}/api/v3/queue", headers={"X-Api-Key": key}, timeout=30,
                      params={"page": page, "pageSize": PAGE_SIZE, cfg["unknown"]: "true"})
        r.raise_for_status()
        body = r.json()
        records += body["records"]
        if not body["records"] or len(records) >= body["totalRecords"]:
            return records
        page += 1


def find_problems(app: str, records: list[dict], stuck_hours: int, now: datetime) -> dict[str, dict]:
    """A season pack is one queue record per episode; downloadId makes it one problem."""
    found: dict[str, dict] = {}
    for rec in records:
        reason = problem_reason(rec, stuck_hours, now)
        if reason:
            pid = f"{app}:{rec.get('downloadId') or rec.get('id')}"
            found.setdefault(pid, {"app": app, "title": rec.get("title") or "(no title)",
                                   "reason": reason[:MAX_REASON]})
    return found


def problem_reason(rec: dict, stuck_hours: int, now: datetime) -> str | None:
    status = (rec.get("status") or "").lower()
    state = (rec.get("trackedDownloadState") or "").lower()
    flagged = (rec.get("trackedDownloadStatus") or "").lower() in ("warning", "error")
    if flagged or status in ("warning", "failed") or state in ("importblocked", "failedpending", "failed"):
        return app_reason(rec) or f"flagged by the app ({state or status})"
    if status == "paused":
        return "paused in the download client"
    if status == "downloadclientunavailable":
        return "download client unavailable"
    added = rec.get("added")
    if added and status not in NOT_JUDGED_BY_AGE:
        age = now - datetime.fromisoformat(added.replace("Z", "+00:00"))
        if age > timedelta(hours=stuck_hours):
            return f"not finished {int(age.total_seconds() // 3600)} h after it was grabbed ({state or status})"
    return None


def app_reason(rec: dict) -> str:
    parts = [rec.get("errorMessage") or ""]
    for sm in rec.get("statusMessages") or []:
        # with no messages, the title itself is the text
        parts += sm.get("messages") or [sm.get("title") or ""]
    return "; ".join(dict.fromkeys(p.strip() for p in parts if p and p.strip()))


def notify(ha_url: str, problems: dict[str, dict], has_new: bool) -> None:
    if not problems:
        call_sb_notify(ha_url, "resolve", {"key": ALERT_KEY, "message": "Sonarr and Radarr queues are clean"})
        return
    items = list(problems.values())
    lines = [f"{p['app']}: {p['title']}\n  {p['reason']}" for p in items[:MAX_LISTED]]
    if len(items) > MAX_LISTED:
        lines.append(f"and {len(items) - MAX_LISTED} more")
    call_sb_notify(ha_url, "raise", {
        "key": ALERT_KEY,
        "title": f"Download queue: {len(items)} problem{'s' if len(items) != 1 else ''}",
        "message": "\n".join(lines),
        "severity": "warning",
        "source": "arr-queue",
        "url": APPS[items[0]["app"]]["page"],
        "escalate": has_new,
    })


def call_sb_notify(ha_url: str, service: str, data: dict) -> None:
    token = wmill.get_variable("u/dschless/ha_token")
    r = httpx.post(f"{ha_url.rstrip('/')}/api/services/sb_notify/{service}", json=data, timeout=30,
                   headers={"Authorization": f"Bearer {token}"})
    r.raise_for_status()
