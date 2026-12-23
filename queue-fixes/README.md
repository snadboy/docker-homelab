# queue-fixes

A page for Sonarr and Radarr queue problems: what is wrong, the fixes that fit, one of them
recommended. `https://queue-fixes.swallow-spectrum.ts.net` (Tailscale only, bedrock).

- **Nothing changes until a fix is tapped.** Fixes that delete a download need a second tap.
  Only the Tailscale logins in `ALLOWED_USERS` can run one; everyone else can only look.
- The 7:00 AM alert is the Windmill job `f/plex/arr_queue_scan`
  (`windmill/scripts/plex_arr_queue_scan.py`), which reads `/api/problems` here.
- What counts as a problem, the fixes and the recommendation are rules in `app/problems.py`,
  keyed on the messages Sonarr and Radarr give. An unrecognised message recommends "Check again".
- Log of every fix: `/data/logs/queue-fixes.log` in the `queue-fixes-data` volume.

## Ship a change

The push builds `ghcr.io/snadboy/queue-fixes:<commit>`. Dockhand only redeploys on a git change,
so then set that commit as the image tag in `docker-compose.yml`.

Tests: `pip install -r requirements.txt pytest && python -m pytest`
