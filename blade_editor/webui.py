"""Minimal local web UI for Blade Editor (stdlib only, 127.0.0.1 + token auth)."""
from __future__ import annotations

import json
import secrets
import sys
import threading
import traceback
import urllib.parse
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

from mcp.server.mcpserver.exceptions import ToolError

from . import __version__, server

MAX_BODY_BYTES = 1_048_576  # 1 MB
_HTML_PATH = Path(__file__).with_name("webui.html")
_JOB_LOCK = threading.Lock()


class _BadInput(ValueError):
    """Raised when an HTTP request body fails boundary validation."""


def _req_str(data: dict[str, Any], key: str) -> str:
    val = data.get(key)
    if not isinstance(val, str) or not val.strip():
        raise _BadInput(f"Field {key!r} must be a non-empty string.")
    return val


def _opt_str(data: dict[str, Any], key: str, default: str | None = None) -> str | None:
    val = data.get(key, default)
    if val is None or val == "":
        return default
    if not isinstance(val, str):
        raise _BadInput(f"Field {key!r} must be a string.")
    return val


def _req_str_list(data: dict[str, Any], key: str, min_items: int = 1) -> list[str]:
    val = data.get(key)
    if not isinstance(val, list) or len(val) < min_items:
        raise _BadInput(f"Field {key!r} must be a list of at least {min_items} non-empty string(s).")
    out: list[str] = []
    for item in val:
        if not isinstance(item, str) or not item.strip():
            raise _BadInput(f"Every item in {key!r} must be a non-empty string.")
        out.append(item)
    return out


def _opt_num(data: dict[str, Any], key: str, default: float | None = None,
             min_val: float | None = None, max_val: float | None = None) -> float | None:
    val = data.get(key, default)
    if val is None or val == "":
        return default
    if isinstance(val, bool) or not isinstance(val, (int, float)):
        raise _BadInput(f"Field {key!r} must be a number.")
    num = float(val)
    if min_val is not None and num < min_val:
        raise _BadInput(f"Field {key!r} must be >= {min_val}.")
    if max_val is not None and num > max_val:
        raise _BadInput(f"Field {key!r} must be <= {max_val}.")
    return num


def _opt_int(data: dict[str, Any], key: str, default: int) -> int:
    val = data.get(key, default)
    if val is None or val == "":
        return default
    if isinstance(val, bool) or not isinstance(val, int):
        raise _BadInput(f"Field {key!r} must be an integer.")
    return val


def _opt_bool(data: dict[str, Any], key: str, default: bool = False) -> bool:
    val = data.get(key, default)
    if val is None:
        return default
    if not isinstance(val, bool):
        raise _BadInput(f"Field {key!r} must be a boolean.")
    return val


def _is_client_error(exc: Exception) -> bool:
    if isinstance(exc, (_BadInput, ValueError)):
        return True
    if isinstance(exc, ToolError):
        if isinstance(exc.__cause__, ValueError):
            return True
        if str(exc).startswith("ValueError:"):
            return True
    return False


def _dispatch_post(path: str, data: dict[str, Any]) -> Any:
    if path == "/api/probe":
        return server.probe_media(_req_str(data, "path"))

    if path == "/api/reference":
        return server.edit_from_reference(
            reference_path=_req_str(data, "reference_path"),
            sources=_req_str_list(data, "sources", min_items=1),
            music=_req_str(data, "music"),
            output_path=_req_str(data, "output_path"),
            duration=_opt_num(data, "duration", default=None, min_val=0.1, max_val=3600.0),
            preview=_opt_bool(data, "preview", default=False),
            project=_opt_str(data, "project", default=None),
        )

    if path == "/api/auto":
        return server.auto_edit(
            sources=_req_str_list(data, "sources", min_items=1),
            music=_req_str(data, "music"),
            output_path=_req_str(data, "output_path"),
            style=_opt_str(data, "style", default="hype") or "hype",
            duration=_opt_num(data, "duration", default=None, min_val=0.1, max_val=3600.0),
            preview=_opt_bool(data, "preview", default=False),
            project=_opt_str(data, "project", default=None),
        )

    if path == "/api/effect":
        return server.apply_effect_preset(
            path=_req_str(data, "path"),
            output_path=_req_str(data, "output_path"),
            preset=_req_str(data, "preset"),
            at=_opt_num(data, "at", default=0.0, min_val=0.0, max_val=36000.0) or 0.0,
            dur=_opt_num(data, "dur", default=None, min_val=0.01, max_val=3600.0),
            preview=_opt_bool(data, "preview", default=False),
            project=_opt_str(data, "project", default=None),
        )

    if path == "/api/join":
        return server.join_with_transition(
            clips=_req_str_list(data, "clips", min_items=2),
            output_path=_req_str(data, "output_path"),
            transition=_opt_str(data, "transition", default="fade") or "fade",
            dur=_opt_num(data, "dur", default=None, min_val=0.0, max_val=10.0),
            preview=_opt_bool(data, "preview", default=False),
            project=_opt_str(data, "project", default=None),
        )

    if path == "/api/upscale":
        return server.upscale_video(
            path=_req_str(data, "path"),
            output_path=_req_str(data, "output_path"),
            scale=_opt_int(data, "scale", default=2),
            engine=_opt_str(data, "engine", default="auto") or "auto",
            sharpen=_opt_num(data, "sharpen", default=0.5, min_val=0.0, max_val=2.0) or 0.0,
        )

    return None


def _make_handler(token: str) -> type[BaseHTTPRequestHandler]:
    class BladeUIHandler(BaseHTTPRequestHandler):
        def log_message(self, format: str, *args: Any) -> None:
            # Keep stdout clean for the printed URL; log quietly to stderr.
            sys.stderr.write(f"[blade-ui] {self.address_string()} - {format % args}\n")

        def _send_json(self, status: int, payload: dict[str, Any]) -> None:
            raw = json.dumps(payload, ensure_ascii=False).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(raw)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(raw)

        def _check_token(self, parsed: urllib.parse.ParseResult) -> bool:
            qs = urllib.parse.parse_qs(parsed.query)
            candidate = self.headers.get("X-Blade-Token") or (qs.get("token", [""])[0])
            if not candidate or not secrets.compare_digest(candidate, token):
                self._send_json(403, {"ok": False, "error": "Forbidden: missing or invalid token."})
                return False
            return True

        def _read_json_body(self) -> dict[str, Any]:
            length_hdr = self.headers.get("Content-Length")
            if length_hdr is None:
                raise _BadInput("Missing Content-Length header.")
            try:
                length = int(length_hdr)
            except ValueError as exc:
                raise _BadInput("Invalid Content-Length header.") from exc
            if length < 0 or length > MAX_BODY_BYTES:
                raise _BadInput(f"Request body exceeds limit ({MAX_BODY_BYTES} bytes).")
            raw = self.rfile.read(length)
            if len(raw) > MAX_BODY_BYTES:
                raise _BadInput(f"Request body exceeds limit ({MAX_BODY_BYTES} bytes).")
            try:
                parsed = json.loads(raw.decode("utf-8"))
            except (UnicodeDecodeError, json.JSONDecodeError) as exc:
                raise _BadInput(f"Invalid JSON body: {exc}") from exc
            if not isinstance(parsed, dict):
                raise _BadInput("JSON body must be an object.")
            return parsed

        def do_GET(self) -> None:
            parsed = urllib.parse.urlparse(self.path)
            if not self._check_token(parsed):
                return

            if parsed.path == "/":
                try:
                    html = _HTML_PATH.read_bytes()
                except OSError as exc:
                    traceback.print_exc(file=sys.stderr)
                    self._send_json(500, {"ok": False, "error": f"UI file unavailable: {exc}"})
                    return
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(html)))
                self.send_header("Cache-Control", "no-store")
                self.end_headers()
                self.wfile.write(html)
                return

            if parsed.path == "/api/info":
                try:
                    info = {
                        "version": __version__,
                        "capabilities": server.capabilities(),
                        "styles": server.styles(),
                        "presets": server.effect_presets(),
                    }
                    self._send_json(200, {"ok": True, "result": info})
                except Exception as exc:
                    traceback.print_exc(file=sys.stderr)
                    self._send_json(500, {"ok": False, "error": str(exc)})
                return

            self._send_json(404, {"ok": False, "error": "Not found."})

        def do_POST(self) -> None:
            parsed = urllib.parse.urlparse(self.path)
            if not self._check_token(parsed):
                return

            if parsed.path not in {
                "/api/probe",
                "/api/reference",
                "/api/auto",
                "/api/effect",
                "/api/join",
                "/api/upscale",
            }:
                self._send_json(404, {"ok": False, "error": "Not found."})
                return

            try:
                data = self._read_json_body()
            except _BadInput as exc:
                self._send_json(400, {"ok": False, "error": str(exc)})
                return

            if not _JOB_LOCK.acquire(blocking=False):
                self._send_json(409, {"ok": False, "error": "Another job is running"})
                return

            try:
                result = _dispatch_post(parsed.path, data)
                self._send_json(200, {"ok": True, "result": result})
            except Exception as exc:
                if _is_client_error(exc):
                    self._send_json(400, {"ok": False, "error": str(exc)})
                else:
                    traceback.print_exc(file=sys.stderr)
                    self._send_json(500, {"ok": False, "error": str(exc)})
            finally:
                _JOB_LOCK.release()

    return BladeUIHandler


def create_server(port: int = 0, token: str | None = None) -> tuple[ThreadingHTTPServer, str, str]:
    """Create a bound ThreadingHTTPServer on 127.0.0.1 and return (httpd, token, url)."""
    tok = token or secrets.token_urlsafe(24)
    httpd = ThreadingHTTPServer(("127.0.0.1", port), _make_handler(tok))
    actual_port = httpd.server_address[1]
    url = f"http://127.0.0.1:{actual_port}/?token={tok}"
    return httpd, tok, url


def serve(port: int = 0, open_browser: bool = True) -> None:
    """Start the local Blade Editor web UI on 127.0.0.1 with token protection."""
    httpd, _tok, url = create_server(port=port)
    print(f"Blade Editor UI: {url}", flush=True)
    if open_browser:
        webbrowser.open(url)
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        httpd.server_close()
