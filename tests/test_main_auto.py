"""Tests for auto-mode CLI arg mapping (offline, no browser, no network)."""

import pytest
from pydantic import ValidationError

from src.main import build_event_config, parse_args


def test_defaults():
    args = parse_args(["--url", "https://www.thaiticketmajor.com/concert/x.html"])
    event = build_event_config(args)
    assert event.url == "https://www.thaiticketmajor.com/concert/x.html"
    assert event.ticket_count == 2
    assert event.sale_datetime is None
    assert event.preferred_zones == []
    assert event.max_price is None


def test_full_mapping():
    args = parse_args(
        [
            "--url", "https://example.com/e.html",
            "--tickets", "4",
            "--sale", "2026-12-20T10:00:00+07:00",
            "--zones", "VIP A B",
            "--max-price", "3500",
        ]
    )
    event = build_event_config(args)
    assert event.ticket_count == 4
    assert event.sale_datetime == "2026-12-20T10:00:00+07:00"
    assert event.preferred_zones == ["VIP", "A", "B"]
    assert event.max_price == 3500


def test_dry_run_requires_url():
    with pytest.raises(SystemExit):
        parse_args(["--dry-run"])


def test_ticket_bounds_enforced():
    args = parse_args(["--url", "https://example.com/e.html", "--tickets", "99"])
    with pytest.raises(ValidationError):
        build_event_config(args)
