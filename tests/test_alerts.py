"""Alert channel tests (all offline - no real network/sound)."""

from src.watching.alerts import (
    AlertDispatcher,
    ConsoleChannel,
    SoundChannel,
    TelegramChannel,
    WebhookChannel,
    build_dispatcher,
)
from src.watching.models import PageStatus, Snapshot, Transition, WatchTarget


def _transition(new: PageStatus, old: PageStatus = PageStatus.UNKNOWN) -> Transition:
    target = WatchTarget(url="https://example.com/event", name="Test Event")
    snapshot = Snapshot(url=target.url, status=new, signals=["keyword:test"])
    return Transition(target=target, old=old, new=new, snapshot=snapshot)


async def test_console_channel(capsys):
    ch = ConsoleChannel()
    assert await ch.send("TITLE", "message") is True
    captured = capsys.readouterr()
    assert "TITLE" in captured.out


async def test_dispatcher_reaches_all_channels(capsys):
    dispatcher = AlertDispatcher([ConsoleChannel()])
    await dispatcher.transition(_transition(PageStatus.ON_SALE))
    out = capsys.readouterr().out
    assert "Test Event" in out
    assert "OPEN THE PAGE AND BUY NOW!" in out


async def test_dispatcher_survives_failing_channel(capsys):
    class BoomChannel(ConsoleChannel):
        name = "boom"

        async def send(self, title, message):
            raise RuntimeError("channel exploded")

    dispatcher = AlertDispatcher([BoomChannel(), ConsoleChannel()])
    await dispatcher.transition(_transition(PageStatus.SOLD_OUT))  # must not raise
    assert "Test Event" in capsys.readouterr().out


async def test_sound_channel_falls_back_to_bell(tmp_path, capsys, monkeypatch):
    ch = SoundChannel(str(tmp_path / "missing.mp3"))
    # no sound file, not on macOS CI path -> prints terminal bell
    monkeypatch.setattr("src.watching.alerts.platform.system", lambda: "Linux")
    assert await ch.send("t", "m") is True
    assert "\a" in capsys.readouterr().out


def test_build_dispatcher_from_config():
    cfg = {
        "sound": {"enabled": True},
        "desktop": {"enabled": True},
        "telegram": {"enabled": False, "bot_token": "x", "chat_id": "y"},
        "webhook": {"enabled": True, "url": "https://hooks.example/x"},
    }
    d = build_dispatcher(cfg)
    names = {c.name for c in d.channels}
    assert names == {"console", "sound", "desktop", "webhook"}


def test_build_dispatcher_target_overrides():
    cfg = {
        "sound": {"enabled": True},
        "desktop": {"enabled": True},
        "telegram": {"enabled": True, "bot_token": "", "chat_id": ""},
    }
    d = build_dispatcher(cfg, target_overrides=["sound", "telegram"])
    names = {c.name for c in d.channels}
    # override list replaces global config; telegram skipped for missing creds
    assert names == {"console", "sound"}


def test_telegram_and_webhook_constructed():
    d = AlertDispatcher([TelegramChannel("tok", "chat"), WebhookChannel("https://x")])
    assert {c.name for c in d.channels} == {"telegram", "webhook", "console"}
