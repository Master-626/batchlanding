"""Loopback-only, dependency-free HTTP adapter for the Batchlanding workbench."""
from __future__ import annotations

import json
import os
import re
import secrets
import shutil
import socket
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from importlib.resources import files

from .delivery import linked
from .ledger import Ledger, LedgerError


class _RequestError(Exception):
    def __init__(self, status, code, message):
        self.status, self.code, self.message = status, code, message


_MAX_JSON = 256 * 1024


class _TooLarge(_RequestError):
    def __init__(self, length):
        super().__init__(413, "payload_too_large", "Contract request exceeds 256 KiB.")
        self.length = length


def _bad(message="Check the request fields and try again."):
    raise _RequestError(400, "invalid_request", message)


def _keys(obj, *required):
    if not isinstance(obj, dict) or set(obj) != set(required):
        _bad()


def _name(value):
    # Only one path component; validation also occurs in the engine.
    if (not isinstance(value, str) or not value or len(value) > 255
            or value in {".", ".."} or any(ch in value for ch in "/\\:\x00")
            or not value.isprintable()):
        _bad("Choose a name from this workspace.")
    return value


def _num(value, low, high):
    if type(value) is not int or not low <= value <= high:
        _bad()
    return value


def _dialect(value):
    if value not in ("comma", "semicolon"):
        _bad("Choose comma or semicolon.")
    return value


class _LocalHTTP(ThreadingHTTPServer):
    daemon_threads = True

    def get_request(self):
        sock, addr = super().get_request()
        sock.settimeout(20)
        return sock, addr


def make_server(workspace, host="127.0.0.1", port=8765):
    """Create a server without starting a thread; port 0 requests a free port."""
    if host not in ("127.0.0.1", "localhost"):
        raise ValueError("Use 127.0.0.1 or localhost. Network access is not supported.")
    ledger = Ledger(workspace)
    # Ledger validates and creates the workspace before we canonicalize it.
    # Windows can return a short name for %TEMP% and a long name for a child.
    root = ledger.root.resolve(strict=True)
    token = secrets.token_urlsafe(32)
    mutation = threading.Lock()
    static = files("batchlanding").joinpath("static")
    assets = {"/": ("index.html", "text/html; charset=utf-8"),
              "/desk.css": ("desk.css", "text/css; charset=utf-8"),
              "/desk.js": ("desk.js", "text/javascript; charset=utf-8"),
              "/mark.svg": ("mark.svg", "image/svg+xml")}

    class Handler(BaseHTTPRequestHandler):
        server_version = "Batchlanding"
        sys_version = ""

        def log_message(self, *args):
            # Requests contain local source metadata; do not write access logs.
            pass

        def _headers(self, status, kind, size, attachment=None):
            self.send_response(status)
            self.send_header("Content-Type", kind)
            self.send_header("Content-Length", str(size))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("X-Frame-Options", "DENY")
            self.send_header("Referrer-Policy", "no-referrer")
            self.send_header("Cross-Origin-Resource-Policy", "same-origin")
            self.send_header("Content-Security-Policy", "default-src 'none'; script-src 'self'; "
                             "style-src 'self'; img-src 'self'; connect-src 'self'; "
                             "form-action 'none'; base-uri 'none'; frame-ancestors 'none'")
            if attachment is not None:
                self.send_header("Content-Disposition", 'attachment; filename="' + attachment + '"')
            self.end_headers()

        def _reply(self, status, obj):
            raw = json.dumps(obj, ensure_ascii=True, allow_nan=False).encode()
            self._headers(status, "application/json; charset=utf-8", len(raw))
            self.wfile.write(raw)

        def _guard(self, *, write=False):
            port = self.server.server_address[1]
            authorities = {f"{h}:{port}" for h in ["127.0.0.1", "localhost"]}
            if port == 80:
                authorities.update(["127.0.0.1", "localhost"])
            hosts = self.headers.get_all("Host", [])
            if len(hosts) != 1 or hosts[0] not in authorities:
                raise _RequestError(403, "local_host_only", "Use the local URL printed by Batchlanding.")
            origin = self.headers.get_all("Origin", [])
            if (origin and origin != ["http://" + hosts[0]]) or (
                    self.headers.get("Sec-Fetch-Site") == "cross-site"):
                raise _RequestError(403, "cross_site", "Open this workbench directly on localhost.")
            if write:
                if (origin != ["http://" + hosts[0]] or len(self.headers.get_all("X-Desk-Token", [])) != 1
                        or not secrets.compare_digest(token.encode(), self.headers["X-Desk-Token"].encode("utf-8"))):
                    raise _RequestError(403, "session_required", "Refresh this tab and try again.")

        def _body(self):
            if self.headers.get("Transfer-Encoding") is not None:
                _bad()
            if self.headers.get_content_type() != "application/json":
                raise _RequestError(415, "json_required", "Send application/json.")
            lengths = self.headers.get_all("Content-Length", [])
            if len(lengths) != 1 or not re.fullmatch("[0-9]{1,10}", lengths[0]):
                _bad()
            length = int(lengths[0])
            if length > _MAX_JSON:
                raise _TooLarge(length)
            try:
                body = json.loads(self.rfile.read(length).decode("utf-8"))
            except (ValueError, UnicodeError, RecursionError):
                _bad("Send a valid UTF-8 JSON object.")
            if not isinstance(body, dict):
                _bad()
            return body

        def _reject_large(self, exc):
            # Closing a Windows socket with unread request bytes can reset it
            # before the client sees 413. Send the complete reply and FIN first.
            # Drain only a small bounded surplus; do not parse or retain it.
            self.close_connection = True
            try:
                self._reply(exc.status, {"error": {"code": exc.code, "message": exc.message}})
                self.wfile.flush()
                self.connection.shutdown(socket.SHUT_WR)
                remaining = min(exc.length, 2 * _MAX_JSON)
                deadline = time.monotonic() + 0.75
                while remaining:
                    timeout = deadline - time.monotonic()
                    if timeout <= 0:
                        break
                    self.connection.settimeout(timeout)
                    chunk = self.rfile.read1(min(16384, remaining))
                    if not chunk:
                        break
                    remaining -= len(chunk)
            except OSError:
                pass  # peer left, or the bounded drain timed out

        def _state(self):
            # Summaries, not all source/reject records, drive the navigation.
            batches = [{k: r.get(k) for k in ("id", "status", "drop", "contract_id", "created_at",
                        "finished_at", "totals")} for r in ledger.batches()]
            contracts = [{k: r.get(k) for k in ("id", "drop", "dialect", "created_at")}
                         for r in ledger.contracts()]
            return dict(token=token, drops=ledger.drops(), batches=batches, contracts=contracts)

        def _dispatch(self, action, b):
            if action == "inspect":
                _keys(b, "drop", "dialect")
                return ledger.inspect(_name(b["drop"]), _dialect(b["dialect"]))
            if action == "approve":
                _keys(b, "drop", "spec", "fingerprint", "dialect")
                if not isinstance(b["spec"], dict) or not isinstance(b["fingerprint"], str):
                    _bad()
                return ledger.approve(_name(b["drop"]), b["spec"], b["fingerprint"], _dialect(b["dialect"]))
            if action == "demo":
                _keys(b, "drop", "variant")
                if b["variant"] not in ("standard", "malformed_csv", "duplicate_header", "mismatched_header"):
                    _bad()
                return {"drop": ledger.demo(_name(b["drop"]), b["variant"])}
            if action == "run":
                _keys(b, "drop", "contract")
                return ledger.run(_name(b["drop"]), _name(b["contract"]))
            if action in ("batch", "contract", "verify"):
                _keys(b, "id")
                return getattr(ledger, action)(_name(b["id"]))
            if action == "rejects":
                _keys(b, "id", "limit", "offset")
                return ledger.rejects(_name(b["id"]), limit=_num(b["limit"], 1, 100),
                                      offset=_num(b["offset"], 0, 2**31-1))
            if action in ("diff", "compare"):
                _keys(b, "left", "right")
                return getattr(ledger, action)(_name(b["left"]), _name(b["right"]))
            if action == "recover":
                _keys(b)
                return ledger.recover()
            raise _RequestError(404, "not_found", "No such workbench action.")

        def _download(self, b):
            _keys(b, "id", "artifact")
            key = _name(b["id"])
            name = b["artifact"]
            allowed = ("receipt.json", "data.parquet", "rejects.jsonl", "contract.json")
            if name not in allowed:
                _bad("Choose a listed delivery artifact.")
            ledger.verify(key)
            # verify() validates the canonical batch ID and verifies this fixed
            # location. Never use the record's display path as a file locator.
            batch_dir = ledger.deliveries / key
            candidate = batch_dir / name
            if any(linked(p) for p in (ledger.root, ledger.deliveries, batch_dir, candidate)):
                _bad()
            path = candidate.resolve(strict=True)
            if (not path.is_file() or not path.parent.samefile(batch_dir)
                    or not path.parents[1].samefile(ledger.deliveries)
                    or not path.parents[2].samefile(root)):
                _bad()
            with path.open("rb") as artifact:
                opened = os.fstat(artifact.fileno())
                if not os.path.samestat(opened, candidate.stat(follow_symlinks=False)):
                    _bad()
                self._headers(200, "application/octet-stream", opened.st_size, name)
                shutil.copyfileobj(artifact, self.wfile)

        def _handle(self, write):
            try:
                self._guard(write=write)
                if not write:
                    if self.path in assets:
                        name, kind = assets[self.path]
                        payload = static.joinpath(name).read_bytes()
                        self._headers(200, kind, len(payload))
                        self.wfile.write(payload)
                    elif self.path == "/api/state":
                        self._reply(200, self._state())
                    else:
                        raise _RequestError(404, "not_found", "Page not found.")
                    return
                b = self._body()
                action = self.path.removeprefix("/api/") if self.path.startswith("/api/") else ""
                if action == "download":
                    self._download(b)
                    return
                if action in ("approve", "demo", "run", "recover"):
                    if not mutation.acquire(blocking=False):
                        raise _RequestError(409, "busy", "Another workspace operation is running.")
                    try:
                        result = self._dispatch(action, b)
                    finally:
                        mutation.release()
                else:
                    result = self._dispatch(action, b)
                self._reply(200, result)
            except LedgerError as exc:
                self._reply(422, {"error": exc.to_dict()})
            except _TooLarge as exc:
                self._reject_large(exc)
            except _RequestError as exc:
                self._reply(exc.status, {"error": {"code": exc.code, "message": exc.message}})
            except (BrokenPipeError, ConnectionResetError, TimeoutError):
                pass
            except Exception:
                # Never send exception repr: it can contain a path or cell value.
                self._reply(500, {"error": {"code": "workspace_error", "message":
                    "The operation could not finish. Check the workspace and available disk space."}})

        def do_GET(self):
            self._handle(False)

        def do_POST(self):
            self._handle(True)

    return _LocalHTTP(("127.0.0.1", port), Handler)


def serve(workspace, host="127.0.0.1", port=8765):
    """Serve until interrupted. Intentionally no auto-open or external binding."""
    with make_server(workspace, host, port) as server:
        print(f"Batchlanding workbench: http://127.0.0.1:{server.server_port}/", flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass
