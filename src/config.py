"""Configuration management for Thai Ticket Major Bot."""

import os
import json
from pathlib import Path
from typing import Optional, List
from datetime import datetime
from dataclasses import dataclass, field
from dotenv import load_dotenv
import yaml

from pydantic import BaseModel, Field, field_validator


# Load environment variables
load_dotenv()


class Credentials(BaseModel):
    """User credentials for authentication."""

    username: str
    password: str
    phone: Optional[str] = None  # For Thai phone verification
    passport_number: Optional[str] = None  # For foreign-buyer ID fields at checkout


class CaptchaConfig(BaseModel):
    """CAPTCHA solving configuration."""

    service: str = Field(default="manual", description="2captcha or manual")
    api_key: Optional[str] = Field(default=None, description="2Captcha API key")
    timeout: int = Field(default=120, description="Seconds to wait for solve")


class EventConfig(BaseModel):
    """Configuration for a specific event."""

    url: str
    sale_datetime: Optional[str] = Field(
        default=None, description="Sale start time (ISO format)"
    )
    ticket_count: int = Field(default=2, ge=1, le=10)
    preferred_zones: List[str] = Field(default_factory=list)
    max_price: Optional[int] = Field(default=None, description="Maximum price per ticket")
    min_price: Optional[int] = Field(default=None, description="Minimum price per ticket")
    event_name: Optional[str] = None

    @field_validator("sale_datetime", mode="before")
    @classmethod
    def parse_datetime(cls, v):
        if v is None:
            return None
        if isinstance(v, str):
            return v
        return v.isoformat()


class BehaviorConfig(BaseModel):
    """Bot behavior configuration."""

    headless: bool = Field(default=False)
    stealth_mode: bool = Field(default=True)
    human_like_delay_min: int = Field(default=500, description="Minimum delay in ms")
    human_like_delay_max: int = Field(default=2000, description="Maximum delay in ms")
    max_queue_wait: int = Field(default=1800, description="Max seconds to wait in queue")
    screenshot_on_step: bool = Field(default=True)
    screenshot_dir: str = Field(default="data/screenshots")
    save_cookies: bool = Field(default=True)
    cookies_path: str = Field(default="data/cookies.json")
    auto_retry: bool = Field(default=True)
    retry_max_attempts: int = Field(default=5)
    retry_delay: int = Field(default=3000, description="Initial retry delay in ms")


class NotificationConfig(BaseModel):
    """Notification settings."""

    sound_enabled: bool = Field(default=True)
    sound_file: str = Field(default="data/success.mp3")
    log_level: str = Field(default="INFO")


class Config(BaseModel):
    """Main configuration container."""

    credentials: Optional[Credentials] = None
    captcha: CaptchaConfig = Field(default_factory=CaptchaConfig)
    events: List[EventConfig] = Field(default_factory=list)
    behavior: BehaviorConfig = Field(default_factory=BehaviorConfig)
    notification: NotificationConfig = Field(default_factory=NotificationConfig)

    class Config:
        arbitrary_types_allowed = True


class ConfigManager:
    """Manages configuration loading and validation."""

    def __init__(self, config_path: Optional[str] = None):
        """Initialize configuration manager.

        Args:
            config_path: Path to YAML config file
        """
        self.config_path = config_path
        self.config = Config()
        self._load_environment()

    def _load_environment(self):
        """Load configuration from environment variables."""

        # Credentials from environment
        username = os.getenv("TTM_USERNAME")
        password = os.getenv("TTM_PASSWORD")
        phone = os.getenv("TTM_PHONE")
        passport = os.getenv("TTM_PASSPORT")

        if username and password:
            self.config.credentials = Credentials(
                username=username, password=password, phone=phone,
                passport_number=passport,
            )

        # CAPTCHA config from environment
        api_key = os.getenv("CAPTCHA_API_KEY")
        if api_key:
            self.config.captcha = CaptchaConfig(
                service=os.getenv("CAPTCHA_SERVICE", "2captcha"), api_key=api_key
            )

    def load_from_file(self, path: str) -> Config:
        """Load configuration from YAML file.

        Args:
            path: Path to YAML configuration file

        Returns:
            Loaded configuration
        """
        config_file = Path(path)
        if not config_file.exists():
            raise FileNotFoundError(f"Config file not found: {path}")

        with open(config_file, "r", encoding="utf-8") as f:
            data = yaml.safe_load(f) or {}

        # Override with environment variables for sensitive data
        if os.getenv("TTM_USERNAME") and os.getenv("TTM_PASSWORD"):
            data["credentials"] = {
                "username": os.getenv("TTM_USERNAME"),
                "password": os.getenv("TTM_PASSWORD"),
                "phone": os.getenv("TTM_PHONE"),
            }

        self.config = Config(**data)
        self.config_path = path
        return self.config

    def load_from_dict(self, data: dict) -> Config:
        """Load configuration from dictionary.

        Args:
            data: Configuration dictionary

        Returns:
            Loaded configuration
        """
        self.config = Config(**data)
        return self.config

    def save_cookies(self, cookies: list) -> None:
        """Save session cookies to file.

        Args:
            cookies: List of cookie dictionaries from browser context
        """
        if not self.config.behavior.save_cookies:
            return

        cookies_path = Path(self.config.behavior.cookies_path)
        cookies_path.parent.mkdir(parents=True, exist_ok=True)

        with open(cookies_path, "w", encoding="utf-8") as f:
            json.dump(cookies, f, indent=2, default=str)

    def load_cookies(self) -> Optional[list]:
        """Load session cookies from file.

        Returns:
            List of cookie dictionaries or None if file doesn't exist
        """
        cookies_path = Path(self.config.behavior.cookies_path)

        if not cookies_path.exists():
            return None

        with open(cookies_path, "r", encoding="utf-8") as f:
            return json.load(f)

    def ensure_directories(self) -> None:
        """Create necessary directories for bot operation."""
        # Screenshot directory
        screenshot_dir = Path(self.config.behavior.screenshot_dir)
        screenshot_dir.mkdir(parents=True, exist_ok=True)

        # Data directory
        data_dir = Path("data")
        data_dir.mkdir(parents=True, exist_ok=True)

    def get_event_config(self, event_url: str) -> Optional[EventConfig]:
        """Get configuration for a specific event URL.

        Args:
            event_url: URL of the event

        Returns:
            EventConfig if found, None otherwise
        """
        for event in self.config.events:
            if event.url == event_url:
                return event
        return None

    def add_event(self, event_config: EventConfig) -> None:
        """Add an event configuration.

        Args:
            event_config: Event configuration to add
        """
        # Check for duplicate URLs
        for i, event in enumerate(self.config.events):
            if event.url == event_config.url:
                self.config.events[i] = event_config
                return

        self.config.events.append(event_config)

    def get_active_events(self) -> List[EventConfig]:
        """Get all configured events.

        Returns:
            List of event configurations
        """
        return self.config.events.copy()


def load_config(config_path: Optional[str] = None) -> ConfigManager:
    """Load configuration from file or environment.

    Args:
        config_path: Optional path to YAML config file

    Returns:
        ConfigManager instance
    """
    manager = ConfigManager(config_path)

    if config_path:
        manager.load_from_file(config_path)

    return manager


def create_example_config(output_path: str = "config.yaml.example") -> None:
    """Create an example configuration file.

    Args:
        output_path: Path to write the example config
    """
    example_config = {
        "credentials": {
            "username": "your_username",
            "password": "your_password",
            "phone": "+66123456789",
        },
        "captcha": {
            "service": "2captcha",
            "api_key": "your_2captcha_api_key",
            "timeout": 120,
        },
        "events": [
            {
                "url": "https://www.thaiticketmajor.com/concert/example.html",
                "sale_datetime": "2025-06-15T10:00:00",
                "ticket_count": 2,
                "preferred_zones": ["VIP", "A"],
                "max_price": 5000,
            }
        ],
        "behavior": {
            "headless": False,
            "stealth_mode": True,
            "human_like_delay_min": 500,
            "human_like_delay_max": 2000,
            "max_queue_wait": 1800,
            "screenshot_on_step": True,
            "screenshot_dir": "data/screenshots",
            "save_cookies": True,
            "cookies_path": "data/cookies.json",
            "auto_retry": True,
            "retry_max_attempts": 5,
            "retry_delay": 3000,
        },
        "notification": {
            "sound_enabled": True,
            "sound_file": "data/success.mp3",
            "log_level": "INFO",
        },
    }

    output_file = Path(output_path)
    output_file.parent.mkdir(parents=True, exist_ok=True)

    with open(output_file, "w", encoding="utf-8") as f:
        yaml.dump(example_config, f, default_flow_style=False, sort_keys=False)


if __name__ == "__main__":
    # Create example config when run directly
    create_example_config()
    print(f"Example config created at: config.yaml.example")
