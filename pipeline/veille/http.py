"""Client HTTP avec limitation de débit par hôte et nouvelles tentatives."""
from __future__ import annotations

import time
from typing import Any
from urllib.parse import urlparse

import httpx


class HttpError(Exception):
    """Échec réseau ou HTTP après toutes les tentatives (source indisponible)."""


RETRY_STATUS = {429, 500, 502, 503, 504}


class HttpClient:
    def __init__(
        self,
        user_agent: str,
        timeout: float = 30.0,
        retries: int = 3,
        min_interval: dict[str, float] | None = None,
        default_interval: float = 0.3,
    ) -> None:
        self._client = httpx.Client(
            timeout=timeout,
            headers={"User-Agent": user_agent},
            follow_redirects=True,
        )
        self.retries = retries
        self.min_interval = min_interval or {}
        self.default_interval = default_interval
        self._last: dict[str, float] = {}

    def _throttle(self, url: str) -> None:
        host = urlparse(url).hostname or ""
        interval = self.min_interval.get(host, self.default_interval)
        last = self._last.get(host, 0.0)
        wait = interval - (time.monotonic() - last)
        if wait > 0:
            time.sleep(wait)
        self._last[host] = time.monotonic()

    def request(self, method: str, url: str, **kwargs: Any) -> httpx.Response:
        error: str = ""
        for attempt in range(self.retries):
            self._throttle(url)
            try:
                resp = self._client.request(method, url, **kwargs)
            except httpx.HTTPError as exc:  # erreurs de transport / délai dépassé
                error = f"{type(exc).__name__}: {exc}"
                time.sleep(2 ** attempt)
                continue
            if resp.status_code in RETRY_STATUS:
                error = f"HTTP {resp.status_code}"
                time.sleep(2 ** (attempt + 1))
                continue
            return resp
        raise HttpError(f"{method} {url} — {error or 'échec'}")

    def get(self, url: str, **kwargs: Any) -> httpx.Response:
        return self.request("GET", url, **kwargs)

    def post(self, url: str, **kwargs: Any) -> httpx.Response:
        return self.request("POST", url, **kwargs)

    def close(self) -> None:
        self._client.close()
