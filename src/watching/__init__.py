"""Multi-provider ticket watcher: monitor event pages, alert on on-sale transitions.

Providers: Thai Ticket Major, Ticketmaster, Live Nation, AXS, SeatGeek, generic.
This module monitors and alerts only - completing a purchase is always manual.
"""

from src.watching.models import PageStatus, Snapshot, Transition, WatchTarget
from src.watching.scheduler import WatchScheduler
from src.watching.state import StateStore

__all__ = [
    "PageStatus",
    "Snapshot",
    "Transition",
    "WatchTarget",
    "WatchScheduler",
    "StateStore",
]
