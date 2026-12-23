import json
import os
from datetime import datetime, timezone

import httpx
import pytest

os.environ.update(SONARR_URL="http://sonarr", SONARR_API_KEY="k", RADARR_URL="http://radarr", RADARR_API_KEY="k",
                  SABNZBD_URL="http://sab", SABNZBD_API_KEY="k", ALLOWED_USERS="me@example.com",
                  HA_URL="http://ha", HA_TOKEN="t", LOG_DIR="/tmp/queue-fixes-test-logs")

from fastapi.testclient import TestClient  # noqa: E402

from app import main  # noqa: E402
from app.problems import build_problem, classify, name_fits, problem_reason  # noqa: E402

NOW = datetime(2026, 12, 23, 13, tzinfo=timezone.utc)
ME = {"Tailscale-User-Login": "me@example.com", "X-Queue-Fixes": "1"}


def rec(**kw):
    return {"id": 1, "title": "Home.2015.S01E01.1080p-FUZEER", "status": "completed", "trackedDownloadStatus": "warning",
            "trackedDownloadState": "importBlocked", "downloadId": "nzo1", "seriesId": 5, "episodeId": 9,
            "series": {"id": 5, "title": "Home Fires (2015)", "year": 2015},
            "episode": {"seasonNumber": 1, "episodeNumber": 1}, "added": "2026-12-23T10:00:00Z",
            "statusMessages": [{"title": "x", "messages": ["Series title mismatch; automatic import is not possible."]}], **kw}


FILE = {"path": "/downloads/a.mkv", "quality": {"quality": {"id": 3}}, "languages": [], "episodes": [], "rejections": []}


@pytest.mark.parametrize("release,title,year,ok", [
    ("Home.2015.S01E01.1080p", "Home Fires (2015)", 2015, False),
    ("Home.Fires.2015.S01E01", "Home Fires (2015)", 2015, True),
    ("Home.Fires.S01E01", "Home", 2015, False),
    ("Only.Murders.in.the.Building.S06E05.1080p", "Only Murders in the Building", 2021, True),
    ("Roar.1997.S01", "Roar (2022)", 2022, False),
    ("Greys.Anatomy.S01E01", "Grey's Anatomy", 2005, True),
])
def test_name_fits(release, title, year, ok):
    assert name_fits(release, title, year) is ok


@pytest.mark.parametrize("text,kind", [
    ("Not an upgrade for existing episode file(s). Existing quality: X", "have"),
    ("Not a Custom Format upgrade for existing movie file(s)", "have"),
    ("Not enough free space", "space"),
    ("No files found are eligible for import in /downloads/x", "broken"),
    ("Episode has a TBA title and recently aired", "title_wait"),
    ("Found matching series via grab history, but release was matched to series by ID.", "name"),
    ("Movie title mismatch, automatic import is not possible. Manual Import required.", "name"),
    ("Aborted, cannot be completed - https://sabnzbd.org/not-complete", "broken"),
    ("[/x] is not a valid local path. You may need a Remote Path Mapping.", "path"),
    ("Something new", "other"),
])
def test_classify(text, kind):
    assert classify(text, "completed", "importpending") == kind


def test_reasons():
    ok = {"trackedDownloadStatus": "ok", "trackedDownloadState": "downloading", "statusMessages": []}
    f = lambda **kw: problem_reason(rec(**ok, **kw), 24, NOW)  # noqa: E731
    assert f(status="downloading") is None
    assert f(status="downloading", added="2026-12-22T06:00:00Z")[0] == "stuck"
    assert f(status="queued", added="2026-12-01T06:00:00Z") is None
    assert f(status="paused")[0] == "paused"
    assert f(status="downloadClientUnavailable")[0] == "client"


def pick(p):
    return next(o["id"] for o in p["options"] if o["recommended"])


def build(r, kind, files=(), app="Sonarr"):
    return build_problem(app, "nzo1", [r], kind, "r", list(files))


def test_recommendations():
    p = build(rec(), "name", [FILE])
    assert pick(p) == "block_search" and {"import", "remove"} <= {o["id"] for o in p["options"]}
    assert p["_files"][0]["episodeIds"] == [9] and p["target"] == "Home Fires (2015) S01E01"
    assert pick(build(rec(title="Home.Fires.2015.S01E01"), "name", [FILE])) == "import"
    assert pick(build(rec(title="Home.Fires.2015.S01E01"), "name")) == "block_search"
    assert pick(build(rec(), "have", [FILE])) == "remove"
    assert pick(build(rec(), "paused")) == "resume"
    assert [o["id"] for o in build(rec(), "client")["options"]] == ["retry"]
    orphan = build(rec(series=None, seriesId=None), "name", [FILE])
    assert pick(orphan) == "remove" and "import" not in {o["id"] for o in orphan["options"]}


def test_import_not_offered_when_unclear():
    other = {**FILE, "series": {"id": 77}}
    assert not build(rec(), "name", [other])["_files"]
    assert not build(rec(), "name", [{**FILE, "rejections": [{"reason": "Sample"}]}])["_files"]
    movie = rec(series=None, seriesId=None, episode=None, movieId=3, movie={"id": 3, "title": "Up", "year": 2009})
    assert not build(movie, "name", [FILE, FILE], "Radarr")["_files"]
    assert build(movie, "name", [FILE], "Radarr")["_files"][0]["movieId"] == 3


@pytest.fixture
def world(monkeypatch):
    """A fake network: Sonarr holds the given queue; every write is recorded."""
    w = {"queue": [rec()], "writes": [], "paused": False, "sonarr_up": True}

    def handle(req):
        host, path = req.url.host, req.url.path
        if req.method != "GET":
            w["writes"].append((req.method, host, path, dict(req.url.params), json.loads(req.content or b"{}")))
        if host == "ha":
            return httpx.Response(200, json=[])
        if host == "sab":
            w["writes"].append(("SAB", dict(req.url.params)))
            return httpx.Response(200, json={"queue": {"paused": w["paused"]}, "status": True})
        if host == "sonarr" and not w["sonarr_up"]:
            return httpx.Response(503)
        if path == "/api/v3/queue":
            records = w["queue"] if host == "sonarr" else []
            return httpx.Response(200, json={"records": records, "totalRecords": len(records)})
        if path == "/api/v3/manualimport":
            return httpx.Response(200, json=[FILE])
        if path == "/api/v3/queue/bulk":
            w["queue"] = []
            return httpx.Response(200, json={})
        if path == "/api/v3/command":
            if json.loads(req.content)["name"] == "ManualImport":
                w["queue"] = []
            return httpx.Response(201, json={"id": 1, "status": "completed", "result": "successful"})
        return httpx.Response(404)

    real = httpx.AsyncClient
    monkeypatch.setattr(main.httpx, "AsyncClient", lambda: real(transport=httpx.MockTransport(handle)))
    with TestClient(main.app) as client:
        w["client"] = client
        yield w


def fix(w, action, headers=ME, problem="Sonarr:nzo1"):
    return w["client"].post("/api/fix", json={"problem": problem, "action": action}, headers=headers)


def test_list(world):
    body = world["client"].get("/api/problems", headers=ME).json()
    assert body["can_fix"] and len(body["problems"]) == 1 and not world["writes"]
    assert not any(k.startswith("_") for k in body["problems"][0])
    assert world["client"].get("/api/problems").json()["can_fix"] is False


def test_unreadable(world):
    world["sonarr_up"] = False
    body = world["client"].get("/api/problems").json()
    assert body["queue_sizes"] == {"Sonarr": None, "Radarr": 0} and "Sonarr" in body["unreadable"]


@pytest.mark.parametrize("action,blocklist,skip", [("block_search", "true", "false"), ("block", "true", "true"), ("remove", "false", "true")])
def test_removals(world, action, blocklist, skip):
    assert fix(world, action).status_code == 200
    method, host, path, params, body = world["writes"][0]
    assert (method, host, path, body) == ("DELETE", "sonarr", "/api/v3/queue/bulk", {"ids": [1]})
    assert params == {"removeFromClient": "true", "blocklist": blocklist, "skipRedownload": skip}
    assert world["writes"][-1][1] == "ha"      # nothing left, so the alert is cleared


def test_import(world):
    assert fix(world, "import").json()["message"] == "Imported."
    sent = world["writes"][0][4]
    assert sent["name"] == "ManualImport" and sent["files"][0]["seriesId"] == 5 and sent["files"][0]["episodeIds"] == [9]


def test_retry_keeps_alert(world):
    assert fix(world, "retry").status_code == 200
    assert [x[2] for x in world["writes"]] == ["/api/v3/command"]


def test_resume_whole_queue(world):
    world["queue"] = [rec(status="paused", trackedDownloadStatus="ok", trackedDownloadState="downloading")]
    world["paused"] = True
    assert "whole" in fix(world, "resume").json()["message"]
    assert [x[1]["mode"] for x in world["writes"] if x[0] == "SAB"] == ["queue", "queue", "resume"]


def test_refusals(world):
    assert fix(world, "remove", {}).status_code == 403
    assert fix(world, "remove", {**ME, "Tailscale-User-Login": "other@example.com"}).status_code == 403
    assert fix(world, "remove", {"Tailscale-User-Login": "me@example.com"}).status_code == 403
    assert fix(world, "resume").status_code == 409
    assert fix(world, "remove", problem="Sonarr:gone").status_code == 409
    assert fix(world, "remove", problem="Lidarr:x").status_code == 404
    assert not world["writes"]
