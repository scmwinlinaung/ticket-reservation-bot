"""Entry point for Thai Ticket Major Bot - Interactive Mode Only."""

import asyncio
import sys
from pathlib import Path
from datetime import datetime
from typing import Optional

# Add src to path
sys.path.insert(0, str(Path(__file__).parent.parent))

from src.config import Config, EventConfig, Credentials, BehaviorConfig
from src.bot import ThaiTicketMajorBot
from src.discovery import EventDiscovery
from src.utils import get_logger, setup_logging


class ProgressTracker:
    """Track and display progress."""

    def __init__(self, logger):
        """Initialize progress tracker.

        Args:
            logger: Logger instance
        """
        self.logger = logger
        self._last_update = None

    def update(self, message: str) -> None:
        """Update progress message.

        Args:
            message: Progress message
        """
        now = datetime.now()
        if self._last_update and (now - self._last_update).total_seconds() < 1:
            return

        self.logger.info(message)
        self._last_update = now


def print_header(text: str) -> None:
    """Print a formatted header.

    Args:
        text: Header text
    """
    print("\n" + "=" * 60)
    print(text.center(60))
    print("=" * 60 + "\n")


def print_subheader(text: str) -> None:
    """Print a formatted subheader.

    Args:
        text: Subheader text
    """
    print("\n" + "-" * 60)
    print(text)
    print("-" * 60)


async def interactive_discovery(bot: ThaiTicketMajorBot, discovery: EventDiscovery) -> Optional[EventConfig]:
    """Interactive event discovery mode.

    Args:
        bot: Bot instance
        discovery: Discovery instance

    Returns:
        EventConfig if user selects an event, None otherwise
    """
    while True:
        print_subheader("Event Discovery")
        print("1. Browse Concerts")
        print("2. Browse Theater")
        print("3. Search for Event")
        print("4. Enter Event URL directly")
        print("0. Back to main menu")

        choice = input("\nEnter choice: ").strip()

        if choice == "0":
            return None
        elif choice == "1":
            print("\nBrowsing Concerts...")
            events = await discovery.discover_events(bot._page, "concert")
            print(discovery.format_events_list(events))
        elif choice == "2":
            print("\nBrowsing Theater...")
            events = await discovery.discover_events(bot._page, "theater")
            print(discovery.format_events_list(events))
        elif choice == "3":
            query = input("Enter search term (e.g., BTS, BigBang): ").strip()
            if query:
                print(f"\nSearching for: {query}")
                events = await discovery.search_events(bot._page, query)
                print(discovery.format_events_list(events))
        elif choice == "4":
            url = input("Enter event URL: ").strip()
            if url:
                return EventConfig(url=url)
        else:
            print("Invalid choice")

        # Ask if user wants to select an event
        if 'events' in locals() and events:
            idx = input("\nEnter event number to select (or 0 to continue searching): ").strip()
            if idx.isdigit() and int(idx) > 0 and int(idx) <= len(events):
                return events[int(idx) - 1]


async def interactive_mode() -> None:
    """Run interactive configuration mode."""
    print_header("THAI TICKET MAJOR BOT")

    # Create minimal config for initialization
    config = Config(behavior=BehaviorConfig(headless=False, stealth_mode=True))
    bot = ThaiTicketMajorBot(config)
    discovery = EventDiscovery(config)

    try:
        # Initialize browser
        print("Initializing browser...")
        await bot.initialize()
        print("✓ Browser initialized\n")

        # Login
        print_subheader("Login")
        username = input("Username/Email: ").strip()
        password = input("Password: ").strip()
        phone = input("Phone (optional, format 08xxxxxxxxx): ").strip() or None

        credentials = Credentials(
            username=username,
            password=password,
            phone=phone,
        )

        config.credentials = credentials

        print("\nLogging in...")
        if not await bot.login():
            print("✗ Login failed!")
            return
        print("✓ Logged in successfully")

        # Find event
        event_config = None

        while not event_config:
            print_subheader("Find Event")
            print("1. Browse/Search Events")
            print("2. Enter Event URL directly")

            choice = input("\nEnter choice (1 or 2): ").strip()

            if choice == "1":
                event_config = await interactive_discovery(bot, discovery)
            elif choice == "2":
                url = input("\nEnter event URL: ").strip()
                if url:
                    event_config = EventConfig(url=url)

            if not event_config:
                again = input("\nTry again? (y/n): ").strip().lower()
                if again != 'y':
                    print("\nExiting...")
                    return

        # Get event details
        print("\nGetting event details...")
        event = await discovery.get_event_details(bot._page, event_config.url)
        if event:
            print(f"\n  Title: {event.title}")
            print(f"  Date: {event.date or 'N/A'}")
            print(f"  Price: {event.price_range or 'N/A'}")
            print(f"  Status: {event.status}")

            confirm = input("\nIs this the correct event? (y/n): ").strip().lower()
            if confirm != 'y':
                print("\nPlease try again...")
                return

        # Get ticket preferences
        print_subheader("Ticket Preferences")

        ticket_count = 2
        tc_input = input("Number of tickets (default 2): ").strip()
        if tc_input.isdigit():
            ticket_count = int(tc_input)
        event_config.ticket_count = ticket_count

        zones_input = input("Preferred zones (space-separated, e.g., VIP A B): ").strip()
        if zones_input:
            event_config.preferred_zones = zones_input.split()
        else:
            event_config.preferred_zones = ["VIP", "A", "B"]

        max_price_input = input("Maximum price per ticket (press Enter to skip): ").strip()
        if max_price_input.isdigit():
            event_config.max_price = int(max_price_input)

        # Summary
        print_subheader("Configuration Summary")
        print(f"  Event: {event.title if event else event_config.url}")
        print(f"  Tickets: {ticket_count}")
        print(f"  Preferred zones: {', '.join(event_config.preferred_zones)}")
        if event_config.max_price:
            print(f"  Max price: {event_config.max_price} THB")

        confirm = input("\nProceed with purchase? (y/n): ").strip().lower()
        if confirm != 'y':
            print("\nCancelled.")
            return

        # Purchase tickets
        print_subheader("Purchasing Tickets")
        logger = get_logger()
        progress = ProgressTracker(logger)

        booking = await bot.purchase_tickets(
            event_config,
            auto_confirm_payment=False,
            on_progress=progress.update,
        )

        # Handle result
        if booking:
            print_header("PURCHASE COMPLETE!")
            if booking.booking_number:
                print(f"Booking Number: {booking.booking_number}")
            print(f"Status: {booking.status}")
            print(f"Timestamp: {booking.timestamp}")
            print("=" * 60)
        else:
            print("\n✗ Purchase failed")

    except KeyboardInterrupt:
        print("\n\nInterrupted by user")
    except Exception as e:
        print(f"\n✗ Error: {e}")
        import traceback
        traceback.print_exc()
    finally:
        await bot.close()


async def main():
    """Main entry point."""
    await interactive_mode()


if __name__ == "__main__":
    asyncio.run(main())
