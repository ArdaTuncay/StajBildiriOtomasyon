"""Tüm toplayıcıların kullandığı ortak HTTP istemcisi.

- Site başına hız sınırı (iki istek arasında en az `min_interval_seconds`)
- robots.txt kontrolü (site başına 24 saat önbellek)
- Ağ hatası, 429 ve 5xx için üstel beklemeli tekrar deneme (Retry-After'a uyar)
"""

from __future__ import annotations

import asyncio
import logging
import time
from collections import defaultdict
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime
from email.utils import parsedate_to_datetime
from typing import Any
from urllib.parse import urlsplit
from urllib.robotparser import RobotFileParser

import httpx

from stajbot.config import HttpSettings

log = logging.getLogger(__name__)

RETRY_STATUSES = frozenset({429, 500, 502, 503, 504})
ROBOTS_TTL_SECONDS = 24 * 3600
ROBOTS_ERROR_TTL_SECONDS = 10 * 60
MAX_RETRY_DELAY_SECONDS = 60.0


class HttpError(Exception):
    """İstek başarısız oldu (ağ hatası veya tüm denemeler tükendi)."""


class HttpStatusError(HttpError):
    def __init__(self, url: str, status_code: int) -> None:
        super().__init__(f"HTTP {status_code}: {url}")
        self.url = url
        self.status_code = status_code


class RobotsDisallowed(HttpError):
    def __init__(self, url: str) -> None:
        super().__init__(f"robots.txt bu adrese erişime izin vermiyor: {url}")
        self.url = url


class HttpClient:
    def __init__(
        self,
        settings: HttpSettings | None = None,
        *,
        client: httpx.AsyncClient | None = None,
        sleep: Callable[[float], Awaitable[Any]] = asyncio.sleep,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self.settings = settings or HttpSettings()
        self._client = client or httpx.AsyncClient(
            timeout=self.settings.timeout_seconds,
            follow_redirects=True,
            headers={
                "User-Agent": self.settings.user_agent,
                "Accept-Language": "tr-TR,tr;q=0.9,en;q=0.8",
            },
        )
        self._sleep = sleep
        self._clock = clock
        self._host_locks: defaultdict[str, asyncio.Lock] = defaultdict(asyncio.Lock)
        self._last_request: dict[str, float] = {}
        self._robots: dict[str, tuple[RobotFileParser, float]] = {}
        self._robots_locks: defaultdict[str, asyncio.Lock] = defaultdict(asyncio.Lock)

    async def __aenter__(self) -> HttpClient:
        return self

    async def __aexit__(self, *exc: object) -> None:
        await self.aclose()

    async def aclose(self) -> None:
        await self._client.aclose()

    # ---------------------------------------------------------------- public

    async def get(self, url: str, *, check_robots: bool | None = None, **kw: Any) -> httpx.Response:
        return await self.request("GET", url, check_robots=check_robots, **kw)

    async def post(
        self, url: str, *, check_robots: bool | None = None, **kw: Any
    ) -> httpx.Response:
        return await self.request("POST", url, check_robots=check_robots, **kw)

    async def get_json(self, url: str, **kw: Any) -> Any:
        resp = await self.get(url, **kw)
        return resp.json()

    async def get_text(self, url: str, **kw: Any) -> str:
        resp = await self.get(url, **kw)
        return resp.text

    async def is_allowed(self, url: str) -> bool:
        if not self.settings.respect_robots:
            return True
        parser = await self._robots_for(url)
        return parser.can_fetch(self.settings.user_agent, url)

    async def request(
        self, method: str, url: str, *, check_robots: bool | None = None, **kw: Any
    ) -> httpx.Response:
        if check_robots is None:
            check_robots = self.settings.respect_robots
        if check_robots and not await self.is_allowed(url):
            raise RobotsDisallowed(url)

        host = _origin(url)
        attempts = self.settings.max_attempts
        for attempt in range(1, attempts + 1):
            await self._throttle(host)
            try:
                resp = await self._client.request(method, url, **kw)
            except httpx.TransportError as exc:
                if attempt == attempts:
                    raise HttpError(f"{method} {url} başarısız: {exc!r}") from exc
                delay = self._backoff(attempt)
                log.info(
                    "ağ hatası, %.1f sn sonra tekrar (%d/%d): %s", delay, attempt, attempts, url
                )
                await self._sleep(delay)
                continue

            if resp.status_code in RETRY_STATUSES and attempt < attempts:
                delay = _retry_after(resp) or self._backoff(attempt)
                delay = min(delay, MAX_RETRY_DELAY_SECONDS)
                log.info(
                    "HTTP %d, %.1f sn sonra tekrar (%d/%d): %s",
                    resp.status_code,
                    delay,
                    attempt,
                    attempts,
                    url,
                )
                await self._sleep(delay)
                continue
            if resp.status_code >= 400:
                raise HttpStatusError(url, resp.status_code)
            return resp

        raise AssertionError("unreachable")  # pragma: no cover

    # --------------------------------------------------------------- private

    def _backoff(self, attempt: int) -> float:
        return self.settings.backoff_base_seconds * (2 ** (attempt - 1))

    async def _throttle(self, host: str) -> None:
        async with self._host_locks[host]:
            last = self._last_request.get(host)
            if last is not None:
                wait = last + self.settings.min_interval_seconds - self._clock()
                if wait > 0:
                    await self._sleep(wait)
            self._last_request[host] = self._clock()

    async def _robots_for(self, url: str) -> RobotFileParser:
        origin = _origin(url)
        async with self._robots_locks[origin]:
            cached = self._robots.get(origin)
            if cached and cached[1] > self._clock():
                return cached[0]
            parser, ttl = await self._fetch_robots(origin)
            self._robots[origin] = (parser, self._clock() + ttl)
            return parser

    async def _fetch_robots(self, origin: str) -> tuple[RobotFileParser, float]:
        parser = RobotFileParser(f"{origin}/robots.txt")
        await self._throttle(origin)
        try:
            resp = await self._client.get(f"{origin}/robots.txt")
        except httpx.TransportError as exc:
            log.warning("robots.txt alınamadı (%r), geçici olarak erişim kapalı: %s", exc, origin)
            parser.disallow_all = True
            return parser, ROBOTS_ERROR_TTL_SECONDS

        status = resp.status_code
        if status in (401, 403):
            parser.disallow_all = True
        elif 400 <= status < 500:
            parser.allow_all = True
        elif status >= 500:
            parser.disallow_all = True
            return parser, ROBOTS_ERROR_TTL_SECONDS
        else:
            parser.parse(resp.text.splitlines())
        return parser, ROBOTS_TTL_SECONDS


def _origin(url: str) -> str:
    parts = urlsplit(url)
    if not parts.scheme or not parts.netloc:
        raise ValueError(f"geçersiz URL: {url!r}")
    return f"{parts.scheme}://{parts.netloc}".lower()


def _retry_after(resp: httpx.Response) -> float | None:
    value = resp.headers.get("Retry-After")
    if not value:
        return None
    value = value.strip()
    if value.isdigit():
        return float(value)
    try:
        when = parsedate_to_datetime(value)
    except (TypeError, ValueError):
        return None
    if when.tzinfo is None:
        when = when.replace(tzinfo=UTC)
    return max(0.0, (when - datetime.now(UTC)).total_seconds())
