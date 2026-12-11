"""Main bot orchestration for Thai Ticket Major Bot."""

import asyncio
from typing import Optional, Callable
from playwright.async_api import async_playwright, Browser, BrowserContext, Page

from src.config import Config, ConfigManager, EventConfig
from src.auth import Authenticator, AuthenticationError
from src.queue import QueueHandler, QueueTimeoutError
from src.selector import TicketSelector, SoldOutError
from src.checkout import (
    CheckoutHandler,
    CheckoutError,
    CheckoutTimeoutError,
    BookingDetails,
)
from src.utils import (
    get_logger,
    random_user_agent,
    random_viewport,
    human_like_delay,
    take_screenshot,
)


class ThaiTicketMajorBot:
    """Main bot class for Thai Ticket Major automation."""

    BASE_URL = "https://www.thaiticketmajor.com"

    def __init__(self, config: Config):
        """Initialize the bot.

        Args:
            config: Bot configuration
        """
        self.config = config
        self.config_manager = ConfigManager()
        self.config_manager.config = config

        self.logger = get_logger()

        # Browser components
        self._playwright = None
        self._browser: Optional[Browser] = None
        self._context: Optional[BrowserContext] = None
        self._page: Optional[Page] = None

        # Module handlers
        self.authenticator: Optional[Authenticator] = None
        self.queue_handler: Optional[QueueHandler] = None
        self.ticket_selector: Optional[TicketSelector] = None
        self.checkout_handler: Optional[CheckoutHandler] = None

        # State tracking
        self._is_initialized = False
        self._is_logged_in = False

    async def initialize(self) -> None:
        """Initialize browser and all handlers."""
        if self._is_initialized:
            self.logger.info("Bot already initialized")
            return

        self.logger.info("Initializing Thai Ticket Major Bot...")

        # Create necessary directories
        self.config_manager.ensure_directories()

        # Start Playwright
        self._playwright = await async_playwright().start()

        # Launch browser with stealth options
        await self._launch_browser()

        # Initialize handlers
        self.authenticator = Authenticator(self.config)
        self.queue_handler = QueueHandler(self.config)
        self.ticket_selector = TicketSelector(self.config)
        self.checkout_handler = CheckoutHandler(self.config)

        self._is_initialized = True
        self.logger.info("Bot initialized successfully")

    async def _launch_browser(self) -> None:
        """Launch the browser, preferring the user's real Chrome.

        TTM's edge denies the login path (/member/login) to Playwright's
        bundled engines (403 Forbidden), but allows the real Chrome binary —
        so channel="chrome" is tried first. Genuine fingerprint, nothing
        spoofed; bundled engines remain as fallbacks.
        """
        import platform

        system = platform.system()
        headless = self.config.behavior.headless

        # Launch args (Chromium-family only; WebKit ignores custom args)
        args = []
        if system == "Linux":
            args = ["--no-sandbox", "--disable-setuid-sandbox"]
        elif self.config.behavior.stealth_mode:
            args.append("--disable-blink-features=AutomationControlled")

        self._using_real_chrome = False

        # (label, engine, launch kwargs) in priority order. Real Chrome first:
        # it is the only engine observed to pass TTM's login-path edge block.
        candidates = [
            ("chrome (installed)", "chromium", {"channel": "chrome", "headless": headless, "args": args}),
        ]
        if system == "Darwin":
            # Safari's engine is built-in and renders TTM content pages well
            candidates.append(("webkit", "webkit", {"headless": headless}))
        candidates.append(("chromium (bundled)", "chromium", {"headless": headless, "args": args}))
        candidates.append(("firefox", "firefox", {"headless": headless}))

        browser_launched = False
        last_error = None

        for label, engine, options in candidates:
            try:
                self.logger.info(f"Attempting to launch {label}...")
                launcher = getattr(self._playwright, engine)
                self._browser = await launcher.launch(**options)
                if options.get("channel") == "chrome":
                    self._using_real_chrome = True
                self.logger.info(f"Successfully launched {label}")
                browser_launched = True
                break
            except Exception as e:
                self.logger.warning(f"Failed to launch {label}: {e}")
                last_error = e
                continue

        if not browser_launched:
            raise RuntimeError(f"Failed to launch any browser. Last error: {last_error}")

        # Context with realistic settings. Deliberately NO user_agent override:
        # a random UA on a different engine is a classic mismatch bot signal —
        # this is likely what got /member/login denied. The browser's native
        # UA is coherent with everything else it sends.
        context_options = {
            "viewport": random_viewport(),
            "locale": "th-TH",
            "timezone_id": "Asia/Bangkok",
        }

        # Only set permissions on Chromium/Firefox (WebKit has limited support)
        if self._browser.browser_type.name != "webkit":
            context_options["permissions"] = ["geolocation"]

        self._context = await self._browser.new_context(**context_options)

        # Load saved cookies if available
        cookies = self.config_manager.load_cookies()
        if cookies:
            await self._context.add_cookies(cookies)
            self.logger.info(f"Loaded {len(cookies)} saved cookies")

        # Create page
        self._page = await self._context.new_page()

        # Apply stealth if enabled
        if self.config.behavior.stealth_mode:
            await self._apply_stealth()

        self.logger.info(f"Browser launched (headless={self.config.behavior.headless})")

    async def _apply_stealth(self) -> None:
        """Apply anti-detection stealth measures."""
        self.logger.debug("Applying stealth measures...")

        if self._page:
            if getattr(self, "_using_real_chrome", False):
                # Real Chrome already has coherent navigator/window objects;
                # faking plugins or window.chrome here would only degrade it.
                # Just hide the automation flag.
                await self._page.add_init_script(
                    "Object.defineProperty(navigator, 'webdriver', {get: () => undefined});"
                )
            else:
                # Hide automation indicators on bundled engines
                await self._page.add_init_script("""
                    Object.defineProperty(navigator, 'webdriver', {get: () => undefined});
                    Object.defineProperty(navigator, 'plugins', {get: () => [1, 2, 3, 4, 5]});
                    Object.defineProperty(navigator, 'languages', {get: () => ['th-TH', 'th', 'en-US', 'en']});
                    window.chrome = {runtime: {}};
                """)

    async def login(self, force_new: bool = False) -> bool:
        """Perform login to Thai Ticket Major.

        Args:
            force_new: Force new login even with valid session

        Returns:
            True if login successful
        """
        if not self._is_initialized:
            await self.initialize()

        if not self.authenticator:
            raise RuntimeError("Authenticator not initialized")

        self.logger.info("Attempting login...")

        try:
            # Try to restore session first
            if not force_new:
                cookies = self.config_manager.load_cookies()
                if cookies:
                    restored = await self.authenticator.restore_session(
                        self._context,
                        self._page,
                        cookies
                    )

                    if restored:
                        self._is_logged_in = True
                        return True

            # Perform actual login
            success = await self.authenticator.login(self._page)

            if success:
                self._is_logged_in = True

                # Save session cookies
                cookies = await self.authenticator.save_session(self._context)
                if cookies:
                    self.config_manager.save_cookies(cookies)

                return True

            return False

        except AuthenticationError as e:
            self.logger.error(f"Authentication failed: {e}")
            await take_screenshot(self._page, "auth_fail", self.config.behavior.screenshot_dir)
            return False

    def mark_logged_in(self) -> None:
        """Mark the session as logged-in without running a login flow.

        For events on non-TTM providers (e.g. AllTicket): the TTM account is
        irrelevant there, so auto_mode skips login entirely — the user logs
        into the provider's own site by hand in the window if needed.
        """
        self._is_logged_in = True

    async def manual_login_wait(self, timeout_s: int = 300) -> bool:
        """Wait for the user to log in by hand in the visible browser window.

        Fallback when automatic login fails; on success the session cookies
        are saved so future runs restore without logging in again.

        Args:
            timeout_s: How long to wait for the manual login

        Returns:
            True if login completed within the timeout
        """
        if not self._is_initialized:
            await self.initialize()

        ok = await self.authenticator.wait_for_manual_login(self._page, timeout_s)
        if ok:
            self._is_logged_in = True
            cookies = await self.authenticator.save_session(self._context)
            if cookies:
                self.config_manager.save_cookies(cookies)
        return ok

    async def purchase_tickets(
        self,
        event_config: EventConfig,
        auto_confirm_payment: bool = False,
        on_progress: Optional[Callable] = None,
    ) -> Optional[BookingDetails]:
        """Purchase tickets for an event.

        Args:
            event_config: Event configuration
            auto_confirm_payment: Whether to auto-confirm payment (dangerous!)
            on_progress: Optional callback for progress updates

        Returns:
            BookingDetails if successful, None otherwise
        """
        if not self._is_logged_in:
            raise RuntimeError("Not logged in. Call login() first.")

        self.logger.info(f"Starting ticket purchase for: {event_config.url}")

        try:
            # Phase 1: Wait for sale to open
            if on_progress:
                on_progress("Waiting for sale to open...")

            sale_started = await self.queue_handler.wait_for_sale_start(
                self._page,
                event_config,
                on_progress,
            )

            if not sale_started:
                self.logger.error("Sale did not start or sold out")
                return None

            # Phase 2: Enter queue
            if on_progress:
                on_progress("Entering queue...")

            queue_entered = await self.queue_handler.enter_queue(self._page)

            if not queue_entered:
                self.logger.error("Failed to enter queue")
                return None

            # Phase 3: Monitor queue
            if on_progress:
                on_progress("Monitoring queue...")

            try:
                await self.queue_handler.monitor_queue(
                    self._page,
                    on_position_change=lambda pos, elapsed: self.logger.info(
                        f"Queue position: {pos} ({elapsed:.0f}s elapsed)"
                    ),
                )

                queue_stats = self.queue_handler.get_queue_stats()
                self.logger.info(f"Queue stats: {queue_stats}")

            except QueueTimeoutError:
                self.logger.error("Queue wait timed out")
                await take_screenshot(
                    self._page, "queue_timeout", self.config.behavior.screenshot_dir
                )
                return None

            # Phase 4: Wait for ticket selection page
            if on_progress:
                on_progress("Waiting for ticket selection...")

            selection_ready = await self.queue_handler.wait_for_ticket_selection(self._page)

            if not selection_ready:
                self.logger.error("Ticket selection page did not load")
                return None

            # Phase 5: Select tickets
            if on_progress:
                on_progress("Selecting tickets...")

            try:
                selected_tickets = await self.ticket_selector.select_tickets(
                    self._page,
                    event_config,
                )
                self.logger.info(f"Selected {len(selected_tickets)} tickets")

            except SoldOutError:
                self.logger.error("Sold out - no matching tickets available")
                await take_screenshot(
                    self._page, "sold_out", self.config.behavior.screenshot_dir
                )
                return None

            # Phase 6: Proceed to checkout
            if on_progress:
                on_progress("Proceeding to checkout...")

            proceeded = await self.ticket_selector.proceed_to_checkout(self._page)

            if not proceeded:
                self.logger.warning("Could not auto-proceed to checkout")

            await asyncio.sleep(2)

            # Phase 7: Complete checkout
            if on_progress:
                on_progress("Completing checkout...")

            try:
                booking = await self.checkout_handler.complete_checkout(
                    self._page,
                    credentials=self.config.credentials,
                    auto_confirm=auto_confirm_payment,
                )

                # Save booking details
                if booking.status == "completed":
                    saved_path = self.checkout_handler.save_booking_confirmation(booking)
                    self.logger.info(f"Booking saved to: {saved_path}")

                if on_progress:
                    on_progress(f"Purchase complete: {booking.booking_number}")

                return booking

            except CheckoutTimeoutError:
                self.logger.error("Checkout timed out")
                return None

            except CheckoutError as e:
                self.logger.error(f"Checkout failed: {e}")
                return None

        except Exception as e:
            self.logger.error(f"Unexpected error during purchase: {e}")
            await take_screenshot(
                self._page, "error_state", self.config.behavior.screenshot_dir
            )
            return None

    async def run_event(
        self,
        event_url: str,
        auto_confirm_payment: bool = False,
    ) -> Optional[BookingDetails]:
        """Run the full purchase flow for an event.

        Args:
            event_url: URL of the event page
            auto_confirm_payment: Whether to auto-confirm payment

        Returns:
            BookingDetails if successful
        """
        event_config = self.config_manager.get_event_config(event_url)

        if not event_config:
            self.logger.warning(f"No config found for {event_url}, using defaults")
            event_config = EventConfig(url=event_url, ticket_count=2)

        return await self.purchase_tickets(event_config, auto_confirm_payment)

    async def navigate_to_event(self, event_url: str) -> None:
        """Navigate to event page.

        Args:
            event_url: URL of the event page
        """
        self.logger.info(f"Navigating to: {event_url}")

        if self._page:
            await self._page.goto(event_url, wait_until="networkidle")
            await human_like_delay(self._page, min_ms=1000, max_ms=2000)

    async def close(self) -> None:
        """Close the browser and cleanup."""
        self.logger.info("Closing bot...")

        try:
            if self._page:
                await self._page.close()
            if self._context:
                await self._context.close()
            if self._browser:
                await self._browser.close()
            if self._playwright:
                await self._playwright.stop()

        except Exception as e:
            self.logger.debug(f"Error during cleanup: {e}")

        self._is_initialized = False
        self._is_logged_in = False

    @property
    def page(self) -> Optional[Page]:
        """Get the current page instance.

        Returns:
            Page instance or None
        """
        return self._page

    @property
    def is_logged_in(self) -> bool:
        """Check if currently logged in.

        Returns:
            True if logged in
        """
        return self._is_logged_in

    @property
    def is_initialized(self) -> bool:
        """Check if bot is initialized.

        Returns:
            True if initialized
        """
        return self._is_initialized


async def run_bot(
    config: Config,
    event_url: str,
    auto_confirm_payment: bool = False,
) -> Optional[BookingDetails]:
    """Run the bot with the given configuration.

    Args:
        config: Bot configuration
        event_url: Event URL
        auto_confirm_payment: Whether to auto-confirm payment

    Returns:
        BookingDetails if successful
    """
    bot = ThaiTicketMajorBot(config)

    try:
        # Initialize
        await bot.initialize()

        # Login
        if not await bot.login():
            print("Login failed!")
            return None

        # Purchase tickets
        return await bot.run_event(event_url, auto_confirm_payment)

    finally:
        await bot.close()


if __name__ == "__main__":
    # Test bot module standalone
    print("Main bot orchestration for Thai Ticket Major Bot")
