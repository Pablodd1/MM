"""Complete a tenant's transcripts: the videos its catalogue lists that its corpus does not hold.

The lens quoted forty-five of the eighty-two videos in the catalogue. The other thirty-seven had
never been transcribed, so on anything he said only in those he appeared silent. This finds what
is missing, fetches the audio, transcribes it on this machine, cuts it into the same windows the
rest of the corpus was cut into (`legacy/build_index.py`), screens it, and saves it as one named
source.

What is saved, and where: the transcripts under ``transcripts/<id>.json`` and ``.txt``; the
passages under ``corpus/<tenant>/sources/<source>.jsonl`` with a manifest per video; what the
consent screen withholds under ``corpus/<tenant>/held/<source>.jsonl``. The index is rebuilt
after every video, so the lens improves as the job runs.

Resumable: a video whose transcript exists is skipped, so the job can be stopped and started
again. Nothing under transcripts/ or corpus/ is ever committed.

    python scripts/complete_transcripts.py --tenant mm --catalogue legacy/video-ids.txt --dry-run
    python scripts/complete_transcripts.py --tenant mm --catalogue legacy/video-ids.txt \\
        --cuda-lib trainenv/Lib/site-packages/torch/lib
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from mmdesk import consent  # noqa: E402
from mmdesk import corpus as corpus_mod  # noqa: E402
from mmdesk import tenants as tenant_mod  # noqa: E402
from mmdesk.media import find_media, legacy_windowing, make_model, transcribe, ytdlp_command  # noqa: E402

VIDEO_ID_PATTERN = r"^[A-Za-z0-9_-]{11}$"
BATCH = 8


def catalogue_ids(path: Path) -> list[str]:
    """The video ids a catalogue lists, in order, without repeats. Comment lines are ignored."""
    import re

    ids: list[str] = []
    for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
        line = line.strip()
        if line and not line.startswith("#") and re.match(VIDEO_ID_PATTERN, line):
            ids.append(line)
    return list(dict.fromkeys(ids))


def missing_ids(tenant, ids: list[str]) -> list[str]:
    """Catalogue ids with no passage in this tenant's index."""
    have = ({r["video_id"] for r in corpus_mod.read_rows(tenant.passages_file)}
            if tenant.has_corpus else set())
    return [video for video in ids if video not in have]


def fetch_audio(video_id: str, audio_dir: Path, tool: str = "yt-dlp") -> tuple[Path, dict]:
    """The audio of one public YouTube video and what YouTube says about it. No login."""
    audio_dir.mkdir(parents=True, exist_ok=True)
    media = find_media(audio_dir, video_id)
    url = f"https://www.youtube.com/watch?v={video_id}"
    info_path = audio_dir / f"{video_id}.info.json"
    if media is None:
        subprocess.run(
            # The smallest audio stream, in small ranged chunks. Speech is resampled to 16 kHz
            # before transcription, so a high-bitrate stream buys nothing but a download YouTube
            # throttles: the heavy stream stalled for a day on three files, this one fetches.
            [*ytdlp_command(tool), "-f", "worstaudio/bestaudio", "--http-chunk-size", "1M",
             "--no-playlist", "--write-info-json", "--no-simulate", "--socket-timeout", "30",
             "--retries", "5", "--no-progress", "-o", str(audio_dir / "%(id)s.%(ext)s"), url],
            check=True, capture_output=True, text=True, encoding="utf-8", errors="replace",
            timeout=3600,
        )
        media = find_media(audio_dir, video_id)
    if media is None:
        raise RuntimeError("no audio could be fetched")
    if not info_path.exists():
        # Audio already on disk from an earlier run: ask YouTube only for the facts.
        subprocess.run(
            [*ytdlp_command(tool), "--skip-download", "--no-playlist", "--write-info-json",
             "--no-simulate", "--socket-timeout", "30", "-o", str(audio_dir / "%(id)s.%(ext)s"),
             url],
            check=False, capture_output=True, text=True, encoding="utf-8", errors="replace",
            timeout=300,
        )
    info: dict = {}
    if info_path.exists():
        try:
            info = json.loads(info_path.read_text(encoding="utf-8", errors="replace"))
        except ValueError:
            info = {}
    return media, info


def save_transcript(video_id: str, title: str, result: dict, model_tag: str,
                    out_dir: Path) -> Path:
    """The transcript in the form the first forty-five were kept: JSON with segments, and text."""
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / f"{video_id}.json").write_text(json.dumps({
        "video_id": video_id, "title": title, "model": model_tag,
        "duration": result["duration"], "language": result["language"], "segments": result["segments"],
    }, indent=1), encoding="utf-8")
    lines = [f"[{int(s['start'] // 60):02d}:{int(s['start'] % 60):02d}] {s['text']}"
             for s in result["segments"]]
    (out_dir / f"{video_id}.txt").write_text("\n".join(lines), encoding="utf-8")
    return out_dir / f"{video_id}.json"


def load_transcript(video_id: str, out_dir: Path) -> dict | None:
    path = out_dir / f"{video_id}.json"
    if not path.exists():
        return None
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def passages(segments: list[dict], video_id: str, title: str, windowing) -> list[dict]:
    """Index rows in the shape the rest of the corpus has: one per time window."""
    rows = []
    for window in windowing.passages(segments):
        text = " ".join(s["text"] for s in window["segments"]).strip()
        if len(text.split()) < 8:
            continue
        rows.append({
            "video_id": video_id, "video_title": title,
            "start_s": round(float(window["start"])),
            "stamp": windowing.stamp(window["start"]),
            "url": f"https://www.youtube.com/watch?v={video_id}&t={int(window['start'])}s",
            "text": text,
        })
    return rows


def complete(tenant_id: str, ids: list[str], source: str, model, model_tag: str, audio_dir: Path,
             transcripts_dir: Path, workdir: Path, windowing,
             hold: tuple[str, ...] = consent.DEFAULT_HOLD, transcribe_fn=transcribe) -> dict:
    """Fetch, transcribe and index every video in `ids`, rebuilding the index after each one."""
    tenant = tenant_mod.get(tenant_id)
    if tenant is None:
        raise SystemExit(f"unknown tenant {tenant_id!r}")
    out_dir = tenant.corpus_path
    # Seed with the rows this source name already holds for videos NOT in this batch. The
    # source file is replaced on save, so without this, an attempt that dies halfway would
    # shrink the tenant's coverage to only the videos it reprocessed (that happened: the index
    # went from 13,277 passages to 12,894 when a later attempt replaced the earlier ones).
    rows: list[dict] = []
    held: list[dict] = []
    manifest: list[dict] = []
    failed: list[str] = []
    batch = set(ids)
    for existing in corpus_mod.source_files(tenant.corpus_path):
        if existing.stem != source:
            continue
        for row in corpus_mod.read_rows(existing):
            if row["video_id"] not in batch:
                rows.append(row)
        break
    if rows:
        print(f"seeding {len(rows)} rows already held under source {source!r}", flush=True)
    for i, video_id in enumerate(ids, 1):
        entry: dict = {"video_id": video_id}
        try:
            media, info = fetch_audio(video_id, audio_dir)
            entry.update(url=f"https://www.youtube.com/watch?v={video_id}",
                         title=str(info.get("title") or video_id),
                         posted=str(info.get("upload_date") or ""))
            saved = load_transcript(video_id, transcripts_dir)
            resumed = saved is not None
            if saved is None:
                result = transcribe_fn(media, model, workdir, batch_size=BATCH)
                result["model"] = model_tag
                save_transcript(video_id, entry["title"], result, model_tag, transcripts_dir)
            else:
                result = saved
                result["model"] = str(saved.get("model") or model_tag)
            mine = passages(result["segments"], video_id, entry["title"], windowing)
            kept = 0
            for row in mine:
                reasons = sorted({c for h in consent.screen(row["text"], hold)
                                  for c in h["categories"]})
                if reasons:
                    held.append({"key": f"{video_id}#{row['start_s']}", "video_id": video_id,
                                 "start_s": row["start_s"], "stamp": row["stamp"], "url": row["url"],
                                 "categories": reasons, "sentences": consent.screen(row["text"], hold),
                                 "text": row["text"]})
                    continue
                rows.append(row)
                kept += 1
            entry.update(duration_s=result.get("duration"), passages=kept,
                         held=len(mine) - kept, segments=len(result["segments"]),
                         words=sum(len(s["text"].split()) for s in result["segments"]),
                         transcriber=result["model"], resumed=resumed)
        except Exception as exc:  # noqa: BLE001 - one bad video must not cost the other thirty-six
            entry["error"] = f"{type(exc).__name__}: {str(exc)[:160]}"
            failed.append(video_id)
        manifest.append(entry)
        print(f"[{i}/{len(ids)}] {video_id} " + (
            f"{(entry.get('duration_s') or 0) / 60:.0f}min -> {entry.get('passages', 0)} passages, "
            f"{entry.get('held', 0)} held" + (" (resumed)" if entry.get("resumed") else "")
            if "error" not in entry else f"FAILED: {entry['error']}"), flush=True)
        if rows or held:
            _save(out_dir, source, rows, held, manifest, model_tag, hold)
    return {"tenant": tenant_id, "source": source, "videos": len(ids),
            "done": len(ids) - len(failed), "failed": failed, "passages": len(rows),
            "held": len(held), "index": corpus_mod.rebuild(out_dir) if rows else None}


def _save(out_dir: Path, source: str, rows: list[dict], held: list[dict], manifest: list[dict],
          model_tag: str, hold: tuple[str, ...]) -> None:
    meta = {m["video_id"]: {"title": m.get("title"), "duration": m.get("duration_s", 0),
                            "synthetic": False}
            for m in manifest if "error" not in m}
    if rows:
        path = corpus_mod.add_source(out_dir, source, rows, meta=meta,
                                     title="Money Mark — published videos")
        (path.parent / f"{source}.manifest.json").write_text(json.dumps({
            "saved_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "transcriber": model_tag, "hold": list(hold), "items": manifest}, indent=2,
            ensure_ascii=False), encoding="utf-8")
    held_dir = out_dir / "held"
    held_dir.mkdir(parents=True, exist_ok=True)
    (held_dir / f"{source}.jsonl").write_text(
        "".join(json.dumps(h, ensure_ascii=False) + "\n" for h in held), encoding="utf-8")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--tenant", required=True)
    ap.add_argument("--catalogue", required=True, help="text file of video ids, one per line")
    ap.add_argument("--source", default="youtube-completed")
    ap.add_argument("--model", default="Systran/faster-distil-whisper-large-v3",
                    help="faster-whisper model; the default keeps close to the large-v3 the first "
                         "transcripts used")
    ap.add_argument("--device", default="auto", choices=("auto", "cpu", "cuda"))
    ap.add_argument("--cuda-lib", default="",
                    help="folder holding cublas/cudnn for the GPU, e.g. a torch install's lib/")
    ap.add_argument("--audio-dir", default=str(ROOT / "audio" / "missing"))
    ap.add_argument("--transcripts-dir", default=str(ROOT / "transcripts"))
    ap.add_argument("--hold", default=",".join(consent.DEFAULT_HOLD))
    ap.add_argument("--limit", type=int, default=0, help="only the first N missing videos")
    ap.add_argument("--dry-run", action="store_true", help="list what is missing; do nothing else")
    args = ap.parse_args()

    ids = catalogue_ids(Path(args.catalogue))
    if not tenant_mod.TENANT_ID.match(args.tenant):
        raise SystemExit(f"tenant id must be 2-32 lower-case letters, digits, '-' or '_': {args.tenant!r}")
    if args.cuda_lib:
        os.environ["MMDESK_CUDA_LIB"] = str(Path(args.cuda_lib).resolve())
    hold = tuple(c.strip() for c in args.hold.split(",") if c.strip())
    unknown = [c for c in hold if c not in consent.CATEGORIES]
    if unknown:
        ap.error(f"unknown hold categories: {unknown}")

    missing = missing_ids(tenant_mod.get(args.tenant), ids)
    if args.limit:
        missing = missing[:args.limit]
    print(f"catalogue {len(ids)} | missing from the index {len(missing)}")
    if args.dry_run or not missing:
        for video_id in missing:
            print("  ", video_id)
        return 0

    model, tag = make_model(args.model, args.device)
    print(f"transcriber: {tag}", flush=True)
    summary = complete(args.tenant, missing, args.source, model, tag,
                       Path(args.audio_dir), Path(args.transcripts_dir),
                       Path(args.audio_dir) / "work", legacy_windowing(), hold=hold)
    print(json.dumps(summary, indent=2))
    return 0 if not summary["failed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
