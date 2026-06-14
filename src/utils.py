"""Utility functions for the Thai Ticket Major Bot."""

import os
import random
import time
import logging
from pathlib import Path
from datetime import datetime
from typing import Optional, List
from playwright.async_api import Page, Browser, BrowserContext

from src.config import Config


# User agent rotation list
USER_AGENTS = [
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/17.1 Safari/605.1.15",
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64; rv:121.0) Gecko/20100101 Firefox/121.0",
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10.15; rv:121.0) Gecko/20100101 Firefox/121.0",
]

# Viewport sizes for realism
VIEWPORTS = [
    {"width": 1920, "height": 1080},
    {"width": 1440, "height": 900},
    {"width": 1366, "height": 768},
    {"width": 1536, "height": 864},
]


# Configure logging
def setup_logging(
    log_level: str = "INFO",
    log_file: Optional[str] = None,
) -> logging.Logger:
    """Set up logging configuration.

    Args:
        log_level: Logging level (DEBUG, INFO, WARNING, ERROR)
        log_file: Optional file path for logging output

    Returns:
        Configured logger instance
    """
    logger = logging.getLogger("ThaiTicketMajorBot")
    logger.setLevel(getattr(logging, log_level.upper(), logging.INFO))

    # Clear existing handlers
    logger.handlers.clear()

    # Console handler
    console_handler = logging.StreamHandler()
    console_handler.setLevel(logging.INFO)
    console_format = logging.Formatter(
        "%(asctime)s - %(levelname)s - %(message)s",
        datefmt="%H:%M:%S",
    )
    console_handler.setFormatter(console_format)
    logger.addHandler(console_handler)

    # File handler if specified
    if log_file:
        log_path = Path(log_file)
        log_path.parent.mkdir(parents=True, exist_ok=True)

        file_handler = logging.FileHandler(log_file, encoding="utf-8")
        file_handler.setLevel(getattr(logging, log_level.upper(), logging.INFO))
        file_format = logging.Formatter(
            "%(asctime)s - %(name)s - %(levelname)s - %(message)s",
            datefmt="%Y-%m-%d %H:%M:%S",
        )
        file_handler.setFormatter(file_format)
        logger.addHandler(file_handler)

    return logger


# Global logger instance
_logger: Optional[logging.Logger] = None


def get_logger() -> logging.Logger:
    """Get or create the global logger instance.

    Returns:
        Logger instance
    """
    global _logger
    if _logger is None:
        _logger = setup_logging()
    return _logger


def random_user_agent() -> str:
    """Get a random user agent string.

    Returns:
        Random user agent
    """
    return random.choice(USER_AGENTS)


def random_viewport() -> dict:
    """Get a random viewport configuration.

    Returns:
        Viewport configuration dictionary
    """
    return random.choice(VIEWPORTS)


async def human_like_delay(
    page: Page,
    min_ms: int = 500,
    max_ms: int = 2000,
    move_mouse: bool = True,
) -> None:
    """Add a human-like delay with optional mouse movement.

    Args:
        page: Playwright page instance
        min_ms: Minimum delay in milliseconds
        max_ms: Maximum delay in milliseconds
        move_mouse: Whether to simulate mouse movement
    """
    delay = random.randint(min_ms, max_ms) / 1000.0

    if move_mouse:
        try:
            viewport = page.viewport_size
            if viewport:
                # Move to random position
                x = random.randint(100, viewport["width"] - 100)
                y = random.randint(100, viewport["height"] - 100)

                await page.mouse.move(x, y, steps=random.randint(5, 15))
        except Exception:
            pass  # Mouse movement is optional

    await page.wait_for_timeout(delay * 1000)


async def human_like_click(
    page: Page,
    selector: str,
    timeout: int = 30000,
    move_before: bool = True,
) -> None:
    """Click an element with human-like behavior.

    Args:
        page: Playwright page instance
        selector: CSS selector for element
        timeout: Timeout in milliseconds
        move_before: Whether to move mouse before clicking
    """
    logger = get_logger()
    logger.debug(f"Clicking element: {selector}")

    # Wait for element to be visible
    await page.wait_for_selector(selector, timeout=timeout, state="visible")

    if move_before:
        # Get element position
        element = await page.query_selector(selector)
        if element:
            box = await element.bounding_box()
            if box:
                # Move near the element
                target_x = box["x"] + box["width"] / 2
                target_y = box["y"] + box["height"] / 2

                # Add some randomness
                offset_x = random.randint(-10, 10)
                offset_y = random.randint(-10, 10)

                await page.mouse.move(
                    target_x + offset_x,
                    target_y + offset_y,
                    steps=random.randint(3, 8),
                )

                await human_like_delay(page, min_ms=50, max_ms=200)

    await page.click(selector)
    await human_like_delay(page, min_ms=100, max_ms=500)


async def safe_click(
    page: Page,
    selector: str,
    timeout: int = 10000,
    retry_count: int = 3,
) -> bool:
    """Safely click an element with retries.

    Args:
        page: Playwright page instance
        selector: CSS selector for element
        timeout: Timeout per attempt in milliseconds
        retry_count: Number of retry attempts

    Returns:
        True if click succeeded, False otherwise
    """
    logger = get_logger()

    for attempt in range(retry_count):
        try:
            await human_like_click(page, selector, timeout=timeout)
            return True

        except Exception as e:
            logger.debug(f"Click attempt {attempt + 1} failed: {e}")
            if attempt < retry_count - 1:
                await page.wait_for_timeout(500)

    return False


async def safe_fill(
    page: Page,
    selector: str,
    value: str,
    timeout: int = 10000,
    human_like: bool = True,
) -> bool:
    """Safely fill an input field with human-like typing.

    Args:
        page: Playwright page instance
        selector: CSS selector for input element
        value: Value to fill
        timeout: Timeout in milliseconds
        human_like: Whether to type character by character

    Returns:
        True if fill succeeded, False otherwise
    """
    logger = get_logger()

    try:
        await page.wait_for_selector(selector, timeout=timeout, state="visible")

        if human_like:
            # Click input first to focus
            await page.click(selector)

            # Type character by character with random delays
            for char in value:
                await page.keyboard.type(char)
                await page.wait_for_timeout(random.randint(50, 150))
        else:
            await page.fill(selector, value)

        logger.debug(f"Filled {selector} with: {value[:10]}...")
        return True

    except Exception as e:
        logger.error(f"Failed to fill {selector}: {e}")
        return False


async def take_screenshot(
    page: Page,
    filename: str,
    directory: str = "data/screenshots",
    full_page: bool = False,
) -> Optional[str]:
    """Take a screenshot of the current page.

    Args:
        page: Playwright page instance
        filename: Screenshot filename
        directory: Directory to save screenshot
        full_page: Whether to capture full scrollable page

    Returns:
        Path to saved screenshot or None on failure
    """
    logger = get_logger()

    try:
        screenshot_dir = Path(directory)
        screenshot_dir.mkdir(parents=True, exist_ok=True)

        # Add timestamp if not present
        if not filename.endswith(".png"):
            filename += ".png"

        timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        base_name = filename.replace(".png", "")
        filepath = screenshot_dir / f"{base_name}_{timestamp}.png"

        # Try standard screenshot first
        try:
            await page.screenshot(path=str(filepath), full_page=full_page, timeout=10000)
        except (AttributeError, TypeError):
            # Python 3.9 incompatibility workaround - get bytes and save manually
            screenshot_data = await page.screenshot(full_page=full_page, timeout=10000)
            with open(filepath, "wb") as f:
                f.write(screenshot_data)
        except Exception:
            # Fallback - try with minimal options
            screenshot_data = await page.screenshot(timeout=10000)
            with open(filepath, "wb") as f:
                f.write(screenshot_data)

        logger.debug(f"Screenshot saved: {filepath}")
        return str(filepath)

    except Exception as e:
        logger.warning(f"Failed to take screenshot: {e}")
        return None


async def wait_for_page_load(
    page: Page,
    timeout: int = 30000,
) -> bool:
    """Wait for page to fully load.

    Args:
        page: Playwright page instance
        timeout: Timeout in milliseconds

    Returns:
        True if page loaded, False on timeout
    """
    try:
        await page.wait_for_load_state("networkidle", timeout=timeout)
        return True
    except Exception:
        return False


def parse_datetime(datetime_str: str) -> Optional[datetime]:
    """Parse datetime string in various formats.

    Args:
        datetime_str: Datetime string

    Returns:
        datetime object or None
    """
    from dateutil import parser

    try:
        return parser.parse(datetime_str)
    except Exception:
        return None


def wait_until_time(
    target_time: datetime,
    check_interval: int = 5,
    callback=None,
) -> None:
    """Wait until a specific time, calling callback periodically.

    Args:
        target_time: Target datetime to wait until
        check_interval: Seconds between callback calls
        callback: Optional function to call during wait
    """
    logger = get_logger()

    while datetime.now() < target_time:
        time_left = (target_time - datetime.now()).total_seconds()

        if time_left <= 0:
            break

        logger.info(f"Waiting for sale to open... {int(time_left)}s remaining")

        if callback:
            callback(time_left)

        time.sleep(min(check_interval, time_left))


def get_random_string(length: int = 10) -> str:
    """Generate a random alphanumeric string.

    Args:
        length: Length of string to generate

    Returns:
        Random string
    """
    import string

    return "".join(random.choices(string.ascii_letters + string.digits, k=length))


def extract_price(price_text: str) -> Optional[int]:
    """Extract numeric price from text.

    Args:
        price_text: Text containing price (e.g., "฿1,500", "1500 THB")

    Returns:
        Price as integer or None
    """
    import re

    # Remove common currency symbols and extract digits
    cleaned = re.sub(r"[฿$,\s]|THB|baht", "", price_text, flags=re.IGNORECASE)
    match = re.search(r"\d+", cleaned)

    if match:
        try:
            return int(match.group())
        except ValueError:
            pass

    return None


def format_thai_phone(phone: str) -> str:
    """Format phone number for Thailand.

    Args:
        phone: Phone number string

    Returns:
        Formatted phone number
    """
    # Remove all non-digit characters
    digits = "".join(c for c in phone if c.isdigit())

    # Add Thai country code if not present
    if not digits.startswith("66"):
        if digits.startswith("0"):
            digits = "66" + digits[1:]
        else:
            digits = "66" + digits

    return digits


def play_sound(sound_file: str) -> bool:
    """Play a sound file for notification.

    Args:
        sound_file: Path to sound file

    Returns:
        True if sound played successfully
    """
    import platform

    logger = get_logger()

    sound_path = Path(sound_file)
    if not sound_path.exists():
        logger.warning(f"Sound file not found: {sound_file}")
        return False

    try:
        system = platform.system()

        if system == "Darwin":  # macOS
            import subprocess

            subprocess.run(["afplay", str(sound_path)], check=False)

        elif system == "Linux":
            import subprocess

            subprocess.run(["aplay", str(sound_path)], check=False)

        elif system == "Windows":
            import winsound

            winsound.PlaySound(str(sound_path), winsound.SND_FILENAME)

        logger.info(f"Played sound: {sound_file}")
        return True

    except Exception as e:
        logger.warning(f"Failed to play sound: {e}")
        return False


async def wait_for_any_selector(
    page: Page,
    selectors: List[str],
    timeout: int = 30000,
) -> Optional[str]:
    """Wait for any of the given selectors to appear.

    Args:
        page: Playwright page instance
        selectors: List of CSS selectors
        timeout: Timeout in milliseconds

    Returns:
        First selector that appeared, or None
    """
    for selector in selectors:
        try:
            await page.wait_for_selector(selector, timeout=timeout)
            return selector
        except Exception:
            continue

    return None


def sanitize_filename(filename: str) -> str:
    """Sanitize filename for safe file system usage.

    Args:
        filename: Original filename

    Returns:
        Sanitized filename
    """
    import re

    # Remove invalid characters
    sanitized = re.sub(r'[<>:"/\\|?*]', "", filename)
    # Replace multiple spaces with single space
    sanitized = re.sub(r"\s+", " ", sanitized)
    # Trim whitespace
    sanitized = sanitized.strip()

    # Limit length
    if len(sanitized) > 200:
        sanitized = sanitized[:200]

    return sanitized or "unnamed"


class BrowserSession:
    """Context manager for browser session management."""

    def __init__(
        self,
        browser: Browser,
        context: BrowserContext,
        page: Page,
    ):
        """Initialize browser session.

        Args:
            browser: Playwright browser instance
            context: Browser context
            page: Page instance
        """
        self.browser = browser
        self.context = context
        self.page = page

    async def close(self) -> None:
        """Close the browser session."""
        try:
            await self.context.close()
            await self.browser.close()
        except Exception:
            pass

    async def __aenter__(self):
        """Enter context manager."""
        return self

    async def __aexit__(self, exc_type, exc_val, exc_tb):
        """Exit context manager."""
        await self.close()


if __name__ == "__main__":
    # Test utilities
    logger = setup_logging("DEBUG")
    logger.info("Logger test")

    print(f"Random UA: {random_user_agent()}")
    print(f"Random viewport: {random_viewport()}")
    print(f"Price extraction: {extract_price('฿1,500')}")
    print(f"Phone formatting: {format_thai_phone('0812345678')}")
