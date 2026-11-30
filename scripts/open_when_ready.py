"""Wait for the app to answer, then open the browser on it.

The demo launcher starts the server and this at the same time: the server takes a few seconds to
load the material, and a browser opened too early shows a connection error that a presenter then
has to explain. This opens nothing until /health answers, and says so if it never does.

    python scripts/open_when_ready.py http://127.0.0.1:8791/?tenant=mm [--wait 60] [--no-open]
"""

from __future__ import annotations

import argparse
import sys
import time
import urllib.error
import urllib.request
import webbrowser


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("url")
    ap.add_argument("--wait", type=float, default=90.0, help="seconds to wait for the server")
    ap.add_argument("--no-open", action="store_true", help="only wait and report")
    args = ap.parse_args()

    health = args.url.split("?")[0].rstrip("/").replace("://", "://") + "/health"
    deadline = time.monotonic() + args.wait
    while True:
        try:
            with urllib.request.urlopen(health, timeout=3) as response:
                if response.status == 200:
                    break
        except (urllib.error.URLError, OSError, ValueError):
            pass
        if time.monotonic() >= deadline:
            print(f"the app did not answer at {health} within {args.wait:.0f}s", file=sys.stderr)
            return 1
        time.sleep(0.5)
    if not args.no_open:
        webbrowser.open(args.url)
    print(f"the app is up: {args.url}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
