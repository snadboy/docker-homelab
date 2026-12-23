"""Sonarr, Radarr, SABnzbd and SB Notify over HTTP."""

import asyncio
import time

import httpx

PAGE_SIZE = 200


class ArrClient:
    def __init__(self, name: str, url: str, api_key: str, http: httpx.AsyncClient):
        self.name, self.base, self.http = name, url.rstrip("/"), http
        self.headers = {"X-Api-Key": api_key}

    async def _call(self, method: str, path: str, timeout: float = 30, **kw):
        r = await self.http.request(method, f"{self.base}/api/v3{path}", headers=self.headers, timeout=timeout, **kw)
        r.raise_for_status()
        return r.json() if r.content else None

    async def queue(self) -> list[dict]:
        extra = ({"includeSeries": "true", "includeEpisode": "true", "includeUnknownSeriesItems": "true"}
                 if self.name == "Sonarr" else {"includeMovie": "true", "includeUnknownMovieItems": "true"})
        records: list[dict] = []
        page = 1
        while True:
            body = await self._call("GET", "/queue", params={"page": page, "pageSize": PAGE_SIZE, **extra})
            records += body["records"]
            if not body["records"] or len(records) >= body["totalRecords"]:
                return records
            page += 1

    async def import_candidates(self, download_id: str) -> list[dict]:
        # reads the files over the network share, so it can be slow
        return await self._call("GET", "/manualimport", timeout=90,
                                params={"downloadId": download_id, "filterExistingFiles": "false"})

    async def remove(self, queue_ids: list[int], blocklist: bool, search: bool) -> None:
        await self._call("DELETE", "/queue/bulk", timeout=60, json={"ids": queue_ids}, params={
            "removeFromClient": "true", "blocklist": str(blocklist).lower(), "skipRedownload": str(not search).lower()})

    async def command(self, body: dict, wait: float = 60) -> dict:
        """Start a command and wait for it to end, up to `wait` seconds."""
        cmd = await self._call("POST", "/command", json=body)
        deadline = time.monotonic() + wait
        while cmd["status"] in ("queued", "started") and time.monotonic() < deadline:
            await asyncio.sleep(1)
            cmd = await self._call("GET", f"/command/{cmd['id']}")
        return cmd


class SabClient:
    def __init__(self, url: str, api_key: str, http: httpx.AsyncClient):
        self.base, self.key, self.http = url.rstrip("/"), api_key, http

    async def _call(self, **params) -> dict:
        r = await self.http.get(f"{self.base}/api", params={**params, "output": "json", "apikey": self.key}, timeout=30)
        r.raise_for_status()
        body = r.json()
        if body.get("status") is False:
            raise ValueError(f"SABnzbd: {body.get('error') or 'refused'}")
        return body

    async def resume(self, nzo_id: str) -> str:
        """Resume the item, and the whole queue if that is what is paused."""
        whole = (await self._call(mode="queue", limit=1))["queue"].get("paused")
        await self._call(mode="queue", name="resume", value=nzo_id)
        if whole:
            await self._call(mode="resume")
            return "Resumed, along with the whole SABnzbd queue, which was paused."
        return "Resumed in SABnzbd."


async def resolve_alert(http: httpx.AsyncClient, ha_url: str, token: str, key: str) -> None:
    r = await http.post(f"{ha_url.rstrip('/')}/api/services/sb_notify/resolve", timeout=15,
                        headers={"Authorization": f"Bearer {token}"},
                        json={"key": key, "message": "Sonarr and Radarr queues are clean"})
    r.raise_for_status()
