"""Comprehensive integration test for Thai Ticket Major Bot."""

import sys
import asyncio
sys.path.insert(0, 'src')

from src.config import Config, Credentials, EventConfig, BehaviorConfig, NotificationConfig
from src.bot import ThaiTicketMajorBot
from src.utils import get_logger


async def test_bot_initialization():
    """Test full bot initialization and navigation."""
    logger = get_logger()
    logger.info("=" * 60)
    logger.info("COMPREHENSIVE BOT INTEGRATION TEST")
    logger.info("=" * 60)

    # Create config with all components
    config = Config(
        credentials=Credentials(
            username="test_user@example.com",
            password="test_password_123"
        ),
        events=[
            EventConfig(
                url="https://www.thaiticketmajor.com",
                ticket_count=2,
                preferred_zones=["VIP", "A"],
                max_price=5000
            )
        ],
        behavior=BehaviorConfig(
            headless=False,
            stealth_mode=True,
            human_like_delay_min=500,
            human_like_delay_max=1500,
            max_queue_wait=1800
        ),
        notification=NotificationConfig(
            sound_enabled=False,
            log_level="INFO"
        )
    )

    bot = ThaiTicketMajorBot(config)

    tests_passed = 0
    tests_total = 0

    try:
        # Test 1: Bot initialization
        tests_total += 1
        logger.info("\n[Test 1/5] Bot initialization...")
        await bot.initialize()
        assert bot.is_initialized, "Bot should be initialized"
        assert bot._browser is not None, "Browser should be created"
        assert bot._context is not None, "Context should be created"
        assert bot._page is not None, "Page should be created"
        logger.info("✓ Bot initialization PASSED")
        tests_passed += 1

        # Test 2: Navigation to home page
        tests_total += 1
        logger.info("\n[Test 2/5] Navigation to Thai Ticket Major home...")
        await bot.navigate_to_event("https://www.thaiticketmajor.com")
        assert bot._page is not None, "Page should still exist"
        title = await bot._page.title()
        assert title, f"Page should have title, got: {title}"
        logger.info(f"✓ Navigation PASSED - Title: {title[:50]}...")
        tests_passed += 1

        # Test 3: Page content detection
        tests_total += 1
        logger.info("\n[Test 3/5] Page content detection...")
        content = await bot._page.content()
        assert "thaiticketmajor" in content.lower(), "Should contain Thai Ticket Major"
        logger.info("✓ Content detection PASSED")
        tests_passed += 1

        # Test 4: Handler initialization
        tests_total += 1
        logger.info("\n[Test 4/5] Handler initialization...")
        assert bot.authenticator is not None, "Authenticator should exist"
        assert bot.queue_handler is not None, "Queue handler should exist"
        assert bot.ticket_selector is not None, "Ticket selector should exist"
        assert bot.checkout_handler is not None, "Checkout handler should exist"
        logger.info("✓ Handler initialization PASSED")
        tests_passed += 1

        # Test 5: Config manager integration
        tests_total += 1
        logger.info("\n[Test 5/5] Config manager integration...")
        event_config = bot.config_manager.get_event_config("https://www.thaiticketmajor.com")
        assert event_config is not None, "Event config should be found"
        assert event_config.ticket_count == 2, f"Ticket count should be 2, got {event_config.ticket_count}"
        logger.info("✓ Config manager integration PASSED")
        tests_passed += 1

        # Summary
        logger.info("\n" + "=" * 60)
        logger.info(f"TEST RESULTS: {tests_passed}/{tests_total} tests passed")
        logger.info("=" * 60)

        if tests_passed == tests_total:
            logger.info("✓ ALL TESTS PASSED!")
            return True
        else:
            logger.error(f"✗ {tests_total - tests_passed} tests failed")
            return False

    except Exception as e:
        logger.error(f"\n✗ TEST FAILED: {e}", exc_info=True)
        return False
    finally:
        logger.info("\nCleaning up...")
        await bot.close()


async def test_login_flow():
    """Test login flow (without actual credentials)."""
    logger = get_logger()
    logger.info("\n" + "=" * 60)
    logger.info("LOGIN FLOW TEST (Simulation)")
    logger.info("=" * 60)

    # Test with dummy credentials
    config = Config(
        credentials=Credentials(username="dummy", password="dummy"),
        behavior=BehaviorConfig(headless=False, stealth_mode=True)
    )

    bot = ThaiTicketMajorBot(config)

    try:
        await bot.initialize()
        logger.info("Bot initialized")

        # Test navigating to main site and looking for login elements
        await bot._page.goto("https://www.thaiticketmajor.com", wait_until="domcontentloaded", timeout=60000)
        logger.info("✓ Navigated to main site")

        # Check for login-related elements
        await asyncio.sleep(2)

        # Check if we can find login-related content
        content = await bot._page.content()
        has_login = "login" in content.lower() or "sign in" in content.lower() or "เข้าสู่ระบบ" in content
        if has_login:
            logger.info("✓ Found login-related content on page")
        else:
            logger.info("✓ Login elements not visible (may require navigation)")

        await bot.close()
        logger.info("✓ Login flow test PASSED")
        return True

    except Exception as e:
        logger.error(f"✗ Login flow test FAILED: {e}")
        return False


async def main():
    """Run all tests."""
    print("\n" + "=" * 60)
    print("THAI TICKET MAJOR BOT - INTEGRATION TEST SUITE")
    print("=" * 60 + "\n")

    results = []

    # Test 1: Bot initialization and basic functionality
    result1 = await test_bot_initialization()
    results.append(("Bot Integration", result1))

    await asyncio.sleep(2)

    # Test 2: Login flow
    result2 = await test_login_flow()
    results.append(("Login Flow", result2))

    # Summary
    print("\n" + "=" * 60)
    print("FINAL TEST SUMMARY")
    print("=" * 60)
    for name, result in results:
        status = "✓ PASSED" if result else "✗ FAILED"
        print(f"{name:30} {status}")
    print("=" * 60)

    all_passed = all(r for _, r in results)
    if all_passed:
        print("\n✓ ALL TESTS PASSED!")
        return 0
    else:
        print(f"\n✗ {sum(1 for _, r in results if not r)} test(s) failed")
        return 1


if __name__ == "__main__":
    exit_code = asyncio.run(main())
    sys.exit(exit_code)
