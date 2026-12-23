"""What counts as a queue problem, which fixes fit it, and which one to recommend.

No network in here: the input is a Sonarr/Radarr queue record plus, for a finished
download, the files the app sees in it (GET /manualimport).
"""

import re
from datetime import datetime, timedelta
from typing import Any

MAX_REASON = 300
NOT_JUDGED_BY_AGE = {"queued", "delay"}

# id -> label, what happens, whether it deletes the download (the page asks for a second tap)
ACTIONS = {
    "retry": ("Check again", "Has {app} look at the download again. Changes nothing else.", False),
    "resume": ("Resume it", "Resumes the download in SABnzbd.", False),
    "import": ("Import it anyway", "Imports {files} as {target}.", False),
    "block_search": ("Block it and find another", "Deletes this download, never grabs this release again, "
                     "and searches for a replacement.", True),
    "block": ("Block it, don't search", "Deletes this download and never grabs this release again. "
              "{app} may still pick up a different release later.", True),
    "remove": ("Just remove it", "Deletes this download. The release is not blocked.", True),
}


def group_records(records: list[dict]) -> dict[str, list[dict]]:
    """A season pack is one queue record per episode; downloadId makes it one download."""
    groups: dict[str, list[dict]] = {}
    for rec in records:
        groups.setdefault(str(rec.get("downloadId") or rec["id"]), []).append(rec)
    return groups


def problem_reason(rec: dict, stuck_hours: int, now: datetime) -> tuple[str, str] | None:
    """(kind, reason) when the record needs a person, else None."""
    status = (rec.get("status") or "").lower()
    state = (rec.get("trackedDownloadState") or "").lower()
    flagged = (rec.get("trackedDownloadStatus") or "").lower() in ("warning", "error")
    if status == "downloadclientunavailable":
        return "client", "The download client can't be reached"
    if flagged or status in ("warning", "failed") or state in ("importblocked", "failedpending", "failed"):
        text = app_reason(rec)
        return classify(text, status, state), text or f"Flagged by the app ({state or status})"
    if status == "paused":
        return "paused", "Paused in the download client"
    added = rec.get("added")
    if added and status not in NOT_JUDGED_BY_AGE:
        age = now - datetime.fromisoformat(added.replace("Z", "+00:00"))
        if age > timedelta(hours=stuck_hours):
            return "stuck", f"Not finished {int(age.total_seconds() // 3600)} hours after it was grabbed"
    return None


def app_reason(rec: dict) -> str:
    parts = [rec.get("errorMessage") or ""]
    for sm in rec.get("statusMessages") or []:
        # with no messages, the title itself is the text
        parts += sm.get("messages") or [sm.get("title") or ""]
    return "; ".join(dict.fromkeys(p.strip() for p in parts if p and p.strip()))[:MAX_REASON]


# First match wins. The texts are Sonarr's and Radarr's own (CompletedDownloadService and
# the import specifications).
KINDS = [
    ("space", r"not enough free space"),
    ("path", r"remote path mapping|not a valid local path|intermediate path|does not exist|access to the path|permission"),
    ("unpacking", r"still being unpacked"),
    ("have", r"not an? (quality |custom format |revision )*upgrade|not a quality revision|already imported|contains more episodes"),
    ("title_wait", r"tba title|does not have a title"),
    ("broken", r"\bsample\b|no audio tracks|no files found|dangerous|executable|password|encrypted|aborted|unpack(ing)? failed"
               r"|corrupt|cannot be completed|repair failed|archive"),
    ("name", r"title mismatch|matched to (series|movie) by id|unable to parse|wasn't grabbed by|unknown (series|movie)"
             r"|invalid (season|episode)|unexpected considering|not found in the grabbed release|were not imported or missing"
             r"|full season|thexem|absolute episode number"),
]


def classify(text: str, status: str, state: str) -> str:
    for kind, pattern in KINDS:
        if re.search(pattern, text, re.I):
            return kind
    return "broken" if status == "failed" or state.startswith("failed") else "other"


def _words(text: str) -> list[str]:
    text = re.sub(r"['’`]", "", text.lower()).replace("&", " and ")
    return re.findall(r"[^\W_]+", text)


def name_fits(release: str, title: str, year: int | None) -> bool:
    """Does the release name start with this title, and with no conflicting year after it?

    "Home.2015.S01E01" does not fit "Home Fires (2015)"; it does fit "Home".
    """
    want = _words(re.sub(r"\(\d{4}\)\s*$", "", title))
    got = _words(release)
    if not want or got[:len(want)] != want:
        return False
    rest = got[len(want):]
    if not rest:
        return True
    if re.fullmatch(r"(19|20)\d\d", rest[0]):
        return not year or abs(int(rest[0]) - year) <= 1
    # the next word must start the release details, not continue a longer title
    return bool(re.match(r"s\d+|e\d+|\d+x\d+|\d{3,4}p$|season|complete|multi|web|bluray|us$|uk$|au$|nz$|repack|proper", rest[0]))


def media_of(rec: dict) -> dict | None:
    return rec.get("series") or rec.get("movie")


def import_files(app: str, group: list[dict], candidates: list[dict]) -> list[dict]:
    """Files for a ManualImport command, or [] when it is not clear what they are."""
    rec = group[0]
    media_id = rec.get("seriesId") or rec.get("movieId")
    if not media_id:
        return []
    usable = [c for c in candidates
              if not any(re.search(r"\bsample\b", r.get("reason") or "", re.I) for r in c.get("rejections") or [])
              and c.get("quality")]
    out = []
    for c in usable:
        item: dict[str, Any] = {
            "path": c["path"], "folderName": c.get("folderName"), "quality": c["quality"],
            "languages": c.get("languages") or [], "releaseGroup": c.get("releaseGroup"),
            "indexerFlags": c.get("indexerFlags") or 0, "downloadId": rec.get("downloadId"),
        }
        found = c.get("series") or c.get("movie")
        if found and found.get("id") and found["id"] != media_id:
            return []                      # the app reads it as another title: not ours to guess
        if app == "Radarr":
            item["movieId"] = media_id
        else:
            ids = [e["id"] for e in c.get("episodes") or []]
            if not ids and len(usable) == 1 and len(group) == 1 and rec.get("episodeId"):
                ids = [rec["episodeId"]]   # one file, one episode grabbed
            if not ids:
                continue
            item |= {"seriesId": media_id, "episodeIds": ids, "releaseType": c.get("releaseType") or "unknown"}
        out.append(item)
    if app == "Radarr" and len(out) != 1:
        return []                          # several video files for one movie: needs a person in Radarr
    return out


def recommend(kind: str, fits: bool, can_import: bool) -> tuple[str, str]:
    """(action id, why)."""
    if kind == "paused":
        return "resume", "It is only paused."
    if kind == "client":
        return "retry", "Nothing is wrong with the download itself. Get SABnzbd running first."
    if kind in ("space", "path"):
        return "retry", "The files are fine, but the app can't store or reach them. Fix that first, then check again."
    if kind == "unpacking":
        return "retry", "It may just need a little longer."
    if kind == "title_wait":
        return "retry", "The episode has no final title yet. It normally imports by itself within a day or two."
    if kind == "have":
        return "remove", "You already have a copy that is as good or better."
    if kind == "broken":
        return "block_search", "The download is damaged or incomplete, so another release is the way to get it."
    if kind == "stuck":
        return "block_search", "It has had plenty of time, so this release probably won't finish."
    if kind == "name":
        if fits and can_import:
            return "import", "The release name fits what was asked for, so the files are very likely right."
        if not fits:
            return "block_search", "The release name looks like a different title, so it is probably the wrong thing."
        return "block_search", "The files can't be matched to what was asked for."
    return "retry", "The cause isn't one I recognise, so start with the fix that changes nothing."


def build_problem(app: str, did: str, group: list[dict], kind: str, reason: str, candidates: list[dict]) -> dict:
    rec = group[0]
    media = media_of(rec) or {}
    titles = [media.get("title") or ""] + [a.get("title") or "" for a in media.get("alternateTitles") or []]
    fits = any(name_fits(rec.get("title") or "", t, media.get("year")) for t in titles if t)
    files = import_files(app, group, candidates)
    target = describe_target(group, media)
    pick, why = recommend(kind, fits, bool(files))

    ids = ["retry"]
    if kind == "paused":
        ids.insert(0, "resume")
    if files:
        ids.append("import")
    # search and block need a title in the library; without one only removal makes sense
    ids += ["block_search", "block", "remove"] if media else ["remove"]
    if kind == "client":
        ids = ["retry"]                    # the client is needed to delete anything
    if pick not in ids:
        pick, why = "remove", "It doesn't belong to anything in the library."

    n = len(files)
    fill = {"app": app, "target": target or "this title", "files": "1 file" if n == 1 else f"{n} files"}
    options = [{"id": i, "label": ACTIONS[i][0], "effect": ACTIONS[i][1].format(**fill),
                "deletes": ACTIONS[i][2], "recommended": i == pick} for i in ids]
    options.sort(key=lambda o: not o["recommended"])
    return {"id": f"{app}:{did}", "app": app, "title": rec.get("title") or "(no title)", "target": target,
            "kind": kind, "reason": reason, "why": why, "options": options,
            "_queue_ids": [r["id"] for r in group], "_download_id": rec.get("downloadId"), "_files": files}


def describe_target(group: list[dict], media: dict) -> str:
    if not media:
        return ""
    title = media.get("title") or ""
    year = media.get("year")
    if year and f"({year})" not in title:
        title = f"{title} ({year})"
    eps = sorted({(r["episode"]["seasonNumber"], r["episode"]["episodeNumber"]) for r in group if r.get("episode")})
    if len(eps) == 1:
        return f"{title} S{eps[0][0]:02}E{eps[0][1]:02}"
    if eps:
        return f"{title}, {len(eps)} episodes"
    return title


def public(problem: dict) -> dict:
    return {k: v for k, v in problem.items() if not k.startswith("_")}
