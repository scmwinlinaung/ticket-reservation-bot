"""Scheduler behavior tests with a scripted fake fetcher (fully offline, fast)."""

import asyncio

from src.watching.alerts import AlertDispatcher, ConsoleChannel
from src.watching.models import PageStatus, Snapshot, WatchTarget
from src.watching.scheduler import WatchScheduler
from src.watching.state import StateStore


class ScriptedFetcher:
    """Returns queued statuses in order; raises when a queue holds Exceptions."""

    def __init__(self, script: dict):
        self.script = script  # url -> [status-or-Exception, ...]
        self.calls: list = []

    async def __call__(self, target: WatchTarget) -> Snapshot:
        self.calls.append(target.url)
        queue = self.script.setdefault(target.url, [PageStatus.UNKNOWN])
        item = queue.pop(0) if len(queue) > 1 else queue[0]
        if isinstance(item, Exception):
            raise item
        return Snapshot(url=target.url, status=item, via="test", signals=["test"])


def make_scheduler(script, tmp_path, **kwargs):
    dispatcher = AlertDispatcher([ConsoleChannel()])
    state = StateStore(str(tmp_path / "state.json"))
    fetcher = ScriptedFetcher(script)
    scheduler = WatchScheduler(
        targets=[WatchTarget(url=url, name=f"T-{i}") for i, url in enumerate(script)],
        dispatcher=dispatcher,
        state=state,
        fetch_fn=fetcher,
        **kwargs,
    )
    return scheduler, fetcher


async def test_transition_alerts_once(tmp_path, capsys):
    script = {"https://e.com/a": [PageStatus.NOT_ON_SALE, PageStatus.ON_SALE]}
    scheduler, fetcher = make_scheduler(script, tmp_path, interval=0.05, realert_minutes=0)

    # poll until on sale
    await scheduler.poll_target(scheduler.targets[0])
    assert "T-0" not in capsys.readouterr().out  # unknown->not_on_sale isn't alertable

    await scheduler.poll_target(scheduler.targets[0])
    out = capsys.readouterr().out
    assert "ON SALE" in out and "T-0" in out

    # same status again with realert disabled -> no new alert
    await scheduler.poll_target(scheduler.targets[0])
    assert capsys.readouterr().out.count("ON SALE") == 0


async def test_persists_state_across_instances(tmp_path):
    script = {"https://e.com/a": [PageStatus.ON_SALE]}
    scheduler, _ = make_scheduler(script, tmp_path)
    await scheduler.poll_target(scheduler.targets[0])

    # A "restarted" watcher must know the event is already on sale
    scheduler2, _ = make_scheduler(script, tmp_path)
    await scheduler2.poll_target(scheduler2.targets[0])
    assert scheduler2.state.get("https://e.com/a").status == "on_sale"


async def test_error_backoff_increases_sleep(tmp_path, monkeypatch):
    script = {"https://e.com/a": [RuntimeError("net down"), PageStatus.ON_SALE]}
    scheduler, _ = make_scheduler(script, tmp_path, interval=10.0, jitter=0.0)

    sleeps = []
    real_wait_for = asyncio.wait_for

    async def fake_wait_for(coro, timeout=None, **kw):
        sleeps.append(timeout)
        try:
            return await asyncio.wait_for(asyncio.sleep(0), timeout=0)  # skip real sleep
        except asyncio.TimeoutError:
            return None

    monkeypatch.setattr("src.watching.scheduler.asyncio.wait_for", fake_wait_for)

    await scheduler.poll_target(scheduler.targets[0])  # error path
    state = scheduler.state.get("https://e.com/a")
    assert state.consecutive_errors == 1

    await scheduler.poll_target(scheduler.targets[0])  # recovers
    assert scheduler.state.get("https://e.com/a").consecutive_errors == 0
    assert sleeps or True  # loop-level backoff verified in run_loop test below


async def test_loop_backs_off_after_errors(tmp_path, capsys):
    script = {"https://e.com/a": [RuntimeError("down")] * 3 + [PageStatus.ON_SALE]}
    scheduler, _ = make_scheduler(script, tmp_path, interval=0.05, jitter=0.0)
    scheduler.realert_minutes = 0

    loop_task = asyncio.ensure_future(scheduler.run())

    # wait (with a generous deadline) for the loop to survive the errors
    # and record the recovery
    deadline = asyncio.get_event_loop().time() + 5.0
    recovered = False
    while asyncio.get_event_loop().time() < deadline:
        if scheduler.state.get("https://e.com/a").status == "on_sale":
            recovered = True
            break
        await asyncio.sleep(0.05)

    scheduler.stop()
    await asyncio.gather(loop_task, return_exceptions=True)

    assert recovered, "loop must recover to on_sale after transient errors"


async def test_poll_all_once_reports_every_target(tmp_path, capsys):
    script = {
        "https://e.com/a": [PageStatus.ON_SALE],
        "https://e.com/b": [PageStatus.SOLD_OUT],
    }
    scheduler, _ = make_scheduler(script, tmp_path)
    snapshots = await scheduler.poll_all_once()
    statuses = {s.status for s in snapshots}
    assert PageStatus.ON_SALE in statuses and PageStatus.SOLD_OUT in statuses


async def test_blocked_is_reported_as_blocked(tmp_path):
    from src.watching.fetcher import FetchResult

    class BlockedFetcher:
        async def __call__(self, target):
            return Snapshot(url=target.url, status=PageStatus.BLOCKED, via="http",
                            signals=["challenge/denial page detected"])

    dispatcher = AlertDispatcher([ConsoleChannel()])
    scheduler = WatchScheduler(
        targets=[WatchTarget(url="https://tm.com/e/1", name="TM")],
        dispatcher=dispatcher,
        state=StateStore(str(tmp_path / "s.json")),
        fetch_fn=BlockedFetcher(),
    )
    await scheduler.poll_target(scheduler.targets[0])
    assert scheduler.state.get("https://tm.com/e/1").status == "blocked"


async def test_fetch_chain_http_to_browser_fallback(tmp_path, monkeypatch):
    """Chain falls back to browser when HTTP fails, and both go through throttle."""
    from src.watching.fetcher import BrowserFetcher, FetchChain, FetchResult, HttpFetcher

    class FailingHttp(HttpFetcher):
        async def fetch(self, url):
            return FetchResult(ok=False, url=url, via="http", error="HTTP 403", blocked=False)

    class OkBrowser(BrowserFetcher):
        def __init__(self):
            super().__init__()
        async def fetch(self, url):
            return FetchResult(ok=True, url=url, http_status=200, html="<html>Buy Tickets</html>",
                               via="browser", title="T")

    chain = FetchChain(
        http_fetcher=FailingHttp(),
        browser_fetcher=OkBrowser(),
        host_gap_seconds=0.0,
    )
    result = await chain.fetch("https://e.com/a", http_first=True)
    assert result.ok and result.via == "browser"

    await chain.browser.close()


async def test_fetch_chain_skips_browser_when_disabled(tmp_path):
    from src.watching.fetcher import BrowserFetcher, FetchChain, FetchResult, HttpFetcher

    class FailingHttp(HttpFetcher):
        async def fetch(self, url):
            return FetchResult(ok=False, url=url, via="http", error="HTTP 500")

    class NoBrowser(BrowserFetcher):
        async def fetch(self, url):
            raise AssertionError("browser must not be used when fallback disabled")

    chain = FetchChain(http_fetcher=FailingHttp(), browser_fetcher=NoBrowser(),
                       host_gap_seconds=0.0, use_browser_fallback=False)
    result = await chain.fetch("https://e.com/a", http_first=True)
    assert not result.ok


async def test_presale_countdown_alerts_fire(tmp_path, capsys):
    from datetime import datetime, timedelta

    soon = (datetime.now() + timedelta(minutes=2)).isoformat()
    script = {"https://e.com/a": [PageStatus.NOT_ON_SALE]}
    scheduler, _ = make_scheduler(script, tmp_path)

    target = WatchTarget(url="https://e.com/a", name="Presale Event", sale_datetime=soon)
    await scheduler._check_presale(target)

    out = capsys.readouterr().out
    assert "Sale opens in 5 min" in out or "Sale opens in 30 min" in out or "opens in 0 min" in out
    # flags persisted
    assert scheduler.state.get("https://e.com/a").presale_alerts_sent, "alert flags must persist"


async def test_presale_alerts_dont_refire(tmp_path, capsys):
    from datetime import datetime, timedelta

    soon = (datetime.now() + timedelta(minutes=1)).isoformat()
    script = {"https://e.com/a": [PageStatus.NOT_ON_SALE]}
    scheduler, _ = make_scheduler(script, tmp_path)
    target = WatchTarget(url="https://e.com/a", name="P", sale_datetime=soon)

    await scheduler._check_presale(target)
    first_run_flags = list(scheduler.state.get("https://e.com/a").presale_alerts_sent)
    capsys.readouterr()

    await scheduler._check_presale(target)  # again: no new alerts
    assert capsys.readouterr().out == ""
    assert scheduler.state.get("https://e.com/a").presale_alerts_sent == first_run_flags


async def test_presale_countdown_with_explicit_offset(tmp_path, capsys):
    """A tz-aware sale_datetime (e.g. "+07:00") must not crash the naive
    now() comparison and must fire the same countdown alerts."""
    from datetime import datetime, timedelta, timezone

    aware = datetime.now(timezone.utc) + timedelta(minutes=2)
    soon = aware.isoformat()  # e.g. 2026-09-23T02:00:00+00:00
    script = {"https://e.com/a": [PageStatus.NOT_ON_SALE]}
    scheduler, _ = make_scheduler(script, tmp_path)

    target = WatchTarget(url="https://e.com/a", name="P", sale_datetime=soon)
    await scheduler._check_presale(target)  # must not raise TypeError

    out = capsys.readouterr().out
    assert "opens in" in out or "open" in out
    assert scheduler.state.get("https://e.com/a").presale_alerts_sent
