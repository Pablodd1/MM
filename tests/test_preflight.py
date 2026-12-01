"""The preflight: what says a demo is ready before anyone opens a browser.

A demo fails in front of a client for reasons nobody checked — a question that gets a refusal, an
index the consent screen has not finished with, a tenant that was never registered. The preflight
exists to find those first. These tests run it as the launcher does, against the synthetic corpus.
"""

from __future__ import annotations

import re
import subprocess
import sys
from pathlib import Path

from conftest import write_index
from sample_corpus import PASSAGES

from mmdesk import retrieval_shim, tenants

ROOT = Path(__file__).resolve().parent.parent
GOOD = "what is the cheat code for risk reward"      # answered by the synthetic corpus
UNANSWERED = "does he use ichimoku clouds"           # a topic it never discusses


def _tenant(tmp_path: Path, questions: str | None, screened: bool = True) -> None:
    """A tenant over the synthetic corpus, with the money talk screened out unless the test wants
    it left in."""
    from mmdesk import consent

    out_dir = tmp_path / "corpus" / "preflight"
    passages = [p for p in PASSAGES if not screened or not consent.screen(p["text"])]
    write_index(out_dir, passages)
    if questions is not None:
        (out_dir / "questions.txt").write_text(questions, encoding="utf-8")
    if tenants.get("preflight") is None:
        tenants.create("preflight", "Preflight")
    conn = tenants._connect()
    try:
        conn.execute("UPDATE tenants SET corpus_dir = ? WHERE id = ?", (str(out_dir), "preflight"))
        conn.commit()
    finally:
        conn.close()
    retrieval_shim.reset_cache()


def _run(*args: str) -> subprocess.CompletedProcess:
    return subprocess.run(
        [sys.executable, str(ROOT / "scripts" / "preflight.py"), "--tenant", "preflight",
         "--skip-market-data", *args],
        capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=180)


def test_a_ready_tenant_says_ready_and_shows_the_quote_behind_each_question(tmp_path):
    _tenant(tmp_path, GOOD)
    result = _run()
    assert result.returncode == 0, result.stdout + result.stderr
    assert "READY — every check passed" in result.stdout
    assert re.search(r"-> \d\d:\d\d:\d\d “", result.stdout), "the stamp and the start of its quote"
    assert "nothing withheld is left" in result.stdout


def test_a_question_the_material_does_not_answer_fails_the_preflight(tmp_path):
    """This is the failure the preflight exists for: a chip a visitor is about to click."""
    _tenant(tmp_path, GOOD + "\n" + UNANSWERED)
    result = _run()
    assert result.returncode == 1
    assert "NOT READY — 1 check(s) failed" in result.stdout
    assert f"{UNANSWERED!r} gets silence" in result.stdout


def test_material_the_consent_screen_has_not_cleaned_is_not_ready(tmp_path):
    """The synthetic corpus has sentences about the author's own money; left in, the preflight
    refuses to call the demo ready."""
    _tenant(tmp_path, GOOD, screened=False)
    result = _run()
    assert result.returncode == 1
    assert "FAIL  consent screen" in result.stdout


def test_without_verified_questions_it_is_ready_but_says_so(tmp_path):
    _tenant(tmp_path, None)
    result = _run()
    assert result.returncode == 0
    assert "WARN  questions" in result.stdout and "generic chips, unverified" in result.stdout


def test_an_unknown_tenant_is_not_ready(tmp_path):
    result = subprocess.run(
        [sys.executable, str(ROOT / "scripts" / "preflight.py"), "--tenant", "nobodyhere",
         "--skip-market-data"],
        capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=60)
    assert result.returncode == 1 and "is not registered" in result.stdout


def test_an_empty_index_file_is_not_ready(tmp_path):
    """A power loss can leave a zero-byte passages.jsonl; that used to pass as READY because
    reading it raises nothing and an empty rows list skipped the material check."""
    out_dir = tmp_path / "corpus" / "preflight"
    out_dir.mkdir(parents=True)
    (out_dir / "passages.jsonl").write_text("", encoding="utf-8")
    if tenants.get("preflight") is None:
        tenants.create("preflight", "Preflight")
    conn = tenants._connect()
    try:
        conn.execute("UPDATE tenants SET corpus_dir = ? WHERE id = ?", (str(out_dir), "preflight"))
        conn.commit()
    finally:
        conn.close()
    result = _run()
    assert result.returncode == 1
    assert "exists but is empty" in result.stdout

