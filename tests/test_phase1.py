"""Phase 1 tests: named recipe styles, styles(), and edit_from_reference()."""
from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

import pytest
from mcp.server.mcpserver.exceptions import ToolError

from blade_editor import autoedit, effects, recipes, render, server

VALID_STYLE_KEYS = {
    "cut_every",
    "punch",
    "flash",
    "shake",
    "glitch",
    "grade",
    "transition",
    "slow_zoom",
    "letterbox",
    "ramp",
    "pattern",
}


def test_recipes_have_styles():
    assert len(recipes.RECIPES) == 12
    by_name = {}
    for rec in recipes.RECIPES:
        assert "style" in rec and isinstance(rec["style"], dict), f"{rec['name']} missing style"
        st = rec["style"]
        unknown = set(st) - VALID_STYLE_KEYS
        assert not unknown, f"{rec['name']} has invalid style keys: {unknown}"
        assert st["grade"] in effects.GRADES, f"{rec['name']} has unknown grade {st['grade']!r}"
        assert "cut_every" in st
        by_name[rec["name"]] = st

    assert by_name["beat_sync_flash"] == autoedit.PRESETS["hype"]
    assert by_name["velocity_edit"] == autoedit.PRESETS["velocity"]
    assert by_name["cinematic_travel"] == autoedit.PRESETS["cinematic"]
    assert by_name["glitch_tech"] == autoedit.PRESETS["glitch"]
    assert by_name["smooth_aesthetic"] == autoedit.PRESETS["smooth"]


def test_auto_edit_accepts_builtin_recipe_name(tmp_path, monkeypatch):
    clip = tmp_path / "clip.mp4"
    music = tmp_path / "music.wav"
    out = tmp_path / "out.mp4"
    clip.write_bytes(b"fake")
    music.write_bytes(b"fake")

    seen: list[dict | str] = []

    def fake_build_edl(src, mus, out_path, style, *args, **kwargs):
        seen.append(style)
        return {
            "output": {"path": out_path, "width": 1080, "height": 1920, "fps": 30},
            "clips": [],
            "_meta": {"style": style},
        }

    monkeypatch.setattr(server, "HOME", tmp_path / "projects")
    monkeypatch.setattr(autoedit, "build_edl", fake_build_edl)
    monkeypatch.setattr(render, "render", lambda edl, work, preview=False: {"path": edl["output"]["path"]})
    monkeypatch.setattr(recipes, "user_recipes", lambda: [])

    res = server.auto_edit(
        sources=[str(clip)],
        music=str(music),
        output_path=str(out),
        style="beat_sync_flash",
        project="phase1_builtin",
    )
    assert res["result"]["path"] == str(out.resolve())
    assert seen == [autoedit.PRESETS["hype"]]

    # User recipe with the same name overrides built-in recipe.
    custom = {"cut_every": 3, "punch": 0.9, "flash": 0.0, "shake": 0.0, "glitch": 0.0, "grade": "cyber", "transition": "cut"}
    monkeypatch.setattr(recipes, "user_recipes", lambda: [{"name": "beat_sync_flash", "style": custom}])
    seen.clear()
    server.auto_edit(
        sources=[str(clip)],
        music=str(music),
        output_path=str(out),
        style="beat_sync_flash",
        project="phase1_builtin",
    )
    assert seen == [custom]


def test_auto_edit_rejects_unknown_style_with_allowed_list(tmp_path, monkeypatch):
    clip = tmp_path / "clip.mp4"
    music = tmp_path / "music.wav"
    out = tmp_path / "out.mp4"
    clip.write_bytes(b"fake")
    music.write_bytes(b"fake")
    monkeypatch.setattr(server, "HOME", tmp_path / "projects")
    monkeypatch.setattr(recipes, "user_recipes", lambda: [])

    with pytest.raises(ToolError) as exc_info:
        server.auto_edit(
            sources=[str(clip)],
            music=str(music),
            output_path=str(out),
            style="نام‌ناشناس",
            project="phase1_unknown",
        )
    msg = str(exc_info.value)
    assert "ValueError" in msg
    assert "hype" in msg
    assert "beat_sync_flash" in msg
    assert "sport_highlight" in msg


def test_styles_lists_presets_and_recipes(monkeypatch):
    monkeypatch.setattr(recipes, "user_recipes", lambda: [{"name": "my_saved_look", "style": {"grade": "warm"}}])
    info = server.styles()
    assert len(info["presets"]) == 6
    assert set(info["presets"]) == set(autoedit.PRESETS)
    assert len(info["recipes"]) == 12
    for item in info["recipes"]:
        assert set(item) == {"name", "idea", "grade", "cut_every"}
        assert item["grade"] in effects.GRADES
    assert info["user"] == ["my_saved_look"]

    caps = server.capabilities()
    assert caps["auto_edit_styles"] == info


def _ffmpeg(args: list[str]) -> None:
    subprocess.run(["ffmpeg", "-y", "-hide_banner", "-loglevel", "error", *args], check=True)


def _write_beat_wav(path: Path, dur: float = 4.0, bpm: float = 120.0, sr: int = 22050) -> None:
    import wave
    import numpy as np

    n = int(dur * sr)
    t = np.arange(n) / sr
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
def test_edit_from_reference_smoke(tmp_path, monkeypatch):
    monkeypatch.setattr(server, "HOME", tmp_path / "projects")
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

    calls = 0
    orig = autoedit.style_from_reference

    def spy(path: str):
        nonlocal calls
        calls += 1
        return orig(path)

    monkeypatch.setattr(autoedit, "style_from_reference", spy)

    res = server.edit_from_reference(
        reference_path=str(ref),
        sources=[str(clip)],
        music=str(music),
        output_path=str(out),
        duration=2.5,
        preview=True,
        project="phase1_ref",
    )

    assert calls == 1
    rendered = Path(res["result"]["output"])
    assert rendered.exists() and rendered.stat().st_size > 0
    assert Path(res["edl_path"]).exists()
    assert isinstance(res["style"], dict)
    assert isinstance(res["reference_summary"], dict)
    assert "meta" in res and "result" in res
