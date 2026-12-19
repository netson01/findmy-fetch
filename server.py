"""HTTP entry for Render: pull KV state, fetch Find My reports, push state back."""

from __future__ import annotations

import hmac
import json
import os
import shutil
import tempfile
import threading
import traceback
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlparse

import requests

import findmy_agent
from state_blob import pack_state, unpack_state

TOKEN = os.environ.get("RENDER_STATE_TOKEN", "")
STATE_URL = (os.environ.get("STATE_URL") or "").rstrip("/")
DAYS = int(os.environ.get("FINDMY_DAYS") or 7)
RUN_LOCK = threading.Lock()


def _auth_ok(header: str | None) -> bool:
    if not TOKEN:
        return False
    got = header or ""
    if not got.startswith("Bearer "):
        return False
    return hmac.compare_digest(got[7:], TOKEN)


def _headers() -> dict[str, str]:
    return {
        "Authorization": f"Bearer {TOKEN}",
        "content-type": "application/json",
        "user-agent": "findmy-render",
    }


def pull_state() -> dict:
    if not STATE_URL:
        raise RuntimeError("STATE_URL missing")
    response = requests.get(STATE_URL + "/state", headers=_headers(), timeout=60)
    if response.status_code == 404:
        raise RuntimeError("session_expired: KV state empty")
    response.raise_for_status()
    return response.json()


def push_state(snapshot: dict) -> None:
    response = requests.put(
        STATE_URL + "/state",
        headers=_headers(),
        json=snapshot,
        timeout=60,
    )
    response.raise_for_status()


def run_once(days: int = DAYS) -> dict:
    snapshot = pull_state()
    tmp = Path(tempfile.mkdtemp(prefix="findmy-run-"))
    try:
        unpack_state(snapshot, tmp)
        os.environ["FINDMY_WORKDIR"] = str(tmp)
        os.environ["MACOS_ADI_STATE"] = str(tmp / "state" / "macadi")
        os.environ["KEYS_DIR"] = str(tmp / "keys")
        os.environ.setdefault(
            "MACOS_ADI_BINARY",
            str(Path(__file__).resolve().parent / "bin" / "CoreADI.x86_64"),
        )
        findmy_agent.refresh_paths()
        env = findmy_agent.load_env()
        for key in ("API_URL", "FINDMY_INGEST_KEY"):
            if not env.get(key):
                raise RuntimeError(f"missing {key}")
        findmy_agent.ensure_adi_env(env)
        if not findmy_agent.acquire_lock():
            raise RuntimeError("agent already running")
        try:
            result = findmy_agent.once(env, days)
        finally:
            findmy_agent.release_lock()
            # ADI store advances on every OTP, even if ingest failed.
            push_state(pack_state(tmp, tmp / "keys"))
        return result
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
        os.environ.pop("FINDMY_WORKDIR", None)
        findmy_agent.refresh_paths()


class Handler(BaseHTTPRequestHandler):
    def log_message(self, fmt: str, *args) -> None:
        print("%s - %s" % (self.address_string(), fmt % args), flush=True)

    def _send(self, code: int, payload: dict) -> None:
        body = json.dumps(payload).encode()
        self.send_response(code)
        self.send_header("content-type", "application/json")
        self.send_header("content-length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self) -> None:  # noqa: N802
        path = urlparse(self.path).path
        if path == "/health":
            self._send(200, {"status": "ok"})
            return
        self._send(404, {"error": "Not found"})

    def do_POST(self) -> None:  # noqa: N802
        path = urlparse(self.path).path
        if path != "/run":
            self._send(404, {"error": "Not found"})
            return
        if not _auth_ok(self.headers.get("Authorization")):
            self._send(401, {"error": "Unauthorized"})
            return
        if not RUN_LOCK.acquire(blocking=False):
            self._send(409, {"ok": False, "error": "already running"})
            return
        try:
            result = run_once()
            code = 200 if not result.get("error") else 500
            self._send(code, {"ok": code == 200, **result})
        except Exception as exc:
            traceback.print_exc()
            self._send(500, {"ok": False, "error": str(exc)})
        finally:
            RUN_LOCK.release()


def main() -> None:
    if not TOKEN:
        raise SystemExit("RENDER_STATE_TOKEN is required")
    port = int(os.environ.get("PORT") or 10000)
    server = ThreadingHTTPServer(("0.0.0.0", port), Handler)
    print(f"findmy-render http://0.0.0.0:{port}", flush=True)
    server.serve_forever()


if __name__ == "__main__":
    main()
