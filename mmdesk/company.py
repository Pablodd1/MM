"""The company block: who the business is and how it has traded, fetched, never estimated.

The prediction-source research and Mark's own review point the same direction: before any
opinion, show the company's real history - size, sector, valuation, and where the price sits
against the past decade - each item fetched from the provider with its date.

Two rules kept from the rest of the app:

* **Data is not advice and not a signal.** None of it feeds the score, the size or the verdict;
  the card says so.
* **A fetch that fails is one absent fact**, not a broken block; and a failed layer never fails
  the card.

The decision bars stay exactly as they are: this module fetches its own long series for the
decade context so verdicts are untouched by a change of lookback.

One fetch per ticker per trading day, cached like the market context.
"""

from __future__ import annotations

import logging
import threading
from datetime import date
from typing import Any

log = logging.getLogger("mmdesk.company")

_NOTE = ("Company facts are fetched market data, not advice and not a signal: none of them "
         "change the score, the size or the verdict on this card.")

_cache_lock = threading.Lock()
_cache: dict[tuple[str, str], tuple[str, dict[str, Any]]] = {}


def _ticker_info(ticker: str) -> dict[str, Any]:
    import yfinance as yf

    info = yf.Ticker(ticker).info or {}
    picked: dict[str, Any] = {}
    for key in ("longName", "sector", "marketCap", "trailingPE"):
        value = info.get(key)
        if value not in (None, "", "N/A"):
            picked[key] = value
    return picked


def _decade_change(ticker: str) -> dict[str, Any] | None:
    """Price change across the last ~10 years of monthly closes, first vs last."""
    import yfinance as yf

    frame = yf.download(ticker, period="10y", interval="1mo", progress=False, auto_adjust=True)
    if frame is None or frame.empty:
        return None
    close = frame["Close"]
    if hasattr(close, "squeeze"):
        close = close.squeeze()
    if hasattr(close, "dropna"):
        close = close.dropna()
    if len(close) < 60:
        return None
    first, last = float(close.iloc[0]), float(close.iloc[-1])
    if first <= 0:
        return None
    last_date = getattr(close.index[-1], "date", lambda: close.index[-1])().isoformat()
    first_date = getattr(close.index[0], "date", lambda: close.index[0])().isoformat()
    return {"first_close": round(first, 4), "last_close": round(last, 4),
            "multiple": round(last / first, 2),
            "first_date": first_date, "as_of": last_date}


def _compact(value: float | None) -> str | None:
    """Market cap in short scale: 4.9e9 becomes '4.9B'."""
    if value is None or value <= 0:
        return None
    for size, unit in ((1e12, "T"), (1e9, "B"), (1e6, "M"), (1e3, "K")):
        if value >= size:
            return f"{value / size:.1f}{unit}"
    return f"{value:.0f}"


def build_block(ticker: str, fetch_info=None, fetch_history=None) -> dict[str, Any]:
    """The company block from freshly fetched Yahoo data; stubs stand in for the providers."""
    fetch_info = fetch_info or _ticker_info
    fetch_history = fetch_history or _decade_change
    block: dict[str, Any] = {"available": True, "note": _NOTE, "sources": []}

    try:
        info = fetch_info(ticker)
    except Exception as exc:  # noqa: BLE001 - a section is absent, never fatal
        log.warning("company info failed for %s: %s", ticker, exc)
        info = {"_reason": f"{type(exc).__name__}: {str(exc)[:80]}"}
    if info and "_reason" not in info:
        pe = info.get("trailingPE")
        block["identity"] = {
            "available": True, "ticker": ticker,
            "name": info.get("longName") or ticker,
            "sector": info.get("sector") or "unknown",
            "market_cap": _compact(info.get("marketCap")),
            "trailing_pe": round(float(pe), 1) if pe else None,
        }
        block["sources"].append({"field": "identity", "provider": "yfinance", "ticker": ticker})
    else:
        block["identity"] = {"available": False,
                             "reason": info.get("_reason", "company profile unavailable")
                             if isinstance(info, dict) else "company profile unavailable"}

    try:
        decade = fetch_history(ticker)
    except Exception as exc:  # noqa: BLE001 - a section is absent, never fatal
        log.warning("decade history failed for %s: %s", ticker, exc)
        decade = None
    if decade:
        multiple = decade["multiple"]
        block["decade"] = {
            "available": True, "ticker": ticker, **decade,
            "position": (f"{multiple}x its price of {decade['first_date']}"
                         if multiple >= 1 else
                         f"{round(100 * (1 - multiple), 1)}% below its price of {decade['first_date']}"),
        }
        block["sources"].append({"field": "decade", "provider": "yfinance", "ticker": ticker,
                                 "rows": "~120 monthly closes", "last_bar": decade["as_of"]})
    else:
        block["decade"] = {"available": False, "reason": "decade history unavailable"}

    block["available"] = bool(block["identity"].get("available") or block["decade"].get("available"))
    return block


def company_block(ticker: str) -> dict[str, Any]:
    """The company block for one ticker, fetched once per process per trading day."""
    today = date.today().isoformat()
    key = (ticker.upper(), today)
    with _cache_lock:
        cached = _cache.get(key)
        if cached:
            return cached[1]
    try:
        block = build_block(ticker)
    except Exception as exc:  # noqa: BLE001 - this layer must never fail a card
        log.warning("company block failed for %s: %s", ticker, exc)
        block = {"available": False,
                 "note": "Company data could not be fetched, so it is absent rather than estimated.",
                 "reason": type(exc).__name__, "sources": []}
    with _cache_lock:
        _cache[key] = (today, block)
    return block


def reset_cache_for_tests() -> None:
    with _cache_lock:
        _cache.clear()
