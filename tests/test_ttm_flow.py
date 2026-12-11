"""Offline browser tests for TTM-specific flow pieces (synthetic pages, no live site)."""

import pytest
from playwright.async_api import async_playwright

from src.auth import Authenticator
from src.config import BehaviorConfig, Config
from src.selector import TicketSelector


SEAT_TABLE = """
<html><body>
  <table id="tableseats"><tbody>
    <tr>
      <td><div class="seatuncheck" title="A-1"></div></td>
      <td><div class="seatuncheck" title="A-2"></div></td>
      <td><div class="seatuncheck" title="A-3"></div></td>
      <td><div class="seatuncheck" title="B-1"></div></td>
      <td class="not-available"><div class="seatuncheck" title="B-2"></div></td>
    </tr>
  </tbody></table>
  <button id="bookmnow">BOOK NOW</button>
  <script>
    // mirror the real TTM map: clicking a seat toggles seatuncheck <-> seatchecked
    document.querySelectorAll('.seatuncheck').forEach(el => {
      el.addEventListener('click', () => {
        if (el.closest('.not-available')) return;
        el.classList.toggle('seatuncheck');
        el.classList.toggle('seatchecked');
      });
    });
  </script>
</body></html>
"""

AKAMAI_MODAL = """
<html><body>
  <p>Please confirm you're a human and, if necessary, resubmit your request.</p>
  <input type="checkbox" id="robot" checked>
  <button id="go">Proceed</button>
  <script>
    window.__clicked = [];
    document.querySelectorAll('button, input').forEach(el => {
      el.addEventListener('click', () => window.__clicked.push(el.id || el.type));
    });
  </script>
</body></html>
"""


async def _new_page(browser, html):
    page = await browser.new_page()
    await page.set_content(html)
    return page


async def test_seat_picker_prefers_consecutive_runs():
    async with async_playwright() as pw:
        browser = await pw.webkit.launch(headless=True)
        page = await _new_page(browser, SEAT_TABLE)
        selector = TicketSelector(Config(behavior=BehaviorConfig(headless=True)))

        result = await page.evaluate(
            selector.SEAT_PICK_JS,
            [2, 3],
        )

        assert result["status"] == "ok"
        # A-1,A-2 is the first consecutive run of 2 (B-2 is not-available)
        assert result["seats"] == ["A-1", "A-2"]
        for seat in result["seats"]:
            checked = await page.evaluate(
                "(t) => { const el = document.querySelector(`div[title='${t}']`);"
                " return el && el.classList.contains('seatchecked'); }",
                seat,
            )
            assert checked, seat
        await browser.close()


async def test_seat_picker_reports_notfound_when_too_few():
    async with async_playwright() as pw:
        browser = await pw.webkit.launch(headless=True)
        page = await _new_page(browser, SEAT_TABLE)
        selector = TicketSelector(Config(behavior=BehaviorConfig(headless=True)))

        # 10 seats requested, only 3 selectable -> notfound
        result = await page.evaluate(selector.SEAT_PICK_JS, [10, 2])
        assert result["status"] == "notfound"
        await browser.close()


async def test_akamai_check_dismissal_clicks_proceed():
    async with async_playwright() as pw:
        browser = await pw.webkit.launch(headless=True)
        page = await _new_page(browser, AKAMAI_MODAL)
        auth = Authenticator(Config(behavior=BehaviorConfig(headless=True)))

        dismissed = await auth._dismiss_akamai_check(page)
        assert dismissed
        clicked = await page.evaluate("window.__clicked")
        assert "go" in clicked  # the Proceed button
        assert "checkbox" not in clicked  # was pre-checked, not re-clicked
        await browser.close()


async def test_akamai_check_clicks_unchecked_checkbox_first():
    html = AKAMAI_MODAL.replace('id="robot" checked', 'id="robot"')
    async with async_playwright() as pw:
        browser = await pw.webkit.launch(headless=True)
        page = await _new_page(browser, html)
        auth = Authenticator(Config(behavior=BehaviorConfig(headless=True)))

        dismissed = await auth._dismiss_akamai_check(page)
        assert dismissed
        clicked = await page.evaluate("window.__clicked")
        assert "robot" in clicked and "go" in clicked
        await browser.close()


async def test_akamai_check_noop_on_normal_page():
    async with async_playwright() as pw:
        browser = await pw.webkit.launch(headless=True)
        page = await _new_page(browser, "<html><body><button id='b'>Buy Ticket</button></body></html>")
        auth = Authenticator(Config(behavior=BehaviorConfig(headless=True)))

        assert not await auth._dismiss_akamai_check(page)
        await browser.close()
