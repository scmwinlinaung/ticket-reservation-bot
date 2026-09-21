"""Provider registry: per-domain fetch and detection defaults."""

from dataclasses import dataclass, field
from typing import Dict, Optional
from urllib.parse import urlparse

from src.utils import get_logger


@dataclass
class Provider:
    """Per-provider defaults for the watcher."""

    name: str
    domains: tuple
    # False for providers whose edge unconditionally challenges plain HTTP
    # clients (they 403/serve a challenge page), so we go straight to browser.
    http_first: bool = True
    # Human-readable label used in alerts
    label: Optional[str] = None
    extra_headers: Dict[str, str] = field(default_factory=dict)


PROVIDERS = {
    "thaiticketmajor": Provider(
        name="thaiticketmajor",
        domains=("thaiticketmajor.com",),
        http_first=True,
        label="Thai Ticket Major",
        extra_headers={"Accept-Language": "th-TH,th;q=0.9,en;q=0.8"},
    ),
    "ticketmaster": Provider(
        name="ticketmaster",
        domains=("ticketmaster.com", "ticketmaster.co.uk", "ticketmaster.ca", "ticketmaster.com.au"),
        http_first=True,  # cheap attempt first; event pages often fall back to browser
        label="Ticketmaster",
    ),
    "livenation": Provider(
        name="livenation",
        domains=("livenation.com", "livenation.co.uk"),
        http_first=True,
        label="Live Nation",
    ),
    "axs": Provider(
        name="axs",
        domains=("axs.com",),
        http_first=False,  # plain HTTP gets an edge challenge page
        label="AXS",
    ),
    "seatgeek": Provider(
        name="seatgeek",
        domains=("seatgeek.com",),
        http_first=False,  # 403 to plain clients
        label="SeatGeek",
    ),
    "generic": Provider(
        name="generic",
        domains=(),
        http_first=True,
        label="Generic",
    ),
}


def detect_provider(url: str) -> Provider:
    """Pick provider defaults from a URL's hostname."""
    host = urlparse(url).netloc.lower()
    if host.startswith("www."):
        host = host[4:]

    for provider in PROVIDERS.values():
        for domain in provider.domains:
            if host == domain or host.endswith("." + domain):
                return provider

    return PROVIDERS["generic"]
