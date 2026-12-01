# Consent record

**Status:** permission granted verbally by Mark Gomes to the project owner, 2026-11-24.
**Recorded by:** the project owner in conversation; this file is the build's record of that
instruction, not a legal instrument.

## What the approval is understood to cover

- Reference to Mark Gomes by name, and to "Money Mark", in the app and its documentation.
- Use of his **likeness** (face/avatar) in the product.
- Use of a **voice** representation in the product.
- Use of his **published video content** as the corpus behind the rules and citations.

## What it does not cover, and must not be assumed

- **Written terms.** No signed document exists yet. For anything beyond a private demo —
  public launch, sale, or paid access — a short written release should record scope,
  territory, duration, revocation, ownership of the avatar/voice model, and compensation
  (if any). This file should then be updated with its date and location.
- **Voice cloning from what we have.** The repository contains no recordings of his voice,
  and no voice model has been trained. Building one requires him to supply samples and to
  approve the specific use.
- **His opinions as ours.** Approval to use his identity is not approval of every card the
  app produces. The output remains the app's, and the disclaimer says so.
- **Third-party rights.** Videos may contain guests, music, or footage he does not control.

## What changed in the build because of this

| Before | After |
|---|---|
| "unofficial prototype built from public content" | "built with Mark Gomes's permission" |
| "He does not endorse this app" | "Built with his permission; he is not responsible for its output" |
| "not affiliated with Mark Gomes" (README) | "built with Mark Gomes's permission" |
| No avatar, no voice, by policy | Permitted; still **not implemented** (see `docs/archive/ROADMAP.md` P3/P4) |

## Still true regardless of consent

The scores are an unvalidated proxy. The market data is delayed daily bars. The tool is not
investment advice, and permission to use a name does not turn a research tool into a
registered advisory service.

## Update — 2026-11-25: full authorization relayed

The project owner relayed that Mark Gomes gave **full authorization** and asked to be shown the
project. This is recorded the same way as the earlier approval: relayed verbally, by the owner,
not a document signed by Mark.

What it covers, on the owner's account:

- use of his name, likeness, voice and published video content;
- showing him the app, including a hosted demo he can open himself;
- the transcribed corpus backing the demo.

What it still does not cover, because no one has said it does:

- a **written** release, licence or revenue share;
- voice cloning or an avatar built from recordings of him;
- redistribution of third-party material that appears inside his videos (music, clips, guests);
- any claim that he endorses the output, or that the scores are his own ratings.

**Practical consequence:** the repo and a hosted demo are fine to show him. Anything public,
paid or presented as his product still waits for a written instrument.

## Update — 2026-11-28: the Instagram material, with one thing set aside

The project owner relayed that the client approved taking all the information from his Instagram
account, `https://www.instagram.com/moneymarkgomes/`, **aside from the information about the
financial investment**. Recorded the same way as the entries above: relayed verbally, by the
owner, not a document signed by Mark.

What "the financial investment information" means was not spelled out, and the build does not
guess. The first real reel learned settles what is at stake: in thirty seconds he says what he
bought, how much, and where the holding sits in his book. (It is not quoted here, for the same
reason it is not indexed.) The build therefore treats **his own money** —
positions, trades, results, and where a holding ranks — as the thing set aside:

- `mmdesk/consent.py` tells a rule from a disclosure, as far as a sentence can be told apart by
  rule, and the lens voice never quotes the second.
- `scripts/learn_reels.py` withholds such passages from the index by default and writes each one,
  with its reason, to a review file. `--release FILE` lets a named passage back in.
- Published **stock picks** (a named ticker with a call) are counted but kept: a pitch is still
  his published method, until the owner says it is not. `--hold personal_position,pick` withholds
  them too.

**For the owner to confirm with Mark:** which of the two he meant. If he meant the picks as well,
the reels need the wider hold before any of them is indexed.

It is a screen, not a guarantee. It errs towards holding, and everything it holds is written
down so a person can read it.

**Access.** Instagram does not list a profile to a logged-out visitor. This project does not log
in, borrow a session, or present itself as one of Instagram's apps. Reels arrive as the account
owner's own data export, or as links supplied by someone who is logged in; each link is then
read through Instagram's public embed, the page any website is allowed to show.

**Record, 2026-11-29.** The project owner signed in to their own Instagram account in their own
browser and asked for the profile to be read. The walk was read-only: it paged the profile's reel
chain and wrote down each post's address — no liking, following, messaging, or change of any kind
to the account. Of 191 posts, 84 held video and were transcribed; the others are images,
carousels and the author's earlier personal posts. Eleven passages were withheld by the screen
above and sit in the review file.

Nothing here widens what the entries above already exclude: no written release, no voice cloning,
and no claim that he endorses the output.
