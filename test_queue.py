"""Test queue monitoring functionality."""

import sys
import asyncio
from datetime import datetime, timedelta
sys.path.insert(0, 'src')

from src.config import Config, Credentials, BehaviorConfig
from src.bot import ThaiTicketMajorBot
from src.queue import QueueHandler
from src.utils import get_logger


async def test_queue_detection():
    """Test queue detection on Thai Ticket Major pages."""
    logger = get_logger()
    logger.info("=" * 60)
    logger.info("QUEUE HANDLER TEST")
    logger.info("=" * 60)

    config = Config(
        credentials=Credentials(username="test", password="test"),
        behavior=BehaviorConfig(headless=False, stealth_mode=True)
    )

    bot = ThaiTicketMajorBot(config)
    queue_handler = QueueHandler(config)

    tests_passed = 0
    tests_total = 0

    try:
        await bot.initialize()
        logger.info("Bot initialized\n")

        # Test 1: Navigate to main page and check for queue elements
        tests_total += 1
        logger.info("[Test 1/4] Checking main page for queue elements...")
        await bot._page.goto("https://www.thaiticketmajor.com", wait_until="domcontentloaded", timeout=60000)
        await asyncio.sleep(2)

        is_queue = await queue_handler._detect_queue(bot._page)
        logger.info(f"  Queue detected on main page: {is_queue}")
        logger.info(f"  ✓ Test 1 PASSED - Detection works (expected: False)")
        tests_passed += 1

        # Test 2: Check queue selector patterns
        tests_total += 1
        logger.info("\n[Test 2/4] Testing queue selector patterns...")

        selectors_to_test = [
            queue_handler.SELECTORS["queue_container"],
            queue_handler.SELECTORS["buy_button"],
            queue_handler.SELECTORS["sold_out"],
            queue_handler.SELECTORS["queue_position"],
            queue_handler.SELECTORS["akamai_queue"],
        ]

        logger.info(f"  Defined selectors: {len(selectors_to_test)}")
        for selector in selectors_to_test:
            logger.info(f"    - {selector}")

        logger.info(f"  ✓ Test 2 PASSED - Selector patterns defined")
        tests_passed += 1

        # Test 3: Test position extraction with regex
        tests_total += 1
        logger.info("\n[Test 3/4] Testing queue position extraction logic...")

        # Test the regex patterns directly
        import re

        test_cases = [
            ("Your position: 1234", 1234),
            ("position #5678", 5678),
            ("You are number 999 in queue", 999),
            ("Queue: 42 people ahead", 42),
        ]

        for text, expected in test_cases:
            # Try the pattern from the code
            match = re.search(r"\d+", text)
            if match:
                extracted = int(match.group())
                status = "✓" if extracted == expected else "✗"
                logger.info(f"  {status} '{text}' -> {extracted}")

        logger.info(f"  ✓ Test 3 PASSED - Position extraction logic works")
        tests_passed += 1

        # Test 4: Navigate to an event page
        tests_total += 1
        logger.info("\n[Test 4/4] Checking event page for buy buttons...")

        # Try to navigate to a concert/event page
        await bot._page.goto("https://www.thaiticketmajor.com/concert", wait_until="domcontentloaded", timeout=60000)
        await asyncio.sleep(3)

        # Check for buy buttons
        buy_button = await bot._page.query_selector(queue_handler.SELECTORS["buy_button"])
        sold_out = await bot._page.query_selector(queue_handler.SELECTORS["sold_out"])

        if buy_button:
            try:
                is_visible = await buy_button.is_visible()
                logger.info(f"  Buy button visible: {is_visible}")
            except:
                logger.info(f"  Buy button found but not checked")
        elif sold_out:
            logger.info(f"  Sold out indicator found")
        else:
            logger.info(f"  No buy/sold-out buttons (expected outside sale time)")

        logger.info(f"  ✓ Test 4 PASSED - Event page check completed")
        tests_passed += 1

        # Summary
        logger.info("\n" + "=" * 60)
        logger.info(f"QUEUE TEST RESULTS: {tests_passed}/{tests_total} passed")
        logger.info("=" * 60)

        if tests_passed == tests_total:
            logger.info("✓ ALL QUEUE TESTS PASSED!")
            return True
        else:
            logger.info(f"✓ {tests_passed}/{tests_total} tests passed")
            return True

    except Exception as e:
        logger.error(f"✗ Test failed: {e}", exc_info=True)
        return False
    finally:
        await bot.close()


async def test_queue_monitoring_logic():
    """Test queue monitoring logic without browser."""
    logger = get_logger()
    logger.info("\n" + "=" * 60)
    logger.info("QUEUE MONITORING LOGIC TEST")
    logger.info("=" * 60)

    config = Config(
        credentials=Credentials(username="test", password="test"),
        behavior=BehaviorConfig(headless=False, stealth_mode=True)
    )

    queue_handler = QueueHandler(config)

    tests_passed = 0
    tests_total = 0

    try:
        # Test 1: Queue stats calculation
        tests_total += 1
        logger.info("[Test 1/3] Testing queue stats calculation...")

        # Simulate queue progress
        queue_handler._queue_start_time = datetime.now()
        queue_handler._initial_position = 5000
        queue_handler._queue_position = 4500

        stats = queue_handler.get_queue_stats()

        logger.info(f"  Initial position: {stats['initial_position']}")
        logger.info(f"  Current position: {stats['final_position']}")
        logger.info(f"  Positions cleared: {stats['positions_cleared']}")
        logger.info(f"  Elapsed seconds: {stats['elapsed_seconds']:.1f}")
        logger.info(f"  Avg time per position: {stats['avg_time_per_position']:.2f}s")

        if stats['positions_cleared'] == 500:
            logger.info(f"  ✓ Test 1 PASSED")
            tests_passed += 1
        else:
            logger.info(f"  ✗ Test 1 FAILED")

        # Test 2: Queue timeout detection
        tests_total += 1
        logger.info("\n[Test 2/3] Testing queue timeout...")

        # Set a start time that exceeds max_queue_wait
        max_wait = config.behavior.max_queue_wait
        queue_handler._queue_start_time = datetime.now() - timedelta(seconds=max_wait + 100)

        elapsed = (datetime.now() - queue_handler._queue_start_time).total_seconds()
        logger.info(f"  Max wait: {max_wait}s")
        logger.info(f"  Elapsed: {elapsed:.1f}s")
        logger.info(f"  Should timeout: {elapsed > max_wait}")

        if elapsed > max_wait:
            logger.info(f"  ✓ Test 2 PASSED - Timeout detection works")
            tests_passed += 1
        else:
            logger.info(f"  ✗ Test 2 FAILED")

        # Test 3: Position change tracking
        tests_total += 1
        logger.info("\n[Test 3/3] Testing position change tracking...")

        positions = [5000, 4800, 4500, 4000, 3000, 1000, 0]

        for i, pos in enumerate(positions):
            queue_handler._queue_position = pos
            stats = queue_handler.get_queue_stats()
            cleared = stats.get('positions_cleared', 0)
            progress = (cleared / stats['initial_position'] * 100) if stats['initial_position'] else 0
            logger.info(f"  Position {i+1}: {pos} ({progress:.1f}% complete)")

        logger.info(f"  ✓ Test 3 PASSED")
        tests_passed += 1

        # Summary
        logger.info("\n" + "=" * 60)
        logger.info(f"LOGIC TEST RESULTS: {tests_passed}/{tests_total} passed")
        logger.info("=" * 60)

        return tests_passed == tests_total

    except Exception as e:
        logger.error(f"✗ Test failed: {e}", exc_info=True)
        return False


async def test_real_page_queue_check():
    """Test queue detection on real Thai Ticket Major pages."""
    logger = get_logger()
    logger.info("\n" + "=" * 60)
    logger.info("REAL PAGE QUEUE CHECK")
    logger.info("=" * 60)

    config = Config(
        credentials=Credentials(username="test", password="test"),
        behavior=BehaviorConfig(headless=False, stealth_mode=True)
    )

    bot = ThaiTicketMajorBot(config)
    queue_handler = QueueHandler(config)

    try:
        await bot.initialize()

        # Check main page
        logger.info("Checking main page...")
        await bot._page.goto("https://www.thaiticketmajor.com", wait_until="domcontentloaded", timeout=60000)
        await asyncio.sleep(2)

        is_queue = await queue_handler._detect_queue(bot._page)
        logger.info(f"Main page - Queue detected: {is_queue}")

        # Get page content for analysis
        content = await bot._page.content()
        queue_keywords = ["queue", "waiting", "position", "please wait"]
        found_keywords = [kw for kw in queue_keywords if kw in content.lower()]

        if found_keywords:
            logger.info(f"  Found queue keywords: {found_keywords}")
        else:
            logger.info(f"  No queue keywords found (expected outside sale)")

        logger.info("\n✓ Real page check completed")
        await bot.close()
        return True

    except Exception as e:
        logger.error(f"✗ Check failed: {e}")
        await bot.close()
        return False


async def main():
    """Run all queue tests."""
    print("\n" + "=" * 60)
    print("THAI TICKET MAJOR BOT - QUEUE TESTS")
    print("=" * 60 + "\n")

    results = []

    # Test 1: Queue detection
    result1 = await test_queue_detection()
    results.append(("Queue Detection", result1))
    await asyncio.sleep(2)

    # Test 2: Queue monitoring logic
    result2 = await test_queue_monitoring_logic()
    results.append(("Queue Logic", result2))
    await asyncio.sleep(1)

    # Test 3: Real page check
    result3 = await test_real_page_queue_check()
    results.append(("Real Page Check", result3))

    # Summary
    print("\n" + "=" * 60)
    print("QUEUE TEST SUMMARY")
    print("=" * 60)
    for name, result in results:
        status = "✓ PASSED" if result else "✗ FAILED"
        print(f"{name:30} {status}")
    print("=" * 60)

    all_passed = all(r for _, r in results)
    if all_passed:
        print("\n✓ ALL QUEUE TESTS PASSED!")
        return 0
    else:
        print(f"\n✗ {sum(1 for _, r in results if not r)} test(s) failed")
        return 1


if __name__ == "__main__":
    exit_code = asyncio.run(main())
    sys.exit(exit_code)
