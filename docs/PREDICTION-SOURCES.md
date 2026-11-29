# Prediction sources — the research, distilled for this app

Provenance: an owner-supplied research package (2026-11-29, "QUANT-QA" handoff, prepared from a
cloud9.markets "5 steps" reel) listing every high-authority source for forecasting, organised by
what it predicts. This page keeps the research's substance, reorganized for the Decision Desk:
what is already wired, what fits the grounding layer next, what waits for keys, and what stays
out — with this app's own rules applied to each row.

Nothing here changes the product's contract: fetched numbers with sources, honest absence, no
performance claims, and no signal that cannot be traced to its data.

---

## 1. The five-step methodology, mapped onto what this app already is

The research's non-negotiable order — data pipeline → backtester with honest costs → strategy
research → replication gate → deployment with safety rails — is a trading-engine build
(its "Layer A"). The Decision Desk is its "Layer B", the Q&A surface, and several of the steps
turn out to already exist here under other names:

| Research step | This app's equivalent | Status |
|---|---|---|
| 1 · Data pipeline with gap logging | `mmdesk/data.py` grounding: provider + timestamp per number, `missing[]`, 422 on gaps — never estimated | shipped |
| — regime context (§3.2 of the research) | `mmdesk/context.py`: SPY vs its 200-day average, VIX with a one-year percentile, yield-curve slope with inversion flag — fetched, labelled, never a signal input | shipped 2026-11-29 |
| 2 · Backtester with honest costs | `mmdesk/rules.py` sizing (fees, slippage, open risk) and `mmdesk/journal.py` grading from fetched bars — the app does not backtest; it *records and grades* real calls, which is stricter than a simulation | shipped, different shape |
| 3 · Walk-forward discipline (test set hidden until the end) | Journal horizons grade only once the window has closed; `/api/journal/score` is a what-if that never writes | shipped |
| 4 · AI replication gate (a strategy is dead unless independently reproduced) | The adapter promotion gate: agreement ≥ 0.85 + leakage-free, held in the registry, not in the trainer — and the lens voice, which a model may only *reproduce* from cited passages, never invent | shipped, same idea on weights instead of strategies |
| 5 · Deployment with kill switch / alerts | Journal scope isolation, rate limiting, adapter endpoint guards | partially; the research's Alpaca/Discord paper-trading service is its own build, not this app |
| — Answer contract: every answer cites evidence | The card cites rules and passages with timestamps; the lens quotes verbatim or refuses | shipped, this app's core |

What this app deliberately does **not** adopt from the package: a strategy zoo, backtest
sweeps, an AI replication harness for strategies, paper-trading execution, Discord alerting.
Those are the trading engine's milestones (the package's §7) and belong to that build. What the
package contributes here is its **source map** and its discipline.

---

## 2. The source map, reorganized for this app

### 2.1 Already wired

| Source | In the app as |
|---|---|
| Yahoo Finance / yfinance (daily OHLCV, fundamentals, earnings dates) | `mmdesk/data.py` grounding; `days_to_earnings` on the rubric |
| SPY, ^VIX, ^TNX, ^IRX regime facts | `mmdesk/context.py` block on every card (added 2026-11-29) |

### 2.2 Fits the grounding layer next — free, no keys beyond a free registration

| Source | URL | What it would add to the card |
|---|---|---|
| FRED | fred.stlouisfed.org · fredgraph.csv?id=SERIES | `macro` context rows: FEDFUNDS, DGS10, T10Y2Y, CPIAUCSL, UNRATE — the research's recession signal (curve inversion) is already approximated from ^TNX/^IRX; FRED makes it authoritative |
| US Treasury par yields | home.treasury.gov daily yield curve | replaces the ×10 Yahoo proxies with the official curve |
| CBOE VIX term structure | cboe.com/tradable_products/vix | VIX vs VIX3M: backwardation as a labelled regime fact |
| SEC EDGAR XBRL companyfacts | data.sec.gov/api/xbrl/companyfacts | a fundamentals block: revenue/EPS/margin per quarter, structured, sourced |
| yfinance `Ticker.calendar` | — | already partly used (earnings date); full next-earnings block |

Shape for all of them: the same as `mmdesk/context.py` — a fetched block, per-item honest
absence, one fetch per process per day, never a signal input until a rule the tenant can see
consumes it.

### 2.3 Roadmap — needs keys or volume

| Source | URL | Notes |
|---|---|---|
| Tiingo / Financial Modeling Prep / Polygon.io | tiingo.com · financialmodelingprep.com · polygon.io | richer EOD + fundamentals; free tiers are small (25–500 req/day). Only worth it when the daily yfinance bar becomes a proven limit |
| Alpha Vantage | alphavantage.co | 25 req/day free — technical indicators; the app computes its own |
| Databento | databento.com | institutional tick data; out of scale for daily decision support |
| ORATS | orats.com | options-implied vol/greeks; would join the volatility context row |
| NewsAPI | newsapi.org | headline sentiment; needs a scorer before it is a fact, not a vibe |

### 2.4 Deliberately out (the research lists them; this app declines, for now)

| Source | Why not yet |
|---|---|
| Reddit r/wallstreetbets corpora | sentiment needs a validated scorer and a question it answers; a card with "the crowd is excited" is a horoscope until then |
| FINRA short interest, CFTC Commitments of Traders | biweekly/weekly positioning: real signals, but nothing in the current rubric consumes them — adding them would be decoration |
| Insider transactions (Form 4) | the research calls this the strongest single-stock signal; agreed, and it deserves its own grounded block with a rule that uses it — not a side number |
| Binance / CoinGecko / CoinGlass | crypto extension is out of scope until the owner asks for it |

### 2.5 ML datasets (the research's §3.7) — relevant to Layer 2 training only

FinGPT, FinRL, FinQA, ConvFinQA, EDGAR-CORPUS, Qlib, FRED-MD: candidates for a *training
corpus*, subject to the same licence rule as everything in `docs/FINETUNE-PLAN.md` (permissive
licences only, no NC/ND). None of it touches the lens corpus — the lens quotes the tenant's own
material and nothing else.

### 2.6 Strategy research feeds

SSRN, arXiv q-fin, Quantpedia, Alpha Architect, AQR: fuel for the *trading engine's* Step 3,
not for this app. Noted here so the pointer survives.

---

## 3. The research's warnings, carried over

- **Not financial advice; educational.** Paper-trade everything. This app already says so on
  every card.
- **No martingale, no averaging down, no grid trading** — hard-banned in the engine; nothing in
  this app's rules suggests them either.
- **A strategy that cannot be explained in plain English never passes the gate** — the same
  rule as the lens voice: no sentence without a citation, no adapter without a measured,
  leakage-free evaluation.
- **If live diverges from forecast by >2σ, flag for human review** — the journal's falsifiers
  and the card's disagreement block are this idea's ancestors; a divergence banner is roadmap.
- **Respect every source's rate limits.** The grounding layer's cache and the context block's
  once-per-day fetch exist for exactly this reason.

---

## 4. Next increments, in the order the research implies

1. **FRED macro rows** in the context block (free key, CSV): FEDFUNDS, DGS10, T10Y2Y, CPIAUCSL,
   UNRATE — same shape as the regime rows shipped today.
2. **Official Treasury curve** replacing the ×10 Yahoo proxies.
3. **EDGAR companyfacts block** per ticker, alongside the rubric's earnings proximity.
4. **VIX term structure** (VIX vs VIX3M) as a fourth regime row.
5. The rest of §2.3–2.4 only when a card question needs them.

Reproduce the shipped part: `mmdesk/context.py` and its tests (`tests/test_context.py`).
