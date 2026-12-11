"""WatchScheduler: concurrent per-target polling with jitter, backoff,
transition alerts, pre-sale countdowns and persistent state.
"""

import asyncio
import random
from datetime import datetime, timedelta
from typing import Callable, List, Optional

from src.utils import get_logger, parse_datetime
from src.watching.alerts import AlertDispatcher
from src.watching.detection import detect_status
from src.watching.fetcher import FetchChain
from src.watching.models import (
    ALERTABLE_STATUSES,
    PageStatus,
    Snapshot,
    Transition,
    WatchTarget,
)
from src.watching.providers import detect_provider
from src.watching.state import StateStore

DEFAULT_INTERVAL = 120.0
DEFAULT_JITTER = 0.25
MAX_BACKOFF = 900.0  # 15 minutes worst case between polls
PRESALE_ALERT_MINUTES = [30, 5, 0]
DEFAULT_REALERT_MINUTES = 10.0  # re-alert while ON_SALE persists; 0 disables


class WatchScheduler:
    def __init__(
        self,
        targets: List[WatchTarget],
        dispatcher: AlertDispatcher,
        state: StateStore,
        fetch_chain: Optional[FetchChain] = None,
        interval: float = DEFAULT_INTERVAL,
        jitter: float = DEFAULT_JITTER,
        realert_minutes: float = DEFAULT_REALERT_MINUTES,
        fetch_fn: Optional[Callable] = None,  # injectable for tests
    ):
        self.targets = targets
        self.dispatcher = dispatcher
        self.state = state
        self.chain = fetch_chain or FetchChain()
        self.interval = interval
        self.jitter = jitter
        self.realert_minutes = realert_minutes
        self._fetch_fn = fetch_fn or self._default_fetch
        self._tasks: List[asyncio.Task] = []
        self._cycle_count = 0
        self.logger = get_logger()
        # Lazily created: on Python 3.9 asyncio.Event binds to the loop at
        # construction, and the scheduler is typically built before
        # asyncio.run() starts its loop (CLI path).
        self.__stop = None

    @property
    def _stop(self) -> asyncio.Event:
        if self.__stop is None:
            self.__stop = asyncio.Event()
        return self.__stop

    # ---------------------------------------------------------------- polling

    async def _default_fetch(self, target: WatchTarget) -> Snapshot:
        provider = detect_provider(target.url)
        result = await self.chain.fetch(target.url, http_first=provider.http_first)

        if result.html is None:
            status, signals = PageStatus.ERROR, [result.error or "no content"]
        elif result.blocked:
            status, signals = PageStatus.BLOCKED, ["challenge/denial page detected"]
        else:
            status, signals = detect_status(result.html)

        return Snapshot(
            url=target.url,
            status=status,
            title=result.title,
            http_status=result.http_status,
            via=result.via,
            signals=signals,
            fetched_at=datetime.now(),
        )

    async def poll_target(self, target: WatchTarget) -> Snapshot:
        """Fetch once, alert on any transition, persist state.

        A raised fetch error is recorded as an ERROR snapshot (so error
        streaks are tracked and can transition) rather than propagated.
        """
        try:
            snapshot = await self._fetch_fn(target)
        except Exception as e:
            self.logger.error(
                f"Fetch failed for {target.display_name()}", exc_info=True
            )
            snapshot = Snapshot(
                url=target.url,
                status=PageStatus.ERROR,
                signals=[f"{type(e).__name__}: {e}"],
                fetched_at=datetime.now(),
            )
        state = self.state.get(target.url)
        old_status = PageStatus(state.status)
        state.last_checked = datetime.now().isoformat()

        if snapshot.status == PageStatus.ERROR:
            state.consecutive_errors += 1
        else:
            state.consecutive_errors = 0

        if snapshot.status != old_status:
            state.status = snapshot.status.value
            state.since = datetime.now().isoformat()
            state.last_realert = None
            transition = Transition(
                target=target, old=old_status, new=snapshot.status, snapshot=snapshot
            )
            if snapshot.status in ALERTABLE_STATUSES:
                await self.dispatcher.transition(transition)
            else:
                self.logger.info(
                    f"{target.display_name()}: {old_status.value} -> {snapshot.status.value}"
                )
        elif snapshot.status == PageStatus.ON_SALE and self.realert_minutes > 0:
            await self._maybe_realert(target, state)

        self.state.save()
        return snapshot

    async def _maybe_realert(self, target: WatchTarget, state) -> None:
        if state.last_realert:
            last = datetime.fromisoformat(state.last_realert)
            if (datetime.now() - last).total_seconds() < self.realert_minutes * 60:
                return
        state.last_realert = datetime.now().isoformat()
        still_on_sale = Transition(
            target=target,
            old=PageStatus.ON_SALE,
            new=PageStatus.ON_SALE,
            snapshot=Snapshot(url=target.url, status=PageStatus.ON_SALE),
        )
        await self.dispatcher.transition(still_on_sale)

    # ---------------------------------------------------------------- presale

    async def _check_presale(self, target: WatchTarget) -> None:
        if not target.sale_datetime:
            return
        sale_time = parse_datetime(target.sale_datetime)
        if not sale_time:
            return
        # now() below is naive local; normalize an explicit-offset sale time
        # (e.g. "2026-09-23T10:00:00+07:00") to the same frame so comparison
        # doesn't raise TypeError.
        if sale_time.tzinfo is not None:
            sale_time = sale_time.astimezone().replace(tzinfo=None)

        state = self.state.get(target.url)
        now = datetime.now()
        for minutes in PRESALE_ALERT_MINUTES:
            flag = f"{minutes}m"
            if flag in state.presale_alerts_sent:
                continue
            trigger_at = sale_time - timedelta(minutes=minutes)
            if now >= trigger_at:
                state.presale_alerts_sent.append(flag)
                self.state.save()
                await self.dispatcher.presale_countdown(target, minutes)

    # ---------------------------------------------------------------- loops

    async def _target_loop(self, target: WatchTarget) -> None:
        interval = target.interval or self.interval
        backoff = 1.0

        while not self._stop.is_set():
            try:
                await self._check_presale(target)
                snapshot = await self.poll_target(target)
                self._cycle_count += 1
                if self._cycle_count % 10 == 1:
                    self.logger.info(
                        f"[health] cycle {self._cycle_count}: watching {len(self.targets)} targets, "
                        f"{target.display_name()}={snapshot.status.value} via {snapshot.via}"
                    )
                backoff = 1.0
            except asyncio.CancelledError:
                raise
            except Exception as e:
                backoff = min(backoff * 2, MAX_BACKOFF / interval)
                self.logger.warning(
                    f"Error polling {target.display_name()}: {e}; backing off x{backoff:.0f}"
                )

            sleep_s = interval * backoff * (1.0 + random.uniform(-self.jitter, self.jitter))
            sleep_s = max(1.0, sleep_s)
            try:
                await asyncio.wait_for(self._stop.wait(), timeout=sleep_s)
            except asyncio.TimeoutError:
                pass

    async def run(self) -> None:
        """Run all target loops until stop() is called."""
        self._tasks = [
            asyncio.ensure_future(self._target_loop(t)) for t in self.targets
        ]
        self.logger.info(f"Watching {len(self.targets)} target(s), interval ~{self.interval:.0f}s")
        try:
            await asyncio.gather(*self._tasks)
        except asyncio.CancelledError:
            pass
        finally:
            await self.close()

    def stop(self) -> None:
        self._stop.set()

    async def close(self) -> None:
        for task in self._tasks:
            if not task.done():
                task.cancel()
        await asyncio.gather(*self._tasks, return_exceptions=True)
        await self.chain.browser.close()
        self.state.save()

    async def poll_all_once(self) -> List[Snapshot]:
        """Single pass over all targets (for --once mode)."""
        snapshots = await asyncio.gather(
            *(self.poll_target(t) for t in self.targets)
        )
        self.state.save()
        return list(snapshots)
