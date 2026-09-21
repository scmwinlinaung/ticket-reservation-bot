"""State store tests: persistence, atomic writes, corruption recovery."""

from src.watching.models import PageStatus
from src.watching.state import StateStore


def test_roundtrip(tmp_path):
    path = tmp_path / "state.json"
    store = StateStore(str(path))
    state = store.get("https://example.com/event")
    state.status = PageStatus.ON_SALE.value
    state.since = "2026-09-20T10:00:00"
    state.presale_alerts_sent.append("30m")
    store.save()

    reloaded = StateStore(str(path))
    state2 = reloaded.get("https://example.com/event")
    assert state2.status == "on_sale"
    assert state2.since == "2026-09-20T10:00:00"
    assert state2.presale_alerts_sent == ["30m"]


def test_missing_file_starts_empty(tmp_path):
    store = StateStore(str(tmp_path / "nope.json"))
    assert store.summary() == {}


def test_corrupt_file_starts_fresh(tmp_path):
    path = tmp_path / "state.json"
    path.write_text("{ this is not json !!", encoding="utf-8")
    store = StateStore(str(path))
    assert store.summary() == {}
    # and saving repairs it
    store.get("https://x").status = "unknown"
    store.save()
    assert StateStore(str(path)).summary() == {"https://x": "unknown"}


def test_save_is_atomic(tmp_path):
    path = tmp_path / "state.json"
    store = StateStore(str(path))
    store.get("https://a").status = "on_sale"
    store.save()
    assert not (tmp_path / "state.tmp").exists(), "temp file must be renamed away"
    assert path.exists()
