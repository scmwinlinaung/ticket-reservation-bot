"""Checkout and purchase completion module for Thai Ticket Major Bot."""

import asyncio
from typing import Any, Dict, Optional
from datetime import datetime
from dataclasses import dataclass, asdict
from playwright.async_api import Page

from src.config import Config, Credentials
from src.utils import (
    get_logger,
    human_like_delay,
    safe_click,
    safe_fill,
    take_screenshot,
    play_sound,
    format_thai_phone,
)


@dataclass
class BookingDetails:
    """Details of a completed booking."""

    booking_number: Optional[str] = None
    event_name: Optional[str] = None
    tickets: Dict[str, Any] = None
    total_amount: Optional[int] = None
    timestamp: Optional[datetime] = None
    payment_method: Optional[str] = None
    status: str = "unknown"


class CheckoutError(Exception):
    """Raised when checkout fails."""

    pass


class CheckoutTimeoutError(Exception):
    """Raised when checkout times out."""

    pass


def _blocking_input() -> str:
    """Blocking stdin read, isolated at module level for testability."""
    return input()


class CheckoutHandler:
    """Handles the checkout process."""

    # Selectors for checkout (will need verification)
    SELECTORS = {
        # Form fields
        "name_input": "input[name*='name'], #firstName, #fullName",
        "email_input": "input[name*='email'], input[type='email']",
        "phone_input": "input[name*='phone'], input[name*='mobile'], #phone",
        # Identity — TTM checkout can ask for Thai ID or passport before
        # payment (foreign buyers use passport; TTM's own field placeholder
        # is "Passport/ID Number", name=passport_number)
        "passport_input": (
            "input[name*='passport'], input[id*='passport'], "
            "input[placeholder*='Passport'], input[name*='idcard'], "
            "input[id*='idcard'], input[name*='id_number']"
        ),
        # Payment
        "payment_method": "input[name*='payment'], .payment-method",
        "credit_card": "input[name*='card'], .credit-card-option",
        # Actions
        "confirm_button": "button[type='submit'], .btn-confirm, #confirmPurchase",
        "agree_terms": "input[type='checkbox'][name*='term'], #agreeTerms",
        # Confirmation
        "confirmation": ".confirmation, .order-success, #orderComplete",
        "booking_number": ".booking-number, .order-number, .confirmation-number",
        # Error
        "error_message": ".error, .alert-error, .checkout-error",
    }

    def __init__(self, config: Config):
        """Initialize checkout handler.

        Args:
            config: Bot configuration
        """
        self.config = config
        self.logger = get_logger()

    async def complete_checkout(
        self,
        page: Page,
        credentials: Optional[Credentials] = None,
        auto_confirm: bool = False,
        timeout: int = 300000,  # 5 minutes default
    ) -> BookingDetails:
        """Complete the checkout process.

        Args:
            page: Playwright page instance
            credentials: User credentials for auto-fill
            auto_confirm: Whether to auto-confirm payment (dangerous!)
            timeout: Timeout in milliseconds

        Returns:
            BookingDetails with confirmation info

        Raises:
            CheckoutError: If checkout fails
            CheckoutTimeoutError: If checkout times out
        """
        self.logger.info("Starting checkout process...")

        start_time = datetime.now()
        booking = BookingDetails(timestamp=start_time)

        await take_screenshot(page, "checkout_start", self.config.behavior.screenshot_dir)

        try:
            # Fill attendee information
            await self._fill_attendee_info(page, credentials)

            # Select payment method
            await self._select_payment_method(page)

            # Terms agreement
            await self._agree_to_terms(page)

            # Take screenshot before final confirmation
            await take_screenshot(
                page, "before_payment", self.config.behavior.screenshot_dir
            )

            if auto_confirm:
                self.logger.warning("AUTO-CONFIRM ENABLED - This will complete the purchase!")

                await self._confirm_purchase(page)

                # Wait for confirmation
                await self._wait_for_confirmation(page, timeout)

                booking.status = "completed"

                # Extract booking details
                await self._extract_booking_details(page, booking)

                await take_screenshot(
                    page, "booking_confirmation", self.config.behavior.screenshot_dir
                )

                # Play success sound
                if self.config.notification.sound_enabled:
                    play_sound(self.config.notification.sound_file)

            else:
                self.logger.info("Manual confirmation required - please complete payment in browser")
                booking.status = "awaiting_payment"

                # Wait for user to complete manually
                await self._wait_for_manual_completion(page, timeout)

                booking.status = "completed"

            self.logger.info(f"Checkout completed: {booking.booking_number}")
            return booking

        except CheckoutTimeoutError:
            raise
        except Exception as e:
            self.logger.error(f"Checkout error: {e}")
            await take_screenshot(
                page, "checkout_error", self.config.behavior.screenshot_dir
            )
            raise CheckoutError(f"Checkout failed: {e}")

    async def _fill_attendee_info(
        self,
        page: Page,
        credentials: Optional[Credentials],
    ) -> None:
        """Fill attendee information form.

        Args:
            page: Playwright page instance
            credentials: User credentials
        """
        self.logger.info("Filling attendee information...")

        if not credentials:
            self.logger.info("No credentials provided, skipping auto-fill")
            return

        # Try to find and fill name field
        try:
            name_field = await page.query_selector(self.SELECTORS["name_input"])
            if name_field and await name_field.is_visible():
                # Use username or extract from email
                name = credentials.username
                await safe_fill(page, self.SELECTORS["name_input"], name)
                self.logger.debug(f"Filled name: {name}")
        except Exception as e:
            self.logger.debug(f"Could not fill name: {e}")

        # Try to find and fill email
        try:
            email_field = await page.query_selector(self.SELECTORS["email_input"])
            if email_field and await email_field.is_visible():
                # Use username as email if it looks like one
                email = credentials.username if "@" in credentials.username else f"{credentials.username}@example.com"
                await safe_fill(page, self.SELECTORS["email_input"], email)
                self.logger.debug(f"Filled email: {email}")
        except Exception as e:
            self.logger.debug(f"Could not fill email: {e}")

        # Try to find and fill phone
        try:
            phone_field = await page.query_selector(self.SELECTORS["phone_input"])
            if phone_field and await phone_field.is_visible():
                phone = credentials.phone or format_thai_phone("0812345678")
                await safe_fill(page, self.SELECTORS["phone_input"], phone)
                self.logger.debug(f"Filled phone: {phone}")
        except Exception as e:
            self.logger.debug(f"Could not fill phone: {e}")

        # ID / passport field (required for foreign buyers before payment):
        # fill from TTM_PASSPORT when set; warn loudly otherwise so the user
        # knows to type it manually in the window before paying
        try:
            id_field = await page.query_selector(self.SELECTORS["passport_input"])
            if id_field and await id_field.is_visible():
                passport = getattr(credentials, "passport_number", None)
                if passport:
                    await safe_fill(page, self.SELECTORS["passport_input"], passport)
                    self.logger.info("Filled passport/ID field from TTM_PASSPORT")
                else:
                    self.logger.warning(
                        "Checkout asks for passport/ID but TTM_PASSPORT is not set "
                        "in .env — fill it by hand in the browser window before paying"
                    )
                    await take_screenshot(
                        page, "passport_field_needs_manual", self.config.behavior.screenshot_dir
                    )
        except Exception as e:
            self.logger.debug(f"Could not fill passport/ID: {e}")

        await human_like_delay(page, min_ms=300, max_ms=800)

    async def _select_payment_method(self, page: Page) -> None:
        """Select payment method.

        Args:
            page: Playwright page instance
        """
        self.logger.info("Selecting payment method...")

        try:
            # Look for payment method options
            payment_options = await page.query_selector_all(
                "input[type='radio'][name*='payment'], input[type='radio'][name*='method']"
            )

            if payment_options:
                # Select first available option (usually credit card)
                for option in payment_options:
                    try:
                        if await option.is_enabled():
                            await option.check()
                            self.logger.info(f"Selected payment option: {await option.get_attribute('value')}")
                            break
                    except Exception:
                        continue

            await human_like_delay(page, min_ms=300, max_ms=600)

        except Exception as e:
            self.logger.debug(f"Error selecting payment method: {e}")

    async def _agree_to_terms(self, page: Page) -> None:
        """Agree to terms and conditions.

        Args:
            page: Playwright page instance
        """
        try:
            terms_checkbox = await page.query_selector(self.SELECTORS["agree_terms"])

            if terms_checkbox and await terms_checkbox.is_visible():
                is_checked = await terms_checkbox.is_checked()

                if not is_checked:
                    await terms_checkbox.check()
                    self.logger.debug("Agreed to terms")

                await human_like_delay(page, min_ms=200, max_ms=500)

        except Exception as e:
            self.logger.debug(f"Error agreeing to terms: {e}")

    async def _confirm_purchase(self, page: Page) -> None:
        """Click the final purchase confirmation button.

        Args:
            page: Playwright page instance
        """
        self.logger.info("Confirming purchase...")

        confirm_selectors = [
            self.SELECTORS["confirm_button"],
            "button:has-text('Confirm')",
            "button:has-text('Pay')",
            "button:has-text('Complete')",
            "button:has-text('Submit')",
        ]

        for selector in confirm_selectors:
            try:
                if await page.is_visible(selector, timeout=3000):
                    await safe_click(page, selector, timeout=5000)
                    await page.wait_for_load_state("networkidle", timeout=10000)
                    return
            except Exception:
                continue

        self.logger.warning("Could not find confirm button")

    async def _wait_for_confirmation(self, page: Page, timeout: int) -> None:
        """Wait for purchase confirmation page.

        Args:
            page: Playwright page instance
            timeout: Timeout in milliseconds

        Raises:
            CheckoutTimeoutError: If confirmation doesn't appear
        """
        self.logger.info(f"Waiting for confirmation (timeout: {timeout}ms)...")

        confirmation_selectors = [
            self.SELECTORS["confirmation"],
            ".order-complete",
            ".purchase-success",
            ".thank-you",
            "#orderSuccess",
        ]

        # Wait with periodic checks
        start = datetime.now()

        while True:
            elapsed = (datetime.now() - start).total_seconds() * 1000

            if elapsed > timeout:
                raise CheckoutTimeoutError(f"Confirmation timeout after {timeout}ms")

            for selector in confirmation_selectors:
                try:
                    if await page.is_visible(selector, timeout=1000):
                        self.logger.info("Confirmation page detected!")
                        return
                except Exception:
                    continue

            await asyncio.sleep(2)

    async def _wait_for_manual_completion(self, page: Page, timeout: int) -> None:
        """Wait for user to manually complete payment.

        Args:
            page: Playwright page instance
            timeout: Timeout in milliseconds

        Raises:
            CheckoutTimeoutError: If user doesn't complete in time
        """
        self.logger.info("Waiting for manual payment completion...")
        print("\n" + "=" * 60)
        print("MANUAL PAYMENT REQUIRED")
        print("Please complete the payment in the browser window.")
        print(f"Press Enter when payment is complete...")
        print("=" * 60 + "\n")

        # Wait for user input, with the timeout as a real failsafe so an
        # abandoned checkout can't hang the bot (and browser) forever
        try:
            await asyncio.wait_for(
                asyncio.get_event_loop().run_in_executor(None, _blocking_input),
                timeout=timeout / 1000.0,
            )
        except asyncio.TimeoutError:
            raise CheckoutTimeoutError(
                f"Manual payment not confirmed within {timeout}ms"
            )

    async def _extract_booking_details(self, page: Page, booking: BookingDetails) -> None:
        """Extract booking details from confirmation page.

        Args:
            page: Playwright page instance
            booking: BookingDetails to populate
        """
        try:
            # Get booking/order number
            booking_elem = await page.query_selector(self.SELECTORS["booking_number"])
            if booking_elem:
                booking.booking_number = await booking_elem.inner_text()

            # Try to get from page content as fallback
            if not booking.booking_number:
                content = await page.content()

                import re

                booking_match = re.search(
                    r'(?:booking|order|confirmation|reference)[\s:#]*([A-Z0-9-]+)',
                    content,
                    re.IGNORECASE
                )
                if booking_match:
                    booking.booking_number = booking_match.group(1)

        except Exception as e:
            self.logger.debug(f"Error extracting booking details: {e}")

    def save_booking_confirmation(self, booking: BookingDetails) -> str:
        """Save booking confirmation to file.

        Args:
            booking: Booking details

        Returns:
            Path to saved file
        """
        from pathlib import Path
        import json

        bookings_dir = Path("data/bookings")
        bookings_dir.mkdir(parents=True, exist_ok=True)

        timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        filename = f"booking_{timestamp}.json"
        filepath = bookings_dir / filename

        # Convert to dict with proper serialization
        data = asdict(booking)
        if data["timestamp"]:
            data["timestamp"] = data["timestamp"].isoformat()

        with open(filepath, "w", encoding="utf-8") as f:
            json.dump(data, f, indent=2, ensure_ascii=False)

        self.logger.info(f"Booking details saved to: {filepath}")
        return str(filepath)


async def dry_run_checkout(page: Page, config: Config) -> None:
    """Perform a dry run of checkout (don't complete purchase).

    Args:
        page: Playwright page instance
        config: Bot configuration
    """
    logger = get_logger()

    logger.info("Dry run mode - will not complete purchase")

    await take_screenshot(page, "dry_run_checkout", config.behavior.screenshot_dir)

    print("\n" + "=" * 60)
    print("DRY RUN MODE - PAYMENT NOT COMPLETED")
    print("Review the checkout page in the browser.")
    print("Press Ctrl+C to exit...")
    print("=" * 60 + "\n")

    # Wait indefinitely
    try:
        while True:
            await asyncio.sleep(60)
    except asyncio.CancelledError:
        logger.info("Dry run ended")


if __name__ == "__main__":
    # Test checkout module standalone
    print("Checkout handler module for Thai Ticket Major Bot")
