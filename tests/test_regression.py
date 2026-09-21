"""Regression tests for bugs found in the original codebase audit."""

import asyncio

import src.bot as bot_module
from src.checkout import CheckoutHandler, CheckoutError, CheckoutTimeoutError


def test_bot_imports_checkout_timeout_error():
    """bot.py catches CheckoutTimeoutError - it must actually be in its namespace.

    (Original bug: NameError crashed the whole purchase flow whenever checkout
    timed out, exactly when graceful handling mattered.)
    """
    assert hasattr(bot_module, "CheckoutTimeoutError"), (
        "src/bot.py must import CheckoutTimeoutError from src.checkout"
    )


async def test_manual_checkout_wait_enforces_timeout(monkeypatch):
    """_wait_for_manual_completion must time out instead of hanging forever.

    (Original bug: the timeout parameter was ignored; an abandoned checkout
    hung the bot and browser indefinitely.)
    """
    import threading

    release = threading.Event()

    def slow_input():
        # Blocks like a real stdin read; released from finally below so the
        # executor thread never outlives the test
        release.wait(30)
        return ""

    monkeypatch.setattr("src.checkout._blocking_input", slow_input)

    from src.config import Config

    handler = CheckoutHandler(Config())

    started = asyncio.get_event_loop().time()
    try:
        await handler._wait_for_manual_completion(page=None, timeout=200)
        raise AssertionError("expected CheckoutTimeoutError")
    except CheckoutTimeoutError:
        pass
    finally:
        release.set()  # let the executor thread exit promptly
    elapsed = asyncio.get_event_loop().time() - started
    assert elapsed < 5, f"should time out in ~0.2s, took {elapsed:.1f}s"


async def test_manual_checkout_returns_promptly_on_enter(monkeypatch):
    """Pressing Enter still works: input arrives before timeout."""
    monkeypatch.setattr("src.checkout._blocking_input", lambda: "done")

    from src.config import Config

    handler = CheckoutHandler(Config())
    await handler._wait_for_manual_completion(page=None, timeout=5000)  # must not raise


def test_booking_details_type_annotation():
    """BookingDetails.tickets was annotated Dict[str, any] (builtin function)."""
    from src.checkout import BookingDetails

    import typing
    hints = typing.get_type_hints(BookingDetails)
    assert hints["tickets"] is not None
    origin = typing.get_origin(hints["tickets"])
    assert origin is dict
