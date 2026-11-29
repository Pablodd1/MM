"""Build the second-opinion training set from a tenant's own material — offline, with no teacher.

`/api/opinion` asks a model for five voices in one object: a stance, an analysis, a lens opinion
"in the material's voice", whether the voices agree, and a falsifier. The adapter built by
`train_decision_lora.py` was trained on a different, smaller schema and so wrote no lens line at
all. This builder produces cases in the shape the app actually sends:

    system     `mmdesk.opinion.SYSTEM`, the very prompt the app uses
    user       `mmdesk.opinion.context_for(card, hits)`, what the app builds for the same question
    assistant  {"stance", "analysis", "lens_opinion", "agreement", "falsifier"}

Every target is deterministic and carries no numeral:

* the card is computed by the shipped engine, on invented bars, exactly as `/api/analyze` computes
  it — so the situation has the shape the model will meet, and the stance is the engine's;
* the cited passages are the ones the app's own retrieval returns for the question;
* the lens line is the author's own sentence for that question, chosen by `mmdesk.grounding.quote`
  without figures, or empty when no digit-free sentence covers it. The model is taught to quote,
  never to invent; at answer time the app removes any lens sentence it cannot find in the passages;
* the analysis and the agreement line say what the card's numbers mean, in words.

What this is not: his judgment. It is the engine's decision explained in a shape a small model can
learn to write, with his sentence attached where there is one.

    python scripts/build_opinion_cases.py --tenant mm --n 360
"""

from __future__ import annotations

import argparse
import json
import random
import sys
from datetime import date, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from mmdesk import grounding, opinion, service  # noqa: E402
from mmdesk import tenants as tenant_mod  # noqa: E402
from mmdesk.retrieval_shim import search  # noqa: E402

TICKERS = ["NVDA", "MSFT", "AMD", "TSLA", "META", "GOOGL", "AAPL", "AVGO", "PLTR", "MU", "SMCI",
           "NFLX", "AMZN", "INTC", "QQQ"]
QUESTIONS = [
    "Is {t} a buy here, with a stop under support?",
    "I already own {t}. Should I add, hold, or trim?",
    "My position in {t} has doubled. Should I sell half?",
    "How much of my account should one position use?",
    "Am I too late to buy {t} after this run-up?",
    "Should I buy {t} here?",
    "Is {t} too expensive to buy right now?",
    "When should I sell half my position?",
    "What is the three point rule?",
    "How much cash should I hold?",
    "Position sizing by conviction",
    "Risk reward ratio and how it sets size",
    "What makes a stock cheap?",
    "When do I take profits after a run?",
    "Where do I put my stop loss?",
    "Does he trade crypto?",
    "Is this a good setup on {t}?",
    "Would he add to {t} at this price?",
    "Should I wait for a pullback before buying {t}?",
    "Is the reward worth the risk on {t}?",
    "What would make this trade wrong?",
    "Should I chase {t} after the breakout?",
    "How do I know if a stock is overvalued?",
    "What is the money mark line?",
    "Should I hold {t} through earnings?",
    "Is it better to wait in cash or buy {t} now?",
    "How do I size a position in {t}?",
    "At what point do I give up on a trade?",
    "Should I average down on {t}?",
    "Is {t} a good long term hold?",
    "what is the cheat code for risk reward",
    "how do I let my winners run",
    "when is the market too expensive to buy",
    "should I buy on a red day",
    "what does he say about chasing stocks",
    "how important is the chart",
    "should I use leverage",
]
WORD = {"favourable": "favourable", "unfavourable": "unfavourable", "mixed": "undecided"}
LIMIT = {"risk": "the risk budget", "cash": "the stated cash", "conviction": "the score's own cap"}


# ------------------------------------------------------------------ an invented market

class _Grounding:
    def __init__(self, ticker: str, seed: int, drift: float, noise: float, level: float) -> None:
        from mmdesk.standard import Bars

        rng = random.Random(seed)
        closes, price = [], level
        for _ in range(260):
            price *= 1 + drift + rng.gauss(0, noise)
            closes.append(max(1.0, round(price, 2)))
        self.ticker = ticker
        self.bars = Bars(close=closes,
                         open=[round(c * (1 + rng.uniform(-0.012, 0.012)), 2) for c in closes],
                         high=[round(c * (1 + abs(rng.gauss(0, 0.012))), 2) for c in closes],
                         low=[round(c * (1 - abs(rng.gauss(0, 0.012))), 2) for c in closes],
                         dates=[str(date(2025, 2, 17) + timedelta(days=i)) for i in range(260)],
                         source="stub")
        self.fundamentals: dict = {}
        self.sources = [{"field": "daily_bars", "provider": "stub", "rows": 260}]
        self.missing: list = []
        self.errors: list = []
        self.as_of = "2026-03-01T00:00:00+00:00"
        self.last_bar = self.bars.dates[-1]


class _Grounder:
    """Stands in for the market-data provider: the bars are invented, and nothing is fetched."""
    current: _Grounding | None = None

    def ground(self, ticker: str, fundamentals: bool = True) -> _Grounding:
        assert _Grounder.current is not None
        return _Grounder.current


# ------------------------------------------------------------------ the target, in words

def analysis_in_words(card: dict) -> str:
    """What the card's numbers mean, with no numeral in it."""
    lens, std, risk = card.get("lens") or {}, card.get("standard_lens") or {}, card.get("risk") or {}
    verdict = card.get("verdict")
    alert = str(lens.get("alert") or "green")
    if verdict == "pass":
        why = {
            "risk": "No position fits inside the risk budget, so the recommendation is to pass rather than force a size.",
            "cash": "The stated cash does not cover a share, so the recommendation is to pass.",
            "conviction": "The position cap that follows from the score admits no position, so the recommendation is to pass.",
        }.get(str(risk.get("capped_by")),
              f"The {alert} alert posture permits no new exposure at this score, so the recommendation is to pass.")
        size = "No shares are bought, so nothing is risked on this setup."
    else:
        why = {
            "add": "The composite score clears the add threshold and reward-to-risk after costs is at least two to one, so the recommendation is to add.",
            "hold": "The composite score sits in the hold band: the odds are acceptable and no edge justifies adding.",
            "trail": "The composite score is below the hold band and reward-to-risk is poor, so the recommendation is to manage the exit rather than add.",
        }[verdict]
        trend = (std.get("trend") or {}).get("score") or 0
        trend_word = "positive" if trend > 0 else "negative" if trend < 0 else "flat"
        support, measures = std.get("charts_supported", 0), std.get("measures_evaluated") or 3
        share = ("a majority of" if support > measures / 2 else
                 "a minority of" if support < measures / 2 else "about half of")
        why += (f" The conventional read is {WORD.get(std.get('action'), 'undecided')}, with the trend "
                f"{trend_word} and {share} the measures supporting a long.")
        limit = LIMIT.get(str(risk.get("capped_by")), "the score")
        size = (f"Position size follows the score and is limited by {limit}, and at the stop the open "
                f"risk would use {_budget_share(risk)} the stated risk budget.")
    return f"{why} {size}"


def _budget_share(risk: dict) -> str:
    used, budget = risk.get("risk_at_stop"), risk.get("risk_budget")
    try:
        share = float(used) / float(budget)
    except (TypeError, ValueError, ZeroDivisionError):
        return "none of"
    return ("about the whole of" if share > 0.9 else "most of" if share > 0.6
            else "about half of" if share > 0.3 else "a small part of")


def agreement_in_words(card: dict) -> str:
    lens, std = card.get("lens") or {}, card.get("standard_lens") or {}
    bullish = lens.get("action") in ("add", "hold")
    passed = lens.get("action") == "pass"
    read = std.get("action")
    if not (card.get("disagreement") or {}).get("exists"):
        if bullish and read == "favourable":
            return "Both voices read the setup as favourable, which removes an argument but not the risk."
        return "Both voices are negative on this setup."
    if bullish and read == "unfavourable":
        return ("The voices disagree: the reference lens likes the odds while the conventional read is "
                "against it, and the invalidation level, not the score, settles it.")
    if bullish:
        return ("The reference lens likes the odds while the conventional read is undecided; a neutral "
                "tape is not a confirmation.")
    if read == "favourable":
        if passed:
            return ("The conventional read likes the setup, but the alert posture and the score permit no "
                    "new position, so the lens will not size it.")
        return ("The conventional read likes the setup, but no position fits the stated risk budget and "
                "caps, and the budget decides.")
    return "Neither voice is positive: the lens will not size it and the conventional read is undecided."


def falsifier_in_words(card: dict) -> str:
    for text in card.get("falsifiers") or []:
        if text and not any(ch.isdigit() for ch in text) and len(text) >= 30:
            return text
    return "A close beyond the invalidation level invalidates the setup; the stop, not the opinion, decides."


# ------------------------------------------------------------------ one case

def build_case(tenant, rng: random.Random, index: int) -> dict | None:
    """A card the engine computed, the passages the app would cite, and the target in words."""
    from mmdesk.service import AnalyzeRequest

    ticker = rng.choice(TICKERS)
    question = rng.choice(QUESTIONS).format(t=ticker)
    drift = rng.choice([-0.004, -0.002, -0.001, 0.0, 0.001, 0.002, 0.003, 0.004])
    noise = rng.choice([0.008, 0.012, 0.016, 0.022, 0.03])
    _Grounder.current = _Grounding(ticker, index, drift, noise, rng.choice([12.0, 45.0, 120.0, 480.0]))
    request = AnalyzeRequest(
        ticker=ticker, question=question,
        alert=rng.choices(["green", "yellow", "orange", "red"], [5, 4, 2, 1])[0],
        account_equity=rng.choice([5_000, 10_000, 25_000, 50_000, 100_000, 250_000]),
        risk_pct=rng.choice([0.0025, 0.005, 0.0075, 0.01, 0.015]),
        cash_pct=rng.choice([None, None, 0.05, 0.1, 0.2, 0.35, 0.6]),
        slippage_bps=rng.choice([0, 0, 5, 20]),
        commission_per_share=rng.choice([0.0, 0.0, 0.005]),
    )
    card = service._build_response(request, "build", tenant, journal=False)
    hits = search(question, k=4, tenant_id=tenant.id)
    quoted = grounding.quote(hits, question, digit_free=True)
    answer = {
        "stance": card["verdict"],
        "analysis": analysis_in_words(card),
        "lens_opinion": quoted["text"] if quoted else "",
        "agreement": agreement_in_words(card),
        "falsifier": falsifier_in_words(card),
    }
    if any(ch.isdigit() for value in answer.values() for ch in value):
        return None
    # The training input compresses what the app sends at answer time, because the sequence
    # length is what a small card pays for: measured at full length, a step cost 77.6 s and a
    # real run 23 hours. The model's targets only ever talk about the decision fields, so the
    # training input keeps those and drops the rest: the context block (the answers never
    # mention VIX or the curve), the rule citations and exits (URLs and lists the prose never
    # references), and the un-quoted passages cut to a look. The quoted passage stays whole —
    # the lens line quotes it. At runtime the model still receives the full context from
    # `opinion.context_for`, a superset of what it trained on.
    context = opinion.context_for(card, hits)
    quoted_id = quoted["video_id"] if quoted else None
    trimmed = []
    for citation in context["cited_passages"]:
        if citation.get("video_id") == quoted_id:
            trimmed.append(citation)
        else:
            trimmed.append(dict(citation, text=str(citation.get("text") or "")[:120]))
    context["cited_passages"] = trimmed
    context.pop("context", None)
    lens = context.get("lens") or {}
    for heavy in ("exits", "cited_rules"):
        lens.pop(heavy, None)
    context["lens"] = {k: v for k, v in lens.items()
                       if k in ("score_10", "action", "position_pct", "shares", "alert",
                                "capped_by")}
    std = context.get("standard_lens") or {}
    context["standard_lens"] = {k: std.get(k) for k in
                                ("action", "trend", "charts_supported", "charts_against",
                                 "measures_evaluated") if k in std}

    return {
        "messages": [
            {"role": "system", "content": opinion.SYSTEM},
            {"role": "user", "content": json.dumps(context, default=str)},
            {"role": "assistant", "content": json.dumps(answer, ensure_ascii=False)},
        ],
        "meta": {"label": answer["stance"], "kind": "opinion", "question": question, "ticker": ticker,
                 "cited": [h["video_id"] for h in hits], "quoted": bool(quoted)},
    }


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--tenant", required=True)
    ap.add_argument("--n", type=int, default=360)
    ap.add_argument("--seed", type=int, default=11)
    ap.add_argument("--out", default="")
    args = ap.parse_args()

    tenant = tenant_mod.get(args.tenant)
    if tenant is None:
        raise SystemExit(f"unknown tenant {args.tenant!r}")
    service.Grounder = _Grounder
    rng = random.Random(args.seed)
    out_path = Path(args.out) if args.out else ROOT / "data" / args.tenant / "opinion-cases.jsonl"
    out_path.parent.mkdir(parents=True, exist_ok=True)

    # Balanced by drawing until every stance has its quota. Random markets refuse most setups
    # (an alert level withholds exposure, a small account cannot buy one share), and a set that is
    # three quarters "pass" teaches a model to explain only a pass.
    quota = max(1, args.n // 4)
    buckets: dict[str, list[dict]] = {stance: [] for stance in ("add", "hold", "trail", "pass")}
    dropped = 0
    for index in range(args.n * 200):
        if all(len(bucket) >= quota for bucket in buckets.values()):
            break
        case = build_case(tenant, rng, index)
        if case is None:
            dropped += 1
            continue
        if len(buckets[case["meta"]["label"]]) < quota:
            buckets[case["meta"]["label"]].append(case)
    cases = [case for stance in buckets.values() for case in stance]
    rng.shuffle(cases)

    with out_path.open("w", encoding="utf-8") as fh:
        for case in cases:
            fh.write(json.dumps(case, ensure_ascii=False) + "\n")

    from collections import Counter
    labels = Counter(c["meta"]["label"] for c in cases)
    print(f"wrote {len(cases)} cases -> {out_path}" + (f" ({dropped} dropped: a numeral in the target)" if dropped else ""))
    print("stances:", dict(labels))
    print(f"with the author's sentence for the lens: {sum(c['meta']['quoted'] for c in cases)}/{len(cases)}")
    if cases:
        print("\nsample answer:", json.dumps(json.loads(cases[0]["messages"][-1]["content"]), indent=1)[:900])
    return 0 if cases else 2


if __name__ == "__main__":
    raise SystemExit(main())
