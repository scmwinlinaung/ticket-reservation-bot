"""Authentication module for Thai Ticket Major Bot."""

import asyncio
import time
from typing import Optional, Tuple
from playwright.async_api import Page, BrowserContext

from src.config import Config, Credentials
from src.utils import (
    get_logger,
    safe_click,
    safe_fill,
    human_like_delay,
    take_screenshot,
)


class AuthenticationError(Exception):
    """Raised when authentication fails."""

    pass


class CaptchaSolver:
    """CAPTCHA solving handler."""

    def __init__(self, config: Config):
        """Initialize CAPTCHA solver.

        Args:
            config: Bot configuration
        """
        self.config = config
        self.logger = get_logger()

    async def solve_captcha(
        self,
        page: Page,
        captcha_selector: Optional[str] = None,
    ) -> bool:
        """Attempt to solve CAPTCHA.

        Args:
            page: Playwright page instance
            captcha_selector: Optional selector for CAPTCHA element

        Returns:
            True if CAPTCHA was solved
        """
        service = self.config.captcha.service

        self.logger.info(f"CAPTCHA detected, using service: {service}")

        if service == "2captcha" and self.config.captcha.api_key:
            return await self._solve_with_2captcha(page, captcha_selector)
        else:
            return await self._solve_manual(page)

    async def _solve_with_2captcha(
        self,
        page: Page,
        captcha_selector: Optional[str] = None,
    ) -> bool:
        """Solve CAPTCHA using 2Captcha service.

        Args:
            page: Playwright page instance
            captcha_selector: Optional selector for CAPTCHA element

        Returns:
            True if solved successfully
        """
        try:
            from twocaptcha import TwoCaptcha

            solver = TwoCaptcha(self.config.captcha.api_key)

            # Look for reCAPTCHA
            recaptcha_site_key = await self._find_recaptcha_site_key(page)

            if recaptcha_site_key:
                self.logger.info("Found reCAPTCHA, solving with 2Captcha...")

                result = solver.recaptcha(
                    sitekey=recaptcha_site_key,
                    url=page.url,
                )

                # Wait for token result
                if hasattr(result, "code"):
                    await self._inject_recaptcha_response(page, result.code)
                    return True

            # Look for image CAPTCHA
            elif captcha_selector:
                captcha_image = await page.query_selector(captcha_selector)
                if captcha_image:
                    self.logger.info("Found image CAPTCHA, solving with 2Captcha...")

                    # Get CAPTCHA image
                    screenshot = await take_screenshot(
                        page, "captcha_temp", directory="data/temp"
                    )

                    if screenshot:
                        with open(screenshot, "rb") as f:
                            captcha_image_data = f.read()

                        result = solver.normal(captcha_image_data)

                        # Fill the solution
                        solution_input = await page.query_selector(
                            "input[name='captcha'], input[type='text']"
                        )
                        if solution_input and hasattr(result, "code"):
                            await solution_input.fill(result.code)
                            return True

            self.logger.warning("No recognized CAPTCHA type found")
            return False

        except ImportError:
            self.logger.error("2Captcha library not installed")
            return False

        except Exception as e:
            self.logger.error(f"2Captcha solve failed: {e}")
            return False

    async def _find_recaptcha_site_key(self, page: Page) -> Optional[str]:
        """Find reCAPTCHA site key on page.

        Args:
            page: Playwright page instance

        Returns:
            Site key string or None
        """
        try:
            # Look for reCAPTCHA iframe
            recaptcha_frame = None
            frames = page.frames

            for frame in frames:
                if "recaptcha" in frame.url.lower():
                    recaptcha_frame = frame
                    break

            if recaptcha_frame:
                # Extract site key from iframe URL
                import re

                match = re.search(r"k=([A-Za-z0-9_-]+)", recaptcha_frame.url)
                if match:
                    return match.group(1)

        except Exception as e:
            self.logger.debug(f"Error finding reCAPTCHA: {e}")

        return None

    async def _inject_recaptcha_response(self, page: Page, response_code: str) -> None:
        """Inject reCAPTCHA response token.

        Args:
            page: Playwright page instance
            response_code: CAPTCHA solution token
        """
        try:
            # Inject the response into the textarea
            await page.evaluate(
                f"document.getElementById('g-recaptcha-response').innerHTML = '{response_code}';"
            )

            # Trigger callback
            await page.evaluate(
                "if (typeof grecaptcha !== 'undefined') {"
                "  grecaptcha.getResponse = function() { return document.getElementById('g-recaptcha-response').innerHTML; };"
                "}"
            )

        except Exception as e:
            self.logger.debug(f"Error injecting CAPTCHA response: {e}")

    async def _solve_manual(self, page: Page) -> bool:
        """Prompt user to solve CAPTCHA manually.

        Args:
            page: Playwright page instance

        Returns:
            True after manual solve
        """
        self.logger.warning("Please solve the CAPTCHA manually in the browser...")
        print("\n" + "=" * 60)
        print("CAPTCHA DETECTED - MANUAL INTERVENTION REQUIRED")
        print("Please solve the CAPTCHA in the browser window.")
        print("Press Enter when done...")
        print("=" * 60 + "\n")

        # Wait for user input
        await asyncio.get_event_loop().run_in_executor(None, input)

        await asyncio.sleep(2)
        return True


class Authenticator:
    """Handles login and authentication for Thai Ticket Major."""

    # Login lives on the event subdomain's PHP app (verified live 2026-12-10).
    # The legacy www.thaiticketmajor.com/member/login path is denied at the
    # edge (403) for all clients — never navigates to a form.
    LOGIN_URL = "https://event.thaiticketmajor.com/user/signin.php?lang=en"
    LOGOUT_URL = "https://event.thaiticketmajor.com/user/logout.php"

    # Selectors — verified against the live signin.php form (2026-12-10):
    #   input[type=email][name=username] placeholder "Username (email)"
    #   input[type=password][name=password]
    #   button.btn-signin "Sign In"
    # NB: generic button[type=submit] is WRONG here — the page has several
    # unrelated submit buttons (search, language, notifications).
    SELECTORS = {
        # Login form (signin.php renders desktop + mobile copies; both match)
        "username_input": (
            "input[name='username'][type='email'], input[name='username'], "
            "input[type='email'][placeholder*='Username']"
        ),
        "password_input": "input[name='password'], input[type='password']",
        "login_button": (
            # :not(.is-loading): the visible button stays in a loading state
            # until page scripts settle; a stuck one is dead (unclickable)
            "button.btn-red.btn-signin:not(.is-loading), button.btn-signin"
        ),
        "captcha_input": "input[name='captcha'], input[id*='captcha']",
        "captcha_image": "img[src*='captcha'], img[id*='captcha']",
        # Post-login verification
        "user_menu": ".user-menu, .member-profile, .logged-in, .btn-user",
        "logout_link": "a[href*='logout'], .logout",
        # Error messages
        "error_message": ".error, .alert-error, .login-error",
    }

    def __init__(self, config: Config):
        """Initialize authenticator.

        Args:
            config: Bot configuration
        """
        self.config = config
        self.captcha_solver = CaptchaSolver(config)
        self.logger = get_logger()
        self._is_logged_in = False

    @property
    def is_logged_in(self) -> bool:
        """Check if currently logged in.

        Returns:
            True if logged in
        """
        return self._is_logged_in

    async def login(
        self,
        page: Page,
        credentials: Optional[Credentials] = None,
    ) -> bool:
        """Perform login to Thai Ticket Major.

        Args:
            page: Playwright page instance
            credentials: Optional credentials (uses config if not provided)

        Returns:
            True if login successful
        """
        if credentials is None:
            credentials = self.config.credentials

        if not credentials:
            raise AuthenticationError("No credentials provided")

        self.logger.info(f"Attempting login for user: {credentials.username}")

        try:
            # Navigate to login page. NB: domcontentloaded + an explicit form
            # wait, NOT networkidle — signin.php keeps background requests in
            # flight (analytics/translate widget) and never goes quiet, so
            # networkidle times out after 30s (seen live 2026-12-10).
            resp = await page.goto(self.LOGIN_URL, wait_until="domcontentloaded")
            try:
                await page.wait_for_selector(
                    self.SELECTORS["username_input"], timeout=20000
                )
            except Exception:
                pass  # blocked-page check below reports the real problem
            await human_like_delay(page, min_ms=1000, max_ms=2000)

            # TTM's edge can interpose a "confirm you're a human" modal
            # (checkbox + Proceed) or a hard denial page. Handle the modal,
            # fail fast on the denial.
            status = resp.status if resp else None
            content = (await page.content())[:20000].lower()
            page_blocked = (
                "don't have permission to access" in content
                or "access denied" in content
            )
            if status in (401, 403, 429) or page_blocked:
                raise AuthenticationError(
                    f"Login page blocked by TTM's edge (HTTP {status or '?'}, "
                    f"{'denial page detected' if page_blocked else 'no denial text'}). "
                    "This is path/IP-level blocking, not a credentials or selector "
                    "problem — the form never loads. If it also shows Forbidden in "
                    "your normal browser, the login path is gated for this network "
                    "(Thai IP may be required); try a VPN or the TTM app. "
                    "Screenshot: data/screenshots/auth_fail*.png"
                )

            await self._dismiss_akamai_check(page)

            # Check if already logged in
            if await self._check_login_status(page):
                self.logger.info("Already logged in")
                self._is_logged_in = True
                return True

            # Fill username
            if not await safe_fill(
                page,
                self.SELECTORS["username_input"],
                credentials.username,
                human_like=True,
            ):
                raise AuthenticationError("Could not fill username field")

            await human_like_delay(page, min_ms=200, max_ms=500)

            # Fill password
            if not await safe_fill(
                page,
                self.SELECTORS["password_input"],
                credentials.password,
                human_like=True,
            ):
                raise AuthenticationError("Could not fill password field")

            await human_like_delay(page, min_ms=200, max_ms=500)

            # Check for CAPTCHA
            captcha_present = await page.is_visible(
                self.SELECTORS["captcha_image"], timeout=2000
            )

            if captcha_present:
                await self.captcha_solver.solve_captcha(
                    page, self.SELECTORS["captcha_input"]
                )

            # Take screenshot before login
            await take_screenshot(page, "before_login", self.config.behavior.screenshot_dir)

            # Click login button; fall back to a direct JS click if the
            # button stays non-actionable (overlay/loading-state residue)
            if not await safe_click(page, self.SELECTORS["login_button"], timeout=5000):
                self.logger.warning("Standard click failed — trying direct JS click")
                js_clicked = await page.evaluate(
                    """() => {
                        const btns = [...document.querySelectorAll('button.btn-signin, .btn-red.btn-signin')];
                        const btn = btns.find(b => !b.classList.contains('is-loading')) || btns[0];
                        if (!btn) return false;
                        btn.click();
                        return true;
                    }"""
                )
                if not js_clicked:
                    raise AuthenticationError("Could not click login button")

            # Wait for login to process
            await page.wait_for_load_state("networkidle", timeout=10000)
            await asyncio.sleep(3)

            # The human-check modal can also appear on the login POST
            await self._dismiss_akamai_check(page)

            # Take screenshot after login
            await take_screenshot(page, "after_login", self.config.behavior.screenshot_dir)

            # Verify login success: a redirect away from signin.php after
            # submitting means the credentials were accepted (failed logins
            # stay on the signin page with an error message)
            if "signin.php" not in page.url:
                self.logger.info("Login successful (redirected past signin page)")
                self._is_logged_in = True
                return True

            if await self._check_login_status(page):
                self.logger.info("Login successful")
                self._is_logged_in = True
                return True
            else:
                # Check for error messages
                error = await self._get_login_error(page)
                raise AuthenticationError(f"Login failed: {error}")

        except AuthenticationError:
            raise
        except Exception as e:
            self.logger.error(f"Login error: {e}")
            await take_screenshot(page, "login_error", self.config.behavior.screenshot_dir)
            raise AuthenticationError(f"Unexpected error during login: {e}")

    async def _dismiss_akamai_check(self, page: Page) -> bool:
        """Click through Akamai's "confirm you're a human" interstitial.

        The modal shows a (often pre-checked) "I'm not a robot" checkbox and a
        Proceed button. Clicking them is normal UI action — Akamai still
        decides from its own signals whether to pass; this solves no puzzle.
        The checkbox and button may live in the main document or an iframe.

        Args:
            page: Playwright page instance

        Returns:
            True if a Proceed/Continue button was found and clicked
        """
        try:
            content = (await page.content())[:30000].lower()
        except Exception:
            return False
        if "confirm you're a human" not in content and "not a robot" not in content:
            return False

        self.logger.info("Akamai human-check modal detected — clicking through")
        await take_screenshot(page, "akamai_check", self.config.behavior.screenshot_dir)

        scopes = [page]
        try:
            scopes.extend(f for f in page.frames if f is not page.main_frame)
        except Exception:
            pass

        for scope in scopes:
            try:
                checkbox = await scope.query_selector("input[type='checkbox']")
                if checkbox and await checkbox.is_visible() and not await checkbox.is_checked():
                    await checkbox.click(timeout=3000)
                    await asyncio.sleep(2)
            except Exception:
                pass

            for text in ["Proceed", "Continue"]:
                try:
                    btn = await scope.query_selector(f"button:has-text('{text}'), input[value*='{text}']")
                    if btn and await btn.is_visible():
                        await btn.click(timeout=5000)
                        try:
                            await page.wait_for_load_state(
                                "domcontentloaded", timeout=15000
                            )
                        except Exception:
                            pass
                        await asyncio.sleep(2)
                        self.logger.info("Akamai human-check dismissed")
                        return True
                except Exception:
                    continue

        self.logger.warning("Human-check modal present but Proceed button not found — may need manual click")
        return False

    async def wait_for_manual_login(self, page: Page, timeout_s: int = 300) -> bool:
        """Open the login page and wait for the user to log in by hand.

        Fallback for when programmatic login is impossible (e.g. TTM's edge
        blocks the automated browser): the user logs in themselves in the
        visible browser window while this polls login state every few seconds.

        Args:
            page: Playwright page instance
            timeout_s: How long to wait for the manual login

        Returns:
            True if the user completed login within the timeout
        """
        self.logger.info(f"Waiting for manual login (up to {timeout_s}s)...")

        try:
            await page.goto(self.LOGIN_URL, wait_until="domcontentloaded")
        except Exception as e:
            self.logger.warning(f"Could not navigate to login page: {e}")

        # Make sure the window shows a usable form (modal dismissed, fields
        # rendered) so the human can actually type and submit
        await self._dismiss_akamai_check(page)
        try:
            await page.wait_for_selector(
                self.SELECTORS["username_input"], timeout=15000
            )
            self.logger.info("Login form is ready in the browser window")
        except Exception:
            self.logger.warning(
                "Login form not visible yet — if the window shows a robot "
                "check, click Proceed; if it shows Forbidden, the path is blocked"
            )

        deadline = time.monotonic() + timeout_s
        while time.monotonic() < deadline:
            # A human-check modal may be blocking the form — click through it
            await self._dismiss_akamai_check(page)

            if await self._check_login_status(page):
                self._is_logged_in = True
                self.logger.info("Manual login detected")
                return True
            await asyncio.sleep(3)

        self.logger.warning("Manual login not completed within timeout")
        return False

    async def _check_login_status(self, page: Page) -> bool:
        """Check if currently logged in.

        Args:
            page: Playwright page instance

        Returns:
            True if logged in
        """
        try:
            # Give the current page a moment to settle — domcontentloaded,
            # NOT networkidle (TTM pages keep background requests in flight)
            await page.wait_for_load_state("domcontentloaded", timeout=5000)

            current_url = page.url

            # Check for user menu elements
            user_menu = await page.query_selector(self.SELECTORS["user_menu"])
            if user_menu:
                return await user_menu.is_visible()

            # Check for logout link
            logout = await page.query_selector(self.SELECTORS["logout_link"])
            if logout:
                return True

            # Logged-in pages show the account email in the header; the
            # signin page never does (input values are not page content)
            if self.config.credentials and "/signin" not in current_url:
                email = self.config.credentials.username.lower()
                content = (await page.content()).lower()
                if email and email in content:
                    return True

            return False

        except Exception as e:
            self.logger.debug(f"Error checking login status: {e}")
            return False

    async def _get_login_error(self, page: Page) -> str:
        """Extract error message from login page.

        Args:
            page: Playwright page instance

        Returns:
            Error message text
        """
        try:
            error_element = await page.query_selector(self.SELECTORS["error_message"])
            if error_element:
                return await error_element.inner_text()

            # Check page content for common error patterns
            content = await page.content()
            if "invalid" in content.lower() or "incorrect" in content.lower():
                return "Invalid username or password"
            if "captcha" in content.lower():
                return "CAPTCHA verification failed"

            return "Unknown error"

        except Exception:
            return "Could not determine error"

    async def logout(self, page: Page) -> bool:
        """Logout from Thai Ticket Major.

        Args:
            page: Playwright page instance

        Returns:
            True if logout successful
        """
        try:
            self.logger.info("Logging out...")

            # Navigate to logout URL
            await page.goto(self.LOGOUT_URL, wait_until="networkidle")

            self._is_logged_in = False
            self.logger.info("Logout successful")
            return True

        except Exception as e:
            self.logger.error(f"Logout error: {e}")
            return False

    async def restore_session(
        self,
        context: BrowserContext,
        page: Page,
        cookies: list,
    ) -> bool:
        """Restore session from saved cookies.

        Args:
            context: Browser context
            page: Playwright page instance
            cookies: List of cookie dictionaries

        Returns:
            True if session was valid
        """
        try:
            if not cookies:
                return False

            self.logger.info("Attempting to restore session from cookies...")

            # Add cookies to context
            await context.add_cookies(cookies)

            # Navigate to site
            await page.goto("https://www.thaiticketmajor.com", wait_until="networkidle")
            await asyncio.sleep(2)

            # Check if session is valid
            if await self._check_login_status(page):
                self.logger.info("Session restored successfully")
                self._is_logged_in = True
                return True
            else:
                self.logger.info("Saved session expired, will login again")
                return False

        except Exception as e:
            self.logger.debug(f"Session restore error: {e}")
            return False

    async def save_session(self, context: BrowserContext) -> list:
        """Save current session cookies.

        Args:
            context: Browser context

        Returns:
            List of cookie dictionaries
        """
        try:
            cookies = await context.cookies()
            self.logger.info(f"Saved {len(cookies)} cookies")
            return cookies

        except Exception as e:
            self.logger.error(f"Failed to save session: {e}")
            return []


if __name__ == "__main__":
    # Test auth module standalone
    print("Authentication module for Thai Ticket Major Bot")
