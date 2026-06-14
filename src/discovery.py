"""Event discovery module for Thai Ticket Major."""

import re
from typing import List, Dict, Optional
from dataclasses import dataclass
from datetime import datetime
from playwright.async_api import Page

from src.config import Config
from src.utils import get_logger


@dataclass
class EventInfo:
    """Information about an event."""

    title: str
    url: str
    date: Optional[str] = None
    venue: Optional[str] = None
    price_range: Optional[str] = None
    status: str = "unknown"  # available, sold-out, coming-soon
    image_url: Optional[str] = None


class EventDiscovery:
    """Discover and verify events on Thai Ticket Major."""

    BASE_URL = "https://www.thaiticketmajor.com"

    # Selectors for event discovery (may need verification)
    SELECTORS = {
        # Event listings
        "event_list": ".event-list, .concert-list, .show-list, [class*='event']",
        "event_item": ".event-item, .concert-item, .show-item, article",
        "event_title": ".event-title, .title, h2, h3",
        "event_link": "a[href*='/concert/'], a[href*='/event/'], a[href*='/show/']",
        "event_date": ".date, .event-date, [class*='date']",
        "event_venue": ".venue, .location, [class*='venue']",
        "event_price": ".price, [class*='price']",
        "event_status": ".status, .badge, [class*='status'], [class*='sold']",
        # Search
        "search_input": "input[name*='search'], input[type='search'], #search",
        "search_button": "button[type='submit'], .search-btn",
        # Categories
        "category_concert": "a[href*='concert'], .category-concert",
        "category_theater": "a[href*='theater'], .category-theater",
    }

    def __init__(self, config: Config):
        """Initialize event discovery.

        Args:
            config: Bot configuration
        """
        self.config = config
        self.logger = get_logger()

    async def discover_events(
        self,
        page: Page,
        category: str = "concert",
        max_events: int = 50,
    ) -> List[EventInfo]:
        """Discover events from Thai Ticket Major.

        Args:
            page: Playwright page instance
            category: Category to browse (concert, theater, etc.)
            max_events: Maximum number of events to return

        Returns:
            List of discovered events
        """
        self.logger.info(f"Discovering events in category: {category}")

        events = []

        try:
            # Navigate to category page
            category_url = f"{self.BASE_URL}/{category}"
            await page.goto(category_url, wait_until="domcontentloaded", timeout=60000)
            self.logger.info(f"Navigated to: {category_url}")

            await page.wait_for_timeout(2000)

            # Try to find event listings
            event_links = await page.query_selector_all(self.SELECTORS["event_link"])

            self.logger.info(f"Found {len(event_links)} potential event links")

            seen_urls = set()

            for link in event_links:
                if len(events) >= max_events:
                    break

                try:
                    href = await link.get_attribute("href")
                    if not href:
                        continue

                    # Convert to absolute URL
                    if href.startswith("/"):
                        full_url = self.BASE_URL + href
                    else:
                        full_url = href

                    # Skip duplicates
                    if full_url in seen_urls:
                        continue
                    seen_urls.add(full_url)

                    # Get event title
                    text = await link.inner_text()
                    title = text.strip()[:100]  # Limit length

                    # Basic validation
                    if "/concert/" in full_url or "/event/" in full_url:
                        event = EventInfo(
                            title=title,
                            url=full_url,
                            status="unknown"
                        )
                        events.append(event)
                        self.logger.debug(f"Found event: {title[:50]}...")

                except Exception as e:
                    self.logger.debug(f"Error parsing event link: {e}")
                    continue

            self.logger.info(f"Discovered {len(events)} events")
            return events

        except Exception as e:
            self.logger.error(f"Error discovering events: {e}")
            return []

    async def search_events(
        self,
        page: Page,
        search_query: str,
    ) -> List[EventInfo]:
        """Search for events by name.

        Args:
            page: Playwright page instance
            search_query: Search term (artist name, event name, etc.)

        Returns:
            List of matching events
        """
        self.logger.info(f"Searching for: {search_query}")

        events = []

        try:
            # Navigate to main page
            await page.goto(self.BASE_URL, wait_until="domcontentloaded", timeout=60000)

            # Look for search input
            search_input = await page.query_selector(self.SELECTORS["search_input"])

            if search_input:
                await search_input.fill(search_query)
                await page.wait_for_timeout(1000)

                # Try to submit search
                search_input = await page.query_selector(self.SELECTORS["search_input"])
                await search_input.press("Enter")
                await page.wait_for_timeout(3000)

                self.logger.info(f"Search submitted for: {search_query}")
            else:
                self.logger.warning("No search input found, browsing all events")
                # Fall back to browsing
                return await self.discover_events(page)

            # Get search results
            content = await page.content()
            event_links = await page.query_selector_all(self.SELECTORS["event_link"])

            seen_urls = set()

            for link in event_links:
                try:
                    href = await link.get_attribute("href")
                    if not href:
                        continue

                    if href.startswith("/"):
                        full_url = self.BASE_URL + href
                    else:
                        full_url = href

                    if full_url in seen_urls:
                        continue
                    seen_urls.add(full_url)

                    text = await link.inner_text()
                    title = text.strip()[:100]

                    if search_query.lower() in title.lower():
                        events.append(EventInfo(title=title, url=full_url))

                except Exception:
                    continue

            self.logger.info(f"Found {len(events)} matching events")
            return events

        except Exception as e:
            self.logger.error(f"Error searching events: {e}")
            return []

    async def get_event_details(
        self,
        page: Page,
        event_url: str,
    ) -> Optional[EventInfo]:
        """Get detailed information about a specific event.

        Args:
            page: Playwright page instance
            event_url: URL of the event page

        Returns:
            EventInfo with details or None
        """
        self.logger.info(f"Getting details for: {event_url}")

        try:
            await page.goto(event_url, wait_until="domcontentloaded", timeout=60000)
            await page.wait_for_timeout(2000)

            # Get title
            title_selectors = ["h1", ".event-title", ".title", "title"]
            title = "Unknown Event"

            for selector in title_selectors:
                try:
                    element = await page.query_selector(selector)
                    if element:
                        title = await element.inner_text()
                        if title and len(title) < 200:
                            break
                except Exception:
                    continue

            # Get page content for parsing
            content = await page.content()

            # Extract date from content
            date_match = self._extract_date(content)

            # Extract price from content
            price_range = self._extract_price_range(content)

            # Check status
            status = await self._get_event_status(page, content)

            event = EventInfo(
                title=title.strip(),
                url=event_url,
                date=date_match,
                price_range=price_range,
                status=status,
            )

            self.logger.info(f"Event details: {title[:50]}... | {date_match} | {status}")
            return event

        except Exception as e:
            self.logger.error(f"Error getting event details: {e}")
            return None

    def _extract_date(self, content: str) -> Optional[str]:
        """Extract event date from page content.

        Args:
            content: Page HTML content

        Returns:
            Date string or None
        """
        import re
        from dateutil import parser

        # Look for date patterns
        patterns = [
            r'\d{1,2}\s+(Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)[a-z]*\s+\d{4}',
            r'\d{4}-\d{2}-\d{2}',
            r'\d{1,2}/\d{1,2}/\d{2,4}',
            r'(January|February|March|April|May|June|July|August|September|October|November|December)\s+\d{1,2},?\s+\d{4}',
        ]

        content_lower = content.lower()

        for pattern in patterns:
            match = re.search(pattern, content, re.IGNORECASE)
            if match:
                try:
                    return match.group(0)
                except Exception:
                    continue

        return None

    def _extract_price_range(self, content: str) -> Optional[str]:
        """Extract price range from page content.

        Args:
            content: Page HTML content

        Returns:
            Price range string or None
        """
        import re

        # Find all prices
        prices = re.findall(r'[฿$]?\s*([0-9,]+)\s*(?:THB|baht)?', content, re.IGNORECASE)

        if prices:
            # Clean up prices
            clean_prices = []
            for p in prices:
                clean = p.replace(',', '')
                try:
                    price_num = int(clean)
                    if 100 <= price_num <= 50000:  # Reasonable ticket price range
                        clean_prices.append(price_num)
                except ValueError:
                    continue

            if clean_prices:
                min_price = min(clean_prices)
                max_price = max(clean_prices)
                return f"฿{min_price:,} - ฿{max_price:,}"

        return None

    async def _get_event_status(self, page: Page, content: str) -> str:
        """Get event status (available, sold-out, etc.).

        Args:
            page: Playwright page instance
            content: Page content

        Returns:
            Status string
        """
        content_lower = content.lower()

        # Check for sold out
        sold_out_patterns = ["sold out", "sold out", "ไม่ว่าง", "หมด"]
        for pattern in sold_out_patterns:
            if pattern in content_lower:
                return "sold-out"

        # Check for coming soon
        coming_patterns = ["coming soon", "เร็วๆ นี้", "เปิดขายเร็วๆ นี้"]
        for pattern in coming_patterns:
            if pattern in content_lower:
                return "coming-soon"

        # Check for buy button
        try:
            buy_button = await page.query_selector(".btn-buy, .buy-ticket, [class*='buy']")
            if buy_button:
                try:
                    if await buy_button.is_visible():
                        return "available"
                except Exception:
                    pass
        except Exception:
            pass

        # Default to unknown
        return "unknown"

    def format_events_list(self, events: List[EventInfo]) -> str:
        """Format events list for display.

        Args:
            events: List of events

        Returns:
            Formatted string
        """
        if not events:
            return "No events found."

        lines = ["\n" + "=" * 80]
        lines.append(f"{'#':<5} {'EVENT':<50} {'STATUS':<15}")
        lines.append("-" * 80)

        for i, event in enumerate(events[:20], 1):  # Show max 20
            title = event.title[:47] + "..." if len(event.title) > 50 else event.title
            lines.append(f"{i:<5} {title:<50} {event.status:<15}")

        lines.append("=" * 80)
        return "\n".join(lines)


async def interactive_event_discovery(config: Config):
    """Interactive event discovery session.

    Args:
        config: Bot configuration
    """
    from src.bot import ThaiTicketMajorBot

    logger = get_logger()

    print("\n" + "=" * 60)
    print("THAI TICKET MAJOR - EVENT DISCOVERY")
    print("=" * 60)

    bot = ThaiTicketMajorBot(config)
    discovery = EventDiscovery(config)

    try:
        await bot.initialize()

        print("\nOptions:")
        print("1. Browse Concerts")
        print("2. Browse Theater")
        print("3. Search for Event")
        print("4. Get Event Details from URL")
        print("5. Exit")

        while True:
            choice = input("\nEnter choice (1-5): ").strip()

            if choice == "1":
                print("\nBrowsing Concerts...")
                events = await discovery.discover_events(bot._page, "concert")
                print(discovery.format_events_list(events))

                if events:
                    idx = input("\nEnter event number to view details (or 0 to skip): ").strip()
                    if idx.isdigit() and int(idx) > 0 and int(idx) <= len(events):
                        event = await discovery.get_event_details(bot._page, events[int(idx) - 1].url)
                        if event:
                            print(f"\n{'='*60}")
                            print(f"Title: {event.title}")
                            print(f"URL: {event.url}")
                            print(f"Date: {event.date or 'N/A'}")
                            print(f"Price: {event.price_range or 'N/A'}")
                            print(f"Status: {event.status}")
                            print(f"{'='*60}")

            elif choice == "2":
                print("\nBrowsing Theater...")
                events = await discovery.discover_events(bot._page, "theater")
                print(discovery.format_events_list(events))

            elif choice == "3":
                query = input("Enter search term: ").strip()
                if query:
                    print(f"\nSearching for: {query}")
                    events = await discovery.search_events(bot._page, query)
                    print(discovery.format_events_list(events))

            elif choice == "4":
                url = input("Enter event URL: ").strip()
                if url:
                    event = await discovery.get_event_details(bot._page, url)
                    if event:
                        print(f"\n{'='*60}")
                        print(f"Title: {event.title}")
                        print(f"URL: {event.url}")
                        print(f"Date: {event.date or 'N/A'}")
                        print(f"Price: {event.price_range or 'N/A'}")
                        print(f"Status: {event.status}")
                        print(f"{'='*60}")
                        print(f"\nAdd this to config.yaml:")
                        print(f"events:")
                        print(f"  - url: \"{event.url}\"")
                        print(f"    sale_datetime: \"{event.date or 'TBD'}\"")
                        print(f"    ticket_count: 2")
                        print(f"    preferred_zones: [\"VIP\", \"A\"]")

            elif choice == "5":
                break

    finally:
        await bot.close()


if __name__ == "__main__":
    import asyncio

    async def main():
        from src.config import Config

        config = Config()
        await interactive_event_discovery(config)

    asyncio.run(main())
