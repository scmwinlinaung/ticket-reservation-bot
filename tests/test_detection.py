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
