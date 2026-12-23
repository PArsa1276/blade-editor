"""Tests for Katana-level upgrades: AE-style effects, 18 grades, 12 SFX, 14 presets,
drop detection, auto-SFX, inspect_folder, and one-call talking_edit."""

import subprocess
from pathlib import Path

import pytest

from blade_editor import autoedit, director, effects, ff, qa, render, server, sfx


def _ff(*args):
    subprocess.run(["ffmpeg", "-hide_banner", "-v", "error", "-y", *args], check=True)


@pytest.fixture(scope="module")
def synth_media(tmp_path_factory):
    d = tmp_path_factory.mktemp("katana")
    # 120 BPM beat with a clear loudness drop at second 4 (quiet 0-4s, loud 4-10s).
    _ff("-f", "lavfi", "-i", "sine=f=1000:d=0.04,apad=pad_dur=0.46", "-t", "0.5", str(d / "click.wav"))
    _ff("-stream_loop", "19", "-i", str(d / "click.wav"), "-t", "10", "-ar", "44100",
        "-af", "volume='if(lt(t,4.0),0.25,1.0)':eval=frame", str(d / "drop_beat.wav"))
    # Multi-shot video clip (9 seconds).
    _ff("-f", "lavfi", "-i", "testsrc2=s=480x270:r=30:d=3",
        "-f", "lavfi", "-i", "smptehdbars=s=480x270:r=30:d=3",
        "-f", "lavfi", "-i", "mandelbrot=s=480x270:r=30,trim=duration=3",
        "-filter_complex", "[0:v]format=yuv420p[a];[1:v]format=yuv420p[b];[2:v]format=yuv420p[c];"
                           "[a][b][c]concat=n=3:v=1[v]",
        "-map", "[v]", "-c:v", "libx264", "-preset", "ultrafast", str(d / "broll.mp4"))
    # Synthetic talking-head video with speech bursts separated by 0.7s pauses.
    _ff("-f", "lavfi", "-i", "testsrc2=s=480x270:r=30:d=6",
        "-f", "lavfi", "-i", "sine=f=320:d=1.2,apad=pad_dur=0.7",
        "-filter_complex", "[1:a]aloop=loop=2:size=83790,atrim=duration=6[a]",
        "-map", "0:v", "-map", "[a]", "-c:v", "libx264", "-preset", "ultrafast",
        "-c:a", "aac", str(d / "talk_clip.mp4"))
    return d


def test_all_12_sfx_generate(tmp_path):
    kinds = sfx.kinds()
    assert len(kinds) >= 12
    for expected in ("pop", "bass_drop", "camera_shutter", "tape_stop", "ding"):
        assert expected in kinds
    for k in kinds:
        p = sfx.make(k, tmp_path)
        assert p.exists() and p.stat().st_size > 1000


def test_new_effects_grades_and_film_burn_render(synth_media, tmp_path):
    assert len(effects.GRADES) >= 18
    for g in ("cinema_warm", "neon_noir", "film_kodak", "bleach_bypass", "golden_hour", "anime_pop", "clean_studio"):
        assert g in effects.GRADES
    out = tmp_path / "fx_showcase.mp4"
    edl = {
        "output": {"path": str(out), "width": 360, "height": 640, "fps": 24, "grade": "neon_noir"},
        "clips": [
            {"src": str(synth_media / "broll.mp4"), "in": 0.2, "out": 1.8, "effects": [
                {"type": "glow", "amount": 0.45, "radius": 14},
                {"type": "vignette_pulse", "at": 0.0, "dur": 0.4, "amount": 0.65},
                {"type": "sharpen", "amount": 0.6},
            ]},
            {"src": str(synth_media / "broll.mp4"), "in": 3.2, "out": 4.8, "transition": "film_burn", "effects": [
                {"type": "vhs", "amount": 0.9},
            ]},
        ],
        "global_effects": [{"type": "glow", "amount": 0.2, "radius": 10}],
        "audio": {"music": str(synth_media / "drop_beat.wav")},
        "sfx": [{"kind": "bass_drop", "at": 0.0}, {"kind": "camera_shutter", "at": 1.6}],
    }
    r = render.render(edl, tmp_path / "work")
    assert abs(r["duration"] - 3.2) < 0.15
    q = qa.check(str(out))
    assert not q["black"] and not q["freeze_starts"]


def test_14_presets_and_drop_auto_sfx(synth_media, tmp_path):
    assert len(autoedit.PRESETS) == 14
    for name in ("aura", "travel", "retro_vhs", "before_after"):
        out = tmp_path / f"{name}.mp4"
        edl = autoedit.build_edl(
            [str(synth_media / "broll.mp4")],
            str(synth_media / "drop_beat.wav"),
            str(out),
            style=name,
            duration=6.0,
            width=360,
            height=640,
            fps=24,
            title="تست",
        )
        meta = edl.pop("_meta")
        assert meta["drop_at"] is not None, f"Drop not detected for {name}"
        assert meta["sfx_count"] >= 2, f"Auto SFX missing for {name}"
        r = render.render(edl, tmp_path / f"work_{name}")
        assert abs(r["duration"] - 6.0) < 0.25


def test_inspect_folder_classifies_assets(synth_media, tmp_path):
    folder = tmp_path / "project_drop"
    folder.mkdir()
    (folder / "ref_viral.mp4").symlink_to(synth_media / "broll.mp4")
    (folder / "clip1.mp4").symlink_to(synth_media / "broll.mp4")
    (folder / "song.wav").symlink_to(synth_media / "drop_beat.wav")
    (folder / "brand_logo.png").write_bytes(b"fake")
    (folder / "photo1.jpg").write_bytes(b"fake")
    (folder / "look.cube").write_text("LUT_3D_SIZE 2\n")

    info = director.inspect_folder(str(folder), check_bpm=True)
    assert info["counts"]["reference_candidates"] == 1
    assert info["counts"]["broll_clips"] == 1
    assert info["counts"]["music"] == 1
    assert info["counts"]["logos"] == 1
    assert info["counts"]["images"] == 1
    assert info["counts"]["luts"] == 1
    assert info["recommended_workflow"]["mode"] == "reference_clone"
    assert abs(info["music"][0]["bpm"] - 120) < 4


def test_talking_edit_end_to_end(synth_media, tmp_path):
    out = tmp_path / "talking_out.mp4"
    res = server.talking_edit(
        str(synth_media / "talk_clip.mp4"),
        str(out),
        style="dynamic",
        music=str(synth_media / "drop_beat.wav"),
        title="سلام رفقا",
        width=360,
        height=640,
        fps=24,
        preview=False,
        project="test_talking",
    )
    assert Path(res["result"]["output"]).exists()
    assert res["meta"]["voice_cleaned"] is True
    assert res["meta"]["segments_kept"] >= 2
    assert res["meta"]["kept_duration"] < res["meta"]["original_duration"]
    q = qa.check(str(out))
    assert q["loudness_lufs"] is not None and -18 <= q["loudness_lufs"] <= -9
    assert not q["black"]


def test_preset_catalog_tool():
    cat = server.preset_catalog()
    assert len(cat["montage_presets"]) == 14
    assert "aura" in cat["montage_presets"]
    assert "dynamic" in cat["talking_styles"]
