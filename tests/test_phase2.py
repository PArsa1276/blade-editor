"""Phase 2 tests: local effect presets, transition presets, and local upscaling."""
from __future__ import annotations

import re
import shutil
import subprocess
from pathlib import Path

import pytest
from mcp.server.mcpserver.exceptions import ToolError

from blade_editor import effects, ff, server


def test_effect_and_transition_presets_valid():
    assert len(effects.EFFECT_PRESETS) >= 12
    for name, spec in effects.EFFECT_PRESETS.items():
        assert spec["category"]
        assert spec["description"]
        resolved = effects.resolve_effect_preset(name, at=0.5, dur=0.4)
        effects.validate(resolved["effects"])
        if resolved["grade"] is not None:
            assert resolved["grade"] in effects.GRADES

    # Colour grades also work as effect preset names.
    grade_res = effects.resolve_effect_preset("teal_orange")
    assert grade_res == {"grade": "teal_orange", "effects": []}

    assert len(effects.TRANSITION_PRESETS) >= 20
    for name, spec in effects.TRANSITION_PRESETS.items():
        assert re.fullmatch(r"[a-z0-9_]+", spec["type"])
        assert spec["dur"] >= 0.0
        tr = effects.resolve_transition_preset(name)
        assert tr["type"] == spec["type"]


def test_effect_presets_tool_and_capabilities():
    info = server.effect_presets()
    assert len(info["effects"]) == len(effects.EFFECT_PRESETS)
    assert len(info["transitions"]) == len(effects.TRANSITION_PRESETS)
    assert "teal_orange" in info["grades"]
    assert "none" not in info["grades"]

    caps = server.capabilities()
    assert caps["effect_presets"] == info


def test_apply_effect_preset_rejects_unknown(tmp_path):
    clip = tmp_path / "clip.mp4"
    clip.write_bytes(b"fake")
    with pytest.raises(ToolError) as exc_info:
        server.apply_effect_preset(
            path=str(clip),
            output_path=str(tmp_path / "out.mp4"),
            preset="not_a_real_preset",
        )
    msg = str(exc_info.value)
    assert "ValueError" in msg
    assert "cinematic_film" in msg
    assert "cyber_glitch" in msg


def test_join_with_transition_validation(tmp_path):
    clip = tmp_path / "clip.mp4"
    clip.write_bytes(b"fake")
    with pytest.raises(ToolError, match="at least 2 clips"):
        server.join_with_transition(clips=[str(clip)], output_path=str(tmp_path / "out.mp4"))

    with pytest.raises(ToolError, match="Unknown transition preset"):
        server.join_with_transition(
            clips=[str(clip), str(clip)],
            output_path=str(tmp_path / "out.mp4"),
            transition="made_up_transition",
        )


def test_upscale_video_validation(tmp_path, monkeypatch):
    clip = tmp_path / "clip.mp4"
    clip.write_bytes(b"fake")
    with pytest.raises(ToolError, match="scale must be 2 or 4"):
        server.upscale_video(path=str(clip), output_path=str(tmp_path / "out.mp4"), scale=3)

    with pytest.raises(ToolError, match="engine must be"):
        server.upscale_video(path=str(clip), output_path=str(tmp_path / "out.mp4"), engine="magic")

    monkeypatch.setattr(shutil, "which", lambda cmd: None)
    monkeypatch.setattr(ff, "probe", lambda p: {"video": {"width": 160, "height": 120, "fps": 24}})
    with pytest.raises(ToolError, match="realesrgan-ncnn-vulkan not found"):
        server.upscale_video(path=str(clip), output_path=str(tmp_path / "out.mp4"), engine="realesrgan")


def _ffmpeg(args: list[str]) -> None:
    subprocess.run(["ffmpeg", "-y", "-hide_banner", "-loglevel", "error", *args], check=True)


@pytest.mark.skipif(not shutil.which("ffmpeg"), reason="ffmpeg not installed")
def test_apply_effect_preset_and_transition_and_upscale_smoke(tmp_path, monkeypatch):
    monkeypatch.setattr(server, "HOME", tmp_path / "projects")
    clip1 = tmp_path / "c1.mp4"
    clip2 = tmp_path / "c2.mp4"
    _ffmpeg(["-f", "lavfi", "-i", "color=c=red:s=160x120:r=24:d=1.2", "-c:v", "libx264", "-pix_fmt", "yuv420p", str(clip1)])
    _ffmpeg(["-f", "lavfi", "-i", "color=c=blue:s=160x120:r=24:d=1.2", "-c:v", "libx264", "-pix_fmt", "yuv420p", str(clip2)])

    # 1) apply_effect_preset
    fx_out = tmp_path / "fx.mp4"
    fx_res = server.apply_effect_preset(
        path=str(clip1),
        output_path=str(fx_out),
        preset="cinematic_film",
        preview=False,
        project="phase2_smoke",
    )
    assert Path(fx_res["result"]["output"]).exists()
    assert Path(fx_res["edl_path"]).exists()
    assert fx_res["preset"] == "cinematic_film"

    # 2) join_with_transition
    tr_out = tmp_path / "joined.mp4"
    tr_res = server.join_with_transition(
        clips=[str(clip1), str(clip2)],
        output_path=str(tr_out),
        transition="slideleft",
        dur=0.3,
        preview=False,
        project="phase2_smoke",
    )
    assert Path(tr_res["result"]["output"]).exists()
    assert tr_res["transition"] == {"type": "slideleft", "dur": 0.3}

    # 3) upscale_video (ffmpeg Lanczos 2x)
    up_out = tmp_path / "upscaled.mp4"
    up_res = server.upscale_video(
        path=str(clip1),
        output_path=str(up_out),
        scale=2,
        engine="ffmpeg",
    )
    assert up_out.exists()
    assert up_res["engine"] == "ffmpeg_lanczos"
    assert up_res["before"] == [160, 120]
    assert up_res["after"] == [320, 240]
