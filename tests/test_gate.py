"""The demo passcode gate: a hosted deployment answers nothing before the key.

The branded demo carries a real person's published material behind his permission; an open URL
would present his name and his words to anyone who guesses it. With ``MMDESK_DEMO_PASSCODE`` set,
everything - the page, the API, even /health - refuses until the visitor holds the cookie the
entry page sets or the ``X-Demo-Key`` header. Without the variable the gate is inert, which is
why the rest of the suite never notices it.
"""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from mmdesk import service
from mmdesk.gate import COOKIE, _cookie_value

KEY = "correct-horse-battery-demo"


@pytest.fixture
def gated(monkeypatch):
    monkeypatch.setenv("MMDESK_DEMO_PASSCODE", KEY)
    # Starlette reads middleware at startup; a fresh TestClient rebuilds the app stack.
    yield TestClient(service.app)


def test_without_the_variable_the_gate_is_inert():
    import os

    assert not os.environ.get("MMDESK_DEMO_PASSCODE")
    body = TestClient(service.app).get("/").text
    assert "Decision Desk" in body and "/enter" not in body[:200]


def test_nothing_is_served_without_the_key(gated):
    page = gated.get("/", follow_redirects=False)
    assert page.status_code == 307 and page.headers["location"].startswith("/enter?next=")
    # The original address rides along, so a shared link like /?tenant=mm survives entry.
    deep = gated.get("/?tenant=mm", follow_redirects=False)
    assert "next=%2F%3Ftenant%3Dmm" in deep.headers["location"]
    api = gated.post("/api/analyze", json={"ticker": "MSFT"})
    assert api.status_code == 401 and api.json()["error"] == "demo_passcode_required"
    health = gated.get("/health")
    assert health.status_code == 401, "even health keeps quiet behind the gate"


def test_the_entry_page_and_the_cookie_it_sets(gated):
    form = gated.get("/enter")
    assert form.status_code == 200 and "Passcode" in form.text
    assert "Money Mark" not in form.text and "Gomes" not in form.text, \
        "the entry page carries no tenant branding"

    wrong = gated.post("/enter", data={"key": "nope"})
    assert wrong.status_code == 401

    enter = gated.post("/enter", data={"key": KEY}, follow_redirects=False)
    assert enter.status_code == 200
    raw = gated.cookies.get(COOKIE)
    assert raw == _cookie_value(KEY), "the cookie is the hash, never the key itself"
    assert "httponly" in enter.headers.get("set-cookie", "").lower()

    with_cookie = gated.get("/")
    assert with_cookie.status_code == 200 and "Decision Desk" in with_cookie.text


def test_the_header_key_opens_the_api_for_checks(gated):
    r = gated.get("/health", headers={"X-Demo-Key": KEY})
    assert r.status_code == 200 and r.json()["ok"] is True
    bad = gated.get("/health", headers={"X-Demo-Key": "wrong"})
    assert bad.status_code == 401


def test_the_cookie_carries_a_hash_not_the_key(gated):
    gated.post("/enter", data={"key": KEY})
    raw = gated.cookies.get(COOKIE)
    assert raw and raw != KEY and len(raw) == 64
