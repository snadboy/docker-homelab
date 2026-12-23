"""Queue fixes: Sonarr and Radarr queue problems, each with fixes to tap.

Nothing is changed until someone in ALLOWED_USERS taps a fix. The list is worked out
from the live queues on every request, and again before a fix runs, so a stale page
can't act on something that has changed.
"""

import asyncio
import logging
import os
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from logging.handlers import RotatingFileHandler
from pathlib import Path

import httpx
from fastapi import FastAPI, Header, HTTPException, Request
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from .clients import ArrClient, SabClient, resolve_alert
from .problems import build_problem, group_records, problem_reason, public

STUCK_HOURS = int(os.environ.get("STUCK_HOURS", "24"))
ALERT_KEY = "arr:queue"
ALLOWED_USERS = {u.strip().lower() for u in os.environ.get("ALLOWED_USERS", "").split(",") if u.strip()}
LOG_DIR = Path(os.environ.get("LOG_DIR", "/data/logs"))

log = logging.getLogger("queue-fixes")


def setup_logging() -> None:
    LOG_DIR.mkdir(parents=True, exist_ok=True)
    fmt = logging.Formatter("%(asctime)s %(levelname)s %(message)s")
    log.setLevel(logging.INFO)
    if not log.handlers:
        for h in (RotatingFileHandler(LOG_DIR / "queue-fixes.log", maxBytes=1_000_000, backupCount=5), logging.StreamHandler()):
            h.setFormatter(fmt)
            log.addHandler(h)


@asynccontextmanager
async def lifespan(app: FastAPI):
    setup_logging()
    async with httpx.AsyncClient() as http:
        app.state.http = http
        app.state.arrs = {n: ArrClient(n, os.environ[f"{n.upper()}_URL"], os.environ[f"{n.upper()}_API_KEY"], http)
                          for n in ("Sonarr", "Radarr")}
        app.state.sab = SabClient(os.environ["SABNZBD_URL"], os.environ["SABNZBD_API_KEY"], http)
        app.state.fix_lock = asyncio.Lock()
        if not ALLOWED_USERS:
            log.warning("ALLOWED_USERS is empty: nobody can run a fix")
        yield


app = FastAPI(title="Queue fixes", lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)


@app.middleware("http")
async def headers(request: Request, call_next):
    response = await call_next(request)
    response.headers["Content-Security-Policy"] = "default-src 'self'; frame-ancestors 'none'"
    response.headers["Cache-Control"] = "no-cache"
    return response


def error_text(exc: Exception) -> str:
    if isinstance(exc, httpx.HTTPStatusError):
        return f"HTTP {exc.response.status_code} from {exc.request.url.path}"
    return type(exc).__name__ + (f": {exc}" if str(exc) else "")


async def scan_app(arr: ArrClient) -> tuple[int, list[dict]]:
    now = datetime.now(timezone.utc)
    records = await arr.queue()

    async def one(did: str, group: list[dict]) -> dict | None:
        hit = next((h for h in (problem_reason(r, STUCK_HOURS, now) for r in group) if h), None)
        if not hit:
            return None
        candidates: list[dict] = []
        if group[0].get("downloadId") and (group[0].get("status") or "").lower() == "completed":
            try:
                candidates = await arr.import_candidates(group[0]["downloadId"])
            except (httpx.HTTPError, ValueError) as exc:   # no import option then; the others still work
                log.warning("%s: files of %s not readable: %s", arr.name, group[0].get("title"), error_text(exc))
        return build_problem(arr.name, did, group, *hit, candidates)

    found = await asyncio.gather(*(one(d, g) for d, g in group_records(records).items()))
    return len(records), [p for p in found if p]


async def scan(state) -> tuple[list[dict], dict[str, int | None], dict[str, str]]:
    problems, sizes, errors = [], {}, {}
    results = await asyncio.gather(*(scan_app(a) for a in state.arrs.values()), return_exceptions=True)
    for name, res in zip(state.arrs, results):
        if isinstance(res, (httpx.HTTPError, ValueError, KeyError)):
            sizes[name], errors[name] = None, error_text(res)
            log.error("%s queue not readable: %s", name, errors[name])
        elif isinstance(res, BaseException):
            raise res
        else:
            sizes[name] = res[0]
            problems += res[1]
    return problems, sizes, errors


def may_fix(login: str | None) -> bool:
    return (login or "").lower() in ALLOWED_USERS


@app.get("/api/problems")
async def get_problems(request: Request, tailscale_user_login: str | None = Header(None)):
    problems, sizes, errors = await scan(request.app.state)
    return {"problems": [public(p) for p in problems], "queue_sizes": sizes, "unreadable": errors,
            "can_fix": may_fix(tailscale_user_login)}


class Fix(BaseModel):
    problem: str
    action: str


# The custom header makes a browser ask first (CORS), so another site can't post here.
@app.post("/api/fix")
async def post_fix(fix: Fix, request: Request, tailscale_user_login: str | None = Header(None),
                   x_queue_fixes: str | None = Header(None)):
    if not x_queue_fixes or not may_fix(tailscale_user_login):
        log.warning("fix refused for %r", tailscale_user_login)
        raise HTTPException(403, "This Tailscale login isn't allowed to run fixes.")
    state = request.app.state
    async with state.fix_lock:          # two taps can't act on the same download
        name = fix.problem.partition(":")[0]
        if name not in state.arrs:
            raise HTTPException(404, "Unknown problem.")
        try:
            _, problems = await scan_app(state.arrs[name])
            problem = next((p for p in problems if p["id"] == fix.problem), None)
            if not problem:
                raise HTTPException(409, "That problem is already gone.")
            if fix.action not in {o["id"] for o in problem["options"]}:
                raise HTTPException(409, "That fix no longer fits this problem. Refresh the page.")
            message = await run_fix(state, problem, fix.action)
        except (httpx.HTTPError, ValueError, KeyError) as exc:
            log.error("fix %s on %s FAILED: %s", fix.action, fix.problem, error_text(exc))
            raise HTTPException(502, f"It didn't work: {error_text(exc)}") from exc
    log.info("fix %s by %s on %s [%s]: %s", fix.action, tailscale_user_login, fix.problem, problem["title"], message)
    await clear_alert_if_clean(state)
    return {"message": message}


async def run_fix(state, p: dict, action: str) -> str:
    arr: ArrClient = state.arrs[p["app"]]
    if action == "resume":
        return await state.sab.resume(p["_download_id"])
    if action == "retry":
        await arr.command({"name": "RefreshMonitoredDownloads"}, wait=30)
        return f"{arr.name} checked it again."
    if action == "import":
        cmd = await arr.command({"name": "ManualImport", "importMode": "auto", "files": p["_files"]}, wait=90)
        if cmd["status"] in ("queued", "started"):
            return "The import is running. Big files take a few minutes."
        if cmd["status"] != "completed" or cmd.get("result") == "unsuccessful":
            raise ValueError(cmd.get("exception") or cmd.get("message") or f"import {cmd['status']}")
        if any(q.get("downloadId") == p["_download_id"] for q in await arr.queue()):
            return f"{arr.name} ran the import, but the download is still in the queue. Check below for the reason."
        return "Imported."
    await arr.remove(p["_queue_ids"], blocklist=action in ("block_search", "block"), search=action == "block_search")
    return {"block_search": f"Removed and blocked. {arr.name} is searching for another release.",
            "block": "Removed and blocked.", "remove": "Removed."}[action]


async def clear_alert_if_clean(state) -> None:
    """Take the morning alert off the phone once nothing is left to fix."""
    url, token = os.environ.get("HA_URL"), os.environ.get("HA_TOKEN")
    if not (url and token):
        return
    try:
        problems, _, errors = await scan(state)
        if not problems and not errors:
            await resolve_alert(state.http, url, token, ALERT_KEY)
    except (httpx.HTTPError, ValueError, KeyError) as exc:   # the fix itself worked
        log.warning("alert not cleared: %s", error_text(exc))


@app.get("/healthz")
async def healthz():
    return {"ok": True}


app.mount("/", StaticFiles(directory=Path(__file__).parent / "static", html=True))
