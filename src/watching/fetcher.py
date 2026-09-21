"""Page fetchers: polite HTTP first, real-browser render as fallback.

The watcher is a *monitor*, not a purchaser: it reads public pages the way a
user would, at modest intervals, and never tries to defeat anti-bot systems.
If a provider blocks a read we record PageStatus.BLOCKED and back off rather
than escalate.
"""

import asyncio
import random
import time
from dataclasses import dataclass, field
from typing import Dict, Optional
from urllib.parse import urlparse

from src.utils import get_logger, random_user_agent
from src.watching.models import PageStatus

# Marker strings that indicate we hit a bot challenge / denial page instead of
# real content. Seeing these means "blocked", NOT "sold out".
BLOCK_MARKERS = [
    "datadome",
    "perimeterx",
    "px-captcha",
    "captcha-delivery",
    "access denied",
    "request blocked",
    "unusual activity",
    "are you a human",
    "verify you are",
    "ddos-guard",
    "just a moment",  # cloudflare challenge
    "cf-chl",
]

DEFAULT_TIMEOUT_HTTP = 25  # seconds
DEFAULT_TIMEOUT_BROWSER_MS = 45000


@dataclass
class FetchResult:
    """Outcome of one fetch attempt."""

    ok: bool
    url: str
    http_status: Optional[int] = None
    html: Optional[str] = None
    title: Optional[str] = None
    via: Optional[str] = None
    error: Optional[str] = None
    blocked: bool = False
    elapsed_ms: int = 0


class HostThrottle:
    """Enforce a minimum gap between requests to the same host."""

    def __init__(self, min_gap_seconds: float = 15.0):
        self.min_gap = min_gap_seconds
        self._last: Dict[str, float] = {}
        self._locks: Dict[str, asyncio.Lock] = {}

    def _lock_for(self, host: str) -> asyncio.Lock:
        if host not in self._locks:
            self._locks[host] = asyncio.Lock()
        return self._locks[host]

    async def wait_turn(self, url: str) -> None:
        host = urlparse(url).netloc
        async with self._lock_for(host):
            last = self._last.get(host)
            if last is not None:
                remaining = self.min_gap - (time.monotonic() - last)
                if remaining > 0:
                    await asyncio.sleep(remaining)
            self._last[host] = time.monotonic()


class HttpFetcher:
    """Plain HTTP fetch with browser-like headers."""

    def __init__(self, timeout: int = DEFAULT_TIMEOUT_HTTP, extra_headers: Optional[dict] = None):
        self.timeout = timeout
        self.extra_headers = extra_headers or {}

    def _fetch_sync(self, url: str) -> FetchResult:
        import requests

        headers = {
            "User-Agent": random_user_agent(),
            "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
            "Accept-Language": "en-US,en;q=0.9,th-TH;q=0.8",
        }
        headers.update(self.extra_headers)

        started = time.monotonic()
        try:
            resp = requests.get(url, headers=headers, timeout=self.timeout, allow_redirects=True)
            elapsed = int((time.monotonic() - started) * 1000)
            html = resp.text if resp.status_code < 400 else None
            blocked = html is not None and _looks_blocked(html)
            return FetchResult(
                ok=resp.status_code < 400 and not blocked,
                url=url,
                http_status=resp.status_code,
                html=html,
                title=_extract_title(html),
                via="http",
                blocked=blocked,
                error=None if resp.status_code < 400 else f"HTTP {resp.status_code}",
                elapsed_ms=elapsed,
            )
        except Exception as e:
            elapsed = int((time.monotonic() - started) * 1000)
            return FetchResult(ok=False, url=url, via="http", error=f"{type(e).__name__}: {e}", elapsed_ms=elapsed)

    async def fetch(self, url: str) -> FetchResult:
        loop = asyncio.get_event_loop()
        return await loop.run_in_executor(None, self._fetch_sync, url)


class BrowserFetcher:
    """Fetch by rendering in a real (headless) browser via Playwright.

    A single browser is shared across fetches; each fetch uses a fresh page in
    one context. This is an actual browser viewing a public page - no spoofing
    beyond normal browser defaults.

    engine: "chromium", "webkit", or "auto" (chromium first; on an edge block
    like Akamai's Access Denied, retry with webkit - some providers' CDNs treat
    the two real engines differently).
    """

    def __init__(
        self,
        headless: bool = True,
        timeout_ms: int = DEFAULT_TIMEOUT_BROWSER_MS,
        engine: str = "chromium",
    ):
        self.headless = headless
        self.timeout_ms = timeout_ms
        self.engine_setting = engine if engine in ("chromium", "webkit", "auto") else "chromium"
        self._engine = self.engine_setting if self.engine_setting != "auto" else "chromium"
        self._playwright = None
        self._browser = None
        self._context = None
        self.logger = get_logger()
        # Locks are created lazily, NOT in __init__: on Python 3.9 asyncio.Lock
        # binds to the event loop at construction, and this object is often
        # built before asyncio.run() starts its loop (CLI path). A lock bound
        # to the wrong loop makes the second concurrent acquirer fail with
        # "got Future attached to a different loop".
        self.__state_lock = None   # guards browser lifecycle state
        self.__fetch_lock = None   # serializes fetches; engine switches mutate
        # the shared browser, so concurrent fetches are unsafe

    @property
    def _lock(self) -> asyncio.Lock:
        if self.__state_lock is None:
            self.__state_lock = asyncio.Lock()
        return self.__state_lock

    @property
    def _fetch_lock(self) -> asyncio.Lock:
        if self.__fetch_lock is None:
            self.__fetch_lock = asyncio.Lock()
        return self.__fetch_lock

    async def _launch(self, engine: str):
        if self._playwright is None:
            from playwright.async_api import async_playwright

            self._playwright = await async_playwright().start()
        if engine == "webkit":
            return await self._playwright.webkit.launch(headless=self.headless)
        return await self._playwright.chromium.launch(headless=self.headless)

    async def _ensure_browser(self):
        async with self._lock:
            if self._browser is not None and self._browser.is_connected():
                return
            try:
                self._browser = await self._launch(self._engine)
            except Exception as e:
                fallback = "chromium" if self._engine == "webkit" else "webkit"
                self.logger.warning(f"{self._engine} launch failed ({e}), trying {fallback}")
                self._engine = fallback
                self._browser = await self._launch(self._engine)
            self._context = await self._browser.new_context(
                user_agent=random_user_agent(),
                viewport={"width": 1440, "height": 900},
                locale="en-US",
            )

    async def _switch_engine(self) -> bool:
        """Switch to the other engine; returns False if already on it."""
        target = "webkit" if self._engine == "chromium" else "chromium"
        if self._engine == target:
            return False
        async with self._lock:
            try:
                if self._context:
                    await self._context.close()
                if self._browser:
                    await self._browser.close()
            except Exception:
                pass
            self._browser = None
            self._context = None
            self._engine = target
        self.logger.info(f"Browser engine switched to {target}")
        return True

    def _should_retry_other_engine(self, result: FetchResult) -> bool:
        if self.engine_setting != "auto":
            return False
        blocked = result.blocked or result.http_status in (401, 403)
        return blocked

    async def _fetch_once(self, url: str) -> FetchResult:
        page = None
        started = time.monotonic()
        engine_name = self._engine
        try:
            page = await self._context.new_page()
            resp = await page.goto(url, wait_until="domcontentloaded", timeout=self.timeout_ms)
            # Give client-rendered content a short, bounded window to appear
            await page.wait_for_timeout(3000)
            html = await page.content()
            title = await page.title()
            status = resp.status if resp else None
            elapsed = int((time.monotonic() - started) * 1000)
            blocked = _looks_blocked(html) or (status is not None and status in (401, 403, 429))
            return FetchResult(
                ok=status is not None and status < 400 and not blocked,
                url=url,
                http_status=status,
                html=html,
                title=title or None,
                via=f"browser-{engine_name}",
                blocked=blocked,
                error=None if status is None or status < 400 else f"HTTP {status}",
                elapsed_ms=elapsed,
            )
        except Exception as e:
            elapsed = int((time.monotonic() - started) * 1000)
            return FetchResult(
                ok=False, url=url, via=f"browser-{engine_name}",
                error=f"{type(e).__name__}: {e}", elapsed_ms=elapsed,
            )
        finally:
            if page is not None:
                try:
                    await page.close()
                except Exception:
                    pass

    async def fetch(self, url: str) -> FetchResult:
        # One browser fetch at a time: an engine switch tears down the shared
        # browser, which would corrupt any concurrent in-flight fetch.
        async with self._fetch_lock:
            await self._ensure_browser()
            result = await self._fetch_once(url)
            if self._should_retry_other_engine(result) and await self._switch_engine():
                await self._ensure_browser()  # relaunch on the new engine
                retry = await self._fetch_once(url)
                return retry if retry.ok or not retry.blocked else result
            return result

    async def close(self):
        async with self._lock:
            try:
                if self._context:
                    await self._context.close()
                if self._browser:
                    await self._browser.close()
                if self._playwright:
                    await self._playwright.stop()
            except Exception:
                pass
            self._browser = None
            self._context = None
            self._playwright = None


class FetchChain:
    """Try polite HTTP first; fall back to a real browser render when needed.

    Escalation happens on two conditions:
      - HTTP failed or was blocked, or
      - HTTP succeeded but the page yielded no recognizable status (typical
        for client-rendered React apps whose raw HTML is an empty shell).

    Providers can set http_first=False to go straight to the browser (used for
    providers whose edge unconditionally challenges plain clients).
    """

    def __init__(
        self,
        http_fetcher: Optional[HttpFetcher] = None,
        browser_fetcher: Optional[BrowserFetcher] = None,
        host_gap_seconds: float = 15.0,
        use_browser_fallback: bool = True,
        browser_engine: str = "chromium",
    ):
        self.http = http_fetcher or HttpFetcher()
        self.browser = browser_fetcher or BrowserFetcher(engine=browser_engine)
        self.throttle = HostThrottle(host_gap_seconds)
        self.use_browser_fallback = use_browser_fallback
        self.logger = get_logger()

    async def fetch(self, url: str, http_first: bool = True) -> FetchResult:
        await self.throttle.wait_turn(url)

        if http_first:
            result = await self.http.fetch(url)
            if result.ok:
                if not self.use_browser_fallback:
                    return result
                # Rendered check for JS-only pages: raw HTML present but no
                # status signals found
                status, _ = _status_of(result.html)
                if status != PageStatus.UNKNOWN:
                    return result
                self.logger.debug(f"HTTP page for {url} has no status signals; rendering in browser")
                await self.throttle.wait_turn(url)
                browser_result = await self.browser.fetch(url)
                return browser_result if browser_result.ok else result

            self.logger.debug(f"HTTP fetch insufficient for {url} ({result.error or 'blocked'}), trying browser")
            if not self.use_browser_fallback:
                return result
            await self.throttle.wait_turn(url)

        return await self.browser.fetch(url)


def _status_of(html: Optional[str]):
    """Late-bound status detection (avoids an import cycle at module load)."""
    from src.watching.detection import detect_status

    return detect_status(html)


def _extract_title(html: Optional[str]) -> Optional[str]:
    if not html:
        return None
    import re

    m = re.search(r"<title[^>]*>([^<]{1,300})</title>", html, re.IGNORECASE)
    return m.group(1).strip() if m else None


def _looks_blocked(html: Optional[str]) -> bool:
    if not html:
        return False
    lowered = html[:50000].lower()
    return any(marker in lowered for marker in BLOCK_MARKERS)
