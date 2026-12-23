"""Phase 3 tests: local stdlib web UI, token auth, validation, lock, HTML safety, and smoke render."""
from __future__ import annotations

import json
import re
import shutil
import subprocess
import sys
import threading
import urllib.error
import urllib.request
from pathlib import Path

import pytest

from blade_editor import server, webui


@pytest.fixture()
def live_ui():
    httpd, token, url = webui.create_server(port=0)
    port = httpd.server_address[1]
    t = threading.Thread(target=httpd.serve_forever, daemon=True)
    t.start()
    try:
        yield f"http://127.0.0.1:{port}", token, url
    finally:
        httpd.shutdown()
        httpd.server_close()
        t.join(timeout=5)


def _req(url: str, method: str = "GET", headers: dict[str, str] | None = None,
         body: bytes | None = None, timeout: float = 10) -> tuple[int, dict[str, str], bytes]:
    req = urllib.request.Request(url, data=body, headers=headers or {}, method=method)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return resp.status, dict(resp.headers.items()), resp.read()
    except urllib.error.HTTPError as err:
        return err.code, dict(err.headers.items()), err.read()


def test_root_token_auth_and_no_file_serving(live_ui):
    base, token, _ = live_ui

    # Missing token -> 403
    code, _, _ = _req(f"{base}/")
    assert code == 403

    # Invalid token -> 403
    code, _, _ = _req(f"{base}/?token=wrong_token")
    assert code == 403

    # Valid token -> 200 text/html
    code, hdrs, raw = _req(f"{base}/?token={token}")
    assert code == 200
    assert "text/html" in hdrs.get("Content-Type", "")
    assert b"Blade Editor" in raw

    # Arbitrary paths / traversal must never serve files
    code, _, _ = _req(f"{base}/pyproject.toml?token={token}")
    assert code == 404
    code, _, _ = _req(f"{base}/../README.md?token={token}")
    assert code == 404


def test_api_info_returns_metadata(live_ui):
    base, token, _ = live_ui

    code, _, _ = _req(f"{base}/api/info", headers={"X-Blade-Token": "invalid"})
    assert code == 403

    code, _, raw = _req(f"{base}/api/info", headers={"X-Blade-Token": token})
    assert code == 200
    data = json.loads(raw.decode("utf-8"))
    assert data["ok"] is True
    res = data["result"]
    assert set(res) >= {"version", "capabilities", "styles", "presets"}
    assert len(res["styles"]["presets"]) == 6
    assert len(res["styles"]["recipes"]) == 12
    assert len(res["presets"]["effects"]) >= 12


def test_post_auto_auth_and_bad_json_validation(live_ui):
    base, token, _ = live_ui

    # Without token -> 403
    code, _, _ = _req(
        f"{base}/api/auto",
        method="POST",
        headers={"Content-Type": "application/json"},
        body=b"{}",
    )
    assert code == 403

    # Non-dict JSON body -> 400
    code, _, raw = _req(
        f"{base}/api/auto",
        method="POST",
        headers={"Content-Type": "application/json", "X-Blade-Token": token},
        body=b"[1, 2, 3]",
    )
    assert code == 400
    data = json.loads(raw.decode("utf-8"))
    assert data["ok"] is False
    assert "object" in data["error"].lower()


def test_post_probe_missing_file_returns_400_not_500(live_ui, tmp_path):
    base, token, _ = live_ui
    missing = str(tmp_path / "does_not_exist.mp4")
    code, _, raw = _req(
        f"{base}/api/probe",
        method="POST",
        headers={"Content-Type": "application/json", "X-Blade-Token": token},
        body=json.dumps({"path": missing}).encode("utf-8"),
    )
    assert code == 400
    data = json.loads(raw.decode("utf-8"))
    assert data["ok"] is False
    assert "not found" in data["error"].lower()


def test_concurrent_post_rejected_with_409(live_ui, monkeypatch):
    base, token, _ = live_ui
    started = threading.Event()
    release = threading.Event()

    def slow_probe(path: str) -> dict:
        started.set()
        release.wait(timeout=5)
        return {"ok": True, "path": path}

    monkeypatch.setattr(server, "probe_media", slow_probe)

    first_result: dict[str, object] = {}

    def run_first():
        code, _, raw = _req(
            f"{base}/api/probe",
            method="POST",
            headers={"Content-Type": "application/json", "X-Blade-Token": token},
            body=json.dumps({"path": "dummy.mp4"}).encode("utf-8"),
        )
        first_result["code"] = code
        first_result["body"] = json.loads(raw.decode("utf-8"))

    t = threading.Thread(target=run_first)
    t.start()
    assert started.wait(timeout=3)

    try:
        code2, _, raw2 = _req(
            f"{base}/api/probe",
            method="POST",
            headers={"Content-Type": "application/json", "X-Blade-Token": token},
            body=json.dumps({"path": "dummy2.mp4"}).encode("utf-8"),
        )
        assert code2 == 409
        data2 = json.loads(raw2.decode("utf-8"))
        assert data2["ok"] is False
        assert "Another job is running" in data2["error"]
    finally:
        release.set()
        t.join(timeout=5)

    assert first_result["code"] == 200
    assert first_result["body"]["ok"] is True


def test_html_has_no_cdn_and_no_innerhtml():
    html = Path(webui.__file__).with_name("webui.html").read_text(encoding="utf-8")
    assert 'lang="fa"' in html and 'dir="rtl"' in html
    assert 'role="status"' in html and 'aria-live="polite"' in html
    assert "innerHTML" not in html
    assert "outerHTML" not in html
    assert "http://" not in html and "https://" not in html


def test_serve_cli_prints_real_port_and_responds():
    proc = subprocess.Popen(
        [sys.executable, "-m", "blade_editor.server", "--ui", "--no-open"],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )
    try:
        assert proc.stdout is not None
        line = proc.stdout.readline().strip()
        m = re.search(r"(http://127\.0\.0\.1:(\d+)/\?token=\S+)", line)
        assert m is not None, f"Unexpected startup output: {line!r}"
        url = m.group(1)
        port = int(m.group(2))
        assert port > 0
        code, hdrs, _ = _req(url)
        assert code == 200
        assert "text/html" in hdrs.get("Content-Type", "")
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait(timeout=5)


def _ffmpeg(args: list[str]) -> None:
    subprocess.run(["ffmpeg", "-y", "-hide_banner", "-loglevel", "error", *args], check=True)


def _write_beat_wav(path: Path, dur: float = 4.0, bpm: float = 120.0, sr: int = 22050) -> None:
    import wave
    import numpy as np

    n = int(dur * sr)
    y = np.zeros(n, dtype=np.float32)
    step = 60.0 / bpm
    k = 0
    while k * step < dur:
        i0 = int(k * step * sr)
        length = min(int(0.08 * sr), n - i0)
        tt = np.arange(length) / sr
        env = np.exp(-tt * 35.0)
        y[i0:i0 + length] += (0.8 * env * np.sin(2 * np.pi * 110.0 * tt)).astype(np.float32)
        k += 1
    pcm = np.clip(y * 32767.0, -32768, 32767).astype(np.int16)
    with wave.open(str(path), "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sr)
        wf.writeframes(pcm.tobytes())


@pytest.mark.skipif(not shutil.which("ffmpeg"), reason="ffmpeg not installed")
def test_api_reference_smoke(live_ui, tmp_path, monkeypatch):
    monkeypatch.setattr(server, "HOME", tmp_path / "projects")
    base, token, _ = live_ui

    ref_a = tmp_path / "ref_a.mp4"
    ref_b = tmp_path / "ref_b.mp4"
    ref = tmp_path / "ref.mp4"
    clip = tmp_path / "clip.mp4"
    music = tmp_path / "music.wav"
    out = tmp_path / "out.mp4"

    _ffmpeg(["-f", "lavfi", "-i", "color=c=red:s=320x240:r=24:d=1", "-c:v", "libx264", "-pix_fmt", "yuv420p", str(ref_a)])
    _ffmpeg(["-f", "lavfi", "-i", "color=c=blue:s=320x240:r=24:d=1", "-c:v", "libx264", "-pix_fmt", "yuv420p", str(ref_b)])
    _ffmpeg([
        "-i", str(ref_a), "-i", str(ref_b),
        "-filter_complex", "[0:v][1:v]concat=n=2:v=1:a=0[v]",
        "-map", "[v]", "-c:v", "libx264", "-pix_fmt", "yuv420p", str(ref),
    ])
    _ffmpeg(["-f", "lavfi", "-i", "testsrc2=size=320x240:rate=24:duration=4", "-c:v", "libx264", "-pix_fmt", "yuv420p", str(clip)])
    _write_beat_wav(music, dur=4.0, bpm=120.0)

    payload = {
        "reference_path": str(ref),
        "sources": [str(clip)],
        "music": str(music),
        "output_path": str(out),
        "duration": 2.5,
        "preview": True,
        "project": "phase3_ref",
    }
    code, _, raw = _req(
        f"{base}/api/reference",
        method="POST",
        headers={"Content-Type": "application/json", "X-Blade-Token": token},
        body=json.dumps(payload).encode("utf-8"),
        timeout=60,
    )
    assert code == 200
    data = json.loads(raw.decode("utf-8"))
    assert data["ok"] is True
    rendered = Path(data["result"]["result"]["output"])
    assert rendered.exists() and rendered.stat().st_size > 0
