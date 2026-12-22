# docker-homelab

Docker Compose stacks for the homelab, deployed via [Dockhand](https://github.com/finsys/dockhand) + Hawser agents.

## Hosts

| Host | Stacks |
|------|--------|
| **utilities** | actual-budget, dockhand, peanut, firefly-iii, gotify, homepage, semaphore, status-dashboard, termix, uptime-kuma |
| **arr** | agregarr, bazarr, lidarr, maintainerr, overseerr, prowlarr, radarr, sonarr, tautulli, tracearr |
| **fetch** | sabnzbd |
| **bedrock** | pulse, cube-loop, sb-save |
| **edge** | cloudflare-overseerr, cloudflare-plex |
| **plex** | plex |

## Stacks

### Media (arr + fetch)

| Stack | Host | Description |
|-------|------|-------------|
| `agregarr/` | arr | Plex collection manager |
| `lidarr/` | arr | Music management |
| `overseerr/` | arr | Media request management |
| `prowlarr/` | arr | Indexer manager |
| `radarr/` | arr | Movie management |
| `sabnzbd/` | fetch | Usenet downloader |
| `sonarr/` | arr | TV series management |
| `tautulli/` | arr | Plex statistics and monitoring |
| `tracearr/` | arr | Media tracking |

### Infrastructure

| Stack | Host | Description |
|-------|------|-------------|
| `dockhand/` | utilities | Deployment manager |
| `homepage/` | utilities | Dashboard |
| `peanut/` | utilities | PeaNUT UPS dashboard (NUT on rpi-nut) |
| `semaphore/` | utilities | Ansible UI, port 3002 |
| `status-dashboard/` | utilities | Nginx status page |
| `uptime-kuma/` | utilities | Uptime monitoring |

### Media Server

| Stack | Host | Description |
|-------|------|-------------|
| `plex/` | plex | Plex Media Server, 12GB mem limit, CPU-only transcoding |

### IoT / Home Automation

| Stack | Host | Description |
|-------|------|-------------|
| `zigbee2mqtt/` | utilities, edge | Zigbee bridge (template — set Z2M_NAME/Z2M_PORT in .env) |

### Cloudflare Tunnels

| Stack | Host | Description |
|-------|------|-------------|
| `cloudflare-dockhand/` | utilities | Tunnel for Dockhand |
| `cloudflare-overseerr/` | edge | Tunnel for Overseerr |
| `cloudflare-plex/` | edge | Tunnel for Plex |

### Notifications

| Stack | Host | Description |
|-------|------|-------------|
| `gotify/` | utilities | Push notification server |

### Utilities / Tools

| Stack | Host | Description |
|-------|------|-------------|
| `actual-budget/` | utilities | Budgeting tool |
| `cube-loop/` | bedrock | Cube Loop puzzle game PWA — `cubeloop.swallow-spectrum.ts.net` (Dockhand stack) |
| `sb-save/` | bedrock | Cloud saves for the SB games (Tailscale identity) — `sbsave.swallow-spectrum.ts.net` (Dockhand stack, volume `sb-save-data`) |
| `firefly-iii/` | utilities | Financial management |
| `pulse/` | bedrock | Proxmox cluster monitoring (requires agents on PVE/PBS nodes) |
| `termix/` | utilities | Web terminal |

## Other Directories

| Path | Description |
|------|-------------|
| `ansible/` | Ansible inventory and playbooks (biweekly apt updates via Semaphore) |
| `home-assistant/` | HA blueprints (Blackshome + custom) |
