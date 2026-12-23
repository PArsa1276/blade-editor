"""Regression tests for Phase 0 code-review hardening fixes:
H-1, H-2, H-3, H-4, M-1, M-2, M-3, M-4, M-5, L-1, L-2, L-3, L-4, R-1, P-1."""

import asyncio
import json
import subprocess
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest
from mcp.server.mcpserver.exceptions import ToolError

from blade_editor import camera, flow, motion, render, server, subject


def test_h1_segment_cache_key_includes_output_fit_and_grade(tmp_path):
    out1 = tmp_path / "a.mp4"
    out2 = tmp_path / "b.mp4"
    work = tmp_path / "work"
    edl1 = {
        "output": {"path": str(out1), "width": 320, "height": 320, "fps": 24, "fit": "cover", "grade": "none"},
        "clips": [{"src": "color:#2288cc", "duration": 0.5}],
    }
    edl2 = {
        "output": {"path": str(out2), "width": 320, "height": 320, "fps": 24, "fit": "contain", "grade": "bw"},
        "clips": [{"src": "color:#2288cc", "duration": 0.5}],
    }
    render.render(edl1, work)
    segs_after_1 = set((work / "segments").glob("seg_*.mkv"))
    render.render(edl2, work)
    segs_after_2 = set((work / "segments").glob("seg_*.mkv"))
    assert len(segs_after_1) == 1
    assert len(segs_after_2) == 2


def test_h2_filtergraph_injection_blocked(tmp_path):
    with pytest.raises(ValueError, match="invalid transition type"):
        render.normalize({
            "output": {"path": str(tmp_path / "out.mp4")},
            "clips": [
                {"src": "color:#000000", "duration": 0.5},
                {"src": "color:#111111", "duration": 0.5, "transition": {"type": "fade,drawtext=text=HACK", "dur": 0.2}},
            ],
        })
    with pytest.raises(ValueError, match="invalid color"):
        render.normalize({
            "output": {"path": str(tmp_path / "out.mp4")},
            "clips": [{"src": "color:black:d=1,drawtext=text=HACK", "duration": 0.5}],
        })


def test_h3_flow_download_non_http_url_returns_false(tmp_path):
    fake_page = SimpleNamespace(url="about:blank")
    ok = asyncio.run(flow._download(fake_page, "abc123", {"url": ""}, tmp_path / "x.mp4"))
    assert ok is False


def test_h4_flow_match_ignores_unrelated_flow_substrings():
    bad_url = "https://example.com/blog/workflow-guide"
    good_url = "https://labs.google/fx/tools/flow/project/123"
    assert not any(bad_url.startswith(m) for m in flow.FLOW_MATCH)
    assert any(good_url.startswith(m) for m in flow.FLOW_MATCH)


def test_m1_budget_resolves_symlinks_and_relative_paths(tmp_path, monkeypatch):
    monkeypatch.setattr(server, "_CALLS", {})
    real = tmp_path / "clip.mp4"
    real.write_bytes(b"12345")
    link = tmp_path / "alias.mp4"
    link.symlink_to(real)
    assert server._budget("analyze_video", str(real)) is None
    assert server._budget("analyze_video", str(link)) is None
    res = server._budget("analyze_video", str(real))
    assert res and res.get("limit_reached") is True


def test_m2_subject_cutout_missing_background_file_errors_clearly(tmp_path):
    clip = tmp_path / "in.mp4"
    clip.write_bytes(b"0")
    with pytest.raises(ToolError, match="File not found"):
        server.subject_cutout(str(clip), str(tmp_path / "out.mp4"), background="missing_dir/bg.mp4")


def test_m3_subject_cutout_zero_fps_falls_back_to_30(tmp_path, monkeypatch):
    seen_fps = {}

    def fake_run(cmd, *a, **k):
        if cmd[0] == "ffprobe":
            return SimpleNamespace(stdout=json.dumps({"streams": [{"width": 64, "height": 64, "r_frame_rate": "0/0"}]}), returncode=0)
        return SimpleNamespace(stdout="", returncode=0)

    def fake_mask(piece, out_mask, W, H, fps, *a, **k):
        seen_fps["fps"] = fps
        Path(out_mask).write_bytes(b"0")
        return out_mask

    monkeypatch.setattr(subprocess, "run", fake_run)
    monkeypatch.setattr(subject, "mask_video", fake_mask)
    monkeypatch.setattr(subject, "device", lambda m: "cpu")
    out = tmp_path / "out.mov"
    r = subject.cutout(str(tmp_path / "in.mp4"), str(out), background="transparent", clean_edges=False)
    assert seen_fps["fps"] == 30
    assert r["fps"] == 30


def test_m4_clean_edges_kills_and_waits_all_processes_on_broken_pipe(tmp_path, monkeypatch):
    events = []

    class FakeProc:
        def __init__(self, name, fail_write=False):
            self.name = name
            self.returncode = 1 if fail_write else 0
            self._killed = False
            self.stdout = SimpleNamespace(read=lambda n: b"\x80" * n)
            self.stdin = SimpleNamespace(
                write=self._write if fail_write else (lambda b: None),
                close=lambda: None,
            )

        def _write(self, _data):
            raise BrokenPipeError("encoder died")

        def poll(self):
            return None if not self._killed else self.returncode

        def kill(self):
            self._killed = True
            events.append(("kill", self.name))

        def wait(self):
            events.append(("wait", self.name))
            return self.returncode

    procs = [FakeProc("dv"), FakeProc("dm"), FakeProc("enc", fail_write=True)]
    it = iter(procs)
    monkeypatch.setattr(subprocess, "Popen", lambda *a, **k: next(it))
    with pytest.raises(RuntimeError, match="Could not write the cleaned subject video"):
        subject._clean_edges(str(tmp_path / "v.mp4"), str(tmp_path / "m.mkv"), str(tmp_path / "out.mkv"), 4, 4, 24)
    assert ("kill", "dv") in events
    assert ("kill", "dm") in events
    assert ("kill", "enc") in events
    assert ("wait", "enc") in events


def test_m5_motion_render_and_template_cleanup_on_error(tmp_path, monkeypatch):
    out = tmp_path / "title.mov"
    monkeypatch.setattr(motion, "ensure_kinetograph", lambda: ["fake-kg"])

    def fake_run(cmd, *a, **k):
        out_idx = cmd.index("-o") + 1
        Path(cmd[out_idx]).write_bytes(b"temp-prores")
        if cmd[out_idx].endswith("_white.mov"):
            return SimpleNamespace(returncode=1, stderr="boom", stdout="")
        return SimpleNamespace(returncode=0, stderr="", stdout="")

    monkeypatch.setattr(subprocess, "run", fake_run)
    with pytest.raises(RuntimeError, match="kinetograph render failed"):
        motion.template("title", out)
    assert not out.with_name("title_black.mov").exists()
    assert not out.with_name("title_white.mov").exists()
    assert not (tmp_path / ".motion_title").exists()


def test_l1_fix_transcript_does_not_overwrite_fixed_input(tmp_path):
    tr = {"language": "en", "duration": 2.0, "segments": [{"start": 0.0, "end": 1.0, "text": "hello", "words": []}]}
    p = tmp_path / "sample_fixed.json"
    p.write_text(json.dumps(tr), encoding="utf-8")
    r1 = server.fix_transcript(str(p), {"0": "hello world"})
    out1 = Path(r1["transcript_path"])
    assert out1.name == "sample_fixed2.json"
    r2 = server.fix_transcript(str(out1), {"0": "hello again"})
    out2 = Path(r2["transcript_path"])
    assert out2.name == "sample_fixed3.json"
    assert json.loads(p.read_text(encoding="utf-8"))["segments"][0]["text"] == "hello"


def test_l2_add_version_never_collides_after_delete(tmp_path, monkeypatch):
    monkeypatch.setattr(server, "HOME", tmp_path)
    edl = {"output": {"path": str(tmp_path / "vid.mp4")}, "clips": []}
    v1 = server._add_version(edl, True, "one", "proj")
    v2 = server._add_version(edl, True, "two", "proj")
    v3 = server._add_version(edl, True, "three", "proj")
    assert (v1, v2, v3) == (1, 2, 3)
    d = server._versions_dir(edl["output"]["path"], "proj")
    (d / "v002.json").unlink()
    v4 = server._add_version(edl, True, "four", "proj")
    assert v4 == 4


def test_l3_save_same_second_no_collision(tmp_path):
    p1 = server._save(tmp_path, "edl", {"n": 1})
    p2 = server._save(tmp_path, "edl", {"n": 2})
    assert p1 != p2
    assert json.loads(Path(p1).read_text())["n"] == 1
    assert json.loads(Path(p2).read_text())["n"] == 2


def test_l4_missing_texts_file_raises_value_error(tmp_path):
    with pytest.raises(ValueError, match="Texts file not found"):
        render.normalize({
            "output": {"path": str(tmp_path / "out.mp4")},
            "clips": [{"src": "color:#000000", "duration": 0.5}],
            "texts": [str(tmp_path / "does_not_exist.json")],
        })


def test_r1_subject_cutout_alpha_color_not_passed_to_abs(tmp_path, monkeypatch):
    seen = {}
    orig_abs = server._abs

    def spy_abs(p):
        assert p != "red@0.5", "_abs must not be called for alpha color"
        return orig_abs(p)

    def fake_cutout(src, out, bg, *a, **k):
        seen["bg"] = bg
        return {"output": out, "background": bg}

    monkeypatch.setattr(server, "_abs", spy_abs)
    monkeypatch.setattr(subject, "cutout", fake_cutout)
    clip = tmp_path / "in.mp4"
    clip.write_bytes(b"0")
    r = server.subject_cutout(str(clip), str(tmp_path / "out.mp4"), background="red@0.5")
    assert seen["bg"] == "red@0.5"
    assert r["background"] == "red@0.5"


def test_p1_extract_motion_empty_measurement_returns_empty_safely(tmp_path, monkeypatch):
    clip = tmp_path / "tiny.mp4"
    clip.write_bytes(b"0")
    empty = {"t": np.zeros(0), "x": np.zeros(0), "y": np.zeros(0), "rot": np.zeros(0), "zoom": np.zeros(0), "fps": 30.0}
    monkeypatch.setattr(camera, "measure", lambda *a, **k: empty)
    r = server.extract_motion(str(clip))
    assert r == {"keys": [], "moves": [], "duration": 0.0}


def test_m6_streaming_read_and_memory_cap(tmp_path, monkeypatch):
    from blade_editor import ff
    clip = tmp_path / "clip.mp4"
    subprocess.run(
        ["ffmpeg", "-hide_banner", "-v", "error", "-y",
         "-f", "lavfi", "-i", "testsrc2=s=160x120:r=10:d=1",
         "-f", "lavfi", "-i", "sine=f=440:d=1",
         "-c:v", "libx264", "-preset", "ultrafast", "-c:a", "aac", str(clip)],
        check=True,
    )
    frames, fps = ff.read_gray_frames(clip, width=80, fps=10)
    assert frames.ndim == 3 and len(frames) >= 8 and fps == 10
    audio = ff.read_audio_mono(clip, sr=8000)
    assert audio.dtype == np.float32 and len(audio) >= 7000
    monkeypatch.setenv("BLADE_MAX_MEDIA_BYTES", "1024")
    with pytest.raises(ff.FFError, match="BLADE_MAX_MEDIA_BYTES"):
        ff.read_gray_frames(clip, width=80, fps=10)


def test_o4_cube_lut_path_escapes_single_quotes():
    from blade_editor import effects
    out = effects.grade("/tmp/user's_lut.cube")
    assert out == ["lut3d=file='/tmp/user\\'s_lut.cube'"]
