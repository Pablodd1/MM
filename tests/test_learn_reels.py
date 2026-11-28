"""Learning reels into a tenant: what comes in, what is kept back, and what is saved.

The fetch itself is not exercised here — it talks to Instagram — but everything on either side of it
is: reading a pasted list of links, unpacking an owner's export, grouping a transcript into passages,
withholding a disclosure, saving a source, and rebuilding an index that already held another one.
"""

from __future__ import annotations

import importlib.util
import json
import platform
import shutil
import subprocess
import sys
import zipfile
from datetime import datetime, timezone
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


reels = _load("learn_reels_under_test", "scripts/learn_reels.py")

HEARD = {
    "r1": {"segments": [{"start": 0.0, "end": 6.0, "text":
                         "Risk reward is the cheat code. You have to let the winners run."}],
           "duration": 7.0, "language": "en", "language_probability": 0.9, "model": "fake/cpu"},
    "r2": {"segments": [{"start": 0.0, "end": 5.0, "text":
                         "I bought 500 shares at 7.50 last week. Cash is a position too, and it pays to wait."}],
           "duration": 6.0, "language": "en", "language_probability": 0.9, "model": "fake/cpu"},
    "r3": {"segments": [], "duration": 0.0, "language": "en", "language_probability": 0.0},
}


def _heard(path: Path, workdir: Path) -> dict:
    return HEARD[path.stem]


# ------------------------------------------------------------------ bringing the material in

def test_links_are_read_from_a_pasted_block_and_deduplicated():
    pasted = """
    Money Mark reels, newest first
    https://www.instagram.com/reel/Df3FrMwFBHl/      Nov 17
    ig: https://www.instagram.com/p/ABCDEFGHijk/?hl=en
    https://www.instagram.com/reel/Df3FrMwFBHl/
    (not a link)
    """
    items = reels.parse_links(pasted)
    assert [i.code for i in items] == ["Df3FrMwFBHl", "ABCDEFGHijk"]
    assert items[0].url == "https://www.instagram.com/reel/Df3FrMwFBHl/"
    assert items[0].origin == "instagram embed"


def _video(path: Path, payload: bytes = b"not really a video") -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(payload)
    return path


def test_a_folder_is_collected_with_whatever_caption_can_be_found(tmp_path):
    media = tmp_path / "media"
    _video(media / "media" / "reels" / "aaa111.mp4")
    _video(media / "media" / "reels" / "bbb222.mp4")
    (media / "media" / "reels" / "bbb222.txt").write_text("Sidecar caption.", encoding="utf-8")
    (media / "media" / "post_1.json").write_text(json.dumps([
        {"uri": "media/reels/aaa111.mp4", "title": "Export caption.", "creation_timestamp": 1794957363},
        {"uri": "media/posts/photo.jpg", "title": "a photo, not a video"},
    ]), encoding="utf-8")
    (media / "media" / "readme.txt").write_text("not a video", encoding="utf-8")

    items = reels.collect_folder(media, tmp_path / "work")
    by_code = {i.code: i for i in items}

    assert set(by_code) == {"aaa111", "bbb222"}
    assert by_code["aaa111"].caption == "Export caption."
    assert by_code["aaa111"].posted == datetime.fromtimestamp(1794957363, tz=timezone.utc).date().isoformat()
    assert by_code["bbb222"].caption == "Sidecar caption."
    assert by_code["bbb222"].path.name == "bbb222.mp4"


def test_a_zip_is_unpacked_but_a_member_that_escapes_its_folder_is_refused(tmp_path):
    export = tmp_path / "export.zip"
    with zipfile.ZipFile(export, "w") as archive:
        archive.writestr("moneymarkgomes_123/media/reels/ccc333.mp4", b"x")

    items = reels.collect_folder(export, tmp_path / "work-a")
    assert [i.code for i in items] == ["ccc333"] and items[0].path.read_bytes() == b"x"

    evil = tmp_path / "evil.zip"
    with zipfile.ZipFile(evil, "w") as archive:
        archive.writestr("../../escaped.mp4", b"x")
    with pytest.raises(ValueError, match="leaves its folder"):
        reels.collect_folder(evil, tmp_path / "work-b")
    assert not (tmp_path / "escaped.mp4").exists()


def test_segments_are_grouped_into_passages_that_keep_where_they_begin():
    segments = [
        {"start": 0.0, "end": 4.0, "text": "A " * 200},
        {"start": 4.5, "end": 9.0, "text": "B " * 200},
        {"start": 9.5, "end": 12.0, "text": "C " * 300},
    ]
    passages = reels.windows(segments, max_chars=900)
    assert [p["start_s"] for p in passages] == [0, 9]      # A and B fit together; C starts a new one
    assert passages[0]["text"].startswith("A ") and passages[0]["text"].endswith("B")
    assert passages[1]["text"].count("C") == 300


# ------------------------------------------------------------------ saving it into a tenant

OLD = [{"video_id": "YTvid00001", "video_title": "An older video", "start_s": 1737, "text":
        "I call it the three point rule. If a stock moves three points down you should take some profits."}]


@pytest.fixture
def learner(tmp_path):
    """A tenant whose index was written the old way: one video, no sources folder."""
    out_dir = tmp_path / "corpus" / "learner"
    corpus_mod.write_index(out_dir, OLD, meta={"YTvid00001": {"title": "An older video", "duration": 3600}})
    if tenants.get("learner") is None:
        tenants.create("learner", "Learner lens")
    conn = tenants._connect()
    try:
        conn.execute("UPDATE tenants SET corpus_dir = ? WHERE id = ?", (str(out_dir), "learner"))
        conn.commit()
    finally:
        conn.close()
    return out_dir


def _items(*codes: str) -> list:
    return [reels.Item(code=c, path=Path(f"{c}.mp4"),
                       url=f"https://www.instagram.com/reel/{c}/", caption=f"Caption {c}",
                       origin="instagram embed") for c in codes]


def test_learning_keeps_what_was_there_withholds_his_money_and_saves_a_source(learner, tmp_path):
    summary = reels.learn("learner", _items("r1", "r2", "r3"), "instagram-reels",
                          transcribe_fn=_heard, raw_root=tmp_path / "reels")

    assert (summary["learned"], summary["failed"], summary["passages"], summary["held"]) == (2, 1, 1, 1)
    assert summary["index"] == {"passages": 2, "videos": 2}     # the older video and the one reel kept

    rows = {r["video_id"]: r for r in corpus_mod.read_rows(learner / "passages.jsonl")}
    assert rows["YTvid00001"]["text"].startswith("I call it the three point rule"), "the older video survives"
    assert rows["r1"]["url"] == "https://www.instagram.com/reel/r1/" and rows["r1"]["stamp"] == "00:00:00"
    assert "r2" not in rows, "the disclosure is not indexed"

    # Saved so a person can read what was held, and why.
    held = [json.loads(line) for line in
            (learner / "held" / "instagram-reels.jsonl").read_text(encoding="utf-8").splitlines()]
    assert [h["key"] for h in held] == ["r2#0"] and held[0]["categories"] == ["personal_position"]

    # Saved so the provenance can be read back.
    manifest = json.loads((learner / "sources" / "instagram-reels.manifest.json").read_text(encoding="utf-8"))
    assert manifest["transcriber"] == "fake/cpu" and manifest["hold"] == ["personal_position"]
    assert [m["code"] for m in manifest["items"]] == ["r1", "r2", "r3"]
    assert "nothing was heard" in manifest["items"][2]["error"]
    assert manifest["items"][0]["url"] == "https://www.instagram.com/reel/r1/"

    names = sorted(p.name for p in (learner / "sources").iterdir())
    assert "000-existing.jsonl" in names and "instagram-reels.jsonl" in names


def test_the_older_videos_real_duration_is_not_lost_in_the_rebuild(learner, tmp_path):
    """The rows of an old index only imply a duration; its metadata file recorded the real one."""
    reels.learn("learner", _items("r1"), "instagram-reels", transcribe_fn=_heard, raw_root=tmp_path / "reels")
    meta = json.loads((learner / "video-meta.json").read_text(encoding="utf-8"))
    assert meta["YTvid00001"]["duration"] == 3600
    assert meta["r1"] == {"title": "Caption r1", "duration": 7.0, "synthetic": False}


def test_a_released_passage_comes_back_and_rerunning_does_not_duplicate(learner, tmp_path):
    reels.learn("learner", _items("r1", "r2"), "instagram-reels", transcribe_fn=_heard, raw_root=tmp_path / "reels")
    reels.learn("learner", _items("r1", "r2"), "instagram-reels", transcribe_fn=_heard,
                release={"r2#0"}, raw_root=tmp_path / "reels")

    rows = corpus_mod.read_rows(learner / "passages.jsonl")
    assert sorted(r["video_id"] for r in rows) == ["YTvid00001", "r1", "r2"]
    held = (learner / "held" / "instagram-reels.jsonl").read_text(encoding="utf-8")
    assert held == "", "a released passage is no longer listed as held"


def test_a_category_the_owner_did_not_set_apart_is_not_withheld(learner, tmp_path):
    reels.learn("learner", _items("r2"), "instagram-reels", transcribe_fn=_heard,
                hold=(), raw_root=tmp_path / "reels")
    rows = corpus_mod.read_rows(learner / "passages.jsonl")
    assert [r["video_id"] for r in rows] == ["YTvid00001", "r2"]


def test_when_everything_is_held_the_review_file_is_still_written(learner, tmp_path):
    """Found on the first real reel: every passage was held, and the run reported that without
    saving a word of what had been held — the one case where that file matters most."""
    before = (learner / "passages.jsonl").read_bytes()
    summary = reels.learn("learner", _items("r2"), "instagram-reels", transcribe_fn=_heard,
                          raw_root=tmp_path / "reels")

    assert summary["passages"] == 0 and summary["held"] == 1 and "index" not in summary
    held = [json.loads(line) for line in
            (learner / "held" / "instagram-reels.jsonl").read_text(encoding="utf-8").splitlines()]
    assert "500 shares" in held[0]["text"]
    manifest = json.loads((learner / "held" / "instagram-reels.manifest.json").read_text(encoding="utf-8"))
    assert manifest["items"][0]["held"] == 1
    assert not corpus_mod.has_sources(learner), "an empty sources folder would empty the next rebuild"
    assert (learner / "passages.jsonl").read_bytes() == before


def test_an_index_is_never_rebuilt_from_nothing(learner):
    with pytest.raises(ValueError, match="no source files"):
        corpus_mod.rebuild(learner)
    assert len(corpus_mod.read_rows(learner / "passages.jsonl")) == 1


def test_ingest_will_not_silently_replace_an_index_built_from_sources(learner, tmp_path):
    """A tenant that gained a sources folder must not have it overwritten by a plain re-ingest."""
    notes = tmp_path / "notes"
    notes.mkdir()
    (notes / "a.md").write_text("Risk reward is the whole method. Size from the score, never from conviction.", encoding="utf-8")
    reels.learn("learner", _items("r1"), "instagram-reels", transcribe_fn=_heard, raw_root=tmp_path / "reels")
    before = (learner / "passages.jsonl").read_bytes()

    def run(*extra):
        return subprocess.run(
            [sys.executable, str(ROOT / "scripts" / "ingest_corpus.py"), "--tenant", "learner",
             "--src", str(notes), "--out", str(learner), *extra],
            capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=120)

    refused = run()
    assert refused.returncode == 2 and "--source" in refused.stdout
    assert (learner / "passages.jsonl").read_bytes() == before

    added = run("--source", "notes-batch")
    assert added.returncode == 0, added.stdout + added.stderr
    assert "notes-batch.jsonl" in [p.name for p in (learner / "sources").iterdir()]
    assert len(corpus_mod.read_rows(learner / "passages.jsonl")) == 3   # old video + reel + note


# ------------------------------------------------------------------ with the real transcriber

def _tool(name: str) -> bool:
    return shutil.which(name) is not None


def _speak(text: str, wav: Path) -> None:
    """Say something with the Windows system voice. Skipped when there is none."""
    command = [
        "powershell", "-NoProfile", "-Command",
        "Add-Type -AssemblyName System.Speech; "
        "$s = New-Object System.Speech.Synthesis.SpeechSynthesizer; "
        f"$s.SetOutputToWaveFile('{wav}'); $s.Speak('{text}'); $s.Dispose()"]
    last = ""
    for _ in (1, 2):                      # loading the speech assembly is occasionally slow to register
        result = subprocess.run(command, capture_output=True, text=True, timeout=60)
        if result.returncode == 0 and wav.exists():
            return
        last = result.stderr.strip()[-200:]
    pytest.skip(f"this machine has no usable system voice: {last}")


def test_a_spoken_sentence_becomes_a_timestamped_passage(learner, tmp_path):
    """Windows speech → mp4 → ffmpeg → faster-whisper → a passage. The whole chain, once.

    Skipped wherever faster-whisper, ffmpeg or a system voice is missing (CI has none of them).
    """
    if platform.system() != "Windows" or not _tool("ffmpeg"):
        pytest.skip("needs Windows and ffmpeg")
    try:
        import faster_whisper  # noqa: F401
    except ImportError:
        pytest.skip("faster-whisper not installed in this environment")

    said = "Risk reward is the cheat code. You have to let your winners run."
    wav = tmp_path / "said.wav"
    _speak(said, wav)
    folder = tmp_path / "saved"
    folder.mkdir()
    mp4 = folder / "ddd444.mp4"
    subprocess.run(
        ["ffmpeg", "-nostdin", "-loglevel", "error", "-y", "-f", "lavfi", "-i", "color=c=black:s=64x64",
         "-i", str(wav), "-shortest", "-c:v", "libx264", "-c:a", "aac", str(mp4)],
        check=True, capture_output=True, timeout=60)

    model, tag = reels.make_model("tiny.en", "cpu")
    items = reels.collect_folder(folder, tmp_path / "work")

    summary = reels.learn("learner", items, "spoken", transcribe_fn=lambda p, workdir: (
        reels.transcribe(p, model, workdir) | {"model": tag}), raw_root=tmp_path / "reels")

    assert summary["learned"] == 1, summary
    passage = next(r for r in corpus_mod.read_rows(learner / "passages.jsonl") if r["video_id"] == "ddd444")
    assert passage["start_s"] == 0 and "risk reward" in passage["text"].lower()
