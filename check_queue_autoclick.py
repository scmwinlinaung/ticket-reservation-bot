"""Standalone check: does the queue auto-clicker actually click?

Synthetic waiting-room pages in a real headless browser + a read-only scan
of the live TTM event page. Run:  python3 check_queue_autoclick.py
"""

import asyncio
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))

from playwright.async_api import async_playwright

from src.config import BehaviorConfig, Config
from src.queue import QueueHandler

PAGE_HARNESS = """
window.__clicked = [];
document.querySelectorAll('button, a, [role=button]').forEach(el => {
  el.addEventListener('click', () => window.__clicked.push(el.textContent.trim()));
});
"""

WAITING_ROOM = """
<html><body>
  <div class="waiting-room"><h1>Waiting Room</h1>
    <p>Your queue position is 1523</p>
    <button id="join" class="btn-buy">Join Queue</button>
    <a id="thai" href="#">เข้าคิว</a>
  </div>
</body></html>
"""

INFO_ONLY = """
<html><body>
  <p>Your queue position is 1523</p>
  <button id="buy">Buy Ticket</button>
</body></html>
"""

HIDDEN_BUTTON = """
<html><body>
  <button id="hidden" style="display:none">Enter Waiting Room</button>
</body></html>
"""

THAI_PAGE = """
<html><body>
  <button id="th">เข้าห้องรอ</button>
</body></html>
"""

IFRAME_ROOM = """
<html><body>
  <h1>Waiting Room</h1>
  <iframe srcdoc='<button id="inframe">Join Queue</button>'></iframe>
</body></html>
"""

LEAVE_AND_JOIN = """
<html><body>
  <button id="leave">Leave Queue</button>
  <button id="join">Join Queue</button>
</body></html>
"""

JOIN_NOW = """
<html><body>
  <button id="now">Join Now</button>
</body></html>
"""


async def clicked_texts(page):
    return await page.evaluate("window.__clicked")


async def run_synthetic(browser):
    results = []

    async def new_page(html):
        # Fresh handler per scenario: the 5s re-click throttle is per-handler
        # state, and scenarios that reuse button text must not throttle each other
        handler = QueueHandler(Config(behavior=BehaviorConfig(headless=True)))
        page = await browser.new_page()
        await page.set_content(html)
        await page.evaluate(PAGE_HARNESS)
        return page, handler

    # 1. English "Join Queue" button -> clicked
    page, handler = await new_page(WAITING_ROOM)
    ok = await handler.try_click_queue_button(page)
    clicks = await clicked_texts(page)
    results.append(("join button clicked", ok and clicks == ["Join Queue"], f"ok={ok} clicks={clicks}"))
    await page.close()

    # 2. Info text + unrelated Buy button -> NOT clicked
    page, handler = await new_page(INFO_ONLY)
    ok = await handler.try_click_queue_button(page)
    clicks = await clicked_texts(page)
    results.append(("info text ignored", (not ok) and clicks == [], f"ok={ok} clicks={clicks}"))
    await page.close()

    # 3. Hidden matching button -> NOT clicked
    page, handler = await new_page(HIDDEN_BUTTON)
    ok = await handler.try_click_queue_button(page)
    clicks = await clicked_texts(page)
    results.append(("hidden button ignored", (not ok) and clicks == [], f"ok={ok} clicks={clicks}"))
    await page.close()

    # 4. Thai queue button -> clicked
    page, handler = await new_page(THAI_PAGE)
    ok = await handler.try_click_queue_button(page)
    clicks = await clicked_texts(page)
    results.append(("thai button clicked", ok and clicks == ["เข้าห้องรอ"], f"ok={ok} clicks={clicks}"))
    await page.close()

    # 5. Join button inside an iframe -> found and clicked
    page, handler = await new_page(IFRAME_ROOM)
    for f in page.frames:
        try:
            await f.evaluate(PAGE_HARNESS)
        except Exception:
            pass
    ok = await handler.try_click_queue_button(page)
    clicks = []
    for f in page.frames:
        try:
            clicks.extend(await f.evaluate("window.__clicked || []"))
        except Exception:
            pass
    results.append(("iframe join button clicked", ok and clicks == ["Join Queue"], f"ok={ok} clicks={clicks}"))
    await page.close()

    # 6. "Leave Queue" excluded, "Join Queue" beside it clicked
    page, handler = await new_page(LEAVE_AND_JOIN)
    ok = await handler.try_click_queue_button(page)
    clicks = await clicked_texts(page)
    results.append(
        ("leave excluded, join clicked", ok and clicks == ["Join Queue"], f"ok={ok} clicks={clicks}")
    )
    await page.close()

    # 7. Generic "Join Now" wording -> clicked
    page, handler = await new_page(JOIN_NOW)
    ok = await handler.try_click_queue_button(page)
    clicks = await clicked_texts(page)
    results.append(("'Join Now' clicked", ok and clicks == ["Join Now"], f"ok={ok} clicks={clicks}"))
    await page.close()

    # 8. Identical re-click throttled within 5s
    page, handler = await new_page(WAITING_ROOM)
    first = await handler.try_click_queue_button(page)
    second = await handler.try_click_queue_button(page)
    results.append(("re-click throttled", first and (not second), f"first={first} second={second}"))
    await page.close()

    return results


async def run_live_check(browser):
    """Read-only: does the real event page expose a queue-entry button now?"""
    handler = QueueHandler(Config(behavior=BehaviorConfig(headless=True)))
    page = await browser.new_page()
    try:
        await page.goto(
            "https://www.thaiticketmajor.com/concert/gmmtv-starlympics-2026.html",
            wait_until="domcontentloaded",
            timeout=45000,
        )
        await page.wait_for_timeout(3000)  # let client render settle
        el = await handler.find_queue_button(page)
        if el is None:
            return "no queue-entry button on live page right now (read-only, nothing clicked)"
        text = (await el.inner_text()).strip()
        return f"MATCHING BUTTON PRESENT on live page: {text!r} — detected, NOT clicked"
    except Exception as e:
        return f"live page check failed: {e}"
    finally:
        await page.close()


async def main():
    async with async_playwright() as pw:
        browser = await pw.chromium.launch(headless=True)

        print("== Synthetic waiting-room checks ==")
        failures = 0
        for name, passed, detail in await run_synthetic(browser):
            mark = "PASS" if passed else "FAIL"
            failures += 0 if passed else 1
            print(f"  [{mark}] {name}: {detail}")

        print("\n== Live event page (read-only) ==")
        print(f"  {await run_live_check(browser)}")

        await browser.close()
        sys.exit(1 if failures else 0)


if __name__ == "__main__":
    asyncio.run(main())
