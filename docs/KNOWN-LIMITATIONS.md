# Known limitations

Written from actual runs, not from imagination. Each item says what happens now and what would
fix it.

## 1. The rubric can reward a falling knife

**Observed:** a live MSFT run scored **8/10 ("add")** while the standard lens was *unfavourable
on 2 of 3 measures*. Price was $494 with a 60-bar high of $558, so the mechanical target produced
a 4.1:1 reward/risk, and `reward_risk` scored 10/10.

**Why it matters:** the deeper a stock falls, the further away its old high — so the rubric
rewards more damage with a better score. That is the opposite of risk control, and it is
precisely the failure mode his own method is designed to avoid by reading the chart structure a
formula cannot see.

**Fix (not yet applied):** score reward/risk against the *nearest tested resistance* rather than
the 60-bar high, and cap the R:R contribution when price sits below the 200-day and the trend
score is negative. Until then, treat any `score ≥ 8` that coincides with
`standard_lens.trend.score < 0` as suspect — the card already shows both, which is why the
disagreement block exists.

## 2. Levels are mechanical when the user does not supply them

Support = 20-bar low × 0.995; target = 60-bar high or price + 2×ATR. These are labelled in
`grounding.level_notes` on every card, but they are not chart structure — no volume shelf, no
prior reaction point, no measured move. A real implementation needs P2 chart parsing.

## 3. Market context runs on delayed daily closes

The market-context block (benchmark trend, VIX percentile, yield-curve slope) is built from the
same delayed daily closes as everything else: the VIX figure is the last *close*, not live; the
one-year percentile is over 260 closes; the curve uses Yahoo's ×10 proxies for the ten-year and
the thirteen-week bill until the official Treasury curve replaces them (`docs/PREDICTION-SOURCES.md`
§2.2). Context is labelled as backdrop and feeds no rule, so its delay cannot change a verdict —
but a reader comparing it to a live screen will see yesterday's regime.

## 3a. Intraday mode runs on daily bars

`intraday_supported()` returns False and the card appends a falsifier, but the mode still runs,
which could mislead. It should refuse outright until a real-time feed exists.

## 4. Corpus coverage is partial during transcription

`/health` reports the passage count. An answer built on 121 passages from one video is not the
same product as one built on 130 hours. Any "he would say" claim inherits that thinness, and the
card's confidence stays `low`/`medium` accordingly.

## 5. BM25 retrieval has no synonym handling

"position sizing" finds his words; "how much to put in" may not. There is a refusal path, but no
embeddings yet, so recall is weaker than it should be for a 130-hour corpus. This will produce
false "he has not addressed this" answers.

## 6. The narrative layer, keyed and unkeyed

The digit ban is enforced the same way wherever prose comes from: the whole completion is checked,
whatever keys the model chose (an adapter trained under `reasoning` used to slip past it). The
template fallback labels itself, and so does every model-written passage. What is still true: the
hosted and adapter paths are exercised by the suite with stand-ins, and a keyed live run should be
recorded before claiming model-written output in front of a client.

## 7. No track record

`confidence.calibration` says `uncalibrated`, and it is telling the truth. The journal is empty
of settled entries; nothing here has been scored against outcomes over months. Any performance
implication would be fabricated.

## 8. Tenants are addressed by id, not credentials

There is no login. A tenant id is an address: anyone who knows one can analyse under it, and the
deterministic endpoints are open by design. What is protected: journals (loopback, admin token, or
the per-browser `X-Journal-Id` scope), the tenant roster and adapter routes (loopback or admin
token; on a serverless host, token only), and the adapter gate. Journals have no encryption at
rest. Real multi-user needs auth with the tenant inside the token — see `docs/HANDOVER.md` §7.

## 9. Third-party content

The corpus and transcripts are not in the tree, and `.gitignore` plus `.vercelignore` keep them out
of commits and deploys; a hygiene test fails the suite if local state is ever tracked. Note that
the full transcript index remains retrievable from **git history** (commit `1d67d2c`) — that is an
owner decision recorded in `docs/HANDOVER.md` §11, not something code can fix. The app itself cites
and links rather than reproducing long excerpts.

## 10. Attribution is per tenant, never global

The shipped product names no one: the engine implements a published method and the UI, card and
docs describe it generically. Consent to use a person's name is recorded in `docs/CONSENT.md` and
is rendered only through a tenant's own `attribution` field — a global label would attribute every
tenant's output to one person, which is exactly the claim to avoid. A written release is still
required before any public, paid, or presented-as-theirs use.

## 11. Retrieval: calibrated refusal, uncalibrated relevance (updated 2026-11-24)

The refusal threshold is no longer a guess. `docs/RETRIEVAL-CALIBRATION.md` records the
measurement: at the old `min_score = 4.0`, **nothing was ever refused**, and irrelevant
questions scored higher than relevant ones because BM25 rewards rare-word overlap.

What ships now:

- a **vocabulary gate** — if the question's rarest content word never occurs in any transcript,
  the app refuses and names the word;
- a **score floor of 8** — below it, matched passages are not presented as his view.

Measured on 20 labelled questions: every never-discussed topic refused, every answerable
question served, precision@1 0.82, recall@5 0.82. The gap is real: two of eleven answerable
questions return an off-topic passage (the sell-half and cash rules both surface a company
discussion instead). A cross-encoder reranker is the fix; a bigger threshold is not.

**The cross-encoder reranker is now built — and measured as not yet better (2026-11-27).**
`mmdesk/rerank.py` runs fastembed's ONNX MiniLM cross-encoder (`Xenova/ms-marco-MiniLM-L-6-v2`,
Apache-2.0) as an opt-in layer: `MMDESK_RERANKER=1` reranks BM25's candidate pool and serves
only passages the model scores as actually answering the question. On clean text it separates
sharply — the true sell-half rule scored +6.2 against −2.0 and −11.1 for the decoys. On the
real corpus it does not win: over the golden set, calibrated BM25 holds hit@1 4/11, hit@5 9/11,
while the best rerank variant trades hit@1 5/11 for hit@5 6/11, and the threshold-only variant
drops hit@5 to 6/11. None dominates, so **it ships off by default** and BM25 stays the served
path; `/health` reports which is active. It may earn its place as the corpus grows or the
passages get more structured — the measurement script is the arbiter, not the intuition.

## 12. The journal has no history yet

Grading is implemented and tested: gap fills, intrabar stops, split-adjusted data, corporate
action flags, and horizons that grade only once they have closed. What it does not have is *time*:
no 30/90/180/365-day horizon has elapsed on real calls, so any accuracy claim would be invented,
and none is made.

## 13. The lens voice is only as good as the match (2026-11-28)

The second opinion's lens line is his own sentence from the cited passages or a plain silence.
That makes it honest by construction and only as useful as keyword retrieval. Measured on the
real corpus over 14 questions: 11 quoted, 5 squarely on point (asked where to put a stop, it
returns his own sentence on why he dislikes stop-loss orders, with its timestamp), 3 honest
silences, and 4 quotes that share the question's words without answering it — all four retrieval
misses of the kind §11 records ("when should I sell half my position" finds a company selling half
its assets). The page names the words such a quote leaves out (`lens_grounding.missing`), which is
a label, not a fix. Widening the candidate pool with the card's own hits changed nothing on any of
the 12 questions tried, so it was not shipped.

## 14. The boundary screen is a rule, not a guarantee (2026-11-28)

`mmdesk/consent.py` withholds sentences that disclose the author's own positions. On the 10,810
passages of the approved corpus it holds 763 (7.1%) and leaves 28 with nothing quotable at all. A
sample of what it holds is mostly real disclosures with some false alarms (a prediction he says
he made, next to the year he made it). It misses anything phrased without a figure or a ranking word: the
first real reel taught it two ways of saying where a holding ranks in his book, and it will
miss the next phrasing nobody has written a test for.

Where it applies: to what the lens voice *selects* to say, and to what the reels script indexes.
The list of matched passages on the card still shows each retrieved passage whole, as it always
has.

## 15. Instagram reels cannot be listed without a login (2026-11-28)

A logged-out visitor is served a profile's bio and post count and nothing else. This project does
not log in, borrow a session, or present itself as one of Instagram's apps, so the reels have to
arrive as links or as the owner's export. One public reel was fetched, transcribed and screened
end to end through `scripts/learn_reels.py`. The parser for the owner's data export has only been
exercised on fixtures shaped like the documented export, because no real export has been run yet.

## 16. Layer 2 on a 4 GB laptop: it trains, and it serves slowly (2026-11-28)

The GPU pipeline had never been executed end to end. On 2026-11-28 it was, on an RTX 3050 Laptop
(4 GB, 1.2 GB of it taken by the desktop), with the environment pinned in `requirements-train.txt`:

- **It trains.** Ten steps on a half-billion-parameter base took 69 s and a peak of 1.62 GB of
  video memory. One epoch over 80 cases (8 steps) took 68 s; evaluating its 12 held-out cases took
  116 s, about 9.6 s per case.
- **Running it found four faults**, none of them visible by reading. `--register` could not import
  the registry and had never worked as the docs show it. The report rounded a loss the trainer now
  logs as a string, which would have crashed any run long enough to log one — after the training,
  before the report. Every tenant's report overwrote one fixed file. And two calls were on their
  way out of the library. All four are fixed and under test.
- **One epoch is not a model.** It learned the shape of an answer (twelve of twelve parsed, every
  one digit-free) and not the rule: every answer was "hold", agreement 0.25, and the promotion gate
  refused it — the first time the gate has been exercised by a real candidate.
- **Serving is the slow part.** The adapter server generated at 4.5 tokens per second with its 4-bit
  load and 8.4 with the whole model in 16-bit (`--precision 16bit`; about twice the video memory, so
  for a small base only). A full opinion is 200 to 400 tokens: half a minute when the adapter answers
  well, twice that when it has to be asked again. The app now waits 120 s for a tenant's own adapter
  instead of the 45 s sized for an API.
- **A misbehaving adapter cannot damage a card.** Through the app, the one-epoch adapter wrote prose
  for the narrative and figures for the opinion. Each was asked once more, then replaced by the
  template and labelled as such, with the author's quoted sentence intact.

Not measured: an adapter of any quality on this machine. The 3B base the model card uses does not
fit 4 GB; a 1.5B base was not downloaded, on a line running at 0.4 MB/s. Nor the speed of a larger
GPU with this stack.
