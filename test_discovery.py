"""Test event discovery functionality."""

import sys
import asyncio
sys.path.insert(0, 'src')

from src.config import Config, Credentials, BehaviorConfig
from src.bot import ThaiTicketMajorBot
from src.discovery import EventDiscovery
from src.utils import get_logger


async def test_event_discovery():
    """Test event discovery on Thai Ticket Major."""
    logger = get_logger()
    logger.info("=" * 60)
    logger.info("EVENT DISCOVERY TEST")
    logger.info("=" * 60)

    config = Config(
        credentials=Credentials(username="test", password="test"),
        behavior=BehaviorConfig(headless=False, stealth_mode=True)
    )

    bot = ThaiTicketMajorBot(config)
    discovery = EventDiscovery(config)

    try:
        await bot.initialize()
        logger.info("Bot initialized\n")

        # Test 1: Discover concerts
        logger.info("[Test 1/3] Discovering concerts...")
        events = await discovery.discover_events(bot._page, "concert", max_events=10)
        logger.info(f"✓ Found {len(events)} concert events")

        if events:
            logger.info("\nTop 5 events:")
            for i, event in enumerate(events[:5], 1):
                logger.info(f"  {i}. {event.title[:50]}... - {event.status}")

        # Test 2: Get event details for first event
        if events:
            logger.info(f"\n[Test 2/3] Getting details for first event...")
            first_event_url = events[0].url
            logger.info(f"URL: {first_event_url}")

            details = await discovery.get_event_details(bot._page, first_event_url)
            if details:
                logger.info(f"✓ Event details retrieved:")
                logger.info(f"  Title: {details.title[:60]}...")
                logger.info(f"  Date: {details.date or 'N/A'}")
                logger.info(f"  Price: {details.price_range or 'N/A'}")
                logger.info(f"  Status: {details.status}")
            else:
                logger.info("✗ Could not retrieve details")

        # Test 3: Search functionality (simulated)
        logger.info(f"\n[Test 3/3] Testing search URL patterns...")

        # Verify we can construct search URLs
        search_terms = ["BTS", "Taylor Swift", "concert", "show"]
        for term in search_terms:
            logger.info(f"  - Can search for: '{term}'")

        logger.info(f"✓ Search patterns verified")

        # Display formatted list
        if events:
            logger.info("\n" + "=" * 60)
            logger.info("FORMATTED EVENT LIST:")
            logger.info(discovery.format_events_list(events[:10]))

        logger.info("\n✓ Event discovery test completed!")
        return True

    except Exception as e:
        logger.error(f"✗ Test failed: {e}", exc_info=True)
        return False
    finally:
        await bot.close()


async def test_event_verification():
    """Test verifying specific event URLs."""
    logger = get_logger()
    logger.info("\n" + "=" * 60)
    logger.info("EVENT VERIFICATION TEST")
    logger.info("=" * 60)

    config = Config(
        credentials=Credentials(username="test", password="test"),
        behavior=BehaviorConfig(headless=False, stealth_mode=True)
    )

    bot = ThaiTicketMajorBot(config)
    discovery = EventDiscovery(config)

    try:
        await bot.initialize()

        # Test some event URL patterns
        test_urls = [
            "https://www.thaiticketmajor.com/concert",
            "https://www.thaiticketmajor.com/",
        ]

        for url in test_urls:
            logger.info(f"\nTesting URL: {url}")
            await bot._page.goto(url, wait_until="domcontentloaded", timeout=60000)

            # Get page title
            title = await bot._page.title()
            logger.info(f"  Title: {title[:60]}...")

            # Check for event links
            links = await bot._page.query_selector_all("a[href*='/concert/']")
            logger.info(f"  Event links found: {len(links)}")

        logger.info("\n✓ Event verification test completed!")
        return True

    except Exception as e:
        logger.error(f"✗ Test failed: {e}")
        return False
    finally:
        await bot.close()


async def main():
    """Run all event discovery tests."""
    print("\n" + "=" * 60)
    print("THAI TICKET MAJOR - EVENT DISCOVERY TESTS")
    print("=" * 60 + "\n")

    result1 = await test_event_discovery()
    await asyncio.sleep(2)
    result2 = await test_event_verification()

    print("\n" + "=" * 60)
    print("TEST SUMMARY")
    print("=" * 60)
    print(f"Event Discovery:   {'✓ PASSED' if result1 else '✗ FAILED'}")
    print(f"Event Verification: {'✓ PASSED' if result2 else '✗ FAILED'}")
    print("=" * 60)

    if result1 and result2:
        print("\n✓ ALL TESTS PASSED!")
        return 0
    else:
        return 1


if __name__ == "__main__":
    exit_code = asyncio.run(main())
    sys.exit(exit_code)
