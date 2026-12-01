"""Is the demo ready? One command answers that before anyone opens a browser.

A demo fails in front of a client for reasons nobody checked: the server is down, the material
did not load, a question somebody is about to click gets a refusal, the market-data provider is
unreachable. This runs the same checks a visitor's first minute would, and says exactly which one
would have been noticed — and nothing is waived: a check that cannot run is reported as such.

    python scripts/preflight.py --tenant mm                          # the material, in-process
    python scripts/preflight.py --tenant mm --url http://127.0.0.1:8791   # a running server

Exit status is 0 when every check passed, 1 otherwise. A warning does not fail the run.
"""

from __future__ import annotations

import argparse
import json
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

PROBE_TICKER = "NVDA"     # a liquid name: the card needs bars, not a particular one
# A check must not become a call in the track record. Under this scope its cards land in a
# journal file of their own, which the page never shows.
CHECK_SCOPE = "preflight-selfcheck"


class Report:
    def __init__(self) -> None:
        self.failures = 0
        self.warnings = 0

    def ok(self, what: str, detail: str = "") -> None:
        print(f"  ok    {what}" + (f"  — {detail}" if detail else ""))

    def warn(self, what: str, detail: str) -> None:
        self.warnings += 1
        print(f"  WARN  {what}  — {detail}")

    def fail(self, what: str, detail: str) -> None:
        self.failures += 1
        print(f"  FAIL  {what}  — {detail}")


def check_in_process(tenant_id: str, report: Report, skip_provider: bool) -> None:
    from mmdesk import consent, grounding, tenants
    from mmdesk.retrieval_shim import search

    tenant = tenants.get(tenant_id)
    if tenant is None:
        report.fail("tenant", f"{tenant_id!r} is not registered — create it before the demo")
        return
    report.ok("tenant", f"{tenant.lens_label}" + (f" · {tenant.attribution}" if tenant.attribution else ""))

    rows: list[dict] = []
    try:
        with tenant.passages_file.open(encoding="utf-8") as fh:
            rows = [json.loads(line) for line in fh if line.strip()]
    except OSError:
        report.fail("material", f"no index at {tenant.passages_file}")
    if tenant.has_corpus and not rows:
        # An interrupted rebuild or a power loss can leave a zero-byte index; that is a broken
        # demo with an honest face, and it used to pass as READY.
        report.fail("material", "the index file exists but is empty - rebuild it or restore the backup")
    if rows:
        videos = {r["video_id"] for r in rows}
        report.ok("material", f"{len(rows):,} passages from {len(videos)} videos")
        left = sum(1 for r in rows if consent.screen(r["text"]))
        if left:
            report.fail("consent screen", f"{left} passages still carry a sentence about the author's own money — run scripts/screen_index.py")
        else:
            report.ok("consent screen", "nothing withheld is left in the index")

    questions = tenant.example_questions
    if not questions:
        report.warn("questions", "no questions.txt beside the material: the page offers its generic chips, unverified")
    for question in questions:
        hits = search(question, k=4, tenant_id=tenant_id)
        quoted = grounding.quote(hits, question)
        if quoted is None:
            report.fail("question", f"{question!r} gets silence")
        elif quoted["missing"]:
            report.fail("question", f"{question!r} is answered by a passage that never mentions {', '.join(quoted['missing'])}")
        else:
            report.ok("question", f"{question!r} -> {quoted['stamp']} “{quoted['text'][:70]}…”")

    adapter = tenant.active_adapter
    if adapter:
        report.warn("adapter", f"{adapter.get('model')} is active: answers take a minute or more on this machine")
    elif tenant.pending_candidate:
        report.ok("adapter", "a trained candidate is registered and inactive; answers come from the template")

    if skip_provider:
        report.warn("market data", "check skipped")
        return
    try:
        from mmdesk.data import Grounder

        grounding_ = Grounder().ground(PROBE_TICKER)
    except Exception as exc:  # noqa: BLE001 - any failure here is one a visitor would see
        report.fail("market data", f"provider raised {type(exc).__name__}; cards would refuse")
        return
    if grounding_.bars is None or getattr(grounding_.bars, "close", None) is None or not len(grounding_.bars.close):
        report.fail("market data", f"no bars for {PROBE_TICKER} ({', '.join(grounding_.missing) or 'provider unreachable'})")
    else:
        report.ok("market data", f"{PROBE_TICKER} bars to {grounding_.last_bar}")


def check_server(base: str, tenant_id: str, report: Report, skip_provider: bool,
                  key: str = "") -> None:
    def call(path: str, payload: dict | None = None, timeout: float = 150.0):
        request = urllib.request.Request(
            base.rstrip("/") + path, method="POST" if payload is not None else "GET",
            data=json.dumps(payload).encode() if payload is not None else None,
            headers={"Content-Type": "application/json", "X-Tenant": tenant_id,
                     "X-Journal-Id": CHECK_SCOPE, **({"X-Demo-Key": key} if key else {})})
        with urllib.request.urlopen(request, timeout=timeout) as response:
            return json.loads(response.read())

    try:
        health = call("/health", timeout=10)
    except (urllib.error.URLError, OSError, ValueError) as exc:
        report.fail("server", f"{base} did not answer /health ({type(exc).__name__}) — start it with demo.cmd")
        return
    report.ok("server", f"{base} is up (version {health.get('version')})")

    try:
        facts = call(f"/api/tenants/{tenant_id}", timeout=10)
    except urllib.error.HTTPError as exc:
        report.fail("tenant", f"{tenant_id!r} is not known to this server (HTTP {exc.code})")
        return
    except (urllib.error.URLError, OSError, ValueError) as exc:
        report.fail("tenant", f"could not read the tenant ({type(exc).__name__})")
        return
    if not facts.get("corpus", {}).get("available"):
        report.fail("material", "the server has no material for this tenant")
    else:
        # How much material is the server's business per tenant; the question checks below are
        # what prove it answers. (/health reports the default tenant only.)
        report.ok("material", "the server has this tenant's material")

    questions = facts.get("example_questions") or []
    if not questions:
        report.warn("questions", "this tenant carries no verified questions; the page shows its generic chips")
    started = time.monotonic()
    try:
        card = call("/api/analyze", {"ticker": PROBE_TICKER,
                                     "question": questions[0] if questions else "is this a buy"})
    except urllib.error.HTTPError as exc:
        detail = exc.read()[:200].decode("utf-8", "replace")
        report.fail("card", f"/api/analyze answered HTTP {exc.code}: {detail}")
        card = None
    except (urllib.error.URLError, OSError, ValueError) as exc:
        report.fail("card", f"/api/analyze failed ({type(exc).__name__})")
        card = None
    if card is not None:
        report.ok("card", f"a card computed in {time.monotonic() - started:.1f}s (verdict {card.get('verdict')})")
        if card.get("lens_quote"):
            report.ok("card quote", f"the card opens with a quote ({card['lens_quote'].get('stamp')})")
        else:
            report.warn("card quote", "this question gives the card no quote; pick another for the first minute")

    for question in questions:
        try:
            opinion = call("/api/opinion", {"ticker": PROBE_TICKER, "question": question})
        except urllib.error.HTTPError as exc:
            report.fail("question", f"{question!r}: /api/opinion answered HTTP {exc.code}")
            continue
        except (urllib.error.URLError, OSError, ValueError) as exc:
            report.fail("question", f"{question!r}: /api/opinion failed ({type(exc).__name__})")
            continue
        grounding_ = opinion.get("lens_grounding") or {}
        if grounding_.get("kind") != "quote":
            report.fail("question", f"{question!r} gets {grounding_.get('kind') or 'no quote'} from the server")
        elif grounding_.get("missing"):
            report.fail("question", f"{question!r} is answered by a passage that never mentions {', '.join(grounding_['missing'])}")
        else:
            report.ok("question", f"{question!r} -> {grounding_.get('stamp')} “{opinion['lens_opinion'][:60]}…”")
    _ = skip_provider


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--tenant", required=True)
    ap.add_argument("--url", default="", help="check a running server instead of the material on disk")
    ap.add_argument("--skip-market-data", action="store_true",
                    help="offline rehearsal: do not call the market-data provider")
    ap.add_argument("--key", default="",
                    help="the demo passcode, when the server sits behind MMDESK_DEMO_PASSCODE")
    args = ap.parse_args()

    report = Report()
    print(f"Decision Desk preflight — tenant {args.tenant!r}"
          + (f" at {args.url}" if args.url else " (material on disk)"))
    if args.url:
        check_server(args.url, args.tenant, report, args.skip_market_data, key=args.key)
    else:
        check_in_process(args.tenant, report, args.skip_market_data)

    if report.failures:
        print(f"\nNOT READY — {report.failures} check(s) failed, {report.warnings} warning(s). "
              "A visitor would notice what is marked FAIL.")
        return 1
    print(f"\nREADY — every check passed ({report.warnings} warning(s)).")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
