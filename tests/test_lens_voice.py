"""The lens voice of the second opinion: his sentence, or silence.

"What would X do?" is the panel a client reads first. These tests pin what keeps it honest: without
a model, a lens line is a sentence the author actually said, in a passage the page cites, chosen for
the question that was asked; with a model, it is cut down to the sentences that are; and neither
path will quote his own money.

None of the passages here is anyone's transcript; they come from the synthetic corpus in
`tests/sample_corpus.py`. Several have the shape of ones a real transcript got wrong: a rule ranked
below the filler before it, and a holding of his own offered as the answer to "should I add".
"""

from __future__ import annotations

import pytest
from conftest import write_index
from sample_corpus import PASSAGES

from mmdesk import grounding, opinion, tenants

RISK_REWARD = PASSAGES[0]["text"]            # "…the cheat code to what I do…"
CASH = PASSAGES[5]["text"]                   # "Cash is a position too, and it pays to wait."


def _citations(*passages: dict) -> list[dict]:
    return [{"video_id": p["video_id"], "video_title": p["video_id"], "start_s": p["start_s"],
             "stamp": "01:00:00", "url": f"https://example.invalid/{p['video_id']}", "text": p["text"]}
            for p in passages]


def _one(text: str) -> list[dict]:
    return [{"text": text, "video_id": "v", "stamp": "00:00:10"}]


# ------------------------------------------------------------------ the voice without a model

def test_the_quote_answers_the_question_from_a_cited_passage():
    quoted = grounding.quote(_citations(PASSAGES[5], PASSAGES[0]), "what is the cheat code for risk reward")
    assert quoted["text"] in RISK_REWARD
    assert quoted["video_id"] == PASSAGES[0]["video_id"] and quoted["stamp"] == "01:00:00"
    assert quoted["terms"] and quoted["missing"] == []


def test_it_ranks_by_the_question_not_by_the_cards_stance():
    """The first version ranked by stance and answered this with the sentence before the rule."""
    quoted = grounding.quote(_citations(PASSAGES[1]), "what is the three point rule")
    assert "three point rule" in quoted["text"]


def test_the_quote_is_one_or_two_adjacent_sentences_never_a_stitch():
    """The best sentence for "cash" and the best for "risk reward" are not adjacent here, so they
    are never joined into a sentence he did not say."""
    text = ("Cash is a position too, and it pays to wait. Nothing here about that at all, honestly. "
            "Risk reward is the whole method, and I check it before anything else.")
    quoted = grounding.quote(_one(text), "cash position risk reward whole method")["text"]
    assert quoted in text
    assert not quoted.startswith("Cash is a position too, and it pays to wait. Risk reward")


def test_a_quoted_figure_is_his_and_only_a_model_is_barred_from_it():
    text = "You have a 10 to 1 risk reward ratio in the scenario I just gave you."
    assert grounding.quote(_one(text), "risk reward ratio")["text"] == text
    assert grounding.quote(_one(text), "risk reward ratio", digit_free=True) is None


def test_nothing_quotable_means_no_quote_rather_than_a_paraphrase():
    for text in ("Talk Live, tickers, risk reward, position sizing, NYSE, NASDAQ.",
                 "I bought 500 shares at 7.50 and sold at 12."):
        assert grounding.quote(_one(text), "risk reward position sizing shares") is None
    assert "share words" in grounding.silence(_one("x"))
    assert "no passage" in grounding.silence([]).lower()
    assert "model wrote" in grounding.silence(_one("x"), model_wrote=True)


def test_a_run_must_cover_half_the_question():
    """The energy-assets sentence carries "sell" and "half" but not "position". Two of the question's
    terms is the floor: it is offered at two of four, and it is silence at two of five."""
    text = "They should take half of their energy assets and sell them to fund the other half."
    assert grounding.quote(_one(text), "when should I sell half my position today") is not None
    assert grounding.quote(_one(text), "when should I sell half my position tomorrow morning") is None


def test_his_own_positions_are_not_volunteered_by_the_lens():
    """The citations are whatever the question retrieved; the lens picks only what it may say."""
    text = ("I already own plenty of this one and I just added forty thousand shares to it. "
            "If your position has doubled you can sell half and put that money in your pocket.")
    quoted = grounding.quote(_one(text), "should I add to my position or sell half")
    assert quoted["text"] == ("If your position has doubled you can sell half and put that money "
                              "in your pocket.")


def test_without_a_question_the_first_quotable_run_is_used():
    assert grounding.quote(_citations(PASSAGES[5]), "")["text"] in CASH


def test_a_word_that_carries_nothing_is_not_reported_as_missing():
    """The page reported that an answer about the stop itself never mentioned "put"."""
    text = "I do not set a stop loss order, because the exit should be a decision and not a trigger."
    quoted = grounding.quote(_one(text), "where do I put my stop loss")
    assert quoted["missing"] == []


# ------------------------------------------------------------------ the voice with a model

def test_a_model_sentence_not_in_the_passages_is_removed_and_the_rest_kept_in_his_wording():
    kept, dropped = grounding.verified(
        "risk reward charts are the cheat code. THAT is the cheat code to what I do. "
        "He would buy this one right now.",
        _citations(PASSAGES[0]))
    assert kept == ["That is the cheat code to what I do."]   # his casing, not the model's
    assert dropped == 2


def test_a_paraphrase_however_faithful_is_not_shown():
    kept, dropped = grounding.verified("Risk reward charts are the key to everything he does.",
                                       _citations(PASSAGES[0]))
    assert kept == [] and dropped == 1


def _stub_model(monkeypatch, content: str) -> list:
    """A hosted model that answers with `content`. Returns the calls it saw."""
    import httpx

    calls: list = []

    class Reply:
        status_code = 200

        def raise_for_status(self):
            return None

        def json(self):
            return {"choices": [{"message": {"content": content}}]}

    def fake_post(url, headers=None, json=None, timeout=None, **kwargs):
        calls.append(dict(json, _timeout=timeout))
        return Reply()

    monkeypatch.setattr(httpx, "post", fake_post)
    monkeypatch.setenv("MMDESK_LLM_KEY", "xai-" + "1" * 20)
    monkeypatch.setenv("MMDESK_ALLOW_CLOUD_LLM", "1")
    return calls


CARD = {"instrument": "STUB", "mode": "swing", "verdict": "add", "question": "is this a buy",
        "lens": {"action": "add", "score_10": 9}, "standard_lens": {"action": "favourable"},
        "risk": {}, "disagreement": {}, "falsifiers": ["A close below the stop."]}


def test_the_opinion_shows_only_the_lens_sentences_that_are_in_the_citations(monkeypatch):
    import json

    reply = json.dumps({
        "stance": "add",
        "analysis": "The odds are strong and the trend agrees.",
        "lens_opinion": "That is the cheat code to what I do. He loves this stock and is buying it himself.",
        "agreement": "The two voices agree.",
        "falsifier": "A close below the invalidation level.",
    })
    _stub_model(monkeypatch, reply)

    out = opinion.opinion(CARD, _citations(PASSAGES[0]), tenant=None)

    assert out["lens_opinion"] == "That is the cheat code to what I do."
    assert out["lens_grounding"] == {"kind": "model", "kept": 1, "dropped": 1}
    assert out["analysis"].startswith("The odds are strong"), "the other voices are untouched"


def test_a_lens_text_that_is_entirely_invented_becomes_silence(monkeypatch):
    import json

    reply = json.dumps({"stance": "add", "analysis": "The odds are strong.",
                        "lens_opinion": "He would back up the truck on this one.",
                        "agreement": "They agree.", "falsifier": "A close below the stop."})
    _stub_model(monkeypatch, reply)

    out = opinion.opinion(CARD, _citations(PASSAGES[0]), tenant=None)

    assert out["lens_opinion"] == grounding.SILENCE_FOR_MODEL
    assert out["lens_grounding"]["kept"] == 0 and out["lens_grounding"]["dropped"] == 1
    assert out["lens_grounding"]["kind"] == "silence"


def test_a_model_that_invents_its_lens_line_cannot_make_it_worse_than_no_model(monkeypatch):
    """With a model active the template is not used. Without a floor, a model that invented its
    lens line would have replaced the verbatim quote with silence."""
    import json

    asked = dict(CARD, question="what is the cheat code for risk reward")
    reply = json.dumps({"stance": "add", "analysis": "The odds are strong.",
                        "lens_opinion": "He would back up the truck on this one.",
                        "agreement": "They agree.", "falsifier": "A close below the stop."})
    _stub_model(monkeypatch, reply)

    out = opinion.opinion(asked, _citations(PASSAGES[0]), tenant=_Tenant())

    assert out["lens_opinion"] in RISK_REWARD, "the lookup's quote is the floor"
    assert out["lens_grounding"]["kind"] == "quote" and out["lens_grounding"]["dropped"] == 1
    assert out["analysis"] == "The odds are strong.", "the model still wrote the other voices"
    assert out["generated_by"] == "adapter mm"


def test_an_adapter_trained_on_the_decision_schema_leaves_the_quote_in_place(monkeypatch):
    """That schema has no lens line at all, so nothing is dropped and nothing is invented."""
    import json

    reply = json.dumps({"stance": "add", "reasoning": "The odds are strong.",
                        "falsifier": "A close below the stop."})
    _stub_model(monkeypatch, reply)

    out = opinion.opinion(dict(CARD, question="what is the cheat code for risk reward"),
                         _citations(PASSAGES[0]), tenant=_Tenant())

    assert out["lens_opinion"] in RISK_REWARD
    assert out["lens_grounding"]["kind"] == "quote" and out["lens_grounding"]["dropped"] == 0
    assert out["analysis"] == "The odds are strong."


class _Tenant:
    """A tenant with an active adapter, as the registry hands it to the opinion layer."""
    id = "mm"
    active_adapter = {"status": "active", "path": "models/mm", "base_url": "http://127.0.0.1:8899/v1",
                      "model": "mm-lens", "key": "local"}


REPLY = {"stance": "add", "analysis": "The odds are strong.",
         "lens_opinion": "That is the cheat code to what I do.",
         "agreement": "They agree.", "falsifier": "A close below the stop."}


def test_an_adapter_is_asked_deterministically_with_room_for_every_voice(monkeypatch):
    import json

    calls = _stub_model(monkeypatch, json.dumps(REPLY))

    out = opinion.opinion(CARD, _citations(PASSAGES[0]), tenant=_Tenant())

    assert out["generated_by"] == "adapter mm"
    assert calls[0]["temperature"] == 0.0, "one voice, asked the same way every time"
    assert calls[0]["max_tokens"] == 400, "the local server's default of 220 cut the answer off"
    assert calls[0]["_timeout"] == 120.0, "an API's timeout was too short for a laptop GPU"


def test_a_hosted_model_keeps_its_sampling_and_also_gets_room(monkeypatch):
    import json

    calls = _stub_model(monkeypatch, json.dumps(REPLY))

    opinion.opinion(CARD, _citations(PASSAGES[0]), tenant=None)

    assert calls[0]["temperature"] == 0.3 and calls[0]["max_tokens"] == 400
    assert calls[0]["_timeout"] == 45.0, "a hosted model keeps the timeout sized for it"


def test_the_context_a_model_sees_is_the_card_and_the_cited_passages():
    context = opinion.context_for(CARD, _citations(PASSAGES[0], PASSAGES[5], PASSAGES[1], PASSAGES[2],
                                                   PASSAGES[3]))
    assert context["computed_verdict"] == "add"
    assert [p["video_id"] for p in context["cited_passages"]] == ["vid-rules", "vid-market",
                                                                 "vid-rules", "vid-rules"]
    assert set(context["cited_passages"][0]) == {"video_id", "stamp", "text"}


# ------------------------------------------------------------------ through the endpoint

@pytest.fixture
def quoted_tenant(tmp_path, stub_market):
    index = write_index(tmp_path / "corpus", PASSAGES)
    if tenants.get("quote") is None:
        tenants.create("quote", "Quoting lens")
    conn = tenants._connect()
    try:
        conn.execute("UPDATE tenants SET corpus_dir = ? WHERE id = ?", (str(index.parent), "quote"))
        conn.commit()
    finally:
        conn.close()
    from mmdesk import retrieval_shim

    retrieval_shim.reset_cache()
    return "quote"


def test_the_card_carries_the_lens_quote_for_the_page(quoted_tenant):
    """The point-of-view block renders from the card itself, without the ask button."""
    from fastapi.testclient import TestClient

    from mmdesk import service

    # AAPL, not the stub ticker: the card searches question + ticker, and the synthetic corpus
    # has no word "stub" — the vocabulary gate would refuse the whole search.
    body = TestClient(service.app).post(
        "/api/analyze", json={"ticker": "AAPL", "question": "what is the cheat code for risk reward"},
        headers={"X-Tenant": quoted_tenant}).json()

    quote = body["lens_quote"]
    assert quote and quote["text"]
    assert any(quote["text"] in c["text"] for c in body["corpus_hits"]),         "the card's quote must come from a passage the card shows"


def test_without_a_model_the_second_opinion_answers_in_his_words(quoted_tenant):
    from fastapi.testclient import TestClient

    from mmdesk import service

    body = TestClient(service.app).post(
        "/api/opinion", json={"ticker": "STUB", "question": "what is the cheat code for risk reward"},
        headers={"X-Tenant": quoted_tenant}).json()

    assert body["generated_by"].startswith("deterministic template")
    assert body["lens_grounding"]["kind"] == "quote"
    assert any(body["lens_opinion"] in c["text"] for c in body["citations"]), \
        "the lens line must be inside a passage the page cites"
    assert body["lens_grounding"]["missing"] == []


def test_a_question_the_material_does_not_answer_is_silence_not_a_guess(quoted_tenant):
    from fastapi.testclient import TestClient

    from mmdesk import service

    body = TestClient(service.app).post(
        "/api/opinion", json={"ticker": "STUB", "question": "does he use ichimoku clouds"},
        headers={"X-Tenant": quoted_tenant}).json()

    assert body["lens_grounding"]["kind"] == "silence"
    assert "No passage" in body["lens_opinion"]


# --------------------------------------------------------- questions about the author himself

def test_a_question_about_the_author_meets_his_intro_not_a_viewer_comment(tmp_path):
    """Mark's own first test: he asked the demo about Mark. The word "Mark" appears throughout
    viewer comments addressed to him, and keyword retrieval quoted one of those as his answer.
    A question whose only content is the author's name is rerouted to his self-introduction."""
    from mmdesk import retrieval_shim

    passages = [
        {"video_id": "introvid0001", "start_s": 190,
         "text": "We got Money Mark. We got Stock Talk Live. Welcome to another big show."},
        {"video_id": "viewervid02", "start_s": 30,
         "text": "Mark, inbox me bro, it's all your last performance man, let's talk."},
    ]
    index = write_index(tmp_path / "corpus", passages)
    if tenants.get("authq") is None:
        tenants.create("authq", "Author lens")
    conn = tenants._connect()
    try:
        conn.execute("UPDATE tenants SET corpus_dir = ? WHERE id = ?", (str(index.parent), "authq"))
        conn.commit()
    finally:
        conn.close()
    retrieval_shim.reset_cache()

    hits = retrieval_shim.search("what does mark do", k=5, tenant_id="authq")
    assert hits and "inbox me bro" not in hits[0]["text"], "a viewer comment is not his answer"
    assert "Stock Talk Live" in hits[0]["text"]
    quoted = grounding.quote(hits, "what does mark do")
    assert quoted and "Stock Talk Live" in quoted["text"] and quoted["missing"] == []


# ------------------------------------------------------------------ the card as a novice meets it

def test_the_verdict_said_in_plain_english_is_in_the_api_itself(quoted_tenant):
    """The Recommendation line lived only in the page's rendering; the JSON carried a bare
    verdict word a non-trader cannot read."""
    from fastapi.testclient import TestClient

    from mmdesk import service

    body = TestClient(service.app).post(
        "/api/analyze", json={"ticker": "AAPL", "question": "what is the cheat code for risk reward"},
        headers={"X-Tenant": quoted_tenant}).json()

    assert body["recommendation"].startswith(("Add", "Hold", "Trail", "Pass", "Trim"))
    assert not any(ch.isdigit() for ch in body["recommendation"])


def test_the_cards_quote_is_ranked_for_the_question_not_the_ticker(quoted_tenant, tmp_path):
    """A passage that stuffed the ticker and one word of the question used to outrank his real
    answer, because the search query was question + ticker. The pool is now ranked for the
    question first, and the quote must be one of the passages the card shows."""
    from conftest import write_index
    from fastapi.testclient import TestClient

    from mmdesk import service

    passages = [
        {"video_id": "trapvid0001", "start_s": 10,
         "text": "NVDA NVDA NVDA. This leads to the stop of business operations, and that stop in "
                 "business causes the loss of jobs everywhere, which is what we said before."},
        {"video_id": "rightvid0002", "start_s": 20,
         "text": "I don't like stop loss. I don't like anything that the day traders do, okay?"},
    ]
    write_index(tmp_path / "corpus2", passages)
    from mmdesk import retrieval_shim, tenants

    conn = tenants._connect()
    try:
        conn.execute("UPDATE tenants SET corpus_dir = ? WHERE id = ?",
                     (str(tmp_path / "corpus2"), "quote"))
        conn.commit()
    finally:
        conn.close()
    retrieval_shim.reset_cache()

    # "what about" rather than "where do I put": on a two-passage corpus the word "put" occurs
    # nowhere, and the vocabulary gate would (rightly) refuse the whole search.
    body = TestClient(service.app).post(
        "/api/analyze", json={"ticker": "NVDA", "question": "what about stop loss"},
        headers={"X-Tenant": "quote"}).json()

    assert "I don't like stop loss" in body["lens_quote"]["text"]
    assert any("I don't like stop loss" in c["text"] for c in body["corpus_hits"])

