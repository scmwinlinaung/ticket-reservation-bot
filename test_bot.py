"""Test script for Thai Ticket Major Bot."""

import sys
import asyncio
sys.path.insert(0, 'src')

from src.config import Config, Credentials, BehaviorConfig
from src.bot import ThaiTicketMajorBot
from src.utils import get_logger


async def test_browser_launch():
    """Test browser initialization and navigation."""
    logger = get_logger()
    logger.info("Testing browser launch...")

    # Create minimal config
    config = Config(
        credentials=Credentials(username='test', password='test'),
        behavior=BehaviorConfig(headless=False, stealth_mode=True)
    )

    bot = ThaiTicketMajorBot(config)

    try:
        # Initialize browser
        await bot.initialize()
        logger.info("Browser initialized successfully")

        # Navigate to main site
        await bot._page.goto("https://www.thaiticketmajor.com", wait_until="domcontentloaded", timeout=60000)
        logger.info("Navigated to Thai Ticket Major")

        # Get page title
        title = await bot._page.title()
        logger.info(f"Page title: {title}")

        # Get page URL
        url = bot._page.url
        logger.info(f"Current URL: {url}")

        # Check for Thai Ticket Major elements
        content = await bot._page.content()
        if "thaiticketmajor" in content.lower() or "ticket" in content.lower():
            logger.info("Successfully detected Thai Ticket Major content")
        else:
            logger.warning("Could not detect expected content")

        # Wait a bit to see the page
        logger.info("Waiting 10 seconds for you to see the browser...")
        await asyncio.sleep(10)

        logger.info("Test completed successfully!")
        return True

    except Exception as e:
        logger.error(f"Test failed: {e}", exc_info=True)
        return False
    finally:
        await bot.close()


if __name__ == "__main__":
    print("Starting bot browser test...")
    print("A browser window should open.")
    print("Press Ctrl+C to stop the test.\n")

    try:
        result = asyncio.run(test_browser_launch())
        if result:
            print("\n✓ Test PASSED")
        else:
            print("\n✗ Test FAILED")
            sys.exit(1)
    except KeyboardInterrupt:
        print("\nTest interrupted by user")
    except Exception as e:
        print(f"\n✗ Test ERROR: {e}")
        sys.exit(1)
