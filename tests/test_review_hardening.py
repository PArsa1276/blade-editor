"""Regression tests for code-review hardening fixes (H-1..H-4, M-1..M-5, M-7, L-1..L-6)."""

import asyncio
import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from blade_editor import flow, render, server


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
    assert len(segs_after_2) == 2, "Changing output.fit/output.grade must create a new cached segment"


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
    # 3rd call via either path hits the cap of 2.
    res = server._budget("analyze_video", str(real))
    assert res and res.get("limit_reached") is True


def test_m2_subject_cutout_missing_background_file_errors_clearly(tmp_path):
    from mcp.server.mcpserver.exceptions import ToolError
    clip = tmp_path / "in.mp4"
    clip.write_bytes(b"0")
    with pytest.raises(ToolError, match="File not found"):
        server.subject_cutout(str(clip), str(tmp_path / "out.mp4"), background="missing_dir/bg.mp4")


def test_l1_fix_transcript_does_not_overwrite_fixed_input(tmp_path):
    tr = {"language": "en", "duration": 2.0, "segments": [{"start": 0.0, "end": 1.0, "text": "hello", "words": []}]}
    p = tmp_path / "sample_fixed.json"
    p.write_text(json.dumps(tr), encoding="utf-8")
    r = server.fix_transcript(str(p), {"0": "hello world"})
    out = Path(r["transcript_path"])
    assert out.resolve() != p.resolve()
    assert out.name == "sample_fixed2.json"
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


def test_r1_subject_cutout_allows_alpha_color_not_treated_as_path(tmp_path, monkeypatch):
    from blade_editor import subject
    seen = {}
    def fake_cutout(src, out, bg, *a, **k):
        seen["bg"] = bg
        return {"output": out, "background": bg}
    monkeypatch.setattr(subject, "cutout", fake_cutout)
    clip = tmp_path / "in.mp4"
    clip.write_bytes(b"0")
    r = server.subject_cutout(str(clip), str(tmp_path / "out.mp4"), background="red@0.5")
    assert seen["bg"] == "red@0.5"
    assert r["background"] == "red@0.5"


def test_p1_extract_motion_empty_measurement_returns_empty_safely(tmp_path, monkeypatch):
    import numpy as np
    from blade_editor import camera
    clip = tmp_path / "tiny.mp4"
    clip.write_bytes(b"0")
    empty = {"t": np.zeros(0), "x": np.zeros(0), "y": np.zeros(0), "rot": np.zeros(0), "zoom": np.zeros(0), "fps": 30.0}
    monkeypatch.setattr(camera, "measure", lambda *a, **k: empty)
    r = server.extract_motion(str(clip))
    assert r == {"keys": [], "moves": [], "duration": 0.0}


def test_o1_allowed_roots_enforced(tmp_path, monkeypatch):
    allowed = tmp_path / "allowed"
    outside = tmp_path / "outside"
    allowed.mkdir()
    outside.mkdir()
    ok_file = allowed / "ok.mp4"
    bad_file = outside / "secret.mp4"
    ok_file.write_bytes(b"1")
    bad_file.write_bytes(b"2")
    monkeypatch.setenv("BLADE_ALLOWED_ROOTS", str(allowed))
    assert server._abs(str(ok_file)) == str(ok_file.resolve())
    with pytest.raises(ValueError, match="BLADE_ALLOWED_ROOTS"):
        server._abs(str(bad_file))


def test_o4_cube_lut_path_escapes_single_quotes():
    from blade_editor import effects
    out = effects.grade("/tmp/user's_lut.cube")
    assert out == ["lut3d=file='/tmp/user\\'s_lut.cube'"]


def test_score_windows_rejects_static_white_title_cards():
    from blade_editor import autoedit
    analysis = {
        "file": {"duration": 10.0},
        "shots": [
            {"start": 0.0, "end": 4.0, "duration": 4.0},  # white static title card
            {"start": 4.0, "end": 9.0, "duration": 5.0},  # real moving action
        ],
        "per_second": [
            {"activity": 0.2, "camera_speed": 0.0, "brightness": 245.0},
            {"activity": 0.1, "camera_speed": 0.0, "brightness": 248.0},
            {"activity": 0.1, "camera_speed": 0.0, "brightness": 246.0},
            {"activity": 0.2, "camera_speed": 0.0, "brightness": 244.0},
            {"activity": 14.0, "camera_speed": 2.0, "brightness": 120.0},
            {"activity": 16.0, "camera_speed": 2.5, "brightness": 115.0},
            {"activity": 15.0, "camera_speed": 1.8, "brightness": 125.0},
            {"activity": 12.0, "camera_speed": 1.5, "brightness": 118.0},
            {"activity": 13.0, "camera_speed": 2.1, "brightness": 122.0},
            {"activity": 11.0, "camera_speed": 1.4, "brightness": 119.0},
        ],
    }
    wins = autoedit._score_windows(analysis, length=1.5)
    assert wins and all(t >= 4.0 for t, _, _ in wins), f"Title card leaked into windows: {wins}"
