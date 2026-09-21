"""Persistent watcher state (atomic JSON file, survives restarts)."""

import json
import os
from datetime import datetime
from pathlib import Path
from typing import Dict

from src.watching.models import StateStoreData, TargetState


class StateStore:
    """Load/save watcher state atomically so a crash never corrupts it."""

    def __init__(self, path: str = "data/watcher_state.json"):
        self.path = Path(path)
        self.data = StateStoreData()
        self.load()

    def load(self) -> None:
        if not self.path.exists():
            self.data = StateStoreData()
            return
        try:
            with open(self.path, "r", encoding="utf-8") as f:
                raw = json.load(f)
            self.data = StateStoreData(
                {url: TargetState(**fields) for url, fields in raw.items()}
            )
        except (json.JSONDecodeError, TypeError, OSError):
            # Corrupt state: start fresh rather than crash the watcher
            self.data = StateStoreData()

    def save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp_path = self.path.with_suffix(".tmp")
        raw = {
            url: {
                "status": state.status,
                "since": state.since,
                "last_checked": state.last_checked,
                "consecutive_errors": state.consecutive_errors,
                "presale_alerts_sent": state.presale_alerts_sent,
                "last_realert": state.last_realert,
            }
            for url, state in self.data.items()
        }
        with open(tmp_path, "w", encoding="utf-8") as f:
            json.dump(raw, f, indent=2, ensure_ascii=False)
        os.replace(tmp_path, self.path)  # atomic on POSIX and Windows

    def get(self, url: str) -> TargetState:
        return self.data.get_state(url)

    def summary(self) -> Dict[str, str]:
        return {url: state.status for url, state in self.data.items()}
