"""The boundary screen: the method against the man's own money.

The approval on record covers a person's published method and not his holdings, trades or results.
Both are stated in the first person, so a sentence has to be told apart from its neighbours by what
it says. These tests pin what is held and — just as important, because a rule with a figure in it is
the method's most quotable form — what is not.

None of the sentences here is anyone's transcript. Several have the shape of ones a real transcript
taught the screen to get right.
"""

from __future__ import annotations

import pytest

from mmdesk import consent


@pytest.mark.parametrize("sentence", [
    "I sell half when my position doubles.",
    "I risk a dollar to make three.",
    "Cash is a position too, and it pays to wait.",
    "If I buy a stock I never chase it.",
    "I never risk more than 1% of my account on a trade.",
    "I keep 20% of my portfolio in cash.",
    "The 200-day moving average is where I told you to buy great companies.",
    "So let's say I put half a mil in this stock and it doubles to a mil.",
    "These are my top ten rules of position sizing.",
    "The number one mistake is buying without a stop.",
])
def test_the_method_stated_in_the_first_person_is_not_held(sentence):
    assert consent.categories(sentence) == set()


@pytest.mark.parametrize("sentence", [
    "I bought 10,000 shares of that one.",
    "I bought ten thousand shares at seven bucks.",
    "I'm still in WXYZ with a 4.20 average.",
    "Over half of my money is in cash right now, earning interest.",
    "It was my biggest position during the decline.",
    "I lost money on that one.",
    "My stop on that was 7.50.",
    "When $XYZW was $7 I backed up the truck.",
    "I already own plenty of this one and I just added another forty thousand shares to it.",
    "So I set up a block trade of twenty thousand shares to add to my position.",
    # The shapes a real reel taught the screen: a purchase with its amount, then the same holding
    # ranked twice without a figure. Only the first was caught.
    "You should not be surprised that I bought another two hundred thousand dollars of the stock.",
    "You all knew it was a top three holding of mine.",
    "It is my number two position now.",
    # Found by asking the finished lens about private shares: three shapes the screen missed one
    # at a time, each caught only after the question surfaced it.
    "I will be selling those shares, though.",
    "I will be getting out of that private investment in the not-too-distant future.",
    "It would be effectively selling out of my private shares by shorting the public shares.",
    "I made so much money and I want to take profits.",
    "I own shares of Anthropic from when it was a private company, not as a public company.",
    "I own shares of Anthropic. That's it.",
])
def test_his_own_money_is_held(sentence):
    assert "personal_position" in consent.categories(sentence)


def test_a_published_pick_is_reported_but_not_held_by_default():
    """A pitch for a ticker is still his published method. It is counted so the owner can decide,
    and held only when the owner says so."""
    sentence = "I like $XYZW here and I am buying more."
    assert consent.held(sentence) == set()
    assert consent.held(sentence, ("personal_position", "pick")) == {"pick"}


def test_the_screen_reports_the_sentence_and_the_reason():
    text = ("I sell half when my position doubles. I bought 500 shares at 7.50 last week. "
            "That is the whole rule.")
    held = consent.screen(text)
    assert [h["sentence"] for h in held] == ["I bought 500 shares at 7.50 last week."]
    assert held[0]["categories"] == ["personal_position"]


def test_an_empty_sentence_holds_nothing():
    assert consent.categories("   ") == set()
