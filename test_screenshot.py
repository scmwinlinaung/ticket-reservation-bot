"""Test screenshot functionality."""

import sys
import asyncio
sys.path.insert(0, 'src')

from src.config import Config, Credentials, BehaviorConfig
from src.bot import ThaiTicketMajorBot
from src.utils import get_logger, take_screenshot


async def test_screenshot():
    """Test screenshot function."""
    logger = get_logger()
    logger.info("Testing screenshot functionality...")

    config = Config(
        credentials=Credentials(username='test', password='test'),
        behavior=BehaviorConfig(headless=False, stealth_mode=True)
    )

    bot = ThaiTicketMajorBot(config)

    try:
        await bot.initialize()
        logger.info("Browser initialized")

        await bot._page.goto("https://example.com", wait_until="domcontentloaded")
        logger.info("Navigated to example.com")

        # Test screenshot
        result = await take_screenshot(bot._page, "test_screenshot", "data")
        if result:
            logger.info(f"Screenshot saved: {result}")
        else:
            logger.warning("Screenshot failed")

        await asyncio.sleep(3)
        logger.info("Test completed!")
        return True

    except Exception as e:
        logger.error(f"Test failed: {e}", exc_info=True)
        return False
    finally:
        await bot.close()


if __name__ == "__main__":
    result = asyncio.run(test_screenshot())
    print(f"\n{'✓ Test PASSED' if result else '✗ Test FAILED'}")
    sys.exit(0 if result else 1)
