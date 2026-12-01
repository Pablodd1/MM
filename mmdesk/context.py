"""Market context on a card: where the market stands, fetched, never estimated.

The prediction-source research (`docs/PREDICTION-SOURCES.md`) ranks macro regime as the layer
that says what kind of market a setup sits in. This module shows that regime as three facts —
the benchmark against its long average, the volatility gauge and where it sits in its own year,
and the yield curve's slope with an inversion flag — each with its source and the date it was
fetched.

Two rules it keeps:

* **Context is not a signal.** None of it feeds the score, the sizing or the verdict; the card
  says so. It answers "what kind of market is this?" — the reader decides what to do with it.
* **Unavailable is a fact, not a fallback.** If a fetch fails, that item says so and names the
  reason. Nothing is estimated from memory, and a failed context never fails the card.

One fetch per process per trading day: the figures are daily closes, so re-fetching per request
would only be load.
"""

from __future__ import annotations

import logging
import threading
from datetime import date
from typing import Any

log = logging.getLogger("mmdesk.context")

SPY = "SPY"
VIX = "^VIX"
TEN_YEAR = "^TNX"      # 10-year yield, in percent
THREE_MONTH = "^IRX"   # 13-week bill yield, in percent
HISTORY_BARS = 260     # a trading year plus margin, for the 200-day average and the percentile

_NOTE = ("Context is fetched market data, not a signal: none of it changes the score, the size "
         "or the verdict on this card.")

_cache_lock = threading.Lock()
_cache: dict[str, Any] = {"day": None, "block": None}


def _fetch_closes(ticker: str) -> tuple[list[float], str] | None:
    """Daily closes for one ticker, oldest first, with the date of the last bar."""
    import yfinance as yf

    frame = yf.download(ticker, period="2y", interval="1d", progress=False, auto_adjust=True)
    if frame is None or frame.empty:
        return None
    close = frame["Close"]
    if hasattr(close, "squeeze"):
        close = close.squeeze()
    if hasattr(close, "dropna"):
        close = close.dropna()
    values = [round(float(v), 4) for v in close.tolist()]
    if len(values) < 60:
        return None
    last_index = close.index[-1]
    as_of = getattr(last_index, "date", lambda: last_index)().isoformat()
    return values, as_of


def _percentile(values: list[float], value: float) -> float:
    below = sum(1 for v in values if v <= value)
    return round(100.0 * below / len(values), 1)


def _vix_band(percentile: float) -> str:
    if percentile < 25:
        return "low for the past year"
    if percentile < 60:
        return "moderate for the past year"
    if percentile < 90:
        return "elevated for the past year"
    return "extreme for the past year"


def _section(fill, reason: str) -> tuple[Any, str | None]:
    """One fetch: its data, or None with the reason it is absent. Never raises."""
    try:
        data = fill()
    except Exception as exc:  # noqa: BLE001 - a section is absent, never fatal
        return None, f"{type(exc).__name__}: {str(exc)[:80]}"
    if data is None:
        return None, reason
    return data, None


def build_block(fetch=None) -> dict[str, Any]:
    """The context block from freshly fetched closes. `fetch` stands in for yfinance in tests.

    Each section stands on its own: one failed series is one absent fact, not a broken block.
    """
    fetch = fetch or _fetch_closes
    block: dict[str, Any] = {"available": True, "note": _NOTE, "sources": []}

    spy, reason = _section(lambda: fetch(SPY), "benchmark bars unavailable")
    if spy is None:
        block["benchmark"] = {"available": False, "reason": reason}
    else:
        closes, as_of = spy
        window = closes[-HISTORY_BARS:]
        average = sum(window[-200:]) / min(200, len(window))
        last = window[-1]
        gap_pct = round(100.0 * (last - average) / average, 1)
        block["benchmark"] = {
            "available": True, "ticker": SPY, "close": last, "sma200": round(average, 4),
            "gap_pct": gap_pct, "above_sma200": last >= average,
            "position": f"{'above' if last >= average else 'below'} its 200-day average",
            "as_of": as_of,
        }
        block["sources"].append({"field": "benchmark", "provider": "yfinance", "ticker": SPY,
                                 "rows": len(window), "last_bar": as_of})

    vix, reason = _section(lambda: fetch(VIX), "volatility gauge unavailable")
    if vix is None:
        block["volatility"] = {"available": False, "reason": reason}
    else:
        closes, as_of = vix
        window = closes[-HISTORY_BARS:]
        last = window[-1]
        percentile = _percentile(window, last)
        block["volatility"] = {
            "available": True, "ticker": VIX, "close": last, "percentile_1y": percentile,
            "position": _vix_band(percentile), "as_of": as_of,
        }
        block["sources"].append({"field": "volatility", "provider": "yfinance", "ticker": VIX,
                                 "rows": len(window), "last_bar": as_of})

    long_yield, reason_long = _section(lambda: fetch(TEN_YEAR), "treasury yields unavailable")
    short_yield, reason_short = _section(lambda: fetch(THREE_MONTH), "treasury yields unavailable")
    if long_yield is None or short_yield is None:
        block["curve"] = {"available": False, "reason": reason_long or reason_short}
    else:
        # Yahoo quotes these tickers already in percent (measured live: 4.99 means 4.99%).
        # An earlier assumption divided by ten and put a ten-times-too-small curve on every card.
        long_value = long_yield[0][-1]
        short_value = short_yield[0][-1]
        slope = round(long_value - short_value, 3)
        as_of = max(long_yield[1], short_yield[1])
        block["curve"] = {
            "available": True, "ten_year_pct": round(long_value, 3),
            "three_month_pct": round(short_value, 3), "slope_pct": slope,
            "inverted": slope < 0,
            "position": "inverted" if slope < 0 else "upward-sloping", "as_of": as_of,
        }
        block["sources"].append({"field": "curve", "provider": "yfinance",
                                 "ticker": f"{TEN_YEAR}/{THREE_MONTH}", "last_bar": as_of})

    block["available"] = all(
        block[key].get("available") for key in ("benchmark", "volatility", "curve"))
    return block


def market_context() -> dict[str, Any]:
    """The context block, fetched once per process per trading day."""
    today = date.today().isoformat()
    with _cache_lock:
        if _cache["day"] == today and _cache["block"] is not None:
            return _cache["block"]
    try:
        block = build_block()
    except Exception as exc:  # noqa: BLE001 - context must never fail a card
        log.warning("market context failed: %s", exc)
        block = {"available": False,
                 "note": "Context could not be fetched, so it is absent rather than estimated.",
                 "reason": type(exc).__name__, "sources": []}
    with _cache_lock:
        _cache["day"] = today
        _cache["block"] = block
    return block


def _reset_cache_for_tests() -> None:
    with _cache_lock:
        _cache["day"] = None
        _cache["block"] = None
