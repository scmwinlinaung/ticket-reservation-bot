"""Quick demo of event discovery functionality."""

import sys
import asyncio
sys.path.insert(0, 'src')

from src.config import Config, BehaviorConfig
from src.bot import ThaiTicketMajorBot
from src.discovery import EventDiscovery
from src.utils import get_logger


async def demo():
    """Demonstrate event discovery."""
    logger = get_logger()

    print("\n" + "=" * 70)
    print("THAI TICKET MAJOR - EVENT DISCOVERY DEMO")
    print("=" * 70)

    config = Config(behavior=BehaviorConfig(headless=False, stealth_mode=True))
    bot = ThaiTicketMajorBot(config)
    discovery = EventDiscovery(config)

    try:
        await bot.initialize()

        print("\n[1] Browsing Concerts...")
        events = await discovery.discover_events(bot._page, "concert", max_events=15)

        if events:
            print(f"\nFound {len(events)} events:")
            print("\n" + discovery.format_events_list(events))

            # Get details for first event
            if events and len(events) > 1:
                print(f"\n[2] Getting details for second event...")
                details = await discovery.get_event_details(bot._page, events[1].url)
                if details:
                    print(f"\n{'='*70}")
                    print(f"Title: {details.title}")
                    print(f"URL: {details.url}")
                    print(f"Date: {details.date or 'N/A'}")
                    print(f"Price Range: {details.price_range or 'N/A'}")
                    print(f"Status: {details.status}")
                    print(f"{'='*70}")

        print("\n" + "=" * 70)
        print("TIPS FOR FINDING YOUR CONCERT:")
        print("=" * 70)
        print("\n1. Use --discover-events flag to browse interactively:")
        print("   python3 src/main.py --discover-events")
        print("\n2. Or use the run script:")
        print("   ./run.sh --discover-events")
        print("\n3. From the discovery menu, you can:")
        print("   - Browse Concerts (option 1)")
        print("   - Browse Theater (option 2)")
        print("   - Search for specific artists (option 3)")
        print("   - Enter an event URL to get details (option 4)")
        print("\n4. When you find your event, copy the URL and add to config.yaml:")
        print("   events:")
        print("     - url: \"https://www.thaiticketmajor.com/concert/your-event\"")
        print("       sale_datetime: \"2025-06-15T10:00:00\"")
        print("       ticket_count: 2")
        print("       preferred_zones: [\"VIP\", \"A\"]")
        print("       max_price: 5000")
        print("\n" + "=" * 70)

    except Exception as e:
        logger.error(f"Error: {e}", exc_info=True)
    finally:
        await bot.close()


if __name__ == "__main__":
    asyncio.run(demo())
