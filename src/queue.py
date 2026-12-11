"""Queue and waiting room handler for Thai Ticket Major Bot."""

import asyncio
import re
import time
from typing import Optional, Callable
from datetime import datetime
from playwright.async_api import ElementHandle, Page

from src.config import Config, EventConfig
from src.utils import (
    get_logger,
    human_like_delay,
    safe_click,
    take_screenshot,
    wait_for_any_selector,
    play_sound,
)


class QueueTimeoutError(Exception):
    """Raised when queue wait times out."""

    pass


class QueueEntryError(Exception):
    """Raised when failing to enter the queue."""

    pass


class QueueHandler:
    """Handles queue and waiting room for ticket sales."""

    # Selectors for queue detection (will need verification)
    SELECTORS = {
        # Buy button (before queue) — TTM: a.btn-buy; AllTicket: hidden-until-
        # on-sale BUY NOW button (btn-atk-primary-info, verified 2026-12-10)
        "buy_button": (
            "a.btn-buy, button.buy-ticket, .purchase-btn, #buyBtn, "
            "button.btn-atk-primary-info"
        ),
        # Queue/waiting room indicators
        "queue_container": ".queue-room, .waiting-room, #queueRoom",
        "queue_position": ".queue-position, .position, .queue-number",
        "queue_message": ".queue-message, .waiting-message",
        "queue_progress": ".queue-progress, progress",
        # Akamai specific
        "akamai_queue": "iframe[src*='akamai'], .akamai-queue",
        # Post-queue (ticket selection)
        "ticket_selection": ".ticket-selection, .seat-selection, #ticketSelection",
        # Sold out indicator
        "sold_out": ".sold-out, .unavailable, #soldOut",
    }

    # Buttons that join/advance a waiting room. TTM queue pages sometimes need
    # an explicit click ("Join Queue" / "เข้าคิว" / "Continue") before you are
    # actually in line. Matching is word-stem based (see QUEUE_ENTRY_WORDS) so
    # any join/queue wording is caught; QUEUE_ENTRY_TEXTS adds full phrases for
    # buttons that don't mention the queue at all ("Continue"). Deliberately
    # excludes generic "buy" text: the buy button has its own selector and flow.
    QUEUE_ENTRY_TEXTS = [
        "continue", "proceed",
        # Thai
        "ไปต่อ", "ดำเนินการต่อ",
    ]

    # Word stems: any clickable element whose text contains one of these is
    # treated as a queue action (substring match, case-insensitive)
    QUEUE_ENTRY_WORDS = [
        "queue", "join", "waiting room", "get in line",
        "คิว", "ห้องรอ", "เข้าแถว",
    ]

    # Inverse actions that must NEVER be auto-clicked even though they
    # mention the queue
    QUEUE_ENTRY_EXCLUDES = [
        "leave", "exit", "cancel", "quit", "skip", "give up",
        "ออกจาก", "ยกเลิก",
    ]

    QUEUE_BUTTON_SELECTOR = (
        "button, a, [role='button'], input[type='submit'], input[type='button']"
    )

    # TTM's waiting rooms are Queue-it redirects — the URL is the reliable
    # signal (verified against a working TTM bot: queue-it.net / queue subdomain)
    QUEUE_URL_PATTERNS = ("queue-it", "queue.thaiticketmajor")

    # TTM session keepalive endpoint (pinged during long queue waits so the
    # session doesn't expire while standing in line)
    KEEPALIVE_URL = "https://event.thaiticketmajor.com/user/checklogin.php"
    KEEPALIVE_INTERVAL_S = 600

    def __init__(self, config: Config):
        """Initialize queue handler.

        Args:
            config: Bot configuration
        """
        self.config = config
        self.logger = get_logger()
        self._queue_start_time: Optional[datetime] = None
        self._queue_position: Optional[int] = None
        self._initial_position: Optional[int] = None
        self._last_queue_click: tuple = None  # (text, monotonic time)
        self._last_keepalive: float = time.monotonic()

    @staticmethod
    def _matches_queue_entry(text: str) -> bool:
        """Return True if button text looks like a queue-entry action.

        Matches any button mentioning join/queue/waiting-room wording
        (word-stem substring) plus standalone continue/proceed phrases,
        while never matching inverse actions like "Leave Queue".

        Args:
            text: Visible button text (any case, any whitespace)

        Returns:
            True if the text looks like a queue-entry action
        """
        normalized = re.sub(r"\s+", " ", (text or "")).strip().lower()
        if not normalized or len(normalized) > 60:  # buttons are short
            return False
        if any(x in normalized for x in QueueHandler.QUEUE_ENTRY_EXCLUDES):
            return False
        if any(p in normalized for p in QueueHandler.QUEUE_ENTRY_TEXTS):
            return True
        return any(w in normalized for w in QueueHandler.QUEUE_ENTRY_WORDS)

    async def find_queue_button(self, page: Page) -> Optional[ElementHandle]:
        """Find a visible, enabled queue-entry button on the page.

        Scans the main document and every child frame — some waiting rooms
        embed the queue widget in an iframe, which page-level selectors
        cannot see into.

        Args:
            page: Playwright page instance

        Returns:
            The first matching element, or None if nothing matches
        """
        scopes = [page]
        try:
            scopes.extend(f for f in page.frames if f is not page.main_frame)
        except Exception:
            pass  # frame list unsettled; main document still scanned

        for scope in scopes:
            el = await self._scan_scope_for_queue_button(scope)
            if el is not None:
                return el
        return None

    async def _scan_scope_for_queue_button(self, scope) -> Optional[ElementHandle]:
        """Scan one page-or-frame scope for a queue-entry button."""
        # Akamai human-check interstitial: an unchecked "I'm not a robot"
        # checkbox is a click-through step like a queue button (no puzzle
        # solving — Akamai still decides from its own signals)
        try:
            content = (await scope.content())[:20000].lower()
            if "not a robot" in content or "confirm you're a human" in content:
                cb = await scope.query_selector("input[type='checkbox']")
                if cb and await cb.is_visible() and not await cb.is_checked():
                    return cb
        except Exception:
            pass  # scope content not readable; fall through to button scan

        try:
            candidates = await scope.query_selector_all(self.QUEUE_BUTTON_SELECTOR)
        except Exception as e:
            self.logger.debug(f"Queue button scan failed: {e}")
            return None

        for el in candidates:
            try:
                if not await el.is_visible():
                    continue
                try:
                    if not await el.is_enabled():
                        continue
                except Exception:
                    pass  # <a> has no enabled state; still clickable

                text = ""
                try:
                    text = (await el.inner_text()).strip()
                except Exception:
                    text = ""
                if not text:
                    text = (await el.get_attribute("value")) or ""
                if not text:
                    continue  # icon-only buttons: don't guess-click
                if self._matches_queue_entry(text):
                    return el
            except Exception:
                continue  # stale element mid-load

        return None

    async def try_click_queue_button(self, page: Page) -> bool:
        """Scan the page for a queue-entry button and click it if present.

        Waiting rooms sometimes require an explicit click to join or advance;
        this keeps the queue phase moving without a human watching the page.
        Re-clicks of the same button are throttled to one per 5 seconds.

        Args:
            page: Playwright page instance

        Returns:
            True if a button was found and clicked
        """
        el = await self.find_queue_button(page)
        if el is None:
            return False

        try:
            text = (await el.inner_text()).strip()
        except Exception:
            text = "?"

        # Throttle identical re-clicks (button can outlive a slow navigation)
        if self._last_queue_click:
            last_text, last_time = self._last_queue_click
            if last_text == text and (time.monotonic() - last_time) < 5.0:
                return False

        self.logger.info(f"QUEUE BUTTON FOUND — clicking: {text!r}")
        await take_screenshot(
            page, "queue_button_found", self.config.behavior.screenshot_dir
        )

        try:
            await el.scroll_into_view_if_needed()
            await el.click(timeout=5000)
        except Exception as e:
            self.logger.warning(f"Queue button click failed: {e}")
            return False

        self._last_queue_click = (text, time.monotonic())
        await take_screenshot(
            page, "after_queue_click", self.config.behavior.screenshot_dir
        )
        try:
            await page.wait_for_load_state("domcontentloaded", timeout=10000)
        except Exception:
            pass  # SPA-style queues may not navigate; not an error
        return True

    async def wait_for_sale_start(
        self,
        page: Page,
        event_config: EventConfig,
        on_progress: Optional[Callable] = None,
    ) -> bool:
        """Wait until the sale start time and monitor for buy button.

        Args:
            page: Playwright page instance
            event_config: Event configuration
            on_progress: Optional callback for progress updates

        Returns:
            True if sale started successfully
        """
        if not event_config.sale_datetime:
            self.logger.info("No sale time configured, monitoring continuously...")
            return True

        from src.utils import parse_datetime

        sale_time = parse_datetime(event_config.sale_datetime)
        if not sale_time:
            self.logger.error("Invalid sale datetime format")
            return False

        if sale_time.tzinfo is not None:
            # Normalize to naive local time before comparing with datetime.now()
            # (same normalization the watcher's scheduler applies)
            sale_time = sale_time.astimezone().replace(tzinfo=None)

        self.logger.info(f"Waiting for sale to open at: {sale_time}")

        # Navigate to event page. NB: domcontentloaded + settle, NOT
        # networkidle — TTM pages keep background requests in flight and
        # goto would time out (same as signin.php, seen live 2026-12-10)
        resp = await page.goto(event_config.url, wait_until="domcontentloaded")
        await page.wait_for_timeout(3000)

        # Transient edge hiccup: if we landed on a not-found page, reload once
        content = (await page.content())[:20000].lower()
        if (
            (resp is not None and resp.status == 404)
            or "page not found" in content
            or "ไม่พบหน้าเว็บไซต์" in content
        ):
            self.logger.warning("Event page looked like a 404 — reloading once")
            try:
                await page.reload(wait_until="domcontentloaded")
                await page.wait_for_timeout(3000)
            except Exception:
                pass

        await take_screenshot(page, "event_page", self.config.behavior.screenshot_dir)

        # Wait until sale time
        now = datetime.now()
        if now < sale_time:
            wait_seconds = (sale_time - now).total_seconds()

            # Start monitoring a bit early (30 seconds before sale time)
            early_start = max(0, wait_seconds - 30)

            if early_start > 0:
                self.logger.info(f"Sale opens in {int(wait_seconds)}s, starting monitoring in {int(early_start)}s")

                # Wait until early start time
                await asyncio.sleep(early_start)

            # Enter active monitoring phase
            self.logger.info("Starting active monitoring for buy button...")

        # Monitor for buy button with frequent refresh
        return await self._monitor_for_buy_button(page, on_progress, event_url=event_config.url)

    async def _monitor_for_buy_button(
        self,
        page: Page,
        on_progress: Optional[Callable] = None,
        max_refreshes: int = 300,
        event_url: Optional[str] = None,
    ) -> bool:
        """Monitor event page for buy button to appear.

        Args:
            page: Playwright page instance
            on_progress: Optional callback for progress updates
            max_refreshes: Maximum number of page refreshes
            event_url: Event URL to navigate back to — if the user detoured
                (e.g. logging into the ticketing site in this window), return
                here instead of reloading their current page

        Returns:
            True if buy button found
        """
        for i in range(max_refreshes):
            try:
                # Redirected into the waiting room (Queue-it) — sale phase done
                url = page.url.lower()
                if any(p in url for p in self.QUEUE_URL_PATTERNS):
                    self.logger.info("Redirected to queue waiting room!")
                    if self.config.notification.sound_enabled:
                        play_sound(self.config.notification.sound_file)
                    return True

                # Waiting-room pages may show a join button instead of a buy
                # button at sale open
                if await self.find_queue_button(page):
                    self.logger.info("QUEUE ENTRY BUTTON found during sale monitoring!")
                    if self.config.notification.sound_enabled:
                        play_sound(self.config.notification.sound_file)
                    return True

                # Check for buy button
                buy_button = await page.query_selector(self.SELECTORS["buy_button"])

                if buy_button:
                    try:
                        is_visible = await buy_button.is_visible()
                        if is_visible:
                            self.logger.info("BUY BUTTON FOUND!")
                            await take_screenshot(
                                page, "buy_button_found", self.config.behavior.screenshot_dir
                            )

                            # Play notification sound
                            if self.config.notification.sound_enabled:
                                play_sound(self.config.notification.sound_file)

                            return True
                    except Exception:
                        pass

                # Check for sold out
                sold_out = await page.query_selector(self.SELECTORS["sold_out"])
                if sold_out:
                    try:
                        if await sold_out.is_visible():
                            self.logger.error("Event is SOLD OUT!")
                            return False
                    except Exception:
                        pass

                # Refresh for next attempt
                self.logger.debug(f"Refresh {i + 1}/{max_refreshes} - Buy button not yet available")

                if on_progress:
                    on_progress(i, max_refreshes)

                # Exponential backoff refresh rate
                refresh_delay = min(2.0, 0.5 * (1.1 ** i))
                await asyncio.sleep(refresh_delay)

                # domcontentloaded: networkidle can stall for seconds on a
                # heavily loaded sale page and delay the next scan
                if event_url and page.url.rstrip("/").split("?")[0] != event_url.rstrip("/").split("?")[0]:
                    # user detoured (login etc.) — go back to the event page
                    # instead of reloading their current page mid-action
                    try:
                        await page.goto(event_url, wait_until="domcontentloaded")
                    except Exception:
                        pass
                else:
                    await page.reload(wait_until="domcontentloaded")
                await human_like_delay(page, min_ms=500, max_ms=1500)

            except Exception as e:
                self.logger.warning(f"Error during monitoring: {e}")
                await asyncio.sleep(1)

        self.logger.warning("Buy button not found after max refreshes")
        return False

    async def enter_queue(self, page: Page) -> bool:
        """Click buy button and enter queue.

        Args:
            page: Playwright page instance

        Returns:
            True if queue entered successfully
        """
        self.logger.info("Attempting to enter queue...")

        try:
            # Click buy button
            if not await safe_click(page, self.SELECTORS["buy_button"], timeout=10000):
                # No usable buy button — the page may already be showing a
                # queue-entry state ("Join Queue" / "เข้าคิว" / "Continue")
                if not await self.try_click_queue_button(page):
                    raise QueueEntryError("Could not click buy button")

            await human_like_delay(page, min_ms=1000, max_ms=2000)

            # Wait for response
            await page.wait_for_load_state("networkidle", timeout=10000)

            await take_screenshot(page, "after_buy_click", self.config.behavior.screenshot_dir)

            # Check if we entered a queue
            queue_detected = await self._detect_queue(page)

            if queue_detected:
                self.logger.info("Entered queue/waiting room")
                self._queue_start_time = datetime.now()
                return True
            else:
                # Might have gone straight to ticket selection
                self.logger.info("No queue detected, proceeding directly")
                return True

        except Exception as e:
            self.logger.error(f"Failed to enter queue: {e}")
            await take_screenshot(page, "queue_entry_error", self.config.behavior.screenshot_dir)
            return False

    async def _detect_queue(self, page: Page) -> bool:
        """Detect if currently in a queue/waiting room.

        Args:
            page: Playwright page instance

        Returns:
            True if in queue
        """
        try:
            # Queue-it waiting rooms: URL is authoritative
            url = page.url.lower()
            if any(p in url for p in self.QUEUE_URL_PATTERNS):
                return True

            # Check for standard queue indicators
            queue_containers = [
                self.SELECTORS["queue_container"],
                self.SELECTORS["akamai_queue"],
                ".waiting",
                ".queue",
                "[class*='queue']",
                "[id*='queue']",
            ]

            for selector in queue_containers:
                try:
                    element = await page.query_selector(selector)
                    if element and await element.is_visible():
                        return True
                except Exception:
                    continue

            # Check for queue-related text in page
            content = await page.content()
            queue_keywords = [
                "queue",
                "waiting room",
                "wait time",
                "position",
                "please wait",
                "almost there",
            ]

            page_lower = content.lower()
            for keyword in queue_keywords:
                if keyword in page_lower:
                    return True

            return False

        except Exception:
            return False

    async def monitor_queue(
        self,
        page: Page,
        on_position_change: Optional[Callable] = None,
    ) -> bool:
        """Monitor queue progress and wait for completion.

        Args:
            page: Playwright page instance
            on_position_change: Optional callback for position updates

        Returns:
            True if queue completed successfully

        Raises:
            QueueTimeoutError: If queue wait exceeds max time
        """
        self.logger.info("Monitoring queue progress...")

        max_wait_seconds = self.config.behavior.max_queue_wait
        check_interval = 2  # Seconds between checks

        while True:
            if self._queue_start_time is None:
                # Entered without a waiting room (straight-through path)
                self._queue_start_time = datetime.now()
            elapsed = (datetime.now() - self._queue_start_time).total_seconds()

            if elapsed > max_wait_seconds:
                raise QueueTimeoutError(f"Queue wait exceeded {max_wait_seconds}s")

            # Actively click any queue-entry/advance button so the wait never
            # stalls on a screen that needed one more click
            if await self.try_click_queue_button(page):
                await asyncio.sleep(2)
                continue

            # Ping the session keepalive during long waits — a session that
            # expires while at the front of the queue is fatal
            if time.monotonic() - self._last_keepalive >= self.KEEPALIVE_INTERVAL_S:
                try:
                    await page.evaluate(
                        f"fetch('{self.KEEPALIVE_URL}', {{credentials: 'include'}})"
                    )
                    self._last_keepalive = time.monotonic()
                    self.logger.debug("Session keepalive pinged")
                except Exception:
                    pass  # cross-origin failures are non-fatal here

            # Check if we're through the queue
            if not await self._detect_queue(page):
                self.logger.info("Queue completed!")
                await take_screenshot(
                    page, "queue_complete", self.config.behavior.screenshot_dir
                )

                # Play notification sound
                if self.config.notification.sound_enabled:
                    play_sound(self.config.notification.sound_file)

                return True

            # Still in queue - get position
            position = await self._get_queue_position(page)

            if position:
                self._queue_position = position

                if self._initial_position is None:
                    self._initial_position = position

                progress = ""
                if self._initial_position and self._initial_position > position:
                    remaining = self._initial_position - position
                    total = self._initial_position
                    percentage = (remaining / total) * 100
                    progress = f" ({percentage:.1f}% complete)"

                self.logger.info(f"Queue position: {position}{progress}")

                if on_position_change:
                    on_position_change(position, elapsed)

            await take_screenshot(
                page, f"queue_{elapsed:.0f}s", self.config.behavior.screenshot_dir
            )

            await asyncio.sleep(check_interval)

    async def _get_queue_position(self, page: Page) -> Optional[int]:
        """Extract current queue position.

        Args:
            page: Playwright page instance

        Returns:
            Queue position number or None
        """
        try:
            # Try to find position in known selectors
            position_selectors = [
                self.SELECTORS["queue_position"],
                ".position",
                ".queue-number",
                "[class*='position']",
            ]

            for selector in position_selectors:
                try:
                    element = await page.query_selector(selector)
                    if element:
                        text = await element.inner_text()
                        # Extract number
                        match = re.search(r"\d+", text)
                        if match:
                            return int(match.group())
                except Exception:
                    continue

            # Try to get from page content
            content = await page.content()

            # Look for patterns like "You are number 1234"
            patterns = [
                r"(?:position|number|#)\s*:?\s*(\d+)",
                r"(\d+)\s*(?:people|users|customers)\s*(?:ahead|in front)",
            ]

            for pattern in patterns:
                match = re.search(pattern, content, re.IGNORECASE)
                if match:
                    return int(match.group(1))

            return None

        except Exception as e:
            self.logger.debug(f"Error getting queue position: {e}")
            return None

    async def wait_for_ticket_selection(
        self,
        page: Page,
        timeout: int = 30000,
    ) -> bool:
        """Wait for ticket selection page to appear after queue.

        Args:
            page: Playwright page instance
            timeout: Timeout in milliseconds

        Returns:
            True if ticket selection page appeared
        """
        self.logger.info("Waiting for ticket selection page...")

        try:
            # Wait for either ticket selection or redirect
            result = await wait_for_any_selector(
                page,
                [
                    self.SELECTORS["ticket_selection"],
                    "#tableseats, .seatuncheck",  # TTM booking seat map
                    "select[name*='ticket']",
                    ".seat-map",
                    ".ticket-list",
                ],
                timeout=timeout,
            )

            if result:
                self.logger.info("Ticket selection page detected")
                await take_screenshot(
                    page, "ticket_selection", self.config.behavior.screenshot_dir
                )
                return True

            # Check URL as fallback
            await page.wait_for_load_state("networkidle", timeout=timeout)
            current_url = page.url

            if any(
                keyword in current_url.lower()
                for keyword in ["seat", "ticket", "selection", "choose"]
            ):
                self.logger.info("Ticket selection detected via URL")
                await take_screenshot(
                    page, "ticket_selection", self.config.behavior.screenshot_dir
                )
                return True

            self.logger.warning("Could not confirm ticket selection page")
            await take_screenshot(
                page, "unknown_state", self.config.behavior.screenshot_dir
            )
            return False

        except Exception as e:
            self.logger.error(f"Error waiting for ticket selection: {e}")
            return False

    def get_queue_stats(self) -> dict:
        """Get statistics about the queue wait.

        Returns:
            Dictionary with queue statistics
        """
        stats = {
            "start_time": self._queue_start_time,
            "initial_position": self._initial_position,
            "final_position": self._queue_position,
        }

        if self._queue_start_time and self._queue_position:
            elapsed = (datetime.now() - self._queue_start_time).total_seconds()
            stats["elapsed_seconds"] = elapsed

            if self._initial_position:
                positions_cleared = self._initial_position - self._queue_position
                stats["positions_cleared"] = positions_cleared
                if elapsed > 0 and positions_cleared > 0:
                    stats["avg_time_per_position"] = elapsed / positions_cleared

        return stats


if __name__ == "__main__":
    # Test queue module standalone
    print("Queue handler module for Thai Ticket Major Bot")
