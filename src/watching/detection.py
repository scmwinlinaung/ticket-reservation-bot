"""Layered on-sale status detection from fetched HTML.

Three layers, most-trusted first:
  1. JSON-LD (schema.org Event.offers.availability / eventStatus)
  2. Embedded JSON status fields (e.g. "availability":"InStock", "saleStatus":"onsale")
  3. Keyword patterns (provider-specific + generic English/Thai)

Signals are accumulated so callers can log *why* a status was chosen; the
most-trusted layer that fires wins.
"""

import json
import re
from typing import List, Optional, Tuple

from src.watching.models import PageStatus

# ---------------------------------------------------------------- keyword maps

# Ordered by precedence within the keyword layer: sold-out/cancelled checks run
# before on-sale checks, because pages often show "Buy" chrome even when the
# specific event is gone.
KEYWORD_RULES = [
    # (status, [patterns], description)
    (PageStatus.CANCELLED, [r"this event has been (cancelled|canceled)", r"event cancelled", r"การแสดงถูกยกเลิก"], "cancelled"),
    (PageStatus.SOLD_OUT, [r"sold\s*out", r"tickets?\s+are\s+gone", r"no\s+tickets\s+available", r"บัตรหมด", r"บัตรถูกจำหน่ายหมดแล้ว"], "sold out"),
    (PageStatus.SALE_ENDED, [r"sale (has )?ended", r"no longer on sale", r"offsale", r"off sale"], "sale ended"),
    (PageStatus.ON_SALE, [
        r"buy\s+(tickets|now)",
        r"see\s+tickets",
        r"get\s+tickets",
        r"find\s+tickets",
        r"view\s+tickets",
        r"on\s+sale\s+now",
        r"tickets?\s+(now\s+)?available",
        r"book\s+(now|tickets)",
        r"ซื้อบัตร",
        r"จองบัตร",
        r"ราคาบัตร",
    ], "on sale"),
    (PageStatus.NOT_ON_SALE, [
        r"coming\s+soon",
        r"on\s+sale\s+(soon|friday|monday|tuesday|wednesday|thursday|saturday|sunday)",
        r"just\s+announced",
        r"tickets?\s+on\s+sale\s+\d",
        r"presale|pre-?sale",
        r"ยังไม่เปิดจำหน่าย",
        r"เร็ว\s*ๆ\s*นี้",
    ], "not on sale"),
]

# Embedded-JSON value maps (layers 1 & 2). Values are normalized to the last
# path segment, lowercased, so "InStock", "https://schema.org/InStock" and
# "http://schema.org/InStock" all collapse to "instock".
_AVAILABILITY_MAP = {
    "instock": PageStatus.ON_SALE,
    "limitedavailability": PageStatus.ON_SALE,
    "instoreonly": PageStatus.ON_SALE,
    "soldout": PageStatus.SOLD_OUT,
    "discontinued": PageStatus.SOLD_OUT,
    "preorder": PageStatus.NOT_ON_SALE,
}


def _normalize_availability(value: str) -> str:
    value = str(value).strip().lower()
    if "/" in value:
        value = value.rstrip("/").rsplit("/", 1)[-1]
    return value

_SALESTATUS_MAP = {
    "onsale": PageStatus.ON_SALE,
    "on_sale": PageStatus.ON_SALE,
    "active": PageStatus.ON_SALE,
    "resale": PageStatus.ON_SALE,
    "offsale": PageStatus.SALE_ENDED,
    "off_sale": PageStatus.SALE_ENDED,
    "soldout": PageStatus.SOLD_OUT,
    "sold_out": PageStatus.SOLD_OUT,
    "pending": PageStatus.NOT_ON_SALE,
    "scheduled": PageStatus.NOT_ON_SALE,
    "tbd": PageStatus.NOT_ON_SALE,
    "cancelled": PageStatus.CANCELLED,
    "canceled": PageStatus.CANCELLED,
    "postponed": PageStatus.CANCELLED,
}


def detect_status(html: Optional[str]) -> Tuple[PageStatus, List[str]]:
    """Return (status, signals) for fetched HTML.

    UNKNOWN with an empty signal list means nothing recognizable was found.
    """
    if not html:
        return PageStatus.ERROR, ["no html"]

    signals: List[str] = []

    # Layer 1: JSON-LD
    status = _detect_jsonld(html, signals)
    if status is not None:
        return status, signals

    # Layer 2: embedded JSON fields
    status = _detect_embedded_json(html, signals)
    if status is not None:
        return status, signals

    # Layer 3: keywords
    text = _visible_text(html)
    status = _detect_keywords(text, signals)
    if status is not None:
        return status, signals

    return PageStatus.UNKNOWN, signals or ["no recognizable signals"]


# ---------------------------------------------------------------- layer 1

def _detect_jsonld(html: str, signals: List[str]) -> Optional[PageStatus]:
    blocks = re.findall(
        r"<script[^>]+type=[\"']application/ld\+json[\"'][^>]*>(.*?)</script>",
        html,
        re.IGNORECASE | re.DOTALL,
    )
    for block in blocks:
        try:
            data = json.loads(block.strip())
        except (json.JSONDecodeError, ValueError):
            continue

        for event in _walk_for_events(data):
            signals.append("jsonld:event")

            offers = event.get("offers")
            availability = None
            if isinstance(offers, dict):
                availability = offers.get("availability")
            elif isinstance(offers, list) and offers:
                # prefer "in stock" among multiple offer groups
                values = [o.get("availability") for o in offers if isinstance(o, dict)]
                if "InStock" in values or "https://schema.org/InStock" in values:
                    availability = "InStock"
                elif values:
                    availability = values[0]

            if availability:
                mapped = _AVAILABILITY_MAP.get(_normalize_availability(availability))
                if mapped:
                    signals.append(f"jsonld:availability={availability}")
                    return mapped

            event_status = event.get("eventStatus")
            if event_status:
                es = str(event_status).lower()
                if "cancelled" in es or "canceled" in es:
                    signals.append(f"jsonld:eventStatus={event_status}")
                    return PageStatus.CANCELLED
                if "postponed" in es:
                    signals.append(f"jsonld:eventStatus={event_status}")
                    return PageStatus.CANCELLED

    return None


def _walk_for_events(data) -> List[dict]:
    """Find all dicts with @type Event (handles lists and @graph)."""
    found: List[dict] = []
    stack = [data]
    while stack:
        item = stack.pop()
        if isinstance(item, list):
            stack.extend(item)
        elif isinstance(item, dict):
            types = item.get("@type", "")
            types_list = types if isinstance(types, list) else [types]
            if any(str(t).lower() == "event" for t in types_list):
                found.append(item)
            stack.extend(v for v in item.values() if isinstance(v, (dict, list)))
    return found


# ---------------------------------------------------------------- layer 2

def _detect_embedded_json(html: str, signals: List[str]) -> Optional[PageStatus]:
    m = re.search(r'"availability"\s*:\s*"([^"]+)"', html)
    if m:
        mapped = _AVAILABILITY_MAP.get(_normalize_availability(m.group(1)))
        if mapped:
            signals.append(f"json:availability={m.group(1)}")
            return mapped

    m = re.search(r'"saleStatus"\s*:\s*"([^"]+)"', html)
    if m:
        mapped = _SALESTATUS_MAP.get(m.group(1).strip().lower())
        if mapped:
            signals.append(f"json:saleStatus={m.group(1)}")
            return mapped

    m = re.search(r'"isSoldOut"\s*:\s*(true|false)', html, re.IGNORECASE)
    if m:
        sold = m.group(1).lower() == "true"
        signals.append(f"json:isSoldOut={m.group(1)}")
        return PageStatus.SOLD_OUT if sold else PageStatus.ON_SALE

    return None


# ---------------------------------------------------------------- layer 3

def _detect_keywords(text: str, signals: List[str]) -> Optional[PageStatus]:
    for status, patterns, label in KEYWORD_RULES:
        for pattern in patterns:
            m = re.search(pattern, text, re.IGNORECASE)
            if m:
                signals.append(f"keyword:{label}:'{m.group(0)[:40]}'")
                return status
    return None


def _visible_text(html: str) -> str:
    """Strip script/style tags and HTML tags, collapse whitespace."""
    text = re.sub(r"<(script|style)[^>]*>.*?</\1>", " ", html, flags=re.IGNORECASE | re.DOTALL)
    text = re.sub(r"<[^>]+>", " ", text)
    text = re.sub(r"\s+", " ", text)
    # unescape a handful of very common entities
    for ent, ch in (("&amp;", "&"), ("&#39;", "'"), ("&quot;", '"'), ("&lt;", "<"), ("&gt;", ">"), ("&nbsp;", " ")):
        text = text.replace(ent, ch)
    return text
