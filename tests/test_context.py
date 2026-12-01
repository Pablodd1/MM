"""The market-context block: fetched regime facts on a card, and where they stop.

The prediction-source research ranks macro regime as the layer that says what kind of market a
setup sits in. These tests pin what this app takes from that: three fetched facts (benchmark
trend, volatility gauge, yield-curve slope), each with a source and a date; honest absence when
a fetch fails; and the boundary — none of it feeds the score, the sizing or the verdict.
"""

from __future__ import annotations

import pytest

from mmdesk import context


def _spy(n: int = 260, start: float = 100.0, drift: float = 0.4) -> list[float]:
    return [round(start + drift * i, 4) for i in range(n)]


class _StubFetch:
    """Returns a canned series per ticker; records what was asked for."""

    def __init__(self, series: dict[str, list[float]] | None = None,
                 fail: set[str] | None = None) -> None:
        self.series = series or {}
        self.fail = fail or set()
        self.asked: list[str] = []

    def __call__(self, ticker: str):
        self.asked.append(ticker)
        if ticker in self.fail:
            return None
        closes = self.series.get(ticker)
        return (closes, "2026-11-28") if closes else None


def test_three_facts_with_sources_and_dates():
    fetch = _StubFetch({
        "SPY": _spy(),                          # steady rise: above its 200-day average
        "^VIX": [20.0] * 250 + [12.0] * 10,     # a new low, equal to its own ten prints
        "^TNX": [4.207] * 260,                  # 4.207% - quoted in percent, as Yahoo does
        "^IRX": [4.992] * 260,                  # 4.992% - above the ten-year: inverted
    })
    block = context.build_block(fetch)

    assert block["available"] is True
    benchmark, vol, curve = block["benchmark"], block["volatility"], block["curve"]
    assert benchmark["above_sma200"] is True and benchmark["as_of"] == "2026-11-28"
    assert vol["percentile_1y"] == pytest.approx(3.8) and "low" in vol["position"]
    assert curve["inverted"] is True and curve["slope_pct"] == pytest.approx(-0.78, abs=0.01)
    assert len(block["sources"]) == 3
    assert not any(ch.isdigit() for ch in block["note"])


def test_the_score_boundaries_compute_from_the_series_not_from_thin_air():
    fetch = _StubFetch({
        "SPY": [90.0] * 130 + [500.0] * 3 + [90.0] * 127,   # spikes inside the average's window
        "^VIX": [10.0] * 255 + [80.0] * 5,      # a spike: near the top of the year
        "^TNX": [4.0] * 260,                    # 4.00%
        "^IRX": [4.0] * 260,                    # 4.00% -> flat, not inverted
    })
    block = context.build_block(fetch)
    assert block["benchmark"]["above_sma200"] is False
    assert block["volatility"]["percentile_1y"] > 95.0
    assert block["curve"]["inverted"] is False and block["curve"]["slope_pct"] == 0


def test_a_failed_fetch_is_absence_not_an_estimate():
    block = context.build_block(_StubFetch({"SPY": _spy(), "^TNX": [4.4] * 260,
                                            "^IRX": [4.2] * 260}, fail={"^VIX"}))
    assert block["volatility"]["available"] is False and "unavailable" in block["volatility"]["reason"]
    assert block["available"] is False, "the block is whole only when every part came back"
    assert block["benchmark"]["available"] is True, "the parts that did come back still show"


def test_a_total_failure_still_never_raises():
    def broken(ticker):
        raise RuntimeError("provider down")

    block = context.build_block(broken)
    assert all(not block[k]["available"] for k in ("benchmark", "volatility", "curve"))


REAL_MARKET_CONTEXT = context.market_context   # captured before the suite's stub applies


def test_market_context_is_fetched_once_per_day(monkeypatch):
    calls: list[str] = []

    def counting_fetch(ticker):
        calls.append(ticker)
        return _spy(60), "2026-11-28"

    def counting_build(fetch=None):
        return counting_fetch("block")

    monkeypatch.setattr(context, "build_block", counting_build)
    a = REAL_MARKET_CONTEXT()
    b = REAL_MARKET_CONTEXT()
    assert a is b, "the second call on the same day is the cached block"
    assert calls == ["block"], "one build per day, whatever the number of requests"


def test_an_exception_in_the_layer_becomes_absence(monkeypatch):
    def raising_build(fetch=None):
        raise RuntimeError("boom")

    monkeypatch.setattr(context, "build_block", raising_build)
    block = REAL_MARKET_CONTEXT()
    assert block["available"] is False and block["reason"] == "RuntimeError"
    assert not any(ch.isdigit() for ch in block["note"])


def test_the_card_carries_context_and_the_second_opinion_sees_it(stub_market, monkeypatch):
    from fastapi.testclient import TestClient

    from mmdesk import context as context_mod
    from mmdesk import opinion, service

    filled = {"available": True, "note": context._NOTE, "sources": [],
              "benchmark": {"available": True, "ticker": "SPY", "close": 500.0, "sma200": 480.0,
                            "gap_pct": 4.2, "above_sma200": True,
                            "position": "above its 200-day average", "as_of": "2026-11-28"},
              "volatility": {"available": True, "ticker": "^VIX", "close": 14.2,
                             "percentile_1y": 12.0, "position": "low for the past year",
                             "as_of": "2026-11-28"},
              "curve": {"available": True, "ten_year_pct": 4.1, "three_month_pct": 4.3,
                        "slope_pct": -0.2, "inverted": True, "position": "inverted",
                        "as_of": "2026-11-28"}}
    monkeypatch.setattr(context_mod, "market_context", lambda: filled)

    client = TestClient(service.app)
    card = client.post("/api/analyze", json={"ticker": "MSFT", "question": "is it a buy"}).json()
    assert card["context"]["benchmark"]["gap_pct"] == 4.2

    seen = opinion.context_for(card, [])
    assert seen["context"]["curve"]["inverted"] is True


def test_the_page_renders_the_context_block():
    from pathlib import Path

    page = (Path(__file__).resolve().parent.parent / "mmdesk" / "static" / "index.html").read_text(
        encoding="utf-8")
    assert "Market context (fetched, not a signal)" in page
    assert "d.context" in page
    for token in ("b.position", "v.percentile_1y", "c.position", "c.slope_pct", "ctx.note"):
        assert token in page, token
