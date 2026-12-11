"""Alert dispatch: console, sound, desktop notification, Telegram, webhook.

All blocking IO runs in an executor so the asyncio scheduler never stalls.
"""

import asyncio
import platform
import subprocess
import sys
from pathlib import Path
from typing import List, Optional

from src.watching.models import PageStatus, Snapshot, Transition
from src.utils import get_logger

MAC_SYSTEM_SOUND = "/System/Library/Sounds/Glass.aiff"

STATUS_ICONS = {
    PageStatus.ON_SALE: "🎫 ON SALE",
    PageStatus.SOLD_OUT: "❌ SOLD OUT",
    PageStatus.SALE_ENDED: "⌛ SALE ENDED",
    PageStatus.NOT_ON_SALE: "🕒 NOT ON SALE",
    PageStatus.CANCELLED: "🚫 CANCELLED",
    PageStatus.UNKNOWN: "❓ UNKNOWN",
    PageStatus.BLOCKED: "🛡️ BLOCKED",
    PageStatus.ERROR: "⚠️ FETCH ERROR",
}


class AlertChannel:
    """Base class for alert channels."""

    name = "base"

    async def send(self, title: str, message: str) -> bool:
        raise NotImplementedError


class ConsoleChannel(AlertChannel):
    """Loud console output (always enabled)."""

    name = "console"

    async def send(self, title: str, message: str) -> bool:
        logger = get_logger()
        logger.info("*** ALERT *** " + title)
        print(f"\a\n{'!' * 60}\n  {title}\n  {message}\n{'!' * 60}\n", flush=True)
        return True


class SoundChannel(AlertChannel):
    """Play a sound file; falls back to a system sound on macOS."""

    name = "sound"

    def __init__(self, sound_file: Optional[str] = None):
        self.sound_file = sound_file

    def _play_sync(self) -> bool:
        path = self.sound_file and Path(self.sound_file)
        if path and path.exists():
            try:
                system = platform.system()
                if system == "Darwin":
                    subprocess.run(["afplay", str(path)], check=False, timeout=10)
                elif system == "Linux":
                    subprocess.run(["aplay", str(path)], check=False, timeout=10)
                else:
                    return False
                return True
            except Exception:
                return False

        # Fallback: system sound (macOS) / terminal bell
        if platform.system() == "Darwin" and Path(MAC_SYSTEM_SOUND).exists():
            try:
                subprocess.run(["afplay", MAC_SYSTEM_SOUND], check=False, timeout=10)
                return True
            except Exception:
                return False
        print("\a", flush=True)
        return True

    async def send(self, title: str, message: str) -> bool:
        loop = asyncio.get_event_loop()
        return await loop.run_in_executor(None, self._play_sync)


class DesktopChannel(AlertChannel):
    """macOS notification center popup (log-only on other platforms)."""

    name = "desktop"

    def _notify_sync(self, title: str, message: str) -> bool:
        if platform.system() != "Darwin":
            return False
        try:
            script = (
                f'display notification "{_escape_applescript(message)}" '
                f'with title "{_escape_applescript(title)}" sound name "Glass"'
            )
            subprocess.run(["osascript", "-e", script], check=False, timeout=10)
            return True
        except Exception:
            return False

    async def send(self, title: str, message: str) -> bool:
        loop = asyncio.get_event_loop()
        return await loop.run_in_executor(None, self._notify_sync, title, message)


class TelegramChannel(AlertChannel):
    """Send via a Telegram bot (bot_token + chat_id required)."""

    name = "telegram"

    def __init__(self, bot_token: str, chat_id: str):
        self.bot_token = bot_token
        self.chat_id = chat_id

    def _send_sync(self, title: str, message: str) -> bool:
        import requests

        try:
            resp = requests.post(
                f"https://api.telegram.org/bot{self.bot_token}/sendMessage",
                json={"chat_id": self.chat_id, "text": f"{title}\n{message}"},
                timeout=15,
            )
            return resp.status_code == 200
        except Exception:
            return False

    async def send(self, title: str, message: str) -> bool:
        loop = asyncio.get_event_loop()
        return await loop.run_in_executor(None, self._send_sync, title, message)


class WebhookChannel(AlertChannel):
    """POST a JSON payload to any endpoint."""

    name = "webhook"

    def __init__(self, url: str):
        self.url = url

    def _send_sync(self, title: str, message: str) -> bool:
        import requests

        try:
            resp = requests.post(
                self.url,
                json={"title": title, "message": message},
                timeout=15,
            )
            return resp.status_code < 400
        except Exception:
            return False

    async def send(self, title: str, message: str) -> bool:
        loop = asyncio.get_event_loop()
        return await loop.run_in_executor(None, self._send_sync, title, message)


class AlertDispatcher:
    """Fans an alert out to the configured channels; one failure never blocks others."""

    def __init__(self, channels: Optional[List[AlertChannel]] = None):
        self.channels: List[AlertChannel] = channels or []
        if not any(c.name == "console" for c in self.channels):
            self.channels.append(ConsoleChannel())
        self.logger = get_logger()

    async def transition(self, transition: Transition) -> None:
        icon = STATUS_ICONS.get(transition.new, transition.new.value)
        title = f"{icon} — {transition.target.display_name()}"
        signals = ", ".join(transition.snapshot.signals[:4]) or "n/a"
        message = (
            f"{transition.old.value} -> {transition.new.value}\n"
            f"{transition.snapshot.url}\n"
            f"detected via: {signals}"
        )
        if transition.new == PageStatus.ON_SALE:
            message += "\n\nOPEN THE PAGE AND BUY NOW! (or: ./auto.sh for auto-click entry)"
        await self.broadcast(title, message)

    async def presale_countdown(self, target, minutes_left: int) -> None:
        title = f"⏰ Sale opens in {minutes_left} min — {target.display_name()}"
        message = f"{target.url}\nLog in now, be ready when it opens."
        await self.broadcast(title, message)

    async def broadcast(self, title: str, message: str) -> None:
        results = await asyncio.gather(
            *(channel.send(title, message) for channel in self.channels),
            return_exceptions=True,
        )
        for channel, result in zip(self.channels, results):
            if isinstance(result, Exception):
                self.logger.warning(f"Alert channel '{channel.name}' failed: {result}")


def _escape_applescript(text: str) -> str:
    return text.replace("\\", "\\\\").replace('"', '\\"')


def build_dispatcher(alerts_config: dict, target_overrides: Optional[List[str]] = None) -> AlertDispatcher:
    """Build an AlertDispatcher from config dict.

    alerts_config example:
        sound: {enabled: true}
        desktop: {enabled: true}
        telegram: {enabled: false, bot_token: "", chat_id: ""}
        webhook: {enabled: false, url: ""}
    """
    channels: List[AlertChannel] = [ConsoleChannel()]
    cfg = alerts_config or {}

    def _enabled(name: str, overrides: Optional[List[str]] = None) -> bool:
        if overrides is not None:
            return name in overrides
        entry = cfg.get(name, {})
        return bool(isinstance(entry, dict) and entry.get("enabled"))

    if _enabled("sound", target_overrides):
        sound_cfg = cfg.get("sound", {}) if isinstance(cfg.get("sound"), dict) else {}
        channels.append(SoundChannel(sound_cfg.get("file")))
    if _enabled("desktop", target_overrides):
        channels.append(DesktopChannel())
    if _enabled("telegram", target_overrides):
        tg = cfg.get("telegram", {})
        if tg.get("bot_token") and tg.get("chat_id"):
            channels.append(TelegramChannel(tg["bot_token"], tg["chat_id"]))
        else:
            get_logger().warning("Telegram alert enabled but bot_token/chat_id missing - skipping")
    if _enabled("webhook", target_overrides):
        url = (cfg.get("webhook") or {}).get("url")
        if url:
            channels.append(WebhookChannel(url))
        else:
            get_logger().warning("Webhook alert enabled but url missing - skipping")

    return AlertDispatcher(channels)
