"""Tests for queue-entry button text matching (offline, no browser)."""

from src.queue import QueueHandler


def test_matches_english_queue_wording():
    for text in [
        "Join Queue",
        "ENTER QUEUE",
        "Join the queue",
        "Join Now",                      # word-stem: any join wording
        "Queue up!",
        "Enter Waiting Room",
        "Join waiting room",
        "Waiting Room Entry",
        "Continue",
        "Proceed to seat selection",
    ]:
        assert QueueHandler._matches_queue_entry(text), text


def test_matches_thai_queue_wording():
    for text in [
        "เข้าคิว",
        "คลิกเพื่อเข้าคิว",
        "เข้าห้องรอ",
        "ไปต่อ",
        "ดำเนินการต่อ",
    ]:
        assert QueueHandler._matches_queue_entry(text), text


def test_never_matches_inverse_actions():
    for text in [
        "Leave Queue",
        "Exit waiting room",
        "Cancel queue entry",
        "Skip the queue",
        "Give up my spot",
        "ออกจากคิว",
        "ยกเลิกคิว",
    ]:
        assert not QueueHandler._matches_queue_entry(text), repr(text)


def test_ignores_unrelated_text():
    for text in [
        "",
        None,
        "   ",
        # NB: "Your queue position is..." DOES word-match by design — the
        # element-type filter (buttons/links only, never <p>) is what keeps
        # status text out, not the string matcher.
        "Buy Ticket",                    # buy button has its own flow/selector
        "Buy tickets now",
        "Sold Out",
        "Terms and conditions apply",    # long text (>60 chars) never matches
        "a" * 61,
    ]:
        assert not QueueHandler._matches_queue_entry(text), repr(text)


def test_whitespace_and_case_normalized():
    assert QueueHandler._matches_queue_entry("  JOIN   the   QUEUE  ")
    assert QueueHandler._matches_queue_entry("continue")
