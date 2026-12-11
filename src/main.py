"""Entry point for Thai Ticket Major Bot.

No arguments  -> interactive mode (guided prompts).
--url URL     -> auto mode: credentials from .env, bot waits for the sale,
                 auto-clicks Buy / Join Queue / queue buttons, stops before
                 payment. This is what ./auto.sh drives.
"""

import argparse
import asyncio
import sys
from pathlib import Path
from datetime import datetime
from typing import Optional
from urllib.parse import urlparse

# Add src to path
sys.path.insert(0, str(Path(__file__).parent.parent))

from pydantic import ValidationError

from src.config import (
    Config,
    ConfigManager,
    EventConfig,
    Credentials,
    BehaviorConfig,
)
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


def parse_args(argv: Optional[list] = None) -> argparse.Namespace:
    """Parse CLI args. Any of these (except --dry-run alone) selects auto mode."""
    parser = argparse.ArgumentParser(
        description=(
            "Thai Ticket Major bot. Run with no arguments for interactive mode, "
            "or pass --url for one-command automation (auto buy/queue click)."
        )
    )
    parser.add_argument("--url", help="Event URL to purchase (enables auto mode)")
    parser.add_argument(
        "--tickets", type=int, default=2, help="Number of tickets (default 2)"
    )
    parser.add_argument(
        "--sale",
        help="Sale start time, ISO with timezone (e.g. 2026-12-20T10:00:00+07:00); "
        "omit to monitor continuously from now",
    )
    parser.add_argument(
        "--zones", help="Preferred zones, space-separated (e.g. 'VIP A B')"
    )
    parser.add_argument(
        "--max-price", type=int, help="Maximum price per ticket in THB"
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Print the resolved configuration and exit (no browser, no login)",
    )
    args = parser.parse_args(argv)
    if args.dry_run and not args.url:
        parser.error("--dry-run requires --url")
    return args


def build_event_config(args: argparse.Namespace) -> EventConfig:
    """Map parsed CLI args to an EventConfig (shared by auto mode and tests)."""
    return EventConfig(
        url=args.url,
        sale_datetime=args.sale,
        ticket_count=args.tickets,
        preferred_zones=args.zones.split() if args.zones else [],
        max_price=args.max_price,
    )


async def auto_mode(args: argparse.Namespace) -> None:
    """Non-interactive purchase flow.

    Credentials come from .env (loaded by ConfigManager); the bot opens a
    headed browser, waits for the sale, clicks Buy / Join Queue and keeps the
    queue moving, then stops at the payment page — payment stays manual.
    """
    config = ConfigManager().config
    config.behavior = BehaviorConfig(headless=False, stealth_mode=True)

    try:
        event_config = build_event_config(args)
    except ValidationError:
        print("✗ Invalid options — tickets must be between 1 and 10")
        sys.exit(1)

    print_header("THAI TICKET MAJOR BOT — AUTO MODE")
    print(f"  Event: {event_config.url}")
    print(f"  Tickets: {event_config.ticket_count}")
    if event_config.preferred_zones:
        print(f"  Preferred zones: {', '.join(event_config.preferred_zones)}")
    if event_config.max_price:
        print(f"  Max price: {event_config.max_price} THB")
    if event_config.sale_datetime:
        print(f"  Sale opens: {event_config.sale_datetime} (bot clicks the moment the button appears)")
    else:
        print("  Sale opens: monitoring continuously (no sale time given)")
    print("  Payment: manual — the bot stops at the payment page")

    if args.dry_run:
        found = config.credentials is not None
        print(f"  Credentials: {'found in .env' if found else 'MISSING (set TTM_USERNAME/TTM_PASSWORD in .env)'}")
        print("\nDry run OK - no browser opened.")
        return

    if not config.credentials:
        print("✗ No credentials in .env — set TTM_USERNAME and TTM_PASSWORD")
        sys.exit(1)

    bot = ThaiTicketMajorBot(config)
    try:
        print("\nInitializing browser...")
        await bot.initialize()
        print("✓ Browser initialized")

        # TTM login only makes sense for thaiticketmajor.com events; on other
        # providers (AllTicket etc.) skip it — the user logs into that site's
        # own account by hand in the window before the sale if needed
        event_host = urlparse(event_config.url).netloc.lower()
        is_ttm = "thaiticketmajor.com" in event_host

        if is_ttm:
            print("Logging in...")
            if not await bot.login():
                print("✗ Automatic login failed (screenshot: data/screenshots/auth_fail*.png)")
                print("\n  Falling back to MANUAL LOGIN:")
                print("  log in yourself in the opened browser window — the bot will")
                print("  detect it and continue (waiting up to 5 minutes).")
                print("  NOTE: if that window shows 'Forbidden' / 'Access Denied', TTM's")
                print("  edge is blocking the login path for this network — no bot fix")
                print("  can bypass that; try a VPN (Thai IP) or the TTM mobile app.\n")
                if not await bot.manual_login_wait(timeout_s=300):
                    print("✗ Still not logged in — aborting")
                    sys.exit(1)
            print("✓ Logged in successfully\n")
        else:
            print(f"Event is on {event_host} — skipping TTM login (not needed here)")
            print("If this site needs an account to buy, log in by hand in the")
            print("opened browser window BEFORE the sale opens.\n")
            bot.mark_logged_in()

        logger = get_logger()
        progress = ProgressTracker(logger)

        booking = await bot.purchase_tickets(
            event_config,
            auto_confirm_payment=False,
            on_progress=progress.update,
        )

        if booking:
            print_header("PURCHASE COMPLETE!")
            if booking.booking_number:
                print(f"Booking Number: {booking.booking_number}")
            print(f"Status: {booking.status}")
            print(f"Timestamp: {booking.timestamp}")
            print("=" * 60)
        else:
            print("\n✗ Purchase failed — check logs and data/screenshots/")

    except KeyboardInterrupt:
        print("\n\nInterrupted by user")
    finally:
        await bot.close()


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

        sale_input = input(
            "Sale start time (ISO with timezone, e.g. 2026-09-26T10:00:00+07:00 "
            "= 12:00 JST; press Enter to start monitoring immediately): "
        ).strip()
        if sale_input:
            event_config.sale_datetime = sale_input

        # Summary
        print_subheader("Configuration Summary")
        print(f"  Event: {event.title if event else event_config.url}")
        print(f"  Tickets: {ticket_count}")
        print(f"  Preferred zones: {', '.join(event_config.preferred_zones)}")
        if event_config.max_price:
            print(f"  Max price: {event_config.max_price} THB")
        if event_config.sale_datetime:
            print(f"  Sale opens: {event_config.sale_datetime} (bot clicks the moment the button appears)")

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
    args = parse_args()
    if args.url:
        await auto_mode(args)
    else:
        await interactive_mode()


if __name__ == "__main__":
    asyncio.run(main())
