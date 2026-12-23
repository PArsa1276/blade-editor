"""Smart Director: zero-friction folder scanning and one-call talking-head auto-editing.

Designed so a complete beginner can drop raw footage, music, photos or a reference video into a
folder and get a polished, platform-ready edit on the very first try.
"""

from __future__ import annotations

import json
import re
from pathlib import Path

from . import audio, captions, ff, qa, render, text

VIDEO_EXT = {".mp4", ".mov", ".mkv", ".webm", ".m4v", ".avi"}
AUDIO_EXT = {".mp3", ".wav", ".m4a", ".flac", ".ogg", ".aac"}
IMAGE_EXT = {".jpg", ".jpeg", ".png", ".webp", ".bmp"}
LUT_EXT = {".cube"}

_REF_RE = re.compile(r"(reference|template|capcut|inspo|مرجع|نمونه|(^|[\s_\-.])(ref|style|example|sample)([\s_\-.]|$))", re.I)
_LOGO_RE = re.compile(r"(^|[\s_\-.])(logo|watermark|brand|icon|لوگو)([\s_\-.]|$)", re.I)
_TALK_RE = re.compile(r"(^|[\s_\-.])(talk|talking|vlog|podcast|interview|speech|cam|a-roll|aroll|گفتگو|صحبت)([\s_\-.]|$)", re.I)


def inspect_folder(folder: str, check_bpm: bool = True) -> dict:
    """Scan a folder of media files, classify every asset, and recommend the best one-shot workflow.

    Returns categorized lists (videos, talking_candidates, broll_clips, reference_candidates,
    music, images, logos, luts) plus a ready-to-use `recommended_workflow` and `summary`."""
    root = Path(folder).expanduser().resolve()
    if not root.is_dir():
        raise ValueError(f"Folder not found: {root}")

    videos, music, images, logos, luts = [], [], [], [], []
    refs, talking, broll = [], [], []

    for p in sorted(root.iterdir()):
        if not p.is_file() or p.name.startswith("."):
            continue
        ext = p.suffix.lower()
        if ext in LUT_EXT:
            luts.append({"path": str(p), "name": p.name})
            continue
        if ext in IMAGE_EXT:
            entry = {"path": str(p), "name": p.name, "size_kb": round(p.stat().st_size / 1024, 1)}
            if _LOGO_RE.search(p.stem):
                logos.append(entry)
            else:
                images.append(entry)
            continue
        if ext in AUDIO_EXT:
            try:
                info = ff.probe(str(p))
            except Exception:
                continue
            entry = {"path": str(p), "name": p.name, "duration": round(info.get("duration") or 0.0, 2)}
            if check_bpm and len(music) < 3 and entry["duration"] >= 3.0:
                try:
                    b = audio.analyze_beats(str(p), duration=min(45.0, entry["duration"]))
                    if b.get("bpm"):
                        entry["bpm"] = b["bpm"]
                except Exception:
                    pass
            music.append(entry)
            continue
        if ext in VIDEO_EXT:
            try:
                info = ff.probe(str(p))
            except Exception:
                continue
            v = info.get("video") or {}
            if not v:
                continue
            w, h = int(v.get("width") or 0), int(v.get("height") or 0)
            dur = round(info.get("duration") or 0.0, 2)
            orient = "9:16" if h > w else ("1:1" if w == h else "16:9")
            entry = {
                "path": str(p),
                "name": p.name,
                "duration": dur,
                "resolution": f"{w}x{h}",
                "aspect": orient,
                "fps": v.get("fps"),
                "has_audio": bool(info.get("audio")),
            }
            videos.append(entry)
            if _REF_RE.search(p.stem):
                refs.append(entry)
            elif _TALK_RE.search(p.stem) or (entry["has_audio"] and dur >= 12.0):
                talking.append(entry)
            else:
                broll.append(entry)

    # Determine the smartest default workflow for a beginner.
    if refs and (broll or talking or images):
        wf = {
            "mode": "reference_clone",
            "reason": f"Found reference video ({refs[0]['name']}) plus source footage.",
            "suggested_call": "auto_edit(sources=[...], music=<ref or music>, style=<ref_path>)",
        }
    elif refs and not (broll or talking):
        wf = {
            "mode": "reference_remake",
            "reason": f"Found reference video ({refs[0]['name']}) with no source video clips.",
            "suggested_call": "remake_plan(reference=<ref_path>)",
        }
    elif talking and not broll and len(talking) == 1 and talking[0]["duration"] >= 90.0:
        wf = {
            "mode": "long_to_shorts",
            "reason": f"Single long talking video ({talking[0]['name']}, {talking[0]['duration']}s).",
            "suggested_call": "transcribe -> fix_transcript -> find_highlights -> make_shorts (or talking_edit for full video)",
        }
    elif talking and not music and not broll:
        wf = {
            "mode": "talking_edit",
            "reason": f"Talking video(s) without separate music ({len(talking)} clip(s)).",
            "suggested_call": "talking_edit(path=<video>, clean_audio=True, remove_pauses=True, punch_zoom=True)",
        }
    elif (broll or talking) and music:
        wf = {
            "mode": "beat_montage",
            "reason": f"Found {len(broll) + len(talking)} video clip(s) and music ({music[0]['name']}).",
            "suggested_call": "auto_edit(sources=[...], music=<music>, style='hype'|'velocity'|'aura'|'cinematic'|...)",
        }
    elif images and music:
        wf = {
            "mode": "photo_montage",
            "reason": f"Found {len(images)} photo(s) and music ({music[0]['name']}).",
            "suggested_call": "render_edl with beat-timed image clips + camera_preset('sway'|'zoom_pulse') + transitions",
        }
    elif broll or talking:
        wf = {
            "mode": "talking_edit" if talking else "montage_needs_music",
            "reason": "Found video clips without a separate music file (can edit with clip audio or ask for a track).",
            "suggested_call": "talking_edit(path=<video>) or render_edl",
        }
    else:
        wf = {
            "mode": "empty_or_unsupported",
            "reason": "No supported video, audio, or image files found in this folder.",
            "suggested_call": "Ask the user for the folder or file paths.",
        }

    return {
        "folder": str(root),
        "counts": {
            "videos": len(videos),
            "reference_candidates": len(refs),
            "talking_candidates": len(talking),
            "broll_clips": len(broll),
            "music": len(music),
            "images": len(images),
            "logos": len(logos),
            "luts": len(luts),
        },
        "reference_candidates": refs,
        "talking_candidates": talking,
        "broll_clips": broll,
        "music": music,
        "images": images,
        "logos": logos,
        "luts": luts,
        "recommended_workflow": wf,
    }


_TALKING_STYLES = {
    "dynamic": {"grade": "clean_studio", "zoom_to": 1.12, "zoom_every": 2, "sharpen": 0.45, "caption_style": "subtitle"},
    "clean":   {"grade": "clean_studio", "zoom_to": 1.07, "zoom_every": 3, "sharpen": 0.35, "caption_style": "minimal"},
    "ugc":     {"grade": "punchy",       "zoom_to": 1.15, "zoom_every": 2, "sharpen": 0.50, "caption_style": "yellow"},
    "cinematic": {"grade": "cinema_warm", "zoom_to": 1.08, "zoom_every": 3, "sharpen": 0.30, "caption_style": "minimal"},
}


def build_talking_edl(
    path: str,
    out_path: str,
    work_dir: Path,
    style: str = "dynamic",
    music: str | None = None,
    music_volume: float = 0.22,
    title: str | None = None,
    transcript_path: str | None = None,
    clean_audio: bool = True,
    remove_pauses: bool = True,
    punch_zoom: bool = True,
    width: int = 1080,
    height: int = 1920,
    fps: int = 30,
    noise_db: float = -35.0,
    min_silence: float = 0.38,
) -> dict:
    """Build a Premiere/CapCut-quality talking-head EDL in one call:
    clean_voice -> pause removal + acoustic snap_cuts -> alternating punch-in zooms ->
    studio grade + sharpen -> optional hook title + pop SFX -> optional ducked music + karaoke captions."""
    if style not in _TALKING_STYLES:
        raise ValueError(f"Unknown talking style '{style}'. Use: {', '.join(_TALKING_STYLES)}")
    cfg = _TALKING_STYLES[style]
    work_dir.mkdir(parents=True, exist_ok=True)
    info = ff.probe(path)
    if not info.get("video"):
        raise ValueError(f"File has no video stream: {path}")
    dur = float(info.get("duration") or 0.0)
    if dur <= 0.1:
        raise ValueError(f"Video is too short: {path}")

    src_video = path
    voice_report = None
    if clean_audio and info.get("audio"):
        cleaned = work_dir / f"{Path(path).stem}_clean.mp4"
        if not cleaned.exists():
            voice_report = qa.clean_voice(path, str(cleaned))
        src_video = str(cleaned)

    keep = [[0.0, round(dur, 3)]]
    snap_report = None
    if remove_pauses and info.get("audio"):
        seg = qa.speech_segments(src_video, noise_db=noise_db, min_silence=min_silence)
        raw_keep = seg.get("keep") or []
        merged: list[list[float]] = []
        for a, b in raw_keep:
            if merged and a - merged[-1][1] < 0.18:
                merged[-1][1] = b
            else:
                merged.append([a, b])
        merged = [[round(a, 3), round(b, 3)] for a, b in merged if b - a >= 0.20]
        if merged:
            try:
                snap_report = qa.snap_cuts(src_video, merged)
                keep = snap_report["keep"]
            except Exception:
                keep = merged

    clips = []
    for idx, (a, b) in enumerate(keep):
        seg_len = b - a
        fx = []
        if cfg["sharpen"] > 0:
            fx.append({"type": "sharpen", "amount": cfg["sharpen"]})
        if punch_zoom and seg_len >= 1.0 and (idx % cfg["zoom_every"] == 1):
            # Alternating subtle punch-in anchored on the speaker's upper-center (face area).
            fx.append({
                "type": "zoom",
                "at": 0.0,
                "dur": min(0.25, seg_len * 0.25),
                "from": cfg["zoom_to"],
                "to": cfg["zoom_to"],
                "anchor": [0.5, 0.35],
            })
        elif punch_zoom and idx == 0 and seg_len >= 1.5:
            # Subtle hook punch on the opening frame.
            fx.append({"type": "zoom_punch", "at": 0.0, "dur": 0.22, "amount": 0.08, "anchor": [0.5, 0.35]})
        clips.append({
            "src": src_video,
            "in": round(float(a), 3),
            "out": round(float(b), 3),
            "focus": "auto",
            "effects": fx,
        })

    texts: list[dict] = []
    sfx_list: list[dict] = []
    if transcript_path:
        data = json.loads(Path(transcript_path).expanduser().read_text(encoding="utf-8"))
        segs = data["segments"] if isinstance(data, dict) else data
        remapped = captions.remap(segs, keep)
        texts += text.captions_to_items(remapped, cfg["caption_style"], "lower", True, 4)

    if title:
        total_est = sum(b - a for a, b in keep)
        texts.append({
            "text": title,
            "start": 0.05,
            "end": min(2.4, max(1.0, total_est)),
            "style": "impact",
            "pos": "upper",
            "anim": "pop",
        })
        sfx_list.append({"kind": "pop", "at": 0.05, "volume": 0.45})

    audio_cfg: dict = {"keep_clip_audio": True, "clip_audio_volume": 1.0, "normalize": True}
    if music:
        audio_cfg.update({
            "music": music,
            "volume": float(music_volume),
            "duck": 0.22,
            "fade_in": 0.5,
            "fade_out": 1.2,
        })

    edl = {
        "output": {
            "path": out_path,
            "width": width,
            "height": height,
            "fps": fps,
            "fit": "cover",
            "grade": cfg["grade"],
        },
        "clips": clips,
        "texts": texts,
        "global_effects": [],
        "audio": audio_cfg,
        "sfx": sfx_list,
    }
    edl["_meta"] = {
        "style": style,
        "segments_kept": len(keep),
        "original_duration": round(dur, 2),
        "kept_duration": round(sum(b - a for a, b in keep), 2),
        "voice_cleaned": bool(clean_audio and info.get("audio")),
        "voice_report": voice_report,
        "snap_ok": snap_report["ok"] if snap_report else None,
        "keep": keep,
    }
    return edl
