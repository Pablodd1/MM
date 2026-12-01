# Demo run sheet

How to show the Decision Desk as "What would Money Mark do?" without anything surprising you in
front of the client. Everything below is verified by `demo.cmd` before the browser opens.

## Before anyone joins — two minutes

1. **Double-click `demo.cmd`** in the repository root. It checks the material, the consent
   screen, every starting question and the market-data provider; prints `READY` or names exactly
   what a visitor would notice; then starts the app and opens the browser on the Money Mark
   tenant. If the app is already running it only checks it and opens the browser.
2. **Leave the black window open.** Closing it stops the demo. Keep the laptop on power and awake.
3. If it prints `NOT READY`, fix the line marked `FAIL` before going on. The usual ones:

   | FAIL says | What it means | What to do |
   |---|---|---|
   | `tenant 'mm' is not registered` | the registry on this machine lost the tenant | re-create it (README, "Showing it as What would Money Mark do?") |
   | `question '…' gets silence` | the material changed under a starting question | edit `corpus/mm/questions.txt`: keep the questions that pass |
   | `… still carry a sentence about the author's own money` | the consent screen has not finished | `python scripts/screen_index.py --tenant mm` |
   | `no bars for NVDA` | the market-data provider is unreachable | check the internet; nothing is estimated, so cards will refuse until it answers |

## The five-minute run, in this order

1. **The page.** "This is a decision-support tool. It computes a position size from rules and
   shows two views of the same trade. The quotes are Mark's own words with the timestamp."
2. **Click the first chip — "where do I put my stop loss" — then Analyse.** The card opens with
   the recommendation in plain English, then *"What Money Mark says"*: his sentence, quoted
   verbatim, with the video and the time. That quote cannot be invented: it is selected from the
   material, never generated.
3. **Ask for a second opinion.** The analysis, his quote, whether the two views agree, and what
   would prove the call wrong. Under a second; no model wrote it, and the page says so.
4. **Market context.** Where the broad market stands today — the benchmark against its long
   average, the fear gauge, the yield curve — fetched and dated, and labelled as backdrop, not a
   signal.
5. **The discipline play.** Set *Market alert* to **orange** and Analyse again. The answer becomes
   **Pass**: the alert is your input, and the app refuses new exposure regardless of how good the
   setup looks. This is the point of the product — the rule beats the story.
6. **Two or three more chips.** Each one is on the verified list, so each gets his real answer.
7. **The journal.** "Every call is recorded and graded against real prices later. No horizon has
   closed yet, so there is no accuracy claim — anywhere."

## Say these. Not those.

**Say:** quotes are verbatim with timestamps; the score is a documented proxy, not a rating by
Mark; sentences about his own holdings and trades are withheld and sit in a review file; the app
never claims to know his positions; it is rule output, not advice.

**Don't:** quote a return, an accuracy or a track record; call it investment advice; say an AI was
"trained on Mark". A trained adapter exists and passed its gate, and it is deliberately **not**
used in this demo: on this laptop it answers in minutes and sometimes invents a figure, where
the quoted sentence is instant and exact.

## If something goes wrong live

- **"unknown tenant"** — the address must end in `?tenant=mm`. `demo.cmd` opens the right one.
- **"no market data"** — the provider did not answer. Say so and retry; the app will not guess.
- **A quote looks off-topic** — the page names the question's words the quote never mentions.
  That is keyword retrieval being honest about its limit; take the next verified chip.
- **The page will not react** — the app window was closed. Run `demo.cmd` again.

## If the laptop reboots or the app dies mid-demo

1. Breathe: nothing is lost. The material, the journal and every recorded call live on this
   machine's disk, not in the app window.
2. Run `demo.cmd` again. It re-checks everything and reopens the browser by itself.
3. If Wi-Fi has not reconnected yet, the market-data check fails. Either wait a moment and
   re-run, or choose **Start anyway**: the page will open, and any card that needs market data
   will say plainly that the provider is unreachable rather than guessing. Do not present that
   state as the product - say "it refuses to estimate without data", which is the point.
4. The public site (mmark-sepia.vercel.app) is a different thing: the generic engine without
   Mark's material. It can demonstrate the maths in a pinch; it is not the branded demo.
5. If the window closed the moment it opened: something else is occupying port 8791 or the
   app failed to start - the window now stays open and shows why. Read the last lines.

## After the demo

The calls made during the demo sit in the journal under the browser's own scope. The preflight's
own checks go to a separate file and are never counted as calls.
