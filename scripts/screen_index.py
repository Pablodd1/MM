"""Apply the consent screen to a tenant's whole index, not only to new material.

The reels script screens what it indexes, but the first corpus was built before the screen
existed, so sentences that disclose the author's own positions stayed quotable from it. This
rewrites each saved source, sentence by sentence: a held sentence is cut out of its passage, a
passage left with nothing is dropped, and everything removed is written to
``held/retrofit.jsonl`` with its reason — and every record there carries the passage's full
original text, which is what makes the removal reversible: the sources are screened too, so a
future rebuild inherits the screen instead of silently restoring what was withheld. An original
copy of the whole index from before the screen exists at ``corpus/passages.jsonl`` for as long
as the owner keeps it.

    python scripts/screen_index.py --tenant mm --dry-run
    python scripts/screen_index.py --tenant mm
"""

from __future__ import annotations

import argparse
import json
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from mmdesk import consent  # noqa: E402
from mmdesk import corpus as corpus_mod  # noqa: E402
from mmdesk import tenants as tenant_mod  # noqa: E402
from mmdesk.persona import SENTENCE_RE  # noqa: E402


def screened_text(text: str, hold: tuple[str, ...]) -> tuple[str, list[dict]]:
    """The passage with its held sentences cut out, and what was cut."""
    removed: list[dict] = []
    kept: list[str] = []
    for sentence in SENTENCE_RE.split(text or ""):
        sentence = sentence.strip()
        if not sentence:
            continue
        categories = sorted(consent.held(sentence, hold))
        if categories:
            removed.append({"sentence": sentence, "categories": categories})
        else:
            kept.append(sentence)
    return " ".join(kept), removed


def screen_source(path: Path, hold: tuple[str, ...]) -> tuple[list[dict], list[dict]]:
    """One source's rows with held sentences removed. Returns (kept rows, audit records)."""
    kept: list[dict] = []
    audit: list[dict] = []
    for row in corpus_mod.read_rows(path):
        text, removed = screened_text(row["text"], hold)
        if not removed:
            kept.append(row)
            continue
        record = dict(row, text=row["text"], held_sentences=removed)
        del record["held_sentences"]
        audit.append({
            "key": f"{row['video_id']}#{row['start_s']}", "video_id": row["video_id"],
            "start_s": row["start_s"], "stamp": row["stamp"], "url": row.get("url", ""),
            "categories": sorted({c for r in removed for c in r["categories"]}),
            "sentences": removed, "text": row["text"],
        })
        if text.strip():
            kept.append(dict(row, text=text))
    return kept, audit


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--tenant", required=True)
    ap.add_argument("--hold", default=",".join(consent.DEFAULT_HOLD))
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()

    tenant = tenant_mod.get(args.tenant)
    if tenant is None:
        raise SystemExit(f"unknown tenant {args.tenant!r}")
    hold = tuple(c.strip() for c in args.hold.split(",") if c.strip())
    unknown = [c for c in hold if c not in consent.CATEGORIES]
    if unknown:
        ap.error(f"unknown hold categories: {unknown}")

    if not corpus_mod.has_sources(tenant.corpus_path):
        # Adopt the index as a source first, so the rewrite goes through the same save-and-
        # rebuild path everything else uses and the original rows are never lost.
        adopted = corpus_mod.adopt_existing(tenant.corpus_path)
        if adopted is None:
            raise SystemExit(f"no index and no sources for tenant {args.tenant!r}")
        print(f"adopted the existing index as a source: {adopted.name}")

    audit_all: list[dict] = []
    changed: dict[str, int] = {}
    for path in corpus_mod.source_files(tenant.corpus_path):
        if path.stem == "000-existing":
            pass  # adopted material is screened like the rest
        kept, audit = screen_source(path, hold)
        audit_all += audit
        if audit:
            changed[path.name] = len(audit)
        if not args.dry_run and audit:
            corpus_mod._write(path, [json.dumps(r, ensure_ascii=False) for r in kept])
    if args.dry_run:
        by_category = Counter(c for a in audit_all for c in a["categories"])
        print(json.dumps({"passages_touched": len(audit_all),
                          "sentences_removed": sum(len(a["sentences"]) for a in audit_all),
                          "by_category": dict(by_category), "by_source": changed}, indent=2))
        return 0
    if not audit_all:
        print("nothing to remove: the index already matches the screen")
        return 0

    rebuilt = corpus_mod.rebuild(tenant.corpus_path)
    held_dir = tenant.corpus_path / "held"
    held_dir.mkdir(parents=True, exist_ok=True)
    # The audit accumulates: each run screens an index that earlier runs already screened, so
    # overwriting would leave only the last run's removals on record.
    audit_path = held_dir / "retrofit.jsonl"
    audit_by_key: dict[str, dict] = {}
    if audit_path.exists():
        for line in audit_path.read_text(encoding="utf-8").splitlines():
            if line.strip():
                record = json.loads(line)
                audit_by_key[record["key"]] = record
    for record in audit_all:
        audit_by_key[record["key"]] = record
    merged = sorted(audit_by_key.values(), key=lambda a: (a["video_id"], a["start_s"]))
    audit_path.write_text(
        "".join(json.dumps(a, ensure_ascii=False) + "\n" for a in merged), encoding="utf-8")
    print(json.dumps({"passages_touched_this_run": len(audit_all),
                      "sentences_removed_this_run": sum(len(a["sentences"]) for a in audit_all),
                      "audit_records_total": len(merged),
                      "by_source": changed, "index": rebuilt,
                      "audit": str(audit_path)}, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
