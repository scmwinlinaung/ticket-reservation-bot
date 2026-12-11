"""Seat and ticket selection module for Thai Ticket Major Bot."""

import re
from typing import Optional, List, Dict, Any
from dataclasses import dataclass
from playwright.async_api import Page

from src.config import Config, EventConfig
from src.utils import (
    get_logger,
    human_like_delay,
    safe_click,
    take_screenshot,
    extract_price,
)


@dataclass
class TicketOption:
    """Represents an available ticket option."""

    zone: str
    price: int
    section: Optional[str] = None
    row: Optional[str] = None
    seat: Optional[str] = None
    selector: Optional[str] = None
    available: bool = True


class TicketSelectionError(Exception):
    """Raised when ticket selection fails."""

    pass


class SoldOutError(Exception):
    """Raised when all tickets are sold out."""

    pass


class TicketSelector:
    """Handles ticket and seat selection."""

    # Selectors for ticket selection (will need verification)
    SELECTORS = {
        # Ticket options
        "ticket_option": "input[type='radio'][name*='ticket'], .ticket-option, .seat-option",
        "ticket_button": "button.select-ticket, .seat-btn, .ticket-btn",
        "zone_select": "select[name*='zone'], .zone-selector",
        # Price display
        "price_display": ".price, .ticket-price, [class*='price']",
        # Continue/next button — TTM's booking confirm ids first (verified
        # against working TTM bots, 2026-12); generic fallbacks after
        "continue_button": (
            "#booknow, #bookmnow, button[type='submit'], .btn-next, #nextBtn, .continue"
        ),
        # Quantity selector
        "quantity_input": "input[type='number'][name*='quantity'], .quantity",
        "quantity_plus": ".quantity-plus, .qty-plus, button[aria-label*='increase']",
        "quantity_minus": ".quantity-minus, .qty-minus, button[aria-label*='decrease']",
        # Status indicators
        "unavailable": ".unavailable, .sold-out, .disabled",
        "available": ".available, .in-stock",
    }

    # TTM's real purchase flow (buy -> terms -> round -> zone map -> seat map).
    # Selectors cross-validated against two working TTM bots (2026-12):
    # github.com/craftbydan/autobot and github.com/mengxu98/thaiticketmajor-script
    TTM_SELECTORS = {
        "buy_now": ".btn-red.btn-buynow",
        "terms_agree": "#rdagree",
        "terms_verify": "#btn_verify",
        "round_select": "select#rdId",
        "seat_table": "#tableseats",
        "seat_available": "div.seatuncheck",
        "seat_selected": ".seatchecked",
        "book_now": "#booknow, #bookmnow",
        # Error alert on the booking page has an OK button wired to MessageClose()
        "error_dialog_ok": "button.btn-red.w-auto[onclick='MessageClose()']",
    }

    # In-page seat picker (runs inside page.evaluate for speed): finds
    # `requiredSeats` consecutive seats within one zone prefix on the
    # #tableseats map, blacklisting failed combos between attempts.
    # Ported from working TTM bots (craftbydan/autobot,
    # mengxu98/thaiticketmajor-script) and unit-tested offline.
    SEAT_PICK_JS = """async ([requiredSeats, maxAttempts]) => {
        const wait = (ms) => new Promise(r => setTimeout(r, ms));
        const seatsRE = /^[^-]+-\\d+$/;
        const rejected = new Set();
        for (let attempt = 0; attempt < maxAttempts; attempt++) {
            const cells = [...document.querySelectorAll('#tableseats div.seatuncheck')]
                .map(el => ({el, title: el.getAttribute('title') || ''}))
                .filter(s => seatsRE.test(s.title) && !s.el.closest('.not-available'));
            if (!cells.length) { await wait(1000); continue; }
            const byPrefix = {};
            for (const c of cells) {
                const [prefix, numStr] = c.title.split('-');
                (byPrefix[prefix] = byPrefix[prefix] || []).push(
                    Object.assign({num: parseInt(numStr, 10)}, c));
            }
            for (const prefix of Object.keys(byPrefix)) {
                const list = byPrefix[prefix].sort((a, b) => a.num - b.num);
                for (let i = 0; i + requiredSeats <= list.length; i++) {
                    const win = list.slice(i, i + requiredSeats);
                    let run = true;
                    for (let j = 0; j < requiredSeats; j++)
                        if (win[j].num !== win[0].num + j) { run = false; break; }
                    if (!run) continue;
                    const key = win.map(w => w.title).join(',');
                    if (rejected.has(key)) continue;
                    for (const w of win) w.el.click();
                    await wait(500);
                    const ok = win.every(w => w.el.classList.contains('seatchecked'));
                    if (ok) return {status: 'ok', seats: win.map(w => w.title)};
                    rejected.add(key);
                    document.querySelectorAll('#tableseats .seatchecked')
                        .forEach(el => el.click());
                    await wait(300);
                }
            }
            await wait(Math.min(500 * (attempt + 1), 2000));
        }
        return {status: 'notfound', seats: []};
    }"""

    def __init__(self, config: Config):
        """Initialize ticket selector.

        Args:
            config: Bot configuration
        """
        self.config = config
        self.logger = get_logger()

    async def select_tickets(
        self,
        page: Page,
        event_config: EventConfig,
    ) -> List[TicketOption]:
        """Select tickets based on event preferences.

        Args:
            page: Playwright page instance
            event_config: Event configuration with preferences

        Returns:
            List of selected ticket options

        Raises:
            TicketSelectionError: If selection fails
            SoldOutError: If no matching tickets available
        """
        self.logger.info("Starting ticket selection...")

        await take_screenshot(page, "selection_start", self.config.behavior.screenshot_dir)

        # TTM's real flow (buy -> terms -> round -> zone map -> seat map) when
        # its page markers are present; generic heuristics otherwise
        if await self._is_ttm_flow(page):
            return await self.select_ttm_tickets(page, event_config)

        # Get available ticket options
        available_tickets = await self._get_available_tickets(page)

        if not available_tickets:
            raise SoldOutError("No tickets available")

        self.logger.info(f"Found {len(available_tickets)} ticket options")

        # Filter by preferences
        filtered = self._filter_by_preferences(
            available_tickets,
            event_config,
        )

        if not filtered:
            self.logger.warning("No tickets match preferences, showing all options:")
            for ticket in available_tickets[:5]:
                self.logger.info(f"  - {ticket.zone}: {ticket.price} THB")
            raise SoldOutError("No tickets match your preferences")

        self.logger.info(f"Found {len(filtered)} matching ticket options")

        # Select the best option(s)
        selected = await self._select_best_option(page, filtered, event_config)

        await take_screenshot(page, "selection_complete", self.config.behavior.screenshot_dir)

        self.logger.info(f"Selected {len(selected)} ticket(s)")
        return selected

    async def _is_ttm_flow(self, page: Page) -> bool:
        """Detect TTM's own purchase pages (vs a generic ticket site)."""
        for selector in (
            self.TTM_SELECTORS["buy_now"],
            self.TTM_SELECTORS["terms_agree"],
            self.TTM_SELECTORS["round_select"],
            self.TTM_SELECTORS["seat_table"],
            "area[href]",  # zone image-map
        ):
            try:
                if await page.query_selector(selector):
                    return True
            except Exception:
                continue
        return False

    async def select_ttm_tickets(
        self,
        page: Page,
        event_config: EventConfig,
    ) -> List[TicketOption]:
        """Drive TTM's real booking flow.

        Steps (selectors validated against live TTM):
          1. Buy Now button on the event page
          2. Terms & conditions page (verify_condition): agree radio + verify
          3. Show round: select#rdId (first round unless told otherwise)
          4. Zone image-map: click the <area> whose href matches a preferred zone
          5. Seat map (#tableseats): pick `ticket_count` consecutive seats
          6. Book Now — proceeds to the payment page

        Raises:
            SoldOutError: if no seats could be selected
        """
        s = self.TTM_SELECTORS

        # 1. Buy Now
        buy = await page.query_selector(s["buy_now"])
        if buy and await buy.is_visible():
            self.logger.info("Clicking Buy Now")
            await safe_click(page, s["buy_now"], timeout=10000)
            try:
                await page.wait_for_load_state("domcontentloaded", timeout=20000)
            except Exception:
                pass
            await human_like_delay(page, min_ms=500, max_ms=1000)

        # 2. Terms & conditions
        if "verify_condition" in page.url or await page.query_selector(s["terms_agree"]):
            self.logger.info("Accepting terms & conditions")
            await take_screenshot(page, "ttm_terms", self.config.behavior.screenshot_dir)
            try:
                await page.click(s["terms_agree"], timeout=5000)
            except Exception:
                pass  # may already be checked
            await safe_click(page, s["terms_verify"], timeout=10000)
            try:
                await page.wait_for_load_state("domcontentloaded", timeout=20000)
            except Exception:
                pass

        # 3. Round (show time) — pick the first by default
        try:
            round_select = await page.query_selector(s["round_select"])
            if round_select:
                options = await page.evaluate(
                    """() => Array.from(document.querySelectorAll('select#rdId option'))
                           .map(o => ({value: o.value, text: o.textContent.trim()}))"""
                )
                self.logger.info(f"Available rounds: {options}")
                await page.select_option(s["round_select"], index=1)
                await human_like_delay(page, min_ms=500, max_ms=1000)
        except Exception as e:
            self.logger.debug(f"Round selection skipped: {e}")

        # 4. Zone image-map — click the first <area> matching a preferred zone
        zones = event_config.preferred_zones or []
        try:
            zone_clicked = await page.evaluate(
                """(zones) => {
                    const areas = [...document.querySelectorAll('area[href]')];
                    if (!areas.length) return null;
                    const norm = (u) => decodeURIComponent(u).toLowerCase();
                    for (const z of zones) {
                        const hit = areas.find(a => norm(a.getAttribute('href')).includes(String(z).toLowerCase()));
                        if (hit) { hit.click(); return hit.getAttribute('href'); }
                    }
                    areas[0].click();
                    return areas[0].getAttribute('href');
                }""",
                zones,
            )
            if zone_clicked:
                self.logger.info(f"Selected zone via map: {zone_clicked}")
                try:
                    await page.wait_for_load_state("domcontentloaded", timeout=30000)
                except Exception:
                    pass
        except Exception as e:
            self.logger.debug(f"Zone map step skipped: {e}")

        # 5. Seat map — wait for seats, pick consecutive ones via in-page JS
        #    (one evaluate call beats dozens of Playwright roundtrips)
        seat_wait_timeout = 45000
        try:
            await page.wait_for_selector(
                f"{s['seat_table']}, {s['seat_available']}", timeout=seat_wait_timeout
            )
        except Exception:
            # seat map may need a reload to appear (reference bots reload)
            try:
                await page.reload(wait_until="domcontentloaded")
                await page.wait_for_selector(
                    f"{s['seat_table']}, {s['seat_available']}", timeout=20000
                )
            except Exception as e:
                raise SoldOutError(f"Seat map never appeared: {e}")

        result = await page.evaluate(
            self.SEAT_PICK_JS,
            [event_config.ticket_count, 5],
        )

        if result.get("status") != "ok":
            await take_screenshot(page, "ttm_no_seats", self.config.behavior.screenshot_dir)
            raise SoldOutError(
                f"No {event_config.ticket_count} consecutive seats selectable "
                f"(tried 5 passes): {result}"
            )

        seats = result["seats"]
        self.logger.info(f"Selected seats: {seats}")
        await take_screenshot(page, "ttm_seats_selected", self.config.behavior.screenshot_dir)

        # 6. Book Now — proceeds to payment (payment itself stays manual)
        try:
            await safe_click(page, s["book_now"], timeout=10000)
            try:
                await page.wait_for_load_state("domcontentloaded", timeout=20000)
            except Exception:
                pass
        except Exception as e:
            self.logger.warning(f"Book Now click failed: {e}")

        zone_label = seats[0].rsplit("-", 1)[0] if seats else "unknown"
        return [
            TicketOption(
                zone=zone_label,
                price=0,  # seat map shows prices per zone; final price at checkout
                seat=seat,
                available=True,
            )
            for seat in seats
        ]

    async def _get_available_tickets(self, page: Page) -> List[TicketOption]:
        """Get all available ticket options from the page.

        Args:
            page: Playwright page instance

        Returns:
            List of available ticket options
        """
        tickets = []

        try:
            # Try different ticket selection patterns
            patterns = [
                self.SELECTORS["ticket_option"],
                self.SELECTORS["ticket_button"],
                "label:has(input[type='radio'])",
                ".ticket-item",
                ".seat-item",
                "[data-price]",
            ]

            for pattern in patterns:
                try:
                    elements = await page.query_selector_all(pattern)
                    if elements:
                        self.logger.debug(f"Found {len(elements)} elements with pattern: {pattern}")

                        for element in elements:
                            ticket = await self._parse_ticket_element(element)
                            if ticket and ticket.available:
                                tickets.append(ticket)

                        if tickets:
                            break

                except Exception as e:
                    self.logger.debug(f"Error with pattern {pattern}: {e}")
                    continue

            # If still no tickets, try parsing from page content
            if not tickets:
                tickets = await self._parse_tickets_from_content(page)

        except Exception as e:
            self.logger.error(f"Error getting available tickets: {e}")

        return tickets

    async def _parse_ticket_element(self, element) -> Optional[TicketOption]:
        """Parse a ticket option from a page element.

        Args:
            element: Playwright element handle

        Returns:
            TicketOption or None
        """
        try:
            # Get text content
            text = await element.inner_text()

            # Get zone/section name
            zone_match = re.search(r"(?:Zone|Section|VIP|Category)[\s:]*([A-Z0-9]+)", text, re.IGNORECASE)
            zone = zone_match.group(1) if zone_match else text.strip()[:20]

            # Get price
            price = extract_price(text)

            # Check if unavailable
            class_list = await element.get_attribute("class") or ""
            is_unavailable = any(
                keyword in class_list.lower() or keyword in text.lower()
                for keyword in ["sold out", "unavailable", "disabled", "soldout"]
            )

            # Get selector for interaction
            try:
                # Look for input or button inside
                input_elem = await element.query_selector("input")
                if input_elem:
                    name = await input_elem.get_attribute("name") or ""
                    value = await input_elem.get_attribute("value") or ""
                    selector = f"input[name='{name}'][value='{value}']"
                else:
                    # Use the element itself
                    selector = None
            except Exception:
                selector = None

            return TicketOption(
                zone=zone,
                price=price or 0,
                selector=selector,
                available=not is_unavailable,
            )

        except Exception as e:
            self.logger.debug(f"Error parsing ticket element: {e}")
            return None

    async def _parse_tickets_from_content(self, page: Page) -> List[TicketOption]:
        """Parse ticket options from page content text.

        Args:
            page: Playwright page instance

        Returns:
            List of ticket options
        """
        tickets = []

        try:
            content = await page.content()

            # Look for price patterns with zone info
            # This is a fallback method
            price_pattern = r"(?:VIP|Zone\s*[A-Z]|Section\s*[A-Z]|\d+THB)[\s:]*([,\d]+)\s*(?:THB|฿|baht)?"

            matches = re.finditer(price_pattern, content, re.IGNORECASE)

            for i, match in enumerate(matches):
                price_text = match.group(0)
                price = extract_price(price_text)

                if price:
                    # Extract zone from surrounding context
                    zone = f"Option {i + 1}"

                    tickets.append(
                        TicketOption(zone=zone, price=price, selector=None)
                    )

        except Exception as e:
            self.logger.debug(f"Error parsing tickets from content: {e}")

        return tickets

    def _filter_by_preferences(
        self,
        tickets: List[TicketOption],
        event_config: EventConfig,
    ) -> List[TicketOption]:
        """Filter tickets by user preferences.

        Args:
            tickets: Available ticket options
            event_config: Event configuration

        Returns:
            Filtered list of tickets
        """
        filtered = []

        for ticket in tickets:
            # Check price range
            if event_config.max_price and ticket.price > event_config.max_price:
                continue

            if event_config.min_price and ticket.price < event_config.min_price:
                continue

            # Check zone preferences
            if event_config.preferred_zones:
                if not any(
                    zone.lower() in ticket.zone.lower()
                    for zone in event_config.preferred_zones
                ):
                    continue

            filtered.append(ticket)

        # Sort by preference (preferred zones first, then by price)
        filtered.sort(key=lambda t: (
            0 if any(
                zone.lower() in t.zone.lower()
                for zone in event_config.preferred_zones
            ) else 1,
            t.price,
        ))

        return filtered

    async def _select_best_option(
        self,
        page: Page,
        tickets: List[TicketOption],
        event_config: EventConfig,
    ) -> List[TicketOption]:
        """Select the best ticket option(s).

        Args:
            page: Playwright page instance
            tickets: Available ticket options
            event_config: Event configuration

        Returns:
            List of selected tickets

        Raises:
            TicketSelectionError: If selection fails
        """
        ticket_count = min(event_config.ticket_count, len(tickets))

        for i, ticket in enumerate(tickets[:ticket_count]):
            try:
                self.logger.info(f"Selecting ticket {i + 1}: {ticket.zone} - {ticket.price} THB")

                # Select based on element type
                if ticket.selector:
                    # Radio button input
                    await safe_click(page, ticket.selector, timeout=5000)

                    # Set quantity if needed
                    await self._set_quantity(page, event_config.ticket_count)

                else:
                    # Try to find and click the ticket element
                    success = await self._find_and_click_ticket(page, ticket)

                    if not success:
                        raise TicketSelectionError(f"Could not select ticket: {ticket.zone}")

                await human_like_delay(page, min_ms=300, max_ms=800)

            except Exception as e:
                self.logger.error(f"Failed to select ticket {i + 1}: {e}")

                if i == 0:
                    # If first selection failed, try next option
                    continue
                else:
                    raise TicketSelectionError(f"Failed to select ticket: {e}")

        return tickets[:ticket_count]

    async def _find_and_click_ticket(self, page: Page, ticket: TicketOption) -> bool:
        """Find and click a ticket option on the page.

        Args:
            page: Playwright page instance
            ticket: Ticket to select

        Returns:
            True if successfully clicked
        """
        try:
            # Try to find element by text content
            elements = await page.query_selector_all(":visible")

            for element in elements:
                try:
                    text = await element.inner_text()

                    if ticket.zone in text and str(ticket.price) in text:
                        # Check for clickable child
                        clickable = await element.query_selector(
                            "button, input[type='radio'], input[type='checkbox'], a[href]"
                        )

                        if clickable:
                            await clickable.click()
                            return True
                        else:
                            await element.click()
                            return True

                except Exception:
                    continue

            return False

        except Exception as e:
            self.logger.debug(f"Error finding ticket: {e}")
            return False

    async def _set_quantity(self, page: Page, quantity: int) -> bool:
        """Set the ticket quantity.

        Args:
            page: Playwright page instance
            quantity: Desired quantity

        Returns:
            True if quantity set successfully
        """
        try:
            # Find quantity input
            qty_input = await page.query_selector(self.SELECTORS["quantity_input"])

            if qty_input:
                # Try to fill directly
                await qty_input.fill(str(quantity))
                return True

            # Try increment/decrement buttons
            current_qty = await self._get_current_quantity(page)

            while current_qty < quantity:
                plus_btn = await page.query_selector(self.SELECTORS["quantity_plus"])
                if plus_btn:
                    await plus_btn.click()
                    current_qty += 1
                    await human_like_delay(page, min_ms=100, max_ms=300)
                else:
                    break

            while current_qty > quantity:
                minus_btn = await page.query_selector(self.SELECTORS["quantity_minus"])
                if minus_btn:
                    await minus_btn.click()
                    current_qty -= 1
                    await human_like_delay(page, min_ms=100, max_ms=300)
                else:
                    break

            return True

        except Exception as e:
            self.logger.debug(f"Error setting quantity: {e}")
            return False

    async def _get_current_quantity(self, page: Page) -> int:
        """Get current ticket quantity.

        Args:
            page: Playwright page instance

        Returns:
            Current quantity
        """
        try:
            qty_input = await page.query_selector(self.SELECTORS["quantity_input"])

            if qty_input:
                value = await qty_input.input_value()
                return int(value) if value.isdigit() else 1

        except Exception:
            pass

        return 1

    async def proceed_to_checkout(self, page: Page, timeout: int = 10000) -> bool:
        """Click continue/proceed button after ticket selection.

        Args:
            page: Playwright page instance
            timeout: Timeout in milliseconds

        Returns:
            True if successfully proceeded
        """
        self.logger.info("Proceeding to checkout...")

        try:
            # Look for continue/submit button
            continue_selectors = [
                self.SELECTORS["continue_button"],
                "button[type='submit']",
                ".btn-continue",
                "#proceed",
                "button:has-text('Continue')",
                "button:has-text('Next')",
                "button:has-text('Proceed')",
            ]

            for selector in continue_selectors:
                try:
                    button = await page.query_selector(selector)
                    if button and await button.is_visible():
                        await safe_click(page, selector, timeout=timeout)

                        await page.wait_for_load_state("networkidle", timeout=timeout)
                        await human_like_delay(page, min_ms=500, max_ms=1500)

                        await take_screenshot(
                            page, "proceed_checkout", self.config.behavior.screenshot_dir
                        )

                        return True

                except Exception:
                    continue

            self.logger.warning("Could not find continue button")
            await take_screenshot(
                page, "no_continue_btn", self.config.behavior.screenshot_dir
            )
            return False

        except Exception as e:
            self.logger.error(f"Error proceeding to checkout: {e}")
            return False

    async def confirm_selection(self, page: Page) -> bool:
        """Final confirmation of ticket selection.

        Args:
            page: Playwright page instance

        Returns:
            True if confirmed
        """
        self.logger.info("Confirming ticket selection...")

        try:
            # Look for confirmation button
            confirm_selectors = [
                "button:has-text('Confirm')",
                "button[type='submit']",
                "#confirm",
                ".btn-confirm",
            ]

            for selector in confirm_selectors:
                try:
                    if await page.is_visible(selector, timeout=2000):
                        await safe_click(page, selector)
                        await page.wait_for_load_state("networkidle")
                        return True
                except Exception:
                    continue

            # May auto-advance
            await asyncio.sleep(2)
            return True

        except Exception as e:
            self.logger.error(f"Error confirming selection: {e}")
            return False


if __name__ == "__main__":
    # Test selector module standalone
    print("Ticket selector module for Thai Ticket Major Bot")
