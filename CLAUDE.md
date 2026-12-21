# docker-homelab

**Repo:** https://github.com/snadboy/docker-homelab (main)
**Local:** `/home/snadboy/projects/docker-homelab`
**Last Updated:** 2026-11-26

---

## Deployment

Stacks are managed by **Dockhand** (hawser agents on each host). Push to git → Dockhand detects → deploys automatically.

| Host | Dockhand Env ID | Connection | Key Stacks |
|------|-----------------|------------|------------|
| utilities | 1 ("Utilities") | local socket — Dockhand runs on utilities itself, no agent needed | semaphore, uptime-kuma, dockhand, gotify, homepage, beszel hub |
| arr | 3 | hawser-edge agent | sonarr, radarr, lidarr, booksarr, prowlarr, overseerr, tautulli, agregarr, tracearr, bazarr, maintainerr, wizarr |
| plex | 8 | hawser-edge agent | plex, transcoding-gpu-benchmark |
| bedrock | 11 | hawser-edge agent | stirling-pdf, the SB game/PWA stacks (sb-todos, sb-save, hearts, …), **selphy-studio** (id 44, added 2026-12-12; needs LAN access to the SELPHY printer) — pwa-appserver/windmill/pulse are NOT Dockhand stacks, see the warning below |
| fetch | 12 | hawser-edge agent | sabnzbd |
| edge | 14 | hawser-edge agent | cloudflare-plex, cloudflare-overseerr |

> **Retired 2026-07:** Traefik and the **cadre** VM (106, pve-maxwell, stopped, onboot=0).
> All ingress is Tailscale VIP services (`*.swallow-spectrum.ts.net`, managed by DockTail
> labels / ts-static-serves). The `*.isnadboy.com` wildcard DNS record is intentionally
> gone — do not re-add it. `snadboy.revp.*` compose labels are inert leftovers.
> zigbee2mqtt moved off cadre: house → utilities, laundry + office → edge.

> **edge (VM 120, pve-euler) joined Dockhand 2026-10-27** as env 14 (hawser agent,
> named volume `hawser_stacks`). Only the two Cloudflare tunnels are git stacks (ids 40/41,
> `TUNNEL_TOKEN` held as a secret stack env var). The retired `zigbee2mqtt-{office,laundry}`
> are deliberately **not** registered — auto-update would start them. Dockhand's
> "hawser-edge"/"edge-agent" is the agent connection type, not this VM. The old hand-run
> copies in `~/docker-homelab/` on edge are stale; don't `compose up` from there.
> **No docktail on edge** (removed 2026-10-27): nothing there is published as a Tailscale
> service, and it sat unhealthy on an orphaned `/run/tailscale` mount. edge is also not in
> `docktail_hosts`. If edge ever needs to publish a service, add it to that group and run
> `tailscaled-runtime-dir.yml` *before* starting docktail. The old compose dir is parked at
> `~/docker-homelab/docktail.removed-20261027` on edge.

> ⚠️ **`pwa-appserver`, `windmill` and `pulse` are NOT Dockhand stacks** (verified
> 2026-09-21 against Dockhand's real DB — this table previously claimed they were).
> Dockhand has **22** stacks and none of them match pwa/windmill/pulse/bulletin;
> bedrock's env 11 holds exactly one, `stirling-pdf`. Those three are deployed **by
> hand** from `~/docker-homelab/` on bedrock, which is **not a git clone** — just a
> loose copy. So a push here never reaches them: the compose has to be copied over
> and `docker compose up -d` run manually.
>
> **Reading Dockhand's database:** `/app/data/dockhand.db` and
> `/app/data/database.db` are **0-byte leftovers**. The real DB is
> **`/app/data/db/dockhand.db`** (~124 MB). Querying the empty ones returns zero
> tables, which reads exactly like "no such stack" — verify against the right path.
> The stack table is `git_stacks` and its name column is **`stack_name`**, not `name`.

(Env 9 "ansible-controller" was deleted 2026-05-02 — it was a leftover from the
pre-migration ansible-controller VM. semaphore was reattached to env 1.)

---

## pwa-appserver deploys (bedrock, manual)

`ghcr.io/snadboy/pwa` is a **private** package, so bedrock needs registry auth to
pull it. Without it `docker compose pull` returns a bare `unauthorized` and the old
image keeps running — silently. That is what happened between 2026-08-27 and
2026-09-21: every push built and pushed fine via Actions, and nothing reached the
host for three weeks.

```bash
# one-time, on bedrock (token from shareables .env)
printf '%s' "$GITHUB_TOKEN" | ssh snadboy@bedrock 'sudo docker login ghcr.io -u snadboy --password-stdin'
```

Done 2026-09-21. Initially with the broad `GITHUB_TOKEN`, then **replaced the same
day with `GHCR_READ_TOKEN`** (shareables `.env`), a classic PAT scoped to
**`read:packages` only**. Verified: it sees **0** private repos where the broad token
sees 16, and `POST /user/repos` is refused. Use that one — `docker login` stores the
credential base64-encoded (**not** encrypted) in `/root/.docker/config.json`, so the
narrower scope is what limits a bedrock compromise to pulling images.

`docker logout ghcr.io` first when rotating, or the old credential can linger.

Deploy is then: copy `pwa-appserver/docker-compose.yml` to
`~/docker-homelab/pwa-appserver/` on bedrock, `docker compose pull && up -d`.

## Key Stack Notes

**semaphore** (`semaphore/docker-compose.yml`)
- Port 3002 on utilities (3000 taken by Dockhand)
- `SEMAPHORE_ADMIN_PASSWORD` and `SEMAPHORE_ENCRYPTION_KEY` in `.env`

**traefik-http-provider** — RETIRED with Traefik (compose dir kept for history)
- `dns_search: ["tail65635.ts.net"]` required — container can't resolve Tailscale short hostnames without it
- Volume: `/var/lib/docker/volumes/traefik-http-provider-config/_data/` on cadre
- `devs` disabled in `ssh-hosts.yaml`

**plex** (`plex/docker-compose.yml`)
- Migrated from multivac VM 110 to colossus LXC 107 on 2026-04-10 (multivac was crash-looping due to suspected Intel Raptor Lake Vmin Shift Instability)
- `mem_limit: 12g`
- Hardware transcoding via `/dev/dri` bind-mount (LXC, not VM-level VFIO). Uses colossus's Meteor Lake Intel Arc iGPU. Verified 8 simultaneous transcodes.
- Earlier GPU-passthrough attempt on multivac VM was reverted because VFIO caused hard host lockups; the LXC bind-mount path is fundamentally different and stable.
- **Duplicate-record ROOT CAUSE + final guard (2026-08-12).** Splits kept recurring after the 08-03 hardening (Lucky again, Hightown, The Mandalorian 17/7 — merged same day). Diagnosed: `FSEventLibraryUpdatesEnabled` (auto-scan on file change) raced the stereo batch's per-file rewrites — 4 workers rewriting one show's files → concurrent partial scans → second show record (Mandalorian's dup held exactly the 7 files rewritten Aug 7). **FSEvents now OFF**; coverage via Sonarr/Radarr Connect scans + hourly scheduled scan + newscan's own end-of-run refresh. Also: Agregarr's background scheduler silently died Aug 10 17:42 (API up, no jobs/logs for 34 h — restart fixed; overlay cron is hourly + 30-min quick-sync). Bogus TVDB episode ("Aflevering 7") drove a phantom Capture banner — unmonitored in Sonarr.
- **Duplicate-record hardening (2026-08-03).** euler's kernel-update reboot (Aug 2 21:29 UTC) raced Plex's startup/Sonarr-triggered scans against the LXC's `soft` NFS mounts: missing paths → trash → `autoEmptyTrash` deleted show records → recreation scans raced → **duplicate show records** for the two actively-importing shows (Lucky (2026), Rectify). Fixed with `PUT /library/metadata/{keeper}/merge?ids={dup}`; find splits by scanning section for repeated `guid`. Hardened: `autoEmptyTrash=0` (Plex prefs — trash now needs explicit emptying after bulk deletes, see maintainerr runbook) + docker.service drop-in `wait-for-media.conf` in CT 107 (`RequiresMountsFor` both NFS mounts — no NAS, no Plex, no empty-tree scans).

**beszel** (`beszel/docker-compose.yml`) — system-metrics monitoring (complements Uptime Kuma)
- Container port 8090; host-side mapped to 8091 on utilities.
- External named volume `beszel-data` (SQLite/PocketBase — pre-create with `docker volume create beszel-data` before first deploy)
- `APP_URL=https://beszel.swallow-spectrum.ts.net` baked into compose; admin user is created via web UI on first launch
- Agents installed by `ansible/playbooks/beszel-agent-install.yml` using the `beszel-agent` role; auth via universal token (hub Settings → Tokens) + hub SSH public key, set as `BESZEL_AGENT_KEY` / `BESZEL_AGENT_TOKEN` in `semaphore/.env` (matches the `BULLETIN_API_KEY` pattern; role reads via `lookup('env', ...)`)

**maintainerr** (`maintainerr/docker-compose.yml`) — rules-based Plex library retention/cleanup (added 2026-07)
- `ghcr.io/maintainerr/maintainerr` (v3; migrated off deprecated `ghcr.io/jorenn92/maintainerr` v2.19 → v3.19 with a backup, 2026-07). Port 6246, external volume `maintainerr-data`. TS service `maintainerr.swallow-spectrum.ts.net` (DockTail).
- Plex connected via web UI (host-plex:32400 + admin token). **Two live rule groups**, both ARMED (`arrAction=Delete`, `listExclusions=1`, `forceSeerr=1`, `deleteAfterDays=30`): "Leaving Soon - TV" (collection id 1, Sonarr #1, Delete entire show) and "Leaving Soon - Movies" (collection id 2, Radarr #1). 30-day grace = Leaving Soon veto window.
- **Watched-episode properties (corrected 2026-07-29 — the earlier note here was imprecise).** Two different Plex properties exist and they disagree:
  - `sw_viewedEpisodes` (id 15) — episodes with a **watch-history** entry (`/status/sessions/history/all`, all accounts). Still better than Tautulli (history only from 2025-04), but Plex's own history only reaches ~2022 and it counts *partial* plays.
  - `sw_markedWatchedEpisodes` (id 45) — `viewedLeafCount`, Plex's **watched flag**. Permanent, includes manually-marked-watched. This is the watched/unwatched state the Plex UI shows.
  - Measured divergence: Crime Story 41 marked / 39 history; The Twilight Zone 155 marked / **24** history.
  - Use `sw_markedWatchedEpisodes < sw_episodes` for "has unwatched episodes" — using `sw_viewedEpisodes` there reads pre-2022 history gaps as unwatched and flags **fully-watched** shows as abandoned. Use `sw_viewedEpisodes == 0` for "nobody ever pressed play" (stricter, safer). `sw_lastWatched` (13) is history-based too and returns **null** with no history, so `BEFORE` fails safe.
- **TV rule definition** (rewritten 2026-07-29; hardened 2026-08-01 against BOTH re-import corruption classes), collection 1:
  - section 0 ("never watched"): `sw_viewedEpisodes == 0` AND `sw_lastEpisodeAddedAt` BEFORE 365d AND `sw_markedWatchedEpisodes == 0` — the last term added 2026-08-01: watched-pre-2022 shows have flags but no history (Pushing Daisies 22/22 marked, 0 history, was queued)
  - OR section 1 ("abandoned"): `sw_markedWatchedEpisodes < sw_episodes` AND `sw_lastWatched` BEFORE 365d AND `sw_lastEpisodeAddedAt` BEFORE 365d AND `sw_viewedEpisodes < sw_episodes` — the last term added 2026-08-01: the Jul-20 re-import WIPED watched flags on some shows while history survived (The Blacklist / A Suitable Boy / Overcompensating: full history, 0 flags, were queued). Both watch signals must now agree unwatched episodes remain.
  - Both branches keep the `sw_lastEpisodeAddedAt` staleness guard **by choice**: it's what stops freshly-downloaded, not-yet-watched shows being queued (without it the rule matched 384 shows / ~34 TB instead of 22 / 2.26 TB). Cost: abandoned-but-still-airing shows (For All Mankind, Bridgerton, Silo) are protected and never caught.
  - Sections: rules within a section are ANDed; each section joins the previous via the operator on that section's **first** rule (`null` for section 0, `"1"` = OR).
  - Verify any rule change with `POST /api/rules/test` `{rulegroupId, mediaId}` — it returns a per-section, per-rule breakdown with the actual values. This is how the fully-watched-shows bug above was caught.
- **`PUT /api/rules` is destructive if under-specified.** It replaces the whole group, and these reset silently when omitted: `deleteAfterDays` (→ null = **no grace period**), `listExclusions` (→ false), `forceSeerr` (→ false), `arrAction`, `sonarrSettingsId`, and the overlay fields (`collection.overlayEnabled`/`overlayTemplateId` → off/null). Safest pattern: `GET /api/rules/{id}`, rebuild the full payload from it (parse each `rules[].ruleJson`), change only what you mean to change. Changing `libraryId`/`dataType`/`manualCollection` **wipes all collection media and exclusions**. Back up first (`docker exec maintainerr cp /opt/data/maintainerr.sqlite /opt/data/maintainerr.sqlite.bak-<ts>`), pass those fields explicitly, verify in the DB after. Rebuild with `POST /api/rules/{id}/execute`, poll `GET /api/rules/execute/status` (key is `processingQueue`, there is no `running`).
- **2026-08-01 incident — prefer DIRECT DB INSERT for rule edits.** A full-payload PUT (built per the pattern above) still **failed to save AND tripped "crucial setting changed"** (suspected `libraryId` int-vs-string mismatch), wiping collection 1's media + **all 737 group-1 exclusions**. Restored from the pre-change backup (attach + `insert into exclusion select * from bak.exclusion where ruleGroupId=1`, container stopped). The safe path used since: stop maintainerr → docker cp DB out → `insert into rules (ruleJson, ruleGroupId, section, isActive) values (?,1,<section>,1)` → cp back (rm stale -wal/-shm) → start → verify with `/api/rules/test` → execute. Rule row order within a section is irrelevant for all-AND sections; section membership comes from BOTH the `section` column and the `section` key inside ruleJson.
- **Movie `addedAt` corruption — REPAIRED 2026-08-05** (found by the first plex-audit run): the same Jul-20 event had stamped 272 movies with 2026-07-21. Fixed from **Radarr `movieFile.dateAdded`** (all 272 matched, 0 failures, locked); real top import day is 2022-03-16 (114 movies). Expect Leaving Soon - Movies to grow at the next rules run — the Jul-28 exclusions (445 vetoes) are intact, so only never-reviewed titles can enter.
- **Plex `addedAt` corruption — REPAIRED 2026-07-31.** A mass Plex re-import (~2026-07-20) had stamped 9,078 episodes + 318 shows with that day's date, making the Leaving Soon staleness guard over-protective. Fixed by copying **Sonarr's `episodefile.dateAdded`** (which survived — the event was Plex-side only) onto Plex `addedAt` for items inside the corruption window, field **locked** against re-corruption: 8,694 episodes + 291 shows written, 0 failures; spike collapsed to 291 genuinely-added episodes. True history: the real bulk import day is **2024-06-08** (2,607 eps). Result: Leaving Soon TV queue went 15 → **82 shows / 4.92 TB** (30-day clocks from 2026-07-31 — incl. Breaking Bad, I Love Lucy, The Mandalorian; review before ~Aug 30). Truth also *protects*: Hitchcock Hour's real last file is 2026-02-03, so it stays shielded. Edit API: `PUT /library/sections/2/all?type=4&id=<rk>&addedAt.value=<epoch>&addedAt.locked=1`. 18 shows (270 eps) no longer in Sonarr were left as-is.
- **Poster overlays enabled (2026-07-29):** both collections stamp members' posters with the custom **"Leaving Banner"** template (id 5, replaced Classic Pill 2026-07-30) — a full-width bottom bar, "Leaving <date>" at 96pt, matching the Agregarr Coming Soon banner style; counts down via Maintainerr's own cron. Template create gotcha: `elements` must be a JSON **array**, not a stringified array. Requires BOTH `overlay_settings.enabled=1` (global, `PUT /api/overlays/settings`) AND per-collection `overlayEnabled=1` + `overlayTemplateId` — **AND `overlay_settings.cronSchedule` must be set** (currently `10 0-23/4 * * *`, every 4h). With a null cron the engine logs "Overlay cron disabled" and stamps exactly once; Plex's nightly maintenance then refreshes agent artwork and silently wipes every pill with nothing to re-apply them (happened 2026-07-29). Force a re-stamp with `POST /api/overlays/process` `{"force": true}` — without `force`, items whose state says already-processed are skipped. Fully revertible: original posters stored in `overlay_item_state.originalPosterPath`, restored when an item leaves the collection; `POST /api/overlays/revert/{collectionId}` is the big undo. Two other seeded presets: Countdown Bar (2), Corner Badge (3).
- **Edition pills + branded collection posters (2026-07-29):** `windmill/scripts/plex_maintainerr_edition_pill_sync.py` (Windmill `f/plex/maintainerr_edition_pill_sync`, 00:30/08:30/16:30 UTC) stamps every Leaving Soon member with a Plex **Edition** pill ("Leaving Aug 28" — real deletion date) on the detail page, with store-and-restore of prior edition text (user edits win). Uses Plex TV Editions (released 2026-07, Plex Pass); the edit-API path preserves watch history, unlike `{edition-}` folder renames. It also re-renders the collection posters (Agregarr family pattern: red gradient + title + 2x2 member grid) on membership change, uploaded via `POST /api/collections/{id}/poster` so Maintainerr owns and pushes them. Gotcha: read membership from the **paged** `/api/collections/media/{id}/content/{p}` endpoint — the `media` array in `GET /api/collections` is truncated.
- An empty Leaving Soon collection means nothing is queued *right now* — **not** that the rules are off. They are armed and repopulate continuously.
- **Part-watched media is invisible to Maintainerr — hence the guard.** Plex only writes watch history on a **COMPLETED** view, and every Maintainerr watch property derives from that history:
  - shows — `sw_viewedEpisodes` / `sw_lastWatched` read history directly
  - movies — `viewCount` comes from `getWatchState()`, which returns `history.length` and falls back to 0 when there is none (it logs a warning for natively-watched-but-no-history items)

  So an episode started and never finished, or a film you are 77% through, reads as *never watched* and gets queued. Confirmed live against the real rules: 2001: A Space Odyssey (114/149 min), Hester Street (76/89), The Big Sleep 1946 (83/114), Killers of the Flower Moon and others all evaluated as deletable. Tautulli logs partial plays but drops anything under its `logging_ignore_interval = 120`s, so it is **not** a usable substitute (a 102-second play was missed entirely). The only complete signal is Plex's per-item `viewOffset` + `lastViewedAt`, which **no Maintainerr property exposes**.
  - Mitigation: `windmill/scripts/plex_maintainerr_partial_watch_guard.py`, deployed as `f/plex/maintainerr_partial_watch_guard` on the Windmill instance at bedrock, schedule `0 45 7,15,23 * * *` UTC (15 min before Maintainerr's `rules_handler_job_cron = 0 0-23/8 * * *`). It covers **both** libraries (TV section 2 → group 1, Movies section 1 → group 2) and maintains exclusions for anything with a resume point touched within 365 days — matching the rules' own window; a shorter one silently leaves part-watched media exposed.
  - It only ever retracts exclusions **it** created (tracked in Windmill state keyed by rule group), so manual vetoes are never touched.
  - **API gotcha:** removing an exclusion must pass `collectionId`, **not** `ruleGroupId` — Maintainerr's `removeExclusionWitData` dereferences `data.context.type` without a null check on the non-`collectionId` branch, so a `{mediaId, ruleGroupId}` body returns HTTP 500.
- **Exclusions are permanent opt-outs, not "remind me later", and they expand down the tree.** Excluding a show writes rows for the show **and every season/episode** beneath it (sharing `parent = <show ratingKey>`) — one show became 13 rows — so exclusion counts jump far faster than the number of titles you excluded. Deleting the single show row by id strands the children.
  - This is why the queues look small. As of 2026-07-29 the movie library had 508 titles older than a year, 467 of them never watched — but **445 were excluded during the manual review pass on 2026-07-28 14:00–15:00** (visible in the `collection_log` table: `Added a specific exclusion for "..."`), leaving just **2 movies queued**. TV sat at 13 shows / 0.50 TB.
  - Consequence: both rules now only catch **newly-aging** content — a trickle of titles crossing the 1-year mark that have not already been ruled on, not another multi-TB sweep. To reconsider a vetoed title its exclusion must be removed (UI, or a scripted bulk retraction).
  - Useful audit trail: `collection_log` in `maintainerr.sqlite` records every add/remove/handle with a timestamp — the fastest way to answer "why is this (not) in the queue".
- **v3 config gotcha:** the delete flags (`listExclusions`/`forceSeerr`/`arrAction`/`deleteAfterDays`) live on the **`collection`** table, NOT `rule_group`. `GET /api/rules` reads rule_group and shows them as `None` — read the `collection` table in `maintainerr.sqlite` (`docker cp maintainerr:/opt/data/maintainerr.sqlite`) for authoritative values.
- **One-time live purge (2026-07-28, grace bypassed just this once):** deleted **464 titles / ~9.7 TB** (316 movies via Radarr 1508→1192; 148 shows via Sonarr 993→845; TV 71→65.4 TB, Movies 20→16.0 TB). Driven **item-by-item** via `POST /api/collections/media/handle` `{collectionId, mediaId=ratingKey}` — this per-item endpoint **ignores grace** and deletes now, so the 30-day setting was never changed (no config to restore). 53 stale "ghost" rows (dead ratingKeys from a Plex rescan; content lives under new keys) returned `removed-missing` and freed nothing — expect ~10% of any tracked count to be such ghosts. Import-list exclusions written (Radarr 318 / Sonarr 393): to recover a deleted title, remove its exclusion in *arr before re-requesting or Seerr silently refuses the re-grab. Radarr/Sonarr **recycleBin is empty** → deletes are permanent unlinks, space freed immediately. After a bulk delete, run ONE full Plex section scan + emptyTrash per section (per-item Connect scans coalesce/drop).

**transcoding-gpu-benchmark** (`transcoding-gpu-benchmark/docker-compose.yml`) — SpaceinvaderOne's 4K transcode benchmark. **Runs on the plex LXC (CT 107 on pve-euler)** — added to arr 2026-08-04, **moved to plex 2026-08-05.**
- `spaceinvaderone/transcoding-gpu-benchmark:latest`, WebUI on **8088**, external volume `tgb-config` (~1.8 GB of test clips pulled on first run), `tmpfs /ramdisk` 512m, `devices: /dev/dri:/dev/dri`. Dockhand env **8** (plex), git_stacks id 28.
- **Why it moved:** arr's sole DRM node was `card1` on the **qxl** driver (QEMU's virtual display) with no `renderD*` node — nothing to encode with, so no GPU test was possible at all; it logged `detected GPUs: QEMU Virtual CPU version 2.5+` (the CPU). On the plex LXC it logs `detected GPUs: Meteor Lake-P [Intel Arc Graphics], Intel(R) Core(TM) Ultra 7 155H` — the real iGPU, via `/dev/dri/renderD128` on the **i915** driver.
- ⚠️ **It contends with Plex for that same iGPU.** The benchmark saturates the GPU by design, so a run will degrade or stall live Plex hardware transcodes. Run it when nobody is watching.
- ⚠️ **Exposure is the STATIC serve path, not DockTail** — plex-lxc has no Tailscale node and no docktail agent. `gpu-benchmark` lives in `ansible/roles/ts-static-serves/defaults/main.yml` targeting `http://192.168.86.40:8088`, advertised by tsvc-able / tsvc-baker (same as `plex` itself). The service name was kept across the move so the URL, the `ts-svc: gpu-benchmark` Kuma monitor and the servarr hub card all survived.
- The servarr hub probes it with a direct LAN `http://192.168.86.40:8088/` call from the advertiser (`_http_up` in `gen-hubs.py`), not over SSH like the docker-host apps — there is no Tailscale node to SSH into.

**lidarr** (`lidarr/docker-compose.yml`) — music manager, the Sonarr/Radarr counterpart (added 2026-11-26)
- `lscr.io/linuxserver/lidarr:latest` (3.1.6 at install), port **8686**, external volume `lidarr-data`. Dockhand env **3** (arr), git_stacks id **43**. DockTail service `lidarr.swallow-spectrum.ts.net`.
- Root folder `/music` = `/mnt/media/Music` on arr = `/volume1/multimedia/Music` on syn-media (33 artist folders, ripped CDs from 2019). Root-folder defaults are **monitor: none** for both existing and new items.
- ⚠️ **Adding a root folder makes Lidarr scan it and ADD every artist it can identify, by itself**, using the root folder's default monitor option. Created with `defaultMonitorOption: all`, it added 12 artists fully monitored (116 albums, 111 "wanted") within ~7 minutes — nothing was grabbed before it was caught. Create a root folder with `none`, or expect to unmonitor afterwards (`PUT /artist/editor`, `PUT /album/monitor`). Auto-added artists get a path built from the MusicBrainz name, which can miss the real folder by case (`Alex de Grassi` vs `Alex De Grassi`).
- **Library state (2026-11-26):** 23 artists, all unmonitored except **Sandy Owen → "Carols"** (the one monitored album; track 1 "Cantique De Noël" is missing on disk, and neither indexer had a release that day). ~half the artists have their files mapped; the rest are listed but their files sit under Unmapped Files (compilations/singles/classical that the `Standard` metadata profile or the 80 % album-match threshold excludes). Not added: `Various Artists` (781 files), the multi-performer classical folders, `Tee Vee Toons`, `The Swingfield Band`, `Windham Hill`, `Unknown artist`.
- Rename is off and tag writing is `no`; the import changed no files on the NAS.
- Download client: SABnzbd via the Tailscale Service on 443 + SSL, same as Sonarr/Radarr, category **`audio`** (SAB's stock category; there is no `music` category). No remote path mapping: `/downloads` is the same share in both containers.
- Indexers come from **Prowlarr** (application id 8, full sync, categories 3000-3060). Only NZBFinder and NZBgeek carry audio; AnimeTosho is not synced.
- API is **v1**, not v3 (`/api/v1/...`). Key: see shareables .env `LIDARR_API_KEY`, `LIDARR_URL`.
- **Explicit network subnet `10.201.0.0/24`** in the compose, so this stack did not take a slot from the bridge-pool countdown below. Reuse the next `10.201.x.0/24` for further arr stacks (booksarr has `.1`) until `default-address-pools` is set.
- On the servarr hub (Managers card, queue count) and the home index via `gen-hubs.py`.
- **Seerr (the `overseerr` container, v3.5.2) has no Lidarr support** — `GET /api/v1/settings/lidarr` is 404 where `/settings/radarr` is 401. Music cannot be requested through it.
- **Not done:** no `ts-svc: lidarr` Kuma monitor and no entry in the HA outage-push automation yet.

**booksarr** (`booksarr/docker-compose.yml`) — Listenarr, the audiobook manager, under the name the user chose (added 2026-12-20)
- `ghcr.io/listenarrs/listenarr:canary-1.11.6`, **pinned**: Listenarr publishes only `canary` builds (its README's `beta`/`stable` tags don't exist yet), so update by bumping the tag. Port **4545**, external volume `booksarr-data` at `/app/config` (`config.json` holds the API key). Dockhand env **3** (arr), git_stacks id **46**. DockTail service `booksarr.swallow-spectrum.ts.net` (auto-approved).
- Library `/audiobooks` = `/mnt/media/Audiobooks` on arr (new, empty folder on syn-media); downloads `/downloads` = `/mnt/docker/downloads`, the same path as Sonarr/Radarr.
- Subnet `10.201.1.0/24` (next arr stack: `10.201.2.0/24`).
- `AuthenticationRequired: false`, like the other arr apps (tailnet/LAN only). The UI still calls itself Listenarr.
- **Wired 2026-12-20:** download client SABnzbd at `sabnzbd.swallow-spectrum.ts.net:443` (SSL), category **`books`** (SAB's existing, otherwise unused one), no remote path mapping (SAB's `/downloads` is the same NAS folder). Indexers imported from Prowlarr (Settings → Indexers → Prowlarr import, `POST /api/v1/indexers/prowlarr/import`): NZBgeek + NZBFinder as Newznab via `https://prowlarr.swallow-spectrum.ts.net/<id>/api`, categories 3000,3030; AnimeTosho skipped by the import. Re-run the import after adding indexers in Prowlarr — Prowlarr cannot push to Listenarr.
- ⚠️ **Root folder gotchas:** Listenarr creates a default root folder at **`/app`** (inside the container) on first start — it was repointed to `/audiobooks` (`PUT /api/v1/rootfolders/1`). On the NFS share its case-sensitivity probe fails (`root_folder_target_unavailable`), so `caseSensitivityMode: "Sensitive"` is set explicitly.
- API: header `X-Api-Key`, key in `/app/config/config.json` (`ApiKey`). Unknown paths (incl. `/health`, `/ping`) return the web page with 200 — the real status route is anonymous `GET /api/v1/prowlarr/system/status` → `{"status":"ok",...}`.
- Monitoring: Kuma **154** `ts-svc: booksarr` (keyword `"status":"ok"` on that route); `sensor.ts_svc_booksarr_status` is in the HA outage-push automation. Hub: servarr Managers card + home Media tile, queue from `GET /api/v1/download/queue` (`items`).
- **Not done:** a Plex audiobook library.

**wizarr** (`wizarr/docker-compose.yml`) — Plex invitation / user-onboarding portal (added 2026-08-02)
- `ghcr.io/wizarrrr/wizarr:latest` (v2026.7.1), container port **5690** → host 5690 on arr, external volume `wizarr-data` mounted at `/data` (the entrypoint creates `/data/database`). TS service `wizarr.swallow-spectrum.ts.net` (DockTail); `APP_URL` is baked into compose so generated invite links use the tailnet name.
- **First run is unconfigured** — visit the URL and complete `/setup/` (create admin, then connect the Plex server) before handing out invites.
- **API key** (see shareables .env: `WIZARR_API_KEY`, `WIZARR_URL`). Header is `X-API-Key`; `GET /api/status` → `{users, invites, pending, expired}`, plus `/api/users` and `/api/invitations`. Swagger at `/api/docs/`.
- ⚠️ Wizarr stores only a bcrypt `key_hash` in the `api_key` table — **the plaintext key cannot be recovered from the container** (unlike every *arr app, whose key sits in a readable config). Losing it means minting a new one in the UI. A second copy lives at `~snadboy/.wizarr-api-key` on arr (mode 600) so the servarr hub probe can read it locally; recreate that file after any arr rebuild.
- Listed on the **servarr hub** (`home.swallow-spectrum.ts.net/#servarr`) under an "Access" card — shows pending-invite count, falling back to user count. See `ansible/roles/ts-static-serves/files/gen-hubs.py`.
- ⚠️ Docker's default `172.17–172.31` bridge pool is **exhausted on arr**, so `wizarr_default` fell through to `192.168.0.0/20`. **This is now 4 stacks away from breaking arr's LAN routing** — see the countdown below.

> ### ⚠️ arr bridge-pool countdown — 5 stacks to a LAN collision
> With `172.17–172.31` exhausted, every new stack on arr takes the next `192.168.x.0/20`:
> `192.168.0.0/20` (wizarr, 2026-08-02) → `.16` → `.32` → `.48` → `.64` → **`192.168.80.0/20` = 192.168.80.0–192.168.95.255, which CONTAINS the LAN `192.168.86.0/24`.**
> The 6th stack after wizarr will blackhole arr's own LAN traffic. (transcoding-gpu-benchmark
> briefly held `192.168.16.0/20`; removing it on 2026-08-05 returned that slot, so the count is
> back to 5 — but the pool is *allocated on demand*, so this only buys room, it doesn't fix it.)
> Fix before then: set an explicit `default-address-pools` (e.g. `10.201.0.0/16`, size 24) in
> `/etc/docker/daemon.json` on arr and restart Docker — note that restarts every container on the
> host, so schedule it.

**arr-dashboard** — **REMOVED 2026-08-01** (commit 4055ce6, superseded by live status on the servarr hub). Compose dir deleted.

> ✅ **Dead `git_stacks` rows cleaned up 2026-09-21.** Rows 25 (`arr-dashboard`),
> 19 (`kiosk-dashboard`, removed 2026-05-02) and 13 (`status-dashboard`, removed
> 2026-05-22) had outlived their compose files and failed the nightly deploy every
> night with `Compose file not found` — for up to four months. Verified first that no
> container by those names existed on any host and no compose file existed in the
> repo, then deleted the rows plus one orphaned `stack_sources` row, keeping
> `stack_events` as audit history. Registry went 22 → **19 stacks, zero in error**.
> DB backed up to `/app/data/db/dockhand.db.bak-deadrows-20260921-150640` first.
- `khak1s/arr-dashboard`, container port 3000 → **host 3005** (3000 taken by tracearr), external volume `arr-dashboard-data`. TS service `arr-dashboard.swallow-spectrum.ts.net`; WebAuthn pinned to that origin. First-run: create admin + add *arr instances via UI.

**Available / Upcoming Episodes** (Plex TV collections; 2026-07-31 redesign, replacing the day-old Episodes trio after real-world viewing found it noisy) —
- **Available Episodes - JaD/J/D** (renamed-in-place configs 831979/835232/835245→835235; Plex rks 62724/62734/62732): pool tag AND ≥1 downloaded-unwatched episode. If the show's next episode airs ≤30d (necessarily undownloaded), the tagger sets a detail-page **Edition chip** `S4E3 - Aug 6` — store-and-restore in `~/scripts/upcoming-chips.json` on arr; **Leaving Soon pills always win the slot** (chip job skips Maintainerr group-1 members via localhost:6246 paged endpoint). Dual-members (also on Upcoming) DO show the red banner here — see next bullet.
- **Upcoming Episodes** (config 960058, tag `upcoming-episodes`, autoPoster): monitored + has files + next **UNDOWNLOADED** episode ≤30d — regardless of watch state (2026-08-01: dual membership with Available is allowed; the caught-up-only rule was dropped by request). **Every Upcoming member gets the red banner** (2026-08-02 reversal, user decision after learning shows have ONE poster in Plex: banner-everywhere beats banner-gaps-in-Upcoming; dual-members therefore show banners on Available too — accepted). The patched `hasUnwatchedDownloaded` context field still exists but is no longer used in any condition. "Undownloaded" matters: pre-released boxsets (Granite Harbour S3 on iPlayer) have future *air* dates but files on disk — the tagger checks per-episode `hasFile` (NOT series `nextAiring`), and an agregarr-patch context field `sonarrNextAiringDownloaded` (season fileCount≥totalCount) suppresses the banner fields for the same case.
- **Banner template 39** (only one enabled for TV): condition = 3 OR-sections (daysUntilRelease / daysUntilNextEpisode / daysUntilNextSeason, each ≤30 AND monitored; watch-state gate removed 2026-08-02). The next-episode section was missing until 2026-08-01 (lost in the PUT-wipe incident) — symptom: banners only on season premieres, never mid-season. Template edits do NOT change item hashes — null `media_item_metadata.lastOverlayInputHash` for affected rks, then run the overlay job.
- ⚠️ **`applyOverlaysDuringSync` is OFF on all four shelf configs** (2026-08-01, deliberately): the collection-sync overlay path passes slim items with **no leafCount/viewedLeafCount** — with the 2026-08-02 gate removal this specific hazard is moot, but keep it off: the slim path can misevaluate any leaf-count-dependent condition that returns later. Banners stamp via the nightly 03:00 `overlay-application` job (or manual `POST /api/v1/settings/jobs/overlay-application/run`) — up to a day's lag for new members. Steady-state sweep is ~15 min (hash-skips); a full re-render after context/patch changes is SLOW (~15-20s/item, ~4h for 749 shows; RT fetches) — one died mid-run on an unexplained container restart, so verify completion, don't assume it.
- **Coming Soon** (118662) excludes all four configs → reduced to **new-series placeholders/trailers only** (returning premieres ≤30d land in Upcoming; CS's own window is 30d, so nothing returning remains).
- Tagger: `f/plex/jad_lifecycle_tagger` (30-min schedule) computes everything; tags by label with Agregarr `sonarrTagId` self-re-pointing.
- ⚠️ API-created Agregarr configs omit fields the UI always sets and later **validates** — config 960058 was missing `sonarrInstanceId` (empty instance dropdown) and `customTVTemplate` ("TV template is required" error blocking saves). When creating a config via API, copy the full field set from a UI-created sibling.
- **PRNZ / TMDB-orphan pipeline**: user created the TMDB entry (330416) + TVDB external id for Project Runway New Zealand; Agregarr's TVDB→TMDB lookup now succeeds, but the **Plex item still has only `tvdb://` in its Guid list** (Plex's cloud metadata lags new TMDB links by days) and Agregarr maps TMDB→Plex by GUID → `mapping completed found:0`. Self-heals when Plex ingests the link; a metadata refresh does NOT force it. Gotcha: with 0 mapped items the sync **refuses to modify the collection** ("No items to create collection from"), stranding stale members — removed Project Runway manually (`DELETE /library/collections/{rk}/children/{itemRk}`).
- ⚠️ **Agregarr template PUT wipes `applicationCondition` when omitted** (route explicitly nulls it) — a templateData-only PUT left banners condition-less for a day (part of the observed noise). Always send templateData AND applicationCondition together; verify via the PUT **response** (docker-cp'd sqlite reads miss WAL).

**Sonarr/Radarr → Plex** — both have a *Plex Media Server* Connect (updateLibrary on) so new arrivals/renames/deletes trigger an instant targeted Plex scan. `renameEpisodes`/`renameMovies` both ON. NOTE: for a *bulk* rename, do the renames then ONE full Plex section scan — the per-item burst gets coalesced/dropped by Plex, leaving stale paths (broken playback) until a full rescan.

---

## Hub pages (`ts-static-serves` role)

One static HTML page, **`home`**, generated on both advertiser VMs by `ts-gen-hubs`
(`ansible/roles/ts-static-serves/files/gen-hubs.py`) every 15 min and served as the
Tailscale Service `home.swallow-spectrum.ts.net` — the **index of EVERY service**,
searchable, live up/down. Start here.

The four topic hubs are **modals on `home`**, deep-linkable:

| Link | Covers |
|---|---|
| `home.swallow-spectrum.ts.net/#servarr` | media automation, live arr status |
| `home.swallow-spectrum.ts.net/#proxmox` | PVE nodes + guests, PBS datastores |
| `home.swallow-spectrum.ts.net/#containers` | every container across the fleet |
| `home.swallow-spectrum.ts.net/#zigbee` | Z2M servers + SLZB coordinator radios |

**Hub VIPs RETIRED 2026-10-10.** `servarr`, `proxmox`, `containers` and `zigbee` were
Tailscale Services of their own until the home redesign; they were dropped from
`ts_hubs` and their service definitions deleted. The modals are built from
`HUB_DATA`, which the hub renderers still fill on every run (their page output is
discarded), so the drill-downs never depended on those VIPs. Nothing in Kuma, HA or
`~/projects` linked to them (checked before retiring). Test a generator change
without touching the served page: `sudo TS_HUBS_OUTDIR=/tmp/ts-hubs-test python3
gen-hubs.py` on an advertiser.

**`home`'s service list is discovered from the local netmap** (`tailscale debug
netmap` → `DNS.ExtraRecords`), which is complete by construction and needs no
OAuth secret on the advertiser. ⚠️ Do **not** reduce this to scraping DockTail
labels + `/etc/ts-static-serves.txt`: that misses services advertised by hand-made
`tailscale serve` configs on other nodes (it silently dropped five). Those two
sources are read only to annotate *where* a service runs. Deploy with
`ansible-playbook -i inventory/hosts.yml playbooks/ts-static-serves.yml`.

**sbhome — REMOVED 2026-09-20.** A hand-built FastAPI dashboard on utilities whose
service list came from the **Traefik API**, retired in July 2026. It kept running
for two months serving a page with every panel empty, and its UniFi panel generated
failing controller logins (`429`) on each load. Replaced by the `home` hub;
container down, VIP service definition and Kuma monitor deleted, stack `git rm`'d.
Note `~/docker-homelab/sbhome/` still exists on utilities until that clone is pulled.

## Ansible

Located in `ansible/` subdirectory, used by Semaphore.

- **Inventory:** `ansible/inventory/hosts.yml`
- **Playbooks:** `ansible/playbooks/apt-update.yml`, `ansible/playbooks/beszel-agent-install.yml`, `ansible/playbooks/technitium-update.yml`
- **Roles:** `ansible/roles/beszel-agent/` (Linux SSH + LXC pct-exec install paths in one role)
- **Config:** `ansible/ansible.cfg` (ServerAliveInterval=30, pipelining on)
- **Schedule:** Biweekly `0 4 */14 * *` (Semaphore project "homelab")
- **Bulletin summary:** `apt-update.yml` final play POSTs a single summary to `ansible/apt-update` on the bulletin board (requires `BULLETIN_API_KEY` in Semaphore env — see `semaphore/.env.example`). Per-host rows use `status=error|warn|ok` to colour-accent errors red and reboot-required orange. `beszel-agent-install.yml` posts to topic `ansible/beszel-agent` with the same shape.

- `iot` removed from inventory (VM 113 destroyed)
- `fetch` added to `ubuntu_vms` group
- `bedrock` added to `ubuntu_vms` group
- `host-plex` removed from `ubuntu_vms` (VM retired 2026-04-10)
- `plex-lxc` (CT 107 on colossus) added to `lxc_containers`
- `sdevs` added to `managed_locally` (unattended-upgrades; excluded from apt_hosts)
- `pve-multivac` was dormant; restored 2026-05-01. ns-tertius (CT 112) DHCP IP drifted from .51→.53, fixed via UniFi reservation.

---

## Last Updated: 2026-07-29

---

## Topic: arr

This repo root is the working directory for a Remote Control topic session covering
media acquisition (sonarr, radarr, prowlarr, bazarr, sabnzbd, overseerr, agregarr,
tracearr, maintainerr, wizarr). Most arr work is **API calls via skills**, not editing
these compose files.

> Sessions rooted in `plex/`, `home-assistant/`, and `unifi-toolkit/` inherit this file
> too — those have their own `CLAUDE.md` for topic-scoped notes.

### Ask me things like
- "Why hasn't \<show\> downloaded?" / "what's stuck in the queue?"
- "Is the download stack healthy?" → `/arr-monitor`
- "Why did \<title\> get tagged / collected / deleted?" (often a scheduled job — below)
- "How much space would deduping reclaim?" → `/plex-dedup`
- "Approve the pending Overseerr requests"

### Something is mutating the library while you look at it

**Seven Windmill schedules act on this topic continuously.** A "why did this change?"
question is usually one of them, not a person:

| Every | Job |
|---|---|
| 5 min | `f/plex/sonarr_tag_mirror` |
| 30 min | `f/plex/jad_lifecycle_tagger` |
| 2 h | `f/plex/plex_dup_merge` · `f/plex/recently_added` |
| 3×/day | `f/plex/maintainerr_edition_pill_sync` · `f/plex/maintainerr_partial_watch_guard` |
| daily 04:30 | `f/plex/maintenance` |

Plus `plex-stereo` every 6 h on the Plex LXC (adds AAC 2.0 to new multichannel-only
media), and Maintainerr's own auto-delete rules. Check
`~/projects/docs/scheduled-work.md` before concluding anything was manual.

**Skills:** `/sonarr` · `/radarr` · (no `/lidarr` skill yet) · `/sabnzbd` · `/overseerr` · `/agregarr` ·
`/arr-monitor` · `/arr-troubleshoot` · `/plex-dedup` · `/tautulli` · `/dockhand`

**Never do this**
- **Never restart an unhealthy `docktail`.** It re-registers Tailscale services, which
  then go dark pending `service-host` approval — this took 8 bedrock services down on
  2026-08-01.
- **Never point the *arr apps' SABnzbd download client at the bare HTTP port.** It does
  not listen on the tailnet; use the Tailscale Service on 443 with `useSsl=true`.
- **Don't assume SABnzbd runs on the same host as the *arr apps.** It does not, and at
  least one skill doc says otherwise. Trust the configured URL — the actual host is in
  `CLAUDE.local.md` (gitignored; this repo is public).
- **Never make `docker-homelab` private without adding a Dockhand credential first.**
  Dockhand clones it *anonymously* — going private silently kills all 22 stack deploys.

<!-- Host names, URLs, and running state live in CLAUDE.local.md (gitignored). -->
