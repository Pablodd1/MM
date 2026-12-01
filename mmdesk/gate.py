"""A passcode in front of a hosted demo, for the one person it is meant for.

The branded demo carries a real person's published material behind his permission. A hosted copy
of it - the demo he opens himself, from his own phone - is within that permission; an open URL
anyone can guess is not, because the page would then present his name and his words to anyone.
When ``MMDESK_DEMO_PASSCODE`` is set, nothing is served until the visitor proves they know it,
either with the cookie the entry page sets or with the ``X-Demo-Key`` header (for checks and
curl). Without the variable - on a developer's machine, on the public generic deployment - this
middleware is inert.

The gate is deliberately blunt: one passcode, no users, no sessions, no recovery flow. Wrong
guesses are slowed by the same limiter the API uses; the comparison is constant-time; the cookie
carries a hash of the passcode rather than the passcode itself, so a browser leak does not leak
the key.
"""

from __future__ import annotations

import hashlib
import hmac
import logging
import time
import urllib.parse
from typing import Any

log = logging.getLogger("mmdesk.gate")

COOKIE = "mm_demo_key"
LIFETIME_S = 7 * 24 * 3600
_WRONG_WINDOW_S = 60
_WRONG_MAX = 10

# Kept minimal on purpose: no tenant branding, no corpus words, nothing personal.
_ENTER_PAGE = """<!doctype html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>Decision Desk - entry</title>
<style>
body{font-family:system-ui,sans-serif;background:#101418;color:#e8e8e8;display:grid;
place-items:center;min-height:100vh;margin:0}
form{display:grid;gap:12px;width:min(320px,90vw)}
h1{font-size:18px;font-weight:600;margin:0}
input{padding:12px;border-radius:8px;border:1px solid #3a4149;background:#171c22;color:#fff}
button{padding:12px;border-radius:8px;border:0;background:#2e7d51;color:#fff;font-weight:600;
cursor:pointer;min-height:44px}
p{color:#9aa3ad;font-size:14px;margin:0}
</style></head><body>
<form method="post" action="/enter">
<h1>Decision Desk</h1>
<input type="password" name="key" autocomplete="off" autofocus
 aria-label="Demo passcode" placeholder="Passcode">
<button type="submit">Enter</button>
<p>This demo is private. Ask for the passcode.</p>
</form></body></html>"""

_ENTER_FAIL = """<!doctype html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>Decision Desk - entry</title></head><body>
<p>That passcode is not right. <a href="/enter">Try again</a>.</p></body></html>"""


def _cookie_value(passcode: str) -> str:
    return hashlib.sha256(("mmdesk-demo-gate:" + passcode).encode()).hexdigest()


class DemoGate:
    """Everything behind one passcode when ``MMDESK_DEMO_PASSCODE`` is set; inert otherwise."""

    def __init__(self, app: Any) -> None:
        self.app = app
        self._wrong: dict[str, list[float]] = {}

    async def __call__(self, scope: dict, receive: Any, send: Any) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        import os

        passcode = os.environ.get("MMDESK_DEMO_PASSCODE", "").strip()
        if not passcode:
            await self.app(scope, receive, send)
            return

        path = scope.get("path", "")
        if path == "/enter":
            await self._enter(scope, receive, send, passcode)
            return

        headers = {k.decode("latin-1"): v.decode("latin-1")
                   for k, v in scope.get("headers", [])}
        presented = ""
        cookie = headers.get("cookie", "")
        for part in cookie.split(";"):
            if part.strip().startswith(COOKIE + "="):
                presented = part.split("=", 1)[1].strip()
        header_key = headers.get("x-demo-key", "")
        expected = _cookie_value(passcode)
        ok = hmac.compare_digest(presented, expected) or hmac.compare_digest(
            header_key.strip(), passcode)

        if ok:
            await self.app(scope, receive, send)
            return
        if path.startswith("/api/") or path == "/health":
            await self._plain(send, 401, {"error": "demo_passcode_required",
                                          "note": "This deployment is private."})
        else:
            # Carry the original address through, so a shared link like /?tenant=mm arrives
            # intact after entry instead of collapsing to the bare root.
            query = (scope.get("query_string") or b"").decode("latin-1")
            next_url = path + (("?" + query) if query else "")
            await self._redirect(send, "/enter?next=" + urllib.parse.quote(next_url, safe=""))

    # ------------------------------------------------------------------ the entry page

    async def _enter(self, scope: dict, receive: Any, send: Any, passcode: str) -> None:
        import urllib.parse

        # Where to land after a successful entry: the address the visitor originally asked for,
        # or the root when there was none. Only a same-site path is honoured - a next= pointing
        # elsewhere would turn the entry page into an open redirector.
        query = (scope.get("query_string") or b"").decode("latin-1")
        params = urllib.parse.parse_qs(query)
        next_url = (params.get("next") or ["/"])[0]
        if not next_url.startswith("/") or next_url.startswith("//"):
            next_url = "/"
        landing = urllib.parse.quote(next_url, safe="/?=&")

        if scope["method"] != "POST":
            page = _ENTER_PAGE.replace('action="/enter"',
                                       'action="/enter?next=' + landing + '"')
            await self._html(send, 200, page)
            return
        client = (scope.get("client") or ("", 0))[0] or "?"
        now = time.monotonic()
        recent = [t for t in self._wrong.get(client, []) if now - t < _WRONG_WINDOW_S]
        if len(recent) >= _WRONG_MAX:
            await self._plain(send, 429, {"error": "too_many_attempts"})
            return
        body = b""
        while True:
            message = await receive()
            body += message.get("body", b"")
            if not message.get("more_body"):
                break

        supplied = ""
        for part in body.decode("utf-8", "replace").split("&"):
            if part.startswith("key="):
                supplied = urllib.parse.unquote_plus(part[4:])
        if supplied and hmac.compare_digest(supplied, passcode):
            await self._html(
                send, 200,
                '<!doctype html><html lang="en"><head><meta charset="utf-8">'
                '<meta http-equiv="refresh" content="0; url=' + landing + '">'
                "<style>body{font-family:system-ui,sans-serif;background:#101418;"
                'color:#e8e8e8;display:grid;place-items:center}</style></head>'
                "<body><p>Entering...</p></body></html>",
                set_cookie=(f"{COOKIE}={_cookie_value(passcode)}; Path=/; Max-Age={LIFETIME_S}; "
                            "HttpOnly; SameSite=Lax; Secure"))
            return
        recent.append(now)
        self._wrong[client] = recent
        log.warning("wrong demo passcode from %s", client)
        await self._html(send, 401, _ENTER_FAIL)

    # ------------------------------------------------------------------ raw responses

    async def _html(self, send: Any, status: int, body: str, set_cookie: str = "") -> None:
        await self._raw(send, status, b"text/html; charset=utf-8", body.encode(), set_cookie)

    async def _plain(self, send: Any, status: int, payload: dict) -> None:
        import json

        await self._raw(send, status, b"application/json", json.dumps(payload).encode())

    async def _redirect(self, send: Any, location: str) -> None:
        await self._raw(send, 307, b"text/plain", b"", location=location)

    async def _raw(self, send: Any, status: int, content_type: bytes, body: bytes,
                   set_cookie: str = "", location: str = "") -> None:
        headers = [(b"content-type", content_type),
                   (b"cache-control", b"no-store"),
                   (b"content-length", str(len(body)).encode())]
        if set_cookie:
            headers.append((b"set-cookie", set_cookie.encode()))
        if location:
            headers.append((b"location", location.encode()))
        await send({"type": "http.response.start", "status": status, "headers": headers})
        await send({"type": "http.response.body", "body": body})
