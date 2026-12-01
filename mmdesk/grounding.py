"""The lens voice of the second opinion: the author's own sentences, or silence.

`/api/opinion` asks for a "lens opinion" — "two to four sentences in the material's voice, grounded
in the cited passages". That rule used to live only in the system prompt. A model that ignored it was
shown as written, and the template — which is what every deployment without a model key actually
serves — answered the panel's whole question with an apology: "No model wrote this line."

Both paths now go through this module:

* :func:`quote` is the lens voice without a model: the run of adjacent sentences in the cited
  passages that best answers the question, verbatim.
* :func:`verified` is the lens voice with one: every sentence the model wrote that is not in the
  cited passages is removed before it reaches the page.

So a lens line is always one of three things — a sentence the author said, in a passage the page
cites with its timestamp; a plain statement that nothing quotable matched; or nothing at all. It is
never a sentence about him that he did not say.

What it will not quote, on either path: a sentence that discloses his own positions
(`mmdesk.consent`). On the model's path only, it will also not quote a sentence with a numeral —
there the rule is the app's, and it exists because a model must not restate a figure. The template
is under no such rule: a quoted figure is his, and it is the figure that makes the rule worth
quoting ("a ten to one risk reward").

The ranking is the lens's own (`persona.best_span`): the question's content words, contiguity, and
silence below a floor of coverage. An earlier version ranked by the card's stance instead, and asked
for a rule it answered with the filler sentence just before the rule.
"""

from __future__ import annotations

import itertools
import re

from retrieval import tokens

from . import consent
from .persona import SENTENCE_RE

MIN_CHARS = 40
MAX_CHARS = 320
MIN_PART = 12      # a sentence shorter than this is an interjection, not something to pair
MIN_MATCH = 25

# What a lens line says when it will not quote. Each states a fact about the passages that matched,
# never a fact about the author's opinion, and none assumes there is an author: the public
# deployment has no material and no persona.
SILENCE_NO_PASSAGE = (
    "No passage in the supplied material matched this question, so the lens says nothing rather "
    "than invent a view."
)
SILENCE_NO_QUOTE = (
    "The passages that matched only share words with the question: none holds a sentence that "
    "addresses it, so the lens says nothing rather than invent a view."
)
SILENCE_FOR_MODEL = (
    "Nothing the model wrote for the lens could be found in the cited passages, so none of it is "
    "shown. The lens says nothing rather than invent a view."
)

# A list of nouns is not something he said *about* anything ("tickers, risk reward, position
# sizing"). A spoken sentence has a pronoun or a verb in it.
_SPOKEN = re.compile(
    r"\b(?:you|your|i|we|it|they|that|this|is|are|was|were|have|has|do|does|don|when|if|the)\b",
    re.IGNORECASE)
_WRAP = "\"'“”‘’-*• "
# Case-folding is not enough: a model that retypes a curly quote or an ellipsis as ASCII has still
# reproduced the sentence.
_MARKS = str.maketrans({"“": "\"", "”": "\"", "’": "'", "‘": "'", "…": "..."})


def sentences(text: str) -> list[str]:
    return [s.strip() for s in SENTENCE_RE.split(text or "") if s.strip()]


def _usable(sentence: str, digit_free: bool) -> bool:
    return (
        len(sentence) >= MIN_PART
        and not (digit_free and any(ch.isdigit() for ch in sentence))
        and not consent.held(sentence)
        and bool(_SPOKEN.search(sentence))
    )


def _runs(passage: str, want: set[str], digit_free: bool) -> list[tuple[str, int, bool, frozenset]]:
    """Every quotable run of one or two *adjacent* sentences: (text, first index, complete, terms).

    Adjacent only. Joining the two best sentences from different places in a passage produces words
    he never said in that order — the same rule `persona.best_span` keeps for the lens.
    """
    parts = sentences(passage)
    ok = [_usable(part, digit_free) for part in parts]
    out: list[tuple[str, int, bool, frozenset]] = []
    for i, single in enumerate(parts):
        if not ok[i]:
            continue
        complete = single.endswith((".", "!", "?"))
        if i + 1 < len(parts) and ok[i + 1]:
            pair = single + " " + parts[i + 1]
            if MIN_CHARS <= len(pair) <= MAX_CHARS:
                out.append((pair, i, complete and parts[i + 1].endswith((".", "!", "?")),
                            frozenset(want & set(tokens(pair)))))
        if MIN_CHARS <= len(single) <= MAX_CHARS:
            out.append((single, i, complete, frozenset(want & set(tokens(single)))))
    return out


# Words that carry nothing of the question. "where do I put my stop loss" is about the stop; a note
# saying the quote never mentions "put" is noise that buries the terms that matter.
_WEAK = frozenset({
    "put", "much", "make", "makes", "use", "using", "way", "thing", "things", "good", "bad",
    "best", "time", "today", "here", "lot", "lots", "need", "want", "know", "does", "did",
})


def _terms(question: str) -> set[str]:
    return set(tokens(question or "")) - _WEAK


def _phrase_hits(question: str, text: str) -> int:
    """How many adjacent word pairs of the question occur as phrases in the run.

    Bag-of-words coverage cannot tell his "I don't like stop loss" from a passage that has "stop
    of business" and "loss of jobs" forty words apart: both cover the words. A passage that keeps
    the question's words *together* is answering the question; one that merely contains them is
    colliding with it. Counting the question's bigrams in the run is that distinction.
    """
    words = [w for w in (question or "").lower().split() if w.isalnum()]
    hay = " ".join((text or "").lower().split())
    return sum(1 for a, b in itertools.pairwise(words) if f"{a} {b}" in hay)


def quote(citations: list[dict] | None, question: str = "",
          digit_free: bool = False) -> dict | None:
    """The sentence run the lens will say, or None when the cited passages hold nothing that answers.

    A run is offered only if it covers at least half of the question's content words; among those,
    the most coverage wins, then the most phrases of the question kept together, then a complete
    sentence, then citation order — so a tie keeps the passage the question actually ranked first,
    and the longer run at the same place.
    """
    want = _terms(question)
    need = (len(want) + 1) // 2
    best: tuple | None = None
    for order, citation in enumerate(citations or []):
        for text, index, complete, covered in _runs(citation.get("text") or "", want, digit_free):
            if len(covered) < need:
                continue
            score = (len(covered), _phrase_hits(question, text), complete, -order, -index)
            if best is None or score > best[0]:
                best = (score, order, text, covered)
    if best is None:
        return None
    _, order, text, covered = best
    source = citations[order]
    return {"text": text, "video_id": source.get("video_id", ""),
            "video_title": source.get("video_title", ""), "stamp": source.get("stamp", ""),
            "url": source.get("url", ""),
            "terms": sorted(covered), "missing": sorted(want - covered)}


def _key(word: str) -> str:
    return word.translate(_MARKS).lower()


def _found(sentence: str, sources: list[list[str]]) -> str | None:
    """His wording of a sentence the model reproduced, or None.

    Matched word for word, ignoring case and whitespace, so what is shown afterwards is the
    passage's own text and not the model's copy of it.
    """
    needle = [_key(word) for word in sentence.split()]
    if not needle or len(" ".join(needle)) < MIN_MATCH:
        return None
    n = len(needle)
    for words in sources:
        for start in range(len(words) - n + 1):
            run = words[start:start + n]
            if [_key(word) for word in run] == needle:
                return " ".join(run)
    return None


def verified(text: str, citations: list[dict] | None = None) -> tuple[list[str], int]:
    """Split a model's lens text into (sentences found in the cited passages, sentences not found).

    Found means the whole sentence occurs in a cited passage, ignoring case and whitespace. A
    paraphrase is not found, however faithful: the point of the lens voice is that it is his
    sentence or it is not shown. What is returned for a found sentence is the passage's wording.
    """
    sources = [(c.get("text") or "").split() for c in citations or []]
    kept: list[str] = []
    dropped = 0
    for raw in sentences(text):
        sentence = raw.strip(_WRAP).rstrip("…").strip(_WRAP)
        match = _found(sentence, sources)
        if match is None:
            dropped += 1
        else:
            kept.append(match)
    return kept, dropped


def silence(citations: list[dict] | None = None, model_wrote: bool = False) -> str:
    if model_wrote:
        return SILENCE_FOR_MODEL
    return SILENCE_NO_QUOTE if citations else SILENCE_NO_PASSAGE
