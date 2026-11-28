"""Learn short videos — reels — into a tenant: fetch, transcribe locally, screen, save, index.

The lens only knows what has been transcribed. This is how a set of reels becomes part of it without
a cloud service hearing a word of it: the audio is pulled with ffmpeg, transcribed on this machine
with faster-whisper, and every passage keeps the second it was said at.

Two ways to bring the material in:

``--links FILE``
    reel links, one per line. Each is fetched through Instagram's own public embed — the page any
    website is allowed to show — with no login, no cookies and no other client. Instagram does not
    list a profile to a logged-out visitor, so the links must come from someone who is logged in:
    the account owner, or a list pasted by hand. If Instagram ever answers "login required", the
    reel is recorded as failed and the run says so; nothing tries to get around it.
``--src FOLDER``
    a folder or a zip of video files: the account owner's own data export ("Download your
    information"), or anything saved by hand.

What is held back. A sentence that discloses the author's own positions is not indexed by default
(`mmdesk.consent`). It is written to ``held/<source>.jsonl`` with its reason, so a person can read
it, and ``--release FILE`` names the passages to let back in.

What is saved. The transcripts become one named source under ``corpus/<tenant>/sources/``, with a
manifest per video — where it came from, its caption, when it was posted, what transcribed it — so
the index can be rebuilt and the provenance read back. Nothing under ``corpus/`` is ever committed.

    python scripts/learn_reels.py --tenant mm --links reels-links.txt
    python scripts/learn_reels.py --tenant mm --src "<downloads>\\moneymarkgomes-export"

Needs ``pip install -r requirements-reels.txt`` and ffmpeg on the PATH.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import shutil
import subprocess
import sys
import tempfile
import wave
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from mmdesk import consent  # noqa: E402
from mmdesk import corpus as corpus_mod  # noqa: E402
from mmdesk import tenants as tenant_mod  # noqa: E402

VIDEO_EXT = {".mp4", ".mov", ".m4v", ".webm", ".mkv"}
REEL_URL = re.compile(r"instagram\.com/(?:reel|p|tv)/([A-Za-z0-9_-]+)", re.IGNORECASE)
MAX_CHARS = 900
INITIAL_PROMPT = "Stock Talk Live, tickers, risk reward, position sizing, NYSE, NASDAQ."


@dataclass
class Item:
    """One video to learn, and what is known about where it came from."""
    code: str                       # the reel's shortcode, or the file's name
    path: Path | None = None        # set once the file is on this machine
    url: str = ""
    caption: str = ""
    posted: str = ""                # ISO date, when known
    origin: str = "folder"          # "instagram embed" or "folder"


def _slug(text: str) -> str:
    """A file-name-safe id for a video with no shortcode."""
    clean = re.sub(r"[^A-Za-z0-9_-]+", "-", text).strip("-")[:40]
    return clean or hashlib.sha1(text.encode()).hexdigest()[:11]


# ------------------------------------------------------------------ bringing the material in

def parse_links(text: str) -> list[Item]:
    """Every Instagram reel or post link in a pasted block, de-duplicated, in order.

    A line may carry anything else around the link — a date, a note — and lines that are not
    Instagram links are ignored rather than guessed at.
    """
    seen: set[str] = set()
    items: list[Item] = []
    for code in REEL_URL.findall(text or ""):
        if code in seen:
            continue
        seen.add(code)
        items.append(Item(code=code, url=f"https://www.instagram.com/reel/{code}/",
                          origin="instagram embed"))
    return items


def _export_index(folder: Path) -> dict[str, list[tuple]]:
    """Caption and date per video, from the JSON files in an account's own data export.

    The export's shape has changed before and will again, so nothing is assumed beyond this: a
    JSON file holds objects with a ``uri`` pointing at a media file, and those objects may carry a
    ``title`` (the caption) and a ``creation_timestamp``.
    """
    index: dict[str, list[tuple]] = {}
    for path in sorted(folder.rglob("*.json")):
        try:
            data = json.loads(path.read_text(encoding="utf-8", errors="replace"))
        except (OSError, ValueError):
            continue
        entries = data if isinstance(data, list) else (
            list(data.values()) if isinstance(data, dict) else [])
        for entry in entries:
            if not isinstance(entry, dict) or not isinstance(entry.get("uri"), str):
                continue
            uri = entry["uri"].replace("\\", "/").lstrip("./").lower()
            posted = entry.get("creation_timestamp")
            try:
                posted = datetime.fromtimestamp(float(posted), tz=timezone.utc).date().isoformat()
            except (TypeError, ValueError, OSError, OverflowError):
                posted = ""
            index.setdefault(Path(uri).name, []).append(
                (uri, str(entry.get("title") or "").strip(), str(posted)))
    return index


def _unzip(zip_path: Path, dest: Path) -> None:
    """Unpack a zip into a fresh folder. A member that would land outside it is refused.

    An export zip is a downloaded file: its contents are data, never instructions, and never a
    path to write somewhere else on this machine.
    """
    import zipfile

    dest.mkdir(parents=True, exist_ok=False)
    root = dest.resolve()
    with zipfile.ZipFile(zip_path) as archive:
        for member in archive.infolist():
            target = (dest / member.filename).resolve()
            if not target.is_relative_to(root):
                raise ValueError(f"zip member leaves its folder: {member.filename[:80]}")
        archive.extractall(dest)


def collect_folder(src: Path, workdir: Path) -> list[Item]:
    """Every video under a folder or zip, with its caption and date where they can be found.

    Captions are looked for in three places, best first: a text file beside the video with the same
    name; the export's own JSON (by file name); a ``captions.json`` at the root mapping each file's
    name to ``{"url", "caption", "posted"}``.
    """
    folder = src
    if src.suffix.lower() == ".zip":
        folder = workdir / "unpacked"
        _unzip(src, folder)
    if not folder.is_dir():
        raise SystemExit(f"not a folder or a zip: {src}")
    exported = _export_index(folder)
    captions: dict = {}
    manual = folder / "captions.json"
    if manual.exists():
        try:
            captions = json.loads(manual.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            captions = {}
    items: list[Item] = []
    for path in sorted(p for p in folder.rglob("*") if p.suffix.lower() in VIDEO_EXT):
        note = captions.get(path.name) or captions.get(path.stem) or {}
        caption, posted, url = "", "", ""
        sidecar = path.with_suffix(".txt")
        if sidecar.exists():
            caption = sidecar.read_text(encoding="utf-8", errors="replace").strip()
        code = _slug(path.stem)
        for uri, title, when in exported.get(path.name.lower(), []):
            code, caption, posted = _slug(Path(uri).stem), caption or title, when
            break
        items.append(Item(
            code=code, path=path, url=str(note.get("url") or url or ""),
            caption=str(note.get("caption") or caption), posted=str(note.get("posted") or posted)))
    return items


def _ytdlp(tool: str) -> list[str]:
    """How to reach yt-dlp: the one on the PATH, else the one installed beside this interpreter."""
    if shutil.which(tool):
        return [tool]
    try:
        import yt_dlp  # noqa: F401
    except ImportError as exc:
        raise RuntimeError(
            "yt-dlp is not installed: pip install -r requirements-reels.txt") from exc
    return [sys.executable, "-m", "yt_dlp"]


def fetch(item: Item, raw_dir: Path, tool: str = "yt-dlp", sleep: float = 2.0) -> Item:
    """Download one public reel through Instagram's public embed. No login, no cookies.

    ``platform=web`` restricts yt-dlp to the embed page. Its other clients present themselves as
    Instagram's own mobile apps, which is not something this project does.
    """
    raw_dir.mkdir(parents=True, exist_ok=True)
    template = str(raw_dir / "%(id)s.%(ext)s")
    result = subprocess.run(
        [*_ytdlp(tool), "--no-playlist", "--write-info-json", "--no-simulate", "-f", "b/bv*+ba",
         "--merge-output-format", "mp4", "--extractor-args", "instagram:platform=web",
         "--sleep-requests", str(sleep), "--retries", "1", "--socket-timeout", "20",
         "--no-progress", "-o", template, item.url],
        capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=300,
    )
    if result.returncode != 0:
        tail = " ".join((result.stderr or "").split()[-12:])
        raise RuntimeError(tail or f"{tool} exited {result.returncode}")
    media = next((p for p in sorted(raw_dir.glob(f"{item.code}.*"))
                  if p.suffix.lower() in VIDEO_EXT), None)
    info_path = raw_dir / f"{item.code}.info.json"
    if media is None or not info_path.exists():
        raise RuntimeError("the embed returned no media")
    info = json.loads(info_path.read_text(encoding="utf-8", errors="replace"))
    posted = ""
    if info.get("timestamp"):
        posted = datetime.fromtimestamp(float(info["timestamp"]), tz=timezone.utc).date().isoformat()
    return Item(code=item.code, path=media, url=item.url,
                caption=str(info.get("description") or "").strip(), posted=posted,
                origin="instagram embed")


# ------------------------------------------------------------------ hearing it

def make_model(name: str, device: str = "auto"):
    """A faster-whisper model, on the GPU when that works and on the CPU when it does not."""
    from faster_whisper import WhisperModel

    if device in ("auto", "cuda"):
        try:
            from mmdesk import gpu

            gpu.enable_cuda_dlls()
            if gpu.cuda_available():
                model = WhisperModel(name, device="cuda", compute_type="int8_float16")
                return model, f"{name}/cuda"
        except Exception as exc:  # noqa: BLE001 - the CPU path is always available
            print(f"gpu unavailable ({type(exc).__name__}); using the cpu", file=sys.stderr)
    return WhisperModel(name, device="cpu", compute_type="int8"), f"{name}/cpu"


def _load_wav(path: Path):
    import numpy as np

    with wave.open(str(path), "rb") as fh:
        raw = fh.readframes(fh.getnframes())
    return np.frombuffer(raw, dtype=np.int16).astype(np.float32) / 32768.0


def transcribe(path: Path, model, workdir: Path, language: str = "en") -> dict:
    """Timestamped segments for one video, or a clear error. Never a guess at what was said."""
    workdir.mkdir(parents=True, exist_ok=True)
    wav = workdir / (path.stem + ".wav")
    subprocess.run(
        ["ffmpeg", "-nostdin", "-loglevel", "error", "-y", "-i", str(path),
         "-vn", "-ar", "16000", "-ac", "1", "-sample_fmt", "s16", str(wav)],
        check=True, capture_output=True, timeout=600,
    )
    try:
        segments, info = model.transcribe(
            _load_wav(wav), language=language, vad_filter=True, beam_size=5,
            initial_prompt=INITIAL_PROMPT)
        rows = [{"start": round(s.start, 2), "end": round(s.end, 2), "text": s.text.strip()}
                for s in segments if s.text.strip()]
    finally:
        # The decoded audio is a by-product; the video it came from is the record.
        wav.unlink(missing_ok=True)
    return {"segments": rows, "duration": round(float(info.duration or 0), 1),
            "language": info.language,
            "language_probability": round(float(info.language_probability or 0), 2)}


def windows(segments: list[dict], max_chars: int = MAX_CHARS) -> list[dict]:
    """Group segments into passages of about ``max_chars``, each stamped where it begins.

    A reel is short, so this is usually one passage; a long one is split at a segment boundary so
    a quote is never cut mid-sentence, and each part still points into the video.
    """
    out: list[dict] = []
    start: float | None = None
    parts: list[str] = []
    for seg in segments:
        text = str(seg.get("text") or "").strip()
        if not text:
            continue
        if parts and sum(len(p) for p in parts) + len(text) > max_chars:
            out.append({"start_s": int(start or 0), "text": " ".join(parts)})
            parts = []
            start = None
        if start is None:
            start = float(seg.get("start") or 0)
        parts.append(text)
    if parts:
        out.append({"start_s": int(start or 0), "text": " ".join(parts)})
    return out


# ------------------------------------------------------------------ keeping it

def _title(item: Item, caption: str) -> str:
    line = next((row.strip() for row in caption.splitlines() if row.strip()), "")
    return (line[:120] if line else f"Instagram reel {item.code}")


def learn(tenant_id: str, items: list[Item], source: str, transcribe_fn=transcribe,
          hold: tuple[str, ...] = consent.DEFAULT_HOLD, release: set[str] | None = None,
          raw_root: Path | None = None) -> dict:
    """Transcribe, screen and save every video as one named source; rebuild the tenant's index.

    A video that fails is recorded and skipped: one bad reel must not cost the other hundred and
    eighty. Held passages are written next to the sources with the sentence and its reason.
    """
    if not tenant_mod.TENANT_ID.match(tenant_id):
        raise SystemExit(f"tenant id must be 2-32 lower-case letters, digits, '-' or '_': {tenant_id!r}")
    tenant = tenant_mod.get(tenant_id)
    if tenant is None:
        raise SystemExit(f"unknown tenant {tenant_id!r} — create it first (POST /api/tenants)")
    out_dir = tenant.corpus_path
    release = release or set()
    workdir = (raw_root or ROOT / "reels" / tenant_id) / "work"
    workdir.mkdir(parents=True, exist_ok=True)

    rows: list[dict] = []
    held: list[dict] = []
    manifest: list[dict] = []
    model_tag = ""
    for i, item in enumerate(items, 1):
        entry = {"code": item.code, "url": item.url, "caption": item.caption,
                 "posted": item.posted, "origin": item.origin, "passages": 0, "held": 0,
                 # A pitch names its ticker in the caption more often than in the audio.
                 "pick": "pick" in consent.categories(item.caption)}
        try:
            result = transcribe_fn(item.path, workdir=workdir) if item.path is not None else None
        except Exception as exc:  # noqa: BLE001 - recorded, never fatal to the batch
            entry["error"] = f"{type(exc).__name__}: {str(exc)[:160]}"
            manifest.append(entry)
            print(f"[{i}/{len(items)}] {item.code} FAILED: {entry['error']}", flush=True)
            continue
        if not result or not result["segments"]:
            entry["error"] = "nothing was heard in this file"
            manifest.append(entry)
            continue
        model_tag = result.get("model", model_tag)
        entry.update(duration_s=result["duration"], language=result["language"],
                     language_probability=result["language_probability"],
                     words=sum(len(w["text"].split()) for w in windows(result["segments"])))
        for window in windows(result["segments"]):
            text = window["text"]
            reasons = sorted({c for h in consent.screen(text, hold) for c in h["categories"]})
            key = f"{item.code}#{window['start_s']}"
            if reasons and key not in release:
                entry["held"] += 1
                held.append({"key": key, "video_id": item.code, "start_s": window["start_s"],
                             "stamp": corpus_mod.stamp(window["start_s"]), "url": item.url,
                             "categories": reasons, "sentences": consent.screen(text, hold),
                             "text": text})
                continue
            rows.append({"video_id": item.code, "video_title": _title(item, item.caption),
                         "start_s": window["start_s"], "stamp": corpus_mod.stamp(window["start_s"]),
                         "text": text, "url": item.url, "source": "instagram"})
            entry["passages"] += 1
        manifest.append(entry)
        print(f"[{i}/{len(items)}] {item.code} {result['duration']:.0f}s -> "
              f"{entry['passages']} passages, {entry['held']} held", flush=True)

    # The review file is written whatever happened: a run that indexed nothing is the run whose
    # held passages a person most needs to read.
    held_dir = out_dir / "held"
    held_dir.mkdir(parents=True, exist_ok=True)
    (held_dir / f"{source}.jsonl").write_text(
        "".join(json.dumps(h, ensure_ascii=False) + "\n" for h in held), encoding="utf-8")
    manifest_text = json.dumps({
        "saved_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "transcriber": model_tag, "hold": list(hold), "released": sorted(release),
        "items": manifest}, indent=2, ensure_ascii=False)
    summary = {"tenant": tenant_id, "source": source, "videos": len(items),
               "learned": sum(1 for m in manifest if "error" not in m),
               "failed": sum(1 for m in manifest if "error" in m),
               "passages": len(rows), "held": len(held),
               "held_file": str(held_dir / f"{source}.jsonl")}
    if not rows:
        # No source file, and sources/ is not created: an empty sources folder would make a later
        # rebuild drop the tenant's existing index.
        (held_dir / f"{source}.manifest.json").write_text(manifest_text, encoding="utf-8")
        summary["note"] = "nothing was indexed; every passage was held or unheard"
        return summary

    path = corpus_mod.add_source(
        out_dir, source, rows,
        meta={m["code"]: {"title": _title(Item(code=m["code"], caption=m["caption"]), m["caption"]),
                          "duration": m.get("duration_s", 0), "synthetic": False}
              for m in manifest if "error" not in m},
        title=f"Instagram reels — {source}")
    (path.parent / f"{source}.manifest.json").write_text(manifest_text, encoding="utf-8")
    summary.update(index=corpus_mod.rebuild(out_dir), written=str(path),
                   manifest=str(path.parent / f"{source}.manifest.json"))
    return summary


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--tenant", required=True)
    ap.add_argument("--links", default="", help="text file of public reel links, one per line")
    ap.add_argument("--src", default="", help="folder or zip of video files")
    ap.add_argument("--source", default="instagram-reels",
                    help="name this material is saved under (lower-case, digits, '-', '_')")
    ap.add_argument("--model", default="small", help="faster-whisper model (tiny, base, small, …)")
    ap.add_argument("--device", default="auto", choices=("auto", "cpu", "cuda"))
    ap.add_argument("--language", default="en")
    ap.add_argument("--hold", default=",".join(consent.DEFAULT_HOLD),
                    help=f"categories to withhold for review, comma-separated: {', '.join(consent.CATEGORIES)}")
    ap.add_argument("--release", default="", help="file of passage keys (<code>#<second>) to let back in")
    ap.add_argument("--limit", type=int, default=0, help="learn only the first N (for a trial run)")
    ap.add_argument("--dry-run", action="store_true", help="list what would be learned; transcribe nothing")
    args = ap.parse_args()

    if not args.links and not args.src:
        ap.error("give --links FILE or --src FOLDER")
    hold = tuple(c.strip() for c in args.hold.split(",") if c.strip())
    unknown = [c for c in hold if c not in consent.CATEGORIES]
    if unknown:
        ap.error(f"unknown hold categories: {unknown}")
    release: set[str] = set()
    if args.release:
        release = {line.strip() for line in Path(args.release).read_text(encoding="utf-8").splitlines()
                   if line.strip() and not line.startswith("#")}

    workdir = Path(tempfile.mkdtemp(prefix="mmdesk-reels-"))
    items: list[Item] = []
    if args.src:
        items += collect_folder(Path(args.src), workdir)
    if args.links:
        links = parse_links(Path(args.links).read_text(encoding="utf-8", errors="replace"))
        raw_dir = ROOT / "reels" / args.tenant / "raw" / args.source
        for i, item in enumerate(links, 1):
            try:
                items.append(fetch(item, raw_dir))
            except Exception as exc:  # noqa: BLE001 - a reel Instagram will not serve is reported
                print(f"[{i}/{len(links)}] {item.code} NOT FETCHED: {exc}", flush=True)
    if args.limit:
        items = items[:args.limit]
    if not items:
        print("nothing to learn: no video was found or fetched")
        return 2
    if args.dry_run:
        for item in items:
            print(f"{item.code}  {item.path.name if item.path else '(not fetched)'}  {item.posted}"
                  f"  {item.caption[:60]!r}")
        print(json.dumps({"videos": len(items), "hold": list(hold), "release": sorted(release)}))
        return 0

    model, tag = make_model(args.model, args.device)
    print(f"transcriber: {tag}", flush=True)

    def run(path: Path, workdir: Path) -> dict:
        result = transcribe(path, model, workdir, language=args.language)
        result["model"] = tag
        return result

    summary = learn(args.tenant, items, args.source, transcribe_fn=run, hold=hold, release=release)
    print(json.dumps(summary, indent=2))
    shutil.rmtree(workdir, ignore_errors=True)
    return 0 if summary.get("learned") else 2


if __name__ == "__main__":
    raise SystemExit(main())
