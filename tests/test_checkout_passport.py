"""Offline browser test: passport/ID field handling at checkout (synthetic page)."""

import pytest
from playwright.async_api import async_playwright

from src.config import BehaviorConfig, Config, Credentials
from src.checkout import CheckoutHandler


CHECKOUT_PAGE = """
<html><body>
  <form>
    <input type="email" name="email" value="">
    <input type="tel" name="phone" value="">
    <input type="text" name="passport_number" placeholder="Passport/ID Number" value="">
    <button type="submit">Pay</button>
  </form>
</body></html>
"""


async def _fill(page, creds):
    handler = CheckoutHandler(Config(behavior=BehaviorConfig(headless=True)))
    await handler._fill_attendee_info(page, creds)


async def test_passport_filled_when_configured():
    async with async_playwright() as pw:
        browser = await pw.webkit.launch(headless=True)
        page = await browser.new_page()
        await page.set_content(CHECKOUT_PAGE)
        creds = Credentials(
            username="user@example.com", password="x",
            passport_number="AB1234567",
        )
        await _fill(page, creds)
        value = await page.eval_on_selector(
            "input[name='passport_number']", "el => el.value"
        )
        assert value == "AB1234567"
        await browser.close()


async def test_passport_field_left_empty_when_not_configured():
    async with async_playwright() as pw:
        browser = await pw.webkit.launch(headless=True)
        page = await browser.new_page()
        await page.set_content(CHECKOUT_PAGE)
        creds = Credentials(username="user@example.com", password="x")
        # must not raise — warns and leaves the field for manual entry
        await _fill(page, creds)
        value = await page.eval_on_selector(
            "input[name='passport_number']", "el => el.value"
        )
        assert value == ""
        await browser.close()
