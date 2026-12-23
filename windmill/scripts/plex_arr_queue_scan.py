# requirements:
# httpx>=0.27.0
# wmill>=1.0.0

"""
Morning scan of the Sonarr and Radarr activity queues.

Deployed as the Windmill script f/plex/arr_queue_scan, daily at 07:00 America/Chicago.
It asks the queue-fixes page (docker-homelab/queue-fixes) what is wrong; the rules for
what counts as a problem, and the fixes offered, live there. This script only alerts.

Anything found is checked again after `recheck_seconds`, and only what is still there
is reported, so an import caught mid-way does not raise an alert. A queue, or the page
itself, that cannot be read is a problem too: unchecked is not healthy.

Result: one SB Notify alert, key `arr:queue`, that opens the page. It is refreshed each
morning and resolved when the queues are clean (the page also resolves it once the last
problem is fixed). A clean morning sends nothing. A problem that was not in the previous
scan is sent with `escalate`, because SB Notify keeps a dismissed alert off the phone
when it is merely re-raised.
"""

import logging
import time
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
MAX_LISTED = 6          # downloads named in the alert; the rest become a count


def main(     # literal defaults only: Windmill passes None for a default that is a name
    dry_run: bool = False,
    recheck_seconds: int = 180,
    page_url: str = "https://queue-fixes.swallow-spectrum.ts.net",
    ha_url: str = "http://192.168.86.224:8123",
) -> dict[str, Any]:
    if wmill is None:
        raise RuntimeError("Runs in Windmill: it needs the u/dschless variables")

    problems, counts = scan(page_url)
    if problems and recheck_seconds:
        logger.info("%d problem(s) seen, checking again in %ds", len(problems), recheck_seconds)
        time.sleep(recheck_seconds)
        again, counts = scan(page_url)
        problems = {pid: p for pid, p in again.items() if pid in problems}

    for p in problems.values():
        logger.warning("%s | %s | suggested: %s", p["title"], p["reason"], p["fix"])
    logger.info("queue sizes %s, %d problem(s)", counts, len(problems))

    if not dry_run:
        previous = set((wmill.get_state() or {}).get("problems", []))
        notify(ha_url, page_url, problems, has_new=bool(set(problems) - previous))
        wmill.set_state({"problems": sorted(problems)})   # after notify: a failed send is retried as new
    return {"dry_run": dry_run, "queue_sizes": counts, "problems": list(problems.values())}


def scan(page_url: str) -> tuple[dict[str, dict], dict[str, int | None]]:
    """All problems keyed by a stable id, and the queue size per app (None = unreadable)."""
    try:
        r = httpx.get(f"{page_url.rstrip('/')}/api/problems", timeout=120)
        r.raise_for_status()
        body = r.json()
        problems = {f"{app}:unreadable": {"title": f"{app} queue not checked", "reason": why, "fix": ""}
                    for app, why in body["unreadable"].items()}
        for p in body["problems"]:
            fix = next(o["label"] for o in p["options"] if o["recommended"])
            problems[p["id"]] = {"title": p["target"] or p["title"], "reason": p["reason"], "fix": fix}
        return problems, body["queue_sizes"]
    except (httpx.HTTPError, ValueError, KeyError) as exc:
        return {"page:unreadable": {"title": "Queues not checked: the Queue fixes page did not answer",
                                    "reason": f"{type(exc).__name__}: {exc}"[:160], "fix": ""}}, {}


def notify(ha_url: str, page_url: str, problems: dict[str, dict], has_new: bool) -> None:
    if not problems:
        call_sb_notify(ha_url, "resolve", {"key": ALERT_KEY, "message": "Sonarr and Radarr queues are clean"})
        return
    items = list(problems.values())
    lines = [p["title"] + "\n  " + (f"Suggested: {p['fix']}" if p["fix"] else p["reason"]) for p in items[:MAX_LISTED]]
    if len(items) > MAX_LISTED:
        lines.append(f"and {len(items) - MAX_LISTED} more")
    call_sb_notify(ha_url, "raise", {
        "key": ALERT_KEY,
        "title": f"Download queue: {len(items)} problem{'s' if len(items) != 1 else ''}, tap to fix",
        "message": "\n".join(lines),
        "severity": "warning",
        "source": "arr-queue",
        "url": page_url,
        "escalate": has_new,
    })


def call_sb_notify(ha_url: str, service: str, data: dict) -> None:
    token = wmill.get_variable("u/dschless/ha_token")
    r = httpx.post(f"{ha_url.rstrip('/')}/api/services/sb_notify/{service}", json=data, timeout=30,
                   headers={"Authorization": f"Bearer {token}"})
    r.raise_for_status()
