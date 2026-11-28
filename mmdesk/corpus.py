"""A tenant's index, and the source files it is built from.

``corpus/<tenant>/passages.jsonl`` is what the lens searches. ``scripts/ingest_corpus.py`` writes it
directly, so a second ingest replaced the first: a tenant that added its reels after its videos would
have silently lost the videos — the material was still on disk somewhere, but the lens no longer
quoted it.

Once a tenant has more than one source, each source is kept as a file under ``sources/`` and the
index is rebuilt from all of them. The sources are the saved material; the index is derived, and can
be rebuilt at any time. A tenant that only ever ingests once writes its index exactly as before.
"""

from __future__ import annotations

import contextlib
import json
import os
import re
from collections import Counter
from pathlib import Path

from retrieval import tokens

SOURCE_DIR = "sources"
INDEX = "passages.jsonl"
META = "video-meta.json"
# A source name becomes a file name under sources/.
SOURCE_NAME = re.compile(r"^[a-z0-9][a-z0-9_-]{0,47}$")
# Where an index written the old way is kept when the tenant gains a second source. It sorts first.
ADOPTED = "000-existing"


def stamp(seconds: int) -> str:
    return f"{seconds // 3600:02d}:{seconds % 3600 // 60:02d}:{seconds % 60:02d}"


def _write(path: Path, lines: list[str]) -> None:
    """Replace the file atomically: a run killed mid-write must not leave a half index."""
    tmp = path.with_name(path.name + f".tmp-{os.getpid()}")
    tmp.write_text("".join(line + "\n" for line in lines), encoding="utf-8")
    os.replace(tmp, path)


def _write_json(path: Path, data: dict) -> None:
    tmp = path.with_name(path.name + f".tmp-{os.getpid()}")
    tmp.write_text(json.dumps(data, indent=2), encoding="utf-8")
    os.replace(tmp, path)


def read_rows(path: Path) -> list[dict]:
    rows = []
    with path.open(encoding="utf-8") as fh:
        for line in fh:
            if line.strip():
                rows.append(json.loads(line))
    return rows


def prepare(rows: list[dict]) -> list[dict]:
    """Give every row the two fields the index needs: an id and its term frequencies.

    The index format is not raw text: it carries a term-frequency map so search does not have to
    tokenise every passage on every query. Plain rows produce an index that loads and then fails at
    the first search (KeyError: 'tf').
    """
    out = []
    for i, row in enumerate(rows):
        row = dict(row)
        row.setdefault("id", f"{row['video_id']}-{int(row['start_s'])}-{i}")
        row.setdefault("tf", dict(Counter(tokens(row["text"]))))
        out.append(row)
    return out


def video_meta(rows: list[dict], title: str = "") -> dict:
    """Per-video facts the coverage report reads, as far as the rows imply them."""
    by_video: dict[str, list[dict]] = {}
    for row in rows:
        by_video.setdefault(row["video_id"], []).append(row)
    return {
        vid: {
            "title": title or vid,
            # The last passage's start, plus a passage's worth: the rows do not record an end.
            "duration": max(int(r["start_s"]) for r in mine) + 120,
            "synthetic": any(r.get("synthetic") for r in mine),
        }
        for vid, mine in by_video.items()
    }


def write_index(out_dir: Path, rows: list[dict], title: str = "",
                meta: dict | None = None) -> dict:
    """Write ``passages.jsonl`` and ``video-meta.json``.

    Per-video facts come from `meta` where it has them, then from what is already on disk (an
    earlier ingest may have recorded a real duration), then from what the rows imply — in that
    order. A recorded duration is a fact; the rows can only guess one from the last timestamp.
    """
    out_dir.mkdir(parents=True, exist_ok=True)
    rows = prepare(rows)
    _write(out_dir / INDEX, [json.dumps(r, ensure_ascii=False) for r in rows])
    meta_path = out_dir / META
    on_disk = {}
    if meta_path.exists():
        try:
            on_disk = json.loads(meta_path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            on_disk = {}
    merged: dict = {}
    # First value wins, so the most reliable source is named first.
    for source in (meta or {}, on_disk, video_meta(rows, title)):
        for vid, entry in source.items():
            merged.setdefault(vid, entry)
    _write_json(meta_path, merged)
    return {"passages": len(rows), "videos": len({r["video_id"] for r in rows})}


def has_sources(out_dir: Path) -> bool:
    return (out_dir / SOURCE_DIR).is_dir()


def source_files(out_dir: Path) -> list[Path]:
    return sorted((out_dir / SOURCE_DIR).glob("*.jsonl"))


def adopt_existing(out_dir: Path, name: str = ADOPTED) -> Path | None:
    """Keep an index written the old way as a source, before anything replaces it.

    Writes the adopted file itself rather than going through `add_source`: that checks for an
    index to adopt, and an index is only "adopted" once the sources folder exists.
    """
    index = out_dir / INDEX
    if not index.exists() or has_sources(out_dir):
        return None
    meta_path = out_dir / META
    meta: dict = {}
    if meta_path.exists():
        try:
            meta = json.loads(meta_path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            meta = {}
    rows = prepare(read_rows(index))
    folder = out_dir / SOURCE_DIR
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"{name}.jsonl"
    _write(path, [json.dumps(r, ensure_ascii=False) for r in rows])
    _write_json(folder / f"{name}.meta.json", video_meta(rows) | meta)
    return path


def rebuild(out_dir: Path) -> dict:
    """Rebuild the index from every source file, in file-name order.

    Refuses to build from nothing: an index replaced by an empty one would not announce itself,
    and the lens would simply stop quoting.
    """
    files = source_files(out_dir)
    if not files:
        raise ValueError(f"no source files under {out_dir / SOURCE_DIR}; the index was left as it is")
    rows: list[dict] = []
    meta: dict = {}
    for path in files:
        rows += read_rows(path)
        sidecar = path.with_name(path.stem + ".meta.json")
        if sidecar.exists():
            with contextlib.suppress(OSError, ValueError):
                meta.update(json.loads(sidecar.read_text(encoding="utf-8")))
    return write_index(out_dir, rows, meta=meta)


def add_source(out_dir: Path, name: str, rows: list[dict], meta: dict | None = None,
               title: str = "") -> Path:
    """Save one source's passages and rebuild the index from all of them.

    A source saved again under the same name replaces itself, so re-learning a set of reels is
    idempotent. Per-video facts given here win over what the rows imply.
    """
    if not SOURCE_NAME.match(name):
        raise ValueError("source name must be 1-48 lower-case letters, digits, '-' or '_'")
    adopt_existing(out_dir)
    folder = out_dir / SOURCE_DIR
    folder.mkdir(parents=True, exist_ok=True)
    rows = prepare(rows)
    path = folder / f"{name}.jsonl"
    _write(path, [json.dumps(r, ensure_ascii=False) for r in rows])
    _write_json(folder / f"{name}.meta.json", video_meta(rows, title) | (meta or {}))
    rebuild(out_dir)
    return path
