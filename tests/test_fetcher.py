"""FetchChain / BrowserFetcher behavior tests (offline, fake transports)."""

from src.watching.fetcher import BrowserFetcher, FetchChain, FetchResult, HttpFetcher
from src.watching.models import PageStatus


class StaticHttp(HttpFetcher):
    def __init__(self, result: FetchResult):
        self._result = result

    async def fetch(self, url):
        return self._result


class StaticBrowser(BrowserFetcher):
    def __init__(self, result: FetchResult):
        super().__init__()
        self._result = result

    async def fetch(self, url):
        return self._result

    async def close(self):
        pass


def http_result(html: str, ok: bool = True, status: int = 200) -> FetchResult:
    return FetchResult(ok=ok, url="https://e.com/a", http_status=status, html=html, via="http")


def browser_result(html: str) -> FetchResult:
    return FetchResult(ok=True, url="https://e.com/a", http_status=200, html=html, via="browser-chromium")


JS_SHELL_HTML = '<html><head><title>Event</title></head><body><div id="root"></div></body></html>'
ONSALE_HTML = "<html><body><a>Buy Tickets</a></body></html>"


async def test_chain_escalates_unknown_to_browser():
    chain = FetchChain(
        http_fetcher=StaticHttp(http_result(JS_SHELL_HTML)),
        browser_fetcher=StaticBrowser(browser_result(ONSALE_HTML)),
        host_gap_seconds=0.0,
    )
    result = await chain.fetch("https://e.com/a", http_first=True)
    assert result.ok and result.via == "browser-chromium"
    assert "Buy Tickets" in result.html
    await chain.browser.close()


async def test_chain_keeps_http_when_signals_present():
    chain = FetchChain(
        http_fetcher=StaticHttp(http_result(ONSALE_HTML)),
        browser_fetcher=StaticBrowser(FetchResult(ok=False, url="x", error="should not be used")),
        host_gap_seconds=0.0,
    )
    result = await chain.fetch("https://e.com/a", http_first=True)
    assert result.ok and result.via == "http"
    await chain.browser.close()


async def test_chain_keeps_http_if_browser_worse():
    chain = FetchChain(
        http_fetcher=StaticHttp(http_result(JS_SHELL_HTML)),
        browser_fetcher=StaticBrowser(FetchResult(ok=False, url="x", error="HTTP 500")),
        host_gap_seconds=0.0,
    )
    result = await chain.fetch("https://e.com/a", http_first=True)
    assert result.via == "http", "failed browser render must not replace an HTTP 200"
    await chain.browser.close()


async def test_chain_no_escalation_when_fallback_disabled():
    chain = FetchChain(
        http_fetcher=StaticHttp(http_result(JS_SHELL_HTML)),
        browser_fetcher=StaticBrowser(FetchResult(ok=False, url="x", error="unused")),
        host_gap_seconds=0.0,
        use_browser_fallback=False,
    )
    result = await chain.fetch("https://e.com/a", http_first=True)
    assert result.via == "http"
    await chain.browser.close()


def test_engine_retry_decision():
    bf = BrowserFetcher(engine="auto")

    bf._engine = "chromium"
    blocked = FetchResult(ok=False, url="x", http_status=403, blocked=True)
    denied = FetchResult(ok=False, url="x", http_status=401, blocked=False)
    assert bf._should_retry_other_engine(blocked) is True
    assert bf._should_retry_other_engine(denied) is True

    ok = FetchResult(ok=True, url="x", http_status=200)
    assert bf._should_retry_other_engine(ok) is False

    server_error = FetchResult(ok=False, url="x", http_status=500)
    assert bf._should_retry_other_engine(server_error) is False, "5xx is not a block"


def test_engine_fixed_never_retries():
    bf = BrowserFetcher(engine="chromium")
    bf._engine = "chromium"
    blocked = FetchResult(ok=False, url="x", http_status=403, blocked=True)
    assert bf._should_retry_other_engine(blocked) is False
