"""Data models for the multi-provider ticket watcher."""

from dataclasses import dataclass, field
from datetime import datetime
from enum import Enum
from typing import Dict, List, Optional


class PageStatus(str, Enum):
    """Observed status of a watched event page."""

    ON_SALE = "on_sale"
    SOLD_OUT = "sold_out"
    SALE_ENDED = "sale_ended"
    NOT_ON_SALE = "not_on_sale"
    CANCELLED = "cancelled"
    UNKNOWN = "unknown"
    BLOCKED = "blocked"   # provider served a challenge/denial page
    ERROR = "error"       # fetch itself failed (network, timeout, ...)


# Statuses worth alerting on when they are *entered* via a transition
ALERTABLE_STATUSES = {
    PageStatus.ON_SALE,
    PageStatus.SOLD_OUT,
    PageStatus.CANCELLED,
    PageStatus.BLOCKED,
}


@dataclass
class Snapshot:
    """Result of fetching and analyzing one event page."""

    url: str
    status: PageStatus
    title: Optional[str] = None
    http_status: Optional[int] = None
    via: Optional[str] = None  # "http" or "browser"
    signals: List[str] = field(default_factory=list)
    fetched_at: datetime = field(default_factory=datetime.now)


@dataclass
class WatchTarget:
    """A single event page to watch."""

    url: str
    name: Optional[str] = None
    provider: Optional[str] = None  # auto-detected from domain when None
    sale_datetime: Optional[str] = None  # ISO format; enables countdown alerts
    interval: Optional[float] = None  # per-target poll interval override (seconds)
    alerts: Optional[List[str]] = None  # channel names; None = use global

    def display_name(self) -> str:
        return self.name or self.url


@dataclass
class Transition:
    """A status change on a watched page."""

    target: WatchTarget
    old: PageStatus
    new: PageStatus
    snapshot: Snapshot

    def describe(self) -> str:
        name = self.target.display_name()
        return f"{name}: {self.old.value} -> {self.new.value}"


@dataclass
class TargetState:
    """Persistent per-target state (survives restarts)."""

    status: str = PageStatus.UNKNOWN.value
    since: Optional[str] = None  # ISO datetime of last transition
    last_checked: Optional[str] = None
    consecutive_errors: int = 0
    presale_alerts_sent: List[str] = field(default_factory=list)  # "30m", "5m", "now"
    last_realert: Optional[str] = None


class StateStoreData(Dict[str, TargetState]):
    """url -> TargetState mapping with helper accessors."""

    def get_state(self, url: str) -> TargetState:
        if url not in self:
            self[url] = TargetState()
        return self[url]
