"""Completing a tenant's transcripts: finding what is missing and adding it in the same shape.

The lens quoted forty-five of the eighty-two videos in the catalogue. These tests pin what the
completion script must get right on the way to the other thirty-seven: it must notice only what
is missing, cut new transcripts into the same windows the old ones were cut into, write rows of
exactly the old shape, withhold a disclosure, survive one bad video, and never transcribe twice.
"""

from __future__ import annotations

import importlib.util
import json
import sys
from pathlib import Path

import pytest

from mmdesk import corpus as corpus_mod
from mmdesk import tenants

ROOT = Path(__file__).resolve().parent.parent


def _load(name: str, relative: str):
    spec = importlib.util.spec_from_file_location(name, ROOT / relative)
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


complete_mod = _load("complete_transcripts_under_test", "scripts/complete_transcripts.py")
WINDOWING = complete_mod.legacy_windowing()

OLD = [{"video_id": "OLDvideo001", "video_title": "An older video", "start_s": 1737,
        "stamp": "00:28:57", "url": "https://www.youtube.com/watch?v=OLDvideo001&t=1737s",
        "text": "I call it the three point rule. If a stock moves three points down, take some profits."}]
RULE = ("Risk reward is the cheat code of this method, and it is the first thing I look at "
        "before I buy anything at all.")


def _segments(*texts: str, step: float = 6.0) -> list[dict]:
    """Segments six seconds apart, in the shape faster-whisper returns."""
    return [{"start": round(i * step, 2), "end": round((i + 1) * step - 0.3, 2), "text": text}
            for i, text in enumerate(texts)]


# ------------------------------------------------------------------ finding what is missing

def test_the_catalogue_is_read_as_ids_only(tmp_path):
    catalogue = tmp_path / "ids.txt"
    catalogue.write_text("# a comment\nabcDEFghi-j\nabcDEFghi-j\nnot an id\n  \n12345678901\n",
                         encoding="utf-8")
    assert complete_mod.catalogue_ids(catalogue) == ["abcDEFghi-j", "12345678901"]


def test_only_what_the_index_lacks_is_missing(tmp_path):
    tenants.create("completer", "Completer lens")
    out_dir = tmp_path / "corpus" / "completer"
    corpus_mod.write_index(out_dir, OLD)
    conn = tenants._connect()
    try:
        conn.execute("UPDATE tenants SET corpus_dir = ? WHERE id = ?", (str(out_dir), "completer"))
        conn.commit()
    finally:
        conn.close()
    assert complete_mod.missing_ids(tenants.get("completer"), ["OLDvideo001", "NEWvideo002"]) == [
        "NEWvideo002"]


def test_a_tenant_with_no_index_is_missing_everything(tmp_path):
    if tenants.get("emptyone") is None:
        tenants.create("emptyone", "Empty lens")
    conn = tenants._connect()
    try:
        conn.execute("UPDATE tenants SET corpus_dir = ? WHERE id = ?",
                     (str(tmp_path / "nowhere"), "emptyone"))
        conn.commit()
    finally:
        conn.close()
    assert complete_mod.missing_ids(tenants.get("emptyone"), ["NEWvideo002"]) == ["NEWvideo002"]


# ------------------------------------------------------------------ cutting it the same way

def test_new_passages_are_cut_into_the_same_windows_and_the_same_row_shape():
    segments = _segments(*(["Risk reward is the whole method, and I check it first every single time."] * 20))
    rows = complete_mod.passages(segments, "NEWvideo002", "A new video", WINDOWING)

    assert [r["start_s"] for r in rows] == [0, 30, 60, 90]       # 45-second windows, 30 apart
    assert sorted(rows[0]) == sorted(OLD[0]), "a new row has exactly an old row's keys"
    assert rows[1]["url"] == "https://www.youtube.com/watch?v=NEWvideo002&t=30s"
    assert rows[1]["stamp"] == "00:00:30" and rows[1]["video_title"] == "A new video"
    assert rows[0]["text"].startswith("Risk reward is the whole")


def test_a_window_with_almost_nothing_in_it_is_dropped():
    rows = complete_mod.passages(_segments("Okay.", "Right."), "NEWvideo002", "A new video", WINDOWING)
    assert rows == []


# ------------------------------------------------------------------ adding it to the tenant

class _Recorder:
    """Stands in for the transcriber and for YouTube, and remembers what it was asked."""

    def __init__(self, transcripts: dict[str, dict], fail: set[str] | None = None) -> None:
        self.transcripts, self.fail, self.calls = transcripts, fail or set(), []

    def fetch(self, video_id, audio_dir, tool="yt-dlp"):
        return Path(f"{video_id}.webm"), {"title": f"Title of {video_id}", "upload_date": "20261117"}

    def __call__(self, path, model, workdir, language="en", batch_size=0):
        video_id = path.stem
        self.calls.append(video_id)
        if video_id in self.fail:
            raise RuntimeError("youtube refused")
        return self.transcripts[video_id]


@pytest.fixture
def completer(tmp_path):
    out_dir = tmp_path / "corpus" / "completer"
    corpus_mod.write_index(out_dir, OLD, meta={"OLDvideo001": {"title": "An older video",
                                                               "duration": 7342}})
    if tenants.get("completer") is None:
        tenants.create("completer", "Completer lens")
    conn = tenants._connect()
    try:
        conn.execute("UPDATE tenants SET corpus_dir = ? WHERE id = ?", (str(out_dir), "completer"))
        conn.commit()
    finally:
        conn.close()
    return out_dir


def _run(tmp_path, recorder, ids=("NEWvideo002", "NEWvideo003", "BADvideo0004")):
    return complete_mod.complete(
        "completer", list(ids), "youtube-completed", model=None, model_tag="fake/cuda",
        audio_dir=tmp_path / "audio", transcripts_dir=tmp_path / "transcripts",
        workdir=tmp_path / "work", windowing=WINDOWING, transcribe_fn=recorder)


def test_new_transcripts_join_the_index_with_the_older_videos_intact(completer, tmp_path, monkeypatch):
    good = {"segments": _segments(*([RULE] * 10)), "duration": 60.0, "language": "en",
            "language_probability": 0.9}
    recorder = _Recorder({"NEWvideo002": dict(good), "NEWvideo003": dict(good)})
    monkeypatch.setattr(complete_mod, "fetch_audio", recorder.fetch)

    summary = _run(tmp_path, recorder, ids=("NEWvideo002", "NEWvideo003"))

    # A minute of speech is two passages: the windows overlap by fifteen seconds.
    assert (summary["done"], summary["failed"], summary["passages"], summary["held"]) == (2, [], 4, 0)
    rows = corpus_mod.read_rows(completer / "passages.jsonl")
    assert sorted({r["video_id"] for r in rows}) == ["NEWvideo002", "NEWvideo003", "OLDvideo001"]
    assert next(r for r in rows if r["video_id"] == "OLDvideo001")["text"].startswith("I call it")
    meta = json.loads((completer / "video-meta.json").read_text(encoding="utf-8"))
    assert meta["OLDvideo001"]["duration"] == 7342, "the older video's real duration survives"
    assert meta["NEWvideo002"] == {"title": "Title of NEWvideo002", "duration": 60.0,
                                   "synthetic": False}
    saved = json.loads((tmp_path / "transcripts" / "NEWvideo002.json").read_text(encoding="utf-8"))
    assert saved["model"] == "fake/cuda" and saved["title"] == "Title of NEWvideo002"
    assert (tmp_path / "transcripts" / "NEWvideo002.txt").read_text(encoding="utf-8").startswith("[00:00]")
    manifest = json.loads((completer / "sources" / "youtube-completed.manifest.json").read_text(encoding="utf-8"))
    assert [m["video_id"] for m in manifest["items"]] == ["NEWvideo002", "NEWvideo003"]
    assert manifest["items"][0]["words"] == 10 * len(RULE.split())


def test_a_disclosure_is_withheld_and_written_down_with_its_reason(completer, tmp_path, monkeypatch):
    speech = _segments("I bought 500 shares at 7.50 last week.", *[RULE] * 8)
    recorder = _Recorder({"NEWvideo002": {"segments": speech, "duration": 54.0, "language": "en",
                                          "language_probability": 0.9}})
    monkeypatch.setattr(complete_mod, "fetch_audio", recorder.fetch)

    summary = _run(tmp_path, recorder, ids=("NEWvideo002",))

    assert summary["held"] == 1 and summary["passages"] == 1
    held = [json.loads(line) for line in
            (completer / "held" / "youtube-completed.jsonl").read_text(encoding="utf-8").splitlines()]
    assert "500 shares" in held[0]["text"] and held[0]["categories"] == ["personal_position"]
    assert "500 shares" not in (completer / "passages.jsonl").read_text(encoding="utf-8")


def test_one_bad_video_does_not_cost_the_others(completer, tmp_path, monkeypatch):
    good = {"segments": _segments(*([RULE] * 10)), "duration": 60.0, "language": "en",
            "language_probability": 0.9}
    recorder = _Recorder({"NEWvideo002": dict(good), "BADvideo0004": dict(good)}, fail={"BADvideo0004"})
    monkeypatch.setattr(complete_mod, "fetch_audio", recorder.fetch)

    summary = _run(tmp_path, recorder, ids=("NEWvideo002", "BADvideo0004"))

    assert summary["done"] == 1 and summary["failed"] == ["BADvideo0004"]
    assert any(r["video_id"] == "NEWvideo002" for r in corpus_mod.read_rows(completer / "passages.jsonl"))
    manifest = json.loads((completer / "sources" / "youtube-completed.manifest.json").read_text(encoding="utf-8"))
    assert "youtube refused" in manifest["items"][1]["error"]


def test_a_transcript_already_on_disk_is_not_transcribed_again(completer, tmp_path, monkeypatch):
    """A run stopped between saving a transcript and rebuilding the index must not redo the hour
    of transcription that produced it."""
    good = {"segments": _segments(*([RULE] * 10)), "duration": 60.0, "language": "en",
            "language_probability": 0.9}
    recorder = _Recorder({"NEWvideo002": dict(good)})
    monkeypatch.setattr(complete_mod, "fetch_audio", recorder.fetch)
    transcripts = tmp_path / "transcripts"
    complete_mod.save_transcript("NEWvideo002", "Title of NEWvideo002", dict(good, model="earlier/cuda"),
                                 "earlier/cuda", transcripts)

    _run(tmp_path, recorder, ids=("NEWvideo002",))

    assert recorder.calls == [], "it was transcribed in an earlier run"
    saved = next(r for r in corpus_mod.read_rows(completer / "passages.jsonl")
                 if r["video_id"] == "NEWvideo002")
    assert saved["video_title"] == "Title of NEWvideo002"


def test_an_unknown_tenant_is_refused_rather_than_created(tmp_path):
    with pytest.raises(SystemExit, match="unknown tenant"):
        complete_mod.complete("nobodyhere", ["NEWvideo002"], "youtube-completed", None, "fake",
                              tmp_path, tmp_path, tmp_path, WINDOWING, transcribe_fn=_Recorder({}))


def test_an_attempt_that_dies_halfway_never_shrinks_the_source(completer, tmp_path, monkeypatch):
    """Found on the real recovery: each attempt saved only its own videos into the shared
    source, so a later attempt replaced an earlier one's coverage. An attempt must seed its
    rows with what the source already holds for videos outside its own batch."""
    good = {"segments": _segments(*([RULE] * 10)), "duration": 60.0, "language": "en",
            "language_probability": 0.9}
    recorder = _Recorder({"NEWvideo002": dict(good), "NEWvideo003": dict(good),
                          "NEWvideo004": dict(good)})
    monkeypatch.setattr(complete_mod, "fetch_audio", recorder.fetch)

    out_dir = completer
    _run(tmp_path, recorder, ids=("NEWvideo002", "NEWvideo003"))
    rows_after_first = {r["video_id"] for r in
                        corpus_mod.read_rows(out_dir / "passages.jsonl")}

    # A later attempt that only knows NEWvideo004 must not erase 002/003 from the source.
    _run(tmp_path, recorder, ids=("NEWvideo004",))
    rows_after_second = {r["video_id"] for r in
                         corpus_mod.read_rows(out_dir / "passages.jsonl")}

    assert rows_after_first == {"NEWvideo002", "NEWvideo003", "OLDvideo001"}
    assert rows_after_second == {"NEWvideo002", "NEWvideo003", "NEWvideo004", "OLDvideo001"}
