"""What the author's approval does not cover, enforced where his words enter the app.

The approval on record (`docs/CONSENT.md`) covers a person's *published method*: the rules, quoted
with a timestamp. It has never covered the man's own money — what he holds, what he bought, what he
made — and when the owner relayed the approval for the Instagram material (2026-11-28) that was the
one thing set aside.

The two look alike in a transcript, because the method is stated in the first person. "I sell half
when my position doubles" is the method. "I bought ten thousand shares" is his finances. This module
separates them as far as a sentence can be separated by rule:

* ``personal_position`` — a first-person trade, holding or result with something specific in it: a
  figure, a dollar amount, a cashtag. Held by default.
* ``pick`` — a named ticker next to an action verb. Counted and reported, not held, because a
  published pitch is still his published method — until the owner says it is not.

A rule may carry a figure ("I never risk more than a percent of my account") and a lesson may be
taught by example ("let's say I put half a mil in this stock and it doubles"). Neither is a
disclosure, and both are common in this material, so what counts is a first-person *act* on a
*holding* at a *specific occasion* — not merely "I", a number and the word "account".

It is a screen, not a guarantee. It errs towards holding: a rule phrased like a trade may be held by
mistake, which costs one quote, while a disclosure phrased like a rule may slip through. So
everything it holds is written to a review file, and nothing it passes is *spoken* by the app except
as his verbatim sentence.
"""

from __future__ import annotations

import re

from .persona import SENTENCE_RE

CATEGORIES = ("personal_position", "pick")
DEFAULT_HOLD = ("personal_position",)

NUMBER_WORDS = (
    "zero|one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve|thirteen|fourteen|fifteen|"
    "sixteen|seventeen|eighteen|nineteen|twenty|thirty|forty|fifty|sixty|seventy|eighty|ninety|"
    "hundred|thousand|million|couple|few|several"
)
_MONEY = r"(?:shares?|bucks?|dollars?|grand|percent|points?|bag)"
_A_SHARE = r"(?:half|third|quarter|most|all)\s+(?:of\s+my|a\s+(?:mil|million|buck|point|share))"

# Something specific: a numeral, a cashtag, a number in words attached to money, a share of "my".
_FIGURE = re.compile(
    r"\d"
    r"|\$[A-Za-z]{1,6}\b"
    r"|\b(?:" + NUMBER_WORDS + r")(?:[\s-]+(?:" + NUMBER_WORDS + r"))*[\s-]+(?:" + _MONEY + r")\b"
    r"|\b" + _A_SHARE,
    re.IGNORECASE)

_SUBJECT = re.compile(r"\b(?:i|i've|i am|i was|i had|i'm|i will|i shall|i'd|my|me)\b", re.IGNORECASE)

# A first-person act on a particular holding. Present-tense habits ("I sell half when it doubles",
# "I never risk more than a percent") are the method and are deliberately absent from this list.
_ACT = re.compile(
    r"\b(?:i|i've|i am|i was|i had|i'm|i will|i shall|i'd|i'm\s+going\s+to)"
    r"(?:\s+(?:still|just|already|now|currently|also|be))?\s+"
    r"(?:own(?:ed|ing)?|holds?|held|bought|selling|sold|sell(?:ing)?|trimmed|added|loading|shorted|"
    r"covered|averaged|scaled|made|lost|risked|paid|spent|banked|cleared|pocketed|took|got|put|"
    r"getting|backed|jumped|grabbed|went|wanted|picked|ended|started|in|out|long|short|up|down)\b",
    re.IGNORECASE)

# A holding itself, named. "I have a lot of shares" needs no verb from the list above. "average"
# is his cost basis ("my average on that"), never a moving average. A private company he owns is
# a holding no matter how large the words around it are.
_HOLDING = re.compile(
    r"\b(?:shares?|holdings?|positions?|(?<!moving )(?<!day )(?<!days )average|avg|cost\s+basis|"
    r"basis|entry|fill|fills|block\s+trade|private\s+(?:shares?|investments?|compan(?:y|ies)|stakes?|"
    r"business(?:es)?))\b", re.IGNORECASE)

# A disposal of a named, particular holding needs no figure at all: "I will be selling those
# shares", "getting out of that private investment", "selling out of my private shares". The
# subject is optional — "it would be selling out of…" is still his book — but two things must
# hold: the holding is particular (my/that/those, never the generic "the"), and the sale is not
# partial. "Sell half when my position doubles" is the method in its most quotable form, so
# "half", "some" and friends immediately after the verb exempt the sentence.
_SPECIFIC_DISPOSAL = re.compile(
    r"\b(?:i|i'll|i will|i shall|i'm|i am|i've|i intend to|i plan to|i want to|it|that)?"
    r"(?:\s+\w+){0,3}?\s+"
    r"(?:selling|sell|sold|exiting|exit|getting\s+out\s+of|get(?:ting)?\s+rid\s+of|trimming|"
    r"closing)"
    r"(?!\s+(?:half|some|all|part|portions?|most|a\s+few))"
    r"(?:\s+\w+){0,3}?\s+"
    r"(?:that|those|this|my|our)\s+(?:\w+\s+){0,2}?"
    r"(?:shares?|holdings?|positions?|investments?|stakes?|private\w*|compan(?:y|ies)|business\w*)\b",
    re.IGNORECASE)

# "my account", allowing a word or two between: "my whole account", "my average on that". These
# are the method's nouns as often as the man's, so they count only with a marker of a specific
# occasion — a past tense, or a share of "my".
_MINE = re.compile(
    r"\bmy(?:\s+\w+){0,2}?\s+(?:account|portfolio|money|stop|target|trades?|risk|price|cost|"
    r"profits?|losses?|loss|gains?|returns?)\b", re.IGNORECASE)
_OCCASION = re.compile(
    r"\b(?:was|were|had|bought|sold|paid|cost|took|made|lost|got|put|averaged|picked|ended|"
    r"started|went|wanted|another)\b"
    r"|\b" + _A_SHARE,
    re.IGNORECASE)

# A result or a ranking stated without any figure is still his money: "I lost money on it",
# "I made so much money", "my biggest position during the decline".
_RESULT = re.compile(
    r"\b(?:i|i've)\s+(?:made|lost)\s+(?:(?:so\s+much|a\s+lot\s+of|so\s+many)\s+)?"
    r"(?:money|a\s+lot|a\s+fortune|plenty|big)\b"
    r"|\bmy\s+(?:biggest|largest|best|worst|favorite|favourite|most\s+\w+|least\s+\w+)\s+"
    r"(?:position|trade|winner|loser|one|holding|call)\b",
    re.IGNORECASE)

# Where a holding sits in his book, said without a figure: that it ranks among his top few
# positions, or that it is now his largest. The first real reel taught this: the screen held the
# sentence with the purchase amount and let the two ranking sentences after it through.
_RANKING = re.compile(
    r"\b(?:top|number)\s+(?:\d+|" + NUMBER_WORDS + r")(?:\s+\w+)?\s+(?:positions?|holdings?)\b"
    r"|\b(?:it'?s|it\s+is|that'?s)\s+(?:now\s+)?(?:my\s+)?"
    r"(?:number\s+(?:one|two|three)|the\s+(?:biggest|largest|favorite|favourite))\b",
    re.IGNORECASE)

# His private-company stake. In this material "the private shares" are always his — nobody
# else's private stake appears — so any mention of them is his money, whatever the voice.
_PRIVATE_STAKE = re.compile(
    r"\bprivate\s+(?:shares?|investments?|stakes?|compan(?:y|ies)|business(?:es)?|equity|money)\b",
    re.IGNORECASE)

# "Let's say I put half a mil in this stock and it doubles" is the rule taught by example. The
# figure is the only thing it has in common with a disclosure.
_HYPOTHETICAL = re.compile(
    r"\b(?:let'?s\s+say|for\s+example|imagine|suppose|hypothetical(?:ly)?|say\s+i|"
    r"if\s+i\s+(?:had|bought|put))\b", re.IGNORECASE)

# First-person ownership of a holding needs no figure: "I own shares of Anthropic. That's it."
# Negated forms ("I don't own it through the stock market") are not ownership.
_OWNERSHIP = re.compile(
    r"\b(?:i|i've|i'm|i have|i had)(?!\s+(?:don't|do\s+not|never|not))\s+"
    r"(?:own|owns|owned|hold|holds|held)\s+(?:\w+\s+){0,2}?"
    r"(?:shares?|stocks?|positions?|holdings?|stakes?)\b",
    re.IGNORECASE)

# "$WATT" is how a ticker is written on Instagram; in speech it is a capitalised token a few words
# after the verb. Case-sensitive on purpose: "buy the AI names" is a sector, "I" is a pronoun.
_PICK = re.compile(
    r"\$[A-Za-z]{1,6}\b"
    r"|\b(?:buy|sell|load|loading|own|pick|accumulate|bought|sold|short|shorting)"
    r"(?:\s+\w+){0,3}?\s+[A-Z]{2,5}\b")


def categories(sentence: str) -> set[str]:
    """Which kinds of out-of-bounds content a sentence contains; empty when it is the method."""
    text = " ".join(sentence.split())
    if not text:
        return set()
    found: set[str] = set()
    if not _HYPOTHETICAL.search(text):
        figure = bool(_FIGURE.search(text))
        if ((_RESULT.search(text) or _RANKING.search(text)
                or _SPECIFIC_DISPOSAL.search(text) or _PRIVATE_STAKE.search(text)
                or _OWNERSHIP.search(text))
                or (figure and (
                    _ACT.search(text)
                    or (_SUBJECT.search(text) and _HOLDING.search(text))
                    or (_MINE.search(text) and _OCCASION.search(text))))):
            found.add("personal_position")
    if _PICK.search(text):
        found.add("pick")
    return found


def held(sentence: str, hold: tuple[str, ...] = DEFAULT_HOLD) -> set[str]:
    return categories(sentence).intersection(hold)


def screen(text: str, hold: tuple[str, ...] = DEFAULT_HOLD) -> list[dict]:
    """The sentences of a passage that must not be used, each with the reasons."""
    return [
        {"sentence": sentence.strip(), "categories": sorted(held(sentence, hold))}
        for sentence in SENTENCE_RE.split(text or "")
        if sentence.strip() and held(sentence, hold)
    ]
