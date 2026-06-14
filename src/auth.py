"""Authentication module for Thai Ticket Major Bot."""

import asyncio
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

    # Site-specific selectors (may need to be updated)
    LOGIN_URL = "https://www.thaiticketmajor.com/member/login"
    LOGOUT_URL = "https://www.thaiticketmajor.com/member/logout"

    # Selectors (these are examples - will need verification)
    SELECTORS = {
        # Login form
        "username_input": "input[name='username'], input[type='text'][id*='user'], input[id*='username']",
        "password_input": "input[name='password'], input[type='password']",
        "login_button": "button[type='submit'], input[type='submit'], .btn-login, #loginBtn",
        "captcha_input": "input[name='captcha'], input[id*='captcha']",
        "captcha_image": "img[src*='captcha'], img[id*='captcha']",
        # Post-login verification
        "user_menu": ".user-menu, .member-profile, .logged-in",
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
            # Navigate to login page
            await page.goto(self.LOGIN_URL, wait_until="networkidle")
            await human_like_delay(page, min_ms=1000, max_ms=2000)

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

            # Click login button
            if not await safe_click(page, self.SELECTORS["login_button"], timeout=5000):
                raise AuthenticationError("Could not click login button")

            # Wait for login to process
            await page.wait_for_load_state("networkidle", timeout=10000)
            await asyncio.sleep(3)

            # Take screenshot after login
            await take_screenshot(page, "after_login", self.config.behavior.screenshot_dir)

            # Verify login success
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

    async def _check_login_status(self, page: Page) -> bool:
        """Check if currently logged in.

        Args:
            page: Playwright page instance

        Returns:
            True if logged in
        """
        try:
            # Check for logged-in indicators
            await page.wait_for_load_state("networkidle", timeout=5000)

            # Check URL (often redirects to profile page after login)
            current_url = page.url
            if "/member/" in current_url and "/login" not in current_url:
                return True

            # Check for user menu elements
            user_menu = await page.query_selector(self.SELECTORS["user_menu"])
            if user_menu:
                return await user_menu.is_visible()

            # Check for logout link
            logout = await page.query_selector(self.SELECTORS["logout_link"])
            if logout:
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
