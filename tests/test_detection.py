"""Status detection tests against realistic HTML fixtures."""

from conftest import load_fixture

from src.watching.detection import detect_status
from src.watching.fetcher import _looks_blocked
from src.watching.models import PageStatus


def test_jsonld_instock_is_on_sale():
    status, signals = detect_status(load_fixture("tm_onsale.html"))
    assert status == PageStatus.ON_SALE
    assert any(s.startswith("jsonld:availability") for s in signals)


def test_jsonld_soldout():
    status, signals = detect_status(load_fixture("tm_soldout.html"))
    assert status == PageStatus.SOLD_OUT
    assert any(s.startswith("jsonld:availability") for s in signals)


def test_jsonld_cancelled_event_status():
    html = (
        '<script type="application/ld+json">'
        '{"@type":"Event","eventStatus":"https://schema.org/EventCancelled"}'
        "</script>"
    )
    status, signals = detect_status(html)
    assert status == PageStatus.CANCELLED


def test_jsonld_survives_multiple_blocks_and_graph():
    html = """
    <script type="application/ld+json">{"@type":"Organization","name":"x"}</script>
    <script type="application/ld+json">not valid json {{{</script>
    <script type="application/ld+json">{"@graph":[{"@type":"Event","offers":{"availability":"http://schema.org/SoldOut"}}]}</script>
    """
    status, _ = detect_status(html)
    assert status == PageStatus.SOLD_OUT


def test_embedded_json_salestatus():
    status, signals = detect_status(load_fixture("embedded_json_onsale.html"))
    assert status == PageStatus.ON_SALE
    assert any("saleStatus" in s for s in signals)


def test_embedded_json_issoldout_true():
    html = '<script>var d = {"isSoldOut": true};</script><h1>Show</h1>'
    status, _ = detect_status(html)
    assert status == PageStatus.SOLD_OUT


def test_embedded_json_issoldout_false_is_on_sale():
    html = '<script>var d = {"isSoldOut": false};</script><h1>Show</h1>'
    status, _ = detect_status(html)
    assert status == PageStatus.ON_SALE


def test_thai_keywords_on_sale():
    status, signals = detect_status(load_fixture("ttm_onsale.html"))
    assert status == PageStatus.ON_SALE
    assert any("keyword" in s for s in signals)


def test_coming_soon_is_not_on_sale():
    status, _ = detect_status(load_fixture("coming_soon.html"))
    assert status == PageStatus.NOT_ON_SALE


def test_soldout_keyword_wins_over_buy_button():
    # "Buy" chrome plus explicit sold-out text -> sold out (precedence)
    html = "<body><button>Buy Tickets</button><p>This event is sold out.</p></body>"
    status, _ = detect_status(html)
    assert status == PageStatus.SOLD_OUT


def test_unknown_when_no_signals():
    html = "<html><body><h1>Something unrelated</h1></body></html>"
    status, signals = detect_status(html)
    assert status == PageStatus.UNKNOWN


def test_error_on_empty_html():
    status, _ = detect_status(None)
    assert status == PageStatus.ERROR
    status, _ = detect_status("")
    assert status == PageStatus.ERROR


def test_blocked_marker_detection():
    assert _looks_blocked(load_fixture("blocked_challenge.html"))
    assert not _looks_blocked(load_fixture("tm_onsale.html"))
    assert not _looks_blocked(None)


def test_keyword_text_strips_script_content():
    # sold-out text inside <script> must NOT count as visible text
    html = '<script>track("this event is sold out");</script><body><a>Get Tickets</a></body>'
    status, _ = detect_status(html)
    assert status == PageStatus.ON_SALE


def _window_html(start_iso: str, end_iso: str, escaped: bool = False) -> str:
    pair = f'"validFromUtc":"{start_iso}","validToUtc":"{end_iso}"'
    if escaped:
        pair = pair.replace('"', '\\"')
    return f"<html><body>event page {pair}</body></html>"


def test_offer_window_future_is_not_on_sale():
    from datetime import datetime, timedelta, timezone

    start = (datetime.now(timezone.utc) + timedelta(hours=2)).isoformat()
    end = (datetime.now(timezone.utc) + timedelta(days=30)).isoformat()
    status, signals = detect_status(_window_html(start, end))
    assert status == PageStatus.NOT_ON_SALE
    assert any(s.startswith("json:offer_window=upcoming") for s in signals)


_BUY_CTA = '<a href="https://ticketmaster.co.th/event/ABC123">ซื้อบัตร</a>'


def test_offer_window_active_with_cta_is_on_sale():
    from datetime import datetime, timedelta, timezone

    start = (datetime.now(timezone.utc) - timedelta(hours=1)).isoformat()
    end = (datetime.now(timezone.utc) + timedelta(days=30)).isoformat()
    status, signals = detect_status(_window_html(start, end) + _BUY_CTA)
    assert status == PageStatus.ON_SALE
    assert any(s.startswith("json:offer_window=active+cta") for s in signals)


def test_offer_window_active_without_cta_is_unknown():
    """LNT carries a coarse window that starts before the announced on-sale
    time; without a visible buy CTA the honest status is UNKNOWN."""
    from datetime import datetime, timedelta, timezone

    start = (datetime.now(timezone.utc) - timedelta(hours=1)).isoformat()
    end = (datetime.now(timezone.utc) + timedelta(days=30)).isoformat()
    status, signals = detect_status(_window_html(start, end))
    assert status == PageStatus.UNKNOWN
    assert any("no purchase CTA" in s for s in signals)


def test_offer_window_active_announcement_link_not_a_cta():
    """The pre-sale announcement links the buy URL with bit.ly anchor text;
    that must not read as a purchase CTA (Stray Kids RUN IT BKK)."""
    from datetime import datetime, timedelta, timezone

    start = (datetime.now(timezone.utc) - timedelta(hours=1)).isoformat()
    end = (datetime.now(timezone.utc) + timedelta(days=30)).isoformat()
    html = (
        _window_html(start, end)
        + '<p>ซื้อบัตรผ่าน ticketmaster <a href="https://ticketmaster.co.th/activity/detail/27th_straykidsbkk?utm_source=LNT">bit.ly/skzrunitbkk</a></p>'
    )
    status, _ = detect_status(html)
    assert status == PageStatus.UNKNOWN


def test_offer_window_ended_is_sale_ended():
    from datetime import datetime, timedelta, timezone

    start = (datetime.now(timezone.utc) - timedelta(days=30)).isoformat()
    end = (datetime.now(timezone.utc) - timedelta(days=1)).isoformat()
    status, _ = detect_status(_window_html(start, end))
    assert status == PageStatus.SALE_ENDED


def test_offer_window_escaped_in_js_string():
    """TM/LN embed the window inside a JS string: \\"validFromUtc\\":...."""
    from datetime import datetime, timedelta, timezone

    start = (datetime.now(timezone.utc) - timedelta(minutes=5)).isoformat().replace("+00:00", "Z")
    end = (datetime.now(timezone.utc) + timedelta(days=30)).isoformat().replace("+00:00", "Z")
    status, _ = detect_status(_window_html(start, end, escaped=True) + _BUY_CTA)
    assert status == PageStatus.ON_SALE


def test_offer_window_beats_descriptive_buy_keywords():
    """Regression (Stray Kids RUN IT BKK, 2026-09-23): the LNT event
    description contains "ซื้อบัตร" *before* the sale opens; the offer
    window must win so the real flip produces a transition alert."""
    from datetime import datetime, timedelta, timezone

    start = (datetime.now(timezone.utc) + timedelta(minutes=30)).isoformat()
    end = (datetime.now(timezone.utc) + timedelta(days=30)).isoformat()
    html = (
        "<html><body><p>ลูกค้าจะต้องสมัครบัญชีและ ซื้อบัตร ผ่าน ticketmaster</p>"
        f"<script>var d={{\\\"validFromUtc\\\":\\\"{start}\\\",\\\"validToUtc\\\":\\\"{end}\\\"}};</script>"
        "</body></html>"
    )
    status, signals = detect_status(html)
    assert status == PageStatus.NOT_ON_SALE
    assert any(s.startswith("json:offer_window") for s in signals)
    assert not any("keyword" in s for s in signals)


def test_offer_window_active_blocks_keyword_false_positive():
    """Same page minutes before the announced 10:00 ICT on-sale: window is
    already 'active' (coarse marker) and the description still says ซื้อบัตร —
    status must stay UNKNOWN, never keyword-ON_SALE."""
    from datetime import datetime, timedelta, timezone

    start = (datetime.now(timezone.utc) - timedelta(minutes=30)).isoformat()
    end = (datetime.now(timezone.utc) + timedelta(days=30)).isoformat()
    html = (
        "<html><body><p>ลูกค้าจะต้องสมัครบัญชีและ ซื้อบัตร ผ่าน ticketmaster</p>"
        f"<script>var d={{\\\"validFromUtc\\\":\\\"{start}\\\",\\\"validToUtc\\\":\\\"{end}\\\"}};</script>"
        "</body></html>"
    )
    status, signals = detect_status(html)
    assert status == PageStatus.UNKNOWN
    assert not any("keyword" in s for s in signals)
