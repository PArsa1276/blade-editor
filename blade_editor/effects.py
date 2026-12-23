"""Turn effect descriptions into ffmpeg filter expressions.

All times are in seconds relative to the start of the stream the filter runs on
(clip time for clip effects, output time for global effects).
"""

from __future__ import annotations

from typing import Any

# --- envelopes --------------------------------------------------------------

def _win(at: float, dur: float) -> str:
    return f"between(t,{at:.4f},{at + dur:.4f})"


def _decay(at: float, dur: float, power: float = 2.0) -> str:
    """1 at `at`, eases to 0 at `at+dur`, 0 outside."""
    dur = max(dur, 1e-3)
    return f"(if({_win(at, dur)},pow(1-(t-{at:.4f})/{dur:.4f},{power}),0))"


def _bell(at: float, dur: float) -> str:
    """0 -> 1 -> 0 over the window."""
    dur = max(dur, 1e-3)
    return f"(if({_win(at, dur)},sin(PI*(t-{at:.4f})/{dur:.4f}),0))"


def _ramp(at: float, dur: float) -> str:
    """0 before, linear 0->1 inside, 1 after."""
    dur = max(dur, 1e-3)
    return f"(clip((t-{at:.4f})/{dur:.4f},0,1))"


def _smooth(x: str) -> str:
    return f"({x})*({x})*(3-2*({x}))"


GRADES = {
    "none": "",
    "teal_orange": "colorbalance=rs=0.08:gs=-0.02:bs=-0.10:rh=-0.06:gh=0.0:bh=0.10,eq=saturation=1.15:contrast=1.08",
    "warm": "colorbalance=rm=0.08:bm=-0.08,eq=saturation=1.1",
    "cold": "colorbalance=rm=-0.06:bm=0.10,eq=saturation=0.95",
    "bw": "hue=s=0,eq=contrast=1.2",
    "high_contrast_bw": "hue=s=0,eq=contrast=1.6:brightness=-0.03",
    "vintage": "curves=preset=vintage,eq=saturation=0.85",
    "punchy": "eq=contrast=1.15:saturation=1.35,unsharp=5:5:0.6",
    "dark_moody": "eq=brightness=-0.06:contrast=1.2:saturation=0.8,colorbalance=bs=0.06",
    "faded": "curves=all='0/0.08 1/0.92',eq=saturation=0.8",
    "cyber": "colorbalance=rs=0.10:bs=0.15:gm=-0.08,eq=saturation=1.3:contrast=1.1",
}

EFFECT_DOCS = {
    "zoom_punch": "Fast zoom in, then ease back. Keys: at, dur(0.25), amount(0.15), anchor([0.5,0.5]).",
    "zoom": "Slow push in or out over a window. Keys: at(0), dur(clip length), from(1.0), to(1.15), "
            "anchor([x,y] 0..1: the point the zoom goes to, e.g. a face at [0.5,0.3]; default the centre; "
            "one anchor per clip).",
    "shake": "Camera shake. Keys: at, dur(0.4), amount(px at 1080p, 18), freq(28).",
    "flash": "Brightness flash. Keys: at, dur(0.15), amount(0.8), color('white'|'black').",
    "rgb_split": "Chromatic split. Keys: at, dur(0.2), amount(px, 10).",
    "glitch": "RGB split + noise + jitter burst. Keys: at, dur(0.25), amount(1.0).",
    "blur": "Blur pulse. Keys: at, dur(0.3), amount(8).",
    "grain": "Film grain on the whole span. Keys: amount(10).",
    "vignette": "Dark edges on the whole span. Keys: amount(0.4).",
    "letterbox": "Black bars. Keys: amount(0.12 of height).",
    "invert": "Invert colors inside a window. Keys: at, dur(0.1).",
    "strobe": "Brightness strobe at a rate. Keys: at, dur, rate(8 per s), amount(0.6).",
    "camera": "Keyframed camera move: keys=[[t, x, y, rot_deg, zoom], ...] (x, y = content offset in "
              "fractions of the frame), ease 'smooth'|'linear'. Get keys from extract_motion to copy a "
              "reference move (sway, whip, rotation, zoom), or write them (e.g. a 360 spin with holds).",
    "motion_blur": "Blend neighbour frames (use with fast zoom/shake). Keys: at, dur(0.3), amount(frames, 4).",
}


def _f(e: dict, key: str, default: float) -> float:
    v = e.get(key, default)
    return float(default if v is None else v)


def motion_chain(effects: list[dict], width: int, height: int, span: float) -> list[str]:
    """Zoom and shake effects become one scale + crop pair (keeps a fixed output size)."""
    zoom_terms: list[str] = []
    sx_terms: list[str] = []
    sy_terms: list[str] = []
    scale_ref = height / 1080.0 if height <= width else width / 1080.0
    for i, e in enumerate(effects):
        typ = e.get("type")
        at = _f(e, "at", 0.0)
        if typ == "zoom_punch":
            dur, amt = _f(e, "dur", 0.25), _f(e, "amount", 0.15)
            zoom_terms.append(f"{amt:.4f}*{_decay(at, dur, 2.0)}")
        elif typ == "zoom":
            dur = _f(e, "dur", max(span - at, 0.01))
            z0, z1 = _f(e, "from", 1.0), _f(e, "to", 1.15)
            zoom_terms.append(f"({z0 - 1:.4f}+({z1 - z0:.4f})*{_smooth(_ramp(at, dur))})")
        elif typ == "shake":
            dur, amt = _f(e, "dur", 0.4), _f(e, "amount", 18.0) * scale_ref
            fq = _f(e, "freq", 28.0)
            env = _decay(at, dur, 1.0)
            ph = 1.7 * (i + 1)
            sx_terms.append(f"{amt:.2f}*{env}*sin(t*{fq:.2f}*6.2832+{ph:.2f})")
            sy_terms.append(f"{amt * 0.8:.2f}*{env}*sin(t*{fq * 1.37:.2f}*6.2832+{ph * 2.1:.2f})")
    if not (zoom_terms or sx_terms):
        return []
    # The point that stays in place while the picture grows (default: the centre).
    anchor = next((e["anchor"] for e in effects if e.get("type") in ("zoom", "zoom_punch") and e.get("anchor")), None)
    ax, ay = (min(1.0, max(0.0, float(v))) for v in (anchor or (0.5, 0.5)))
    shake_max = 0.0
    for e in effects:
        if e.get("type") == "shake":
            shake_max = max(shake_max, _f(e, "amount", 18.0) * scale_ref)
    margin = 1.0 + (2.2 * shake_max / min(width, height) if shake_max else 0.0)
    z = "(1+" + ("+".join(zoom_terms) if zoom_terms else "0") + f")*{margin:.4f}"
    sx = "+".join(sx_terms) or "0"
    sy = "+".join(sy_terms) or "0"
    return [
        f"scale=w='trunc({width}*{z}/2)*2+2':h='trunc({height}*{z}/2)*2+2':eval=frame:flags=bicubic",
        f"crop=w={width}:h={height}:x='clip((iw-{width})*{ax:.4f}+{sx},0,iw-{width})':"
        f"y='clip((ih-{height})*{ay:.4f}+{sy},0,ih-{height})'",
        "setsar=1",
    ]


def look_chain(effects: list[dict], width: int, height: int, span: float) -> list[str]:
    """Color, flash, split, blur and texture effects."""
    out: list[str] = []
    bright_terms: list[str] = []
    for e in effects:
        typ = e.get("type")
        at = _f(e, "at", 0.0)
        if typ == "flash":
            dur, amt = _f(e, "dur", 0.15), _f(e, "amount", 0.8)
            sign = -1.0 if e.get("color") == "black" else 1.0
            bright_terms.append(f"{sign * amt:.3f}*{_decay(at, dur, 1.5)}")
        elif typ == "strobe":
            dur, amt, rate = _f(e, "dur", 0.5), _f(e, "amount", 0.6), _f(e, "rate", 8.0)
            bright_terms.append(f"{amt:.3f}*if({_win(at, dur)},gt(sin(t*{rate:.2f}*6.2832),0),0)")
        elif typ == "rgb_split":
            dur, amt = _f(e, "dur", 0.2), int(_f(e, "amount", 10.0) * width / 1080)
            out.append(f"rgbashift=rh={amt}:bh=-{amt}:enable='{_win(at, dur)}'")
        elif typ == "glitch":
            dur, amt = _f(e, "dur", 0.25), _f(e, "amount", 1.0)
            px = max(2, int(14 * amt * width / 1080))
            out.append(f"rgbashift=rh={px}:bv={px // 2}:gh=-{px // 2}:enable='{_win(at, dur)}'")
            out.append(f"noise=alls={int(40 * amt)}:allf=t:enable='{_win(at, dur)}'")
            out.append(f"hue=H='{2.5 * amt:.2f}*sin(t*90)':enable='{_win(at, dur)}'")
        elif typ == "blur":
            dur, amt = _f(e, "dur", 0.3), max(1, int(_f(e, "amount", 8.0)))
            out.append(f"gblur=sigma={amt}:enable='{_win(at, dur)}'")
        elif typ == "motion_blur":
            out.append(f"tmix=frames={max(2, int(_f(e, 'amount', 4)))}:enable='{_win(at, _f(e, 'dur', 0.3))}'")
        elif typ == "invert":
            out.append(f"negate=enable='{_win(at, _f(e, 'dur', 0.1))}'")
        elif typ == "grain":
            out.append(f"noise=alls={int(_f(e, 'amount', 10))}:allf=t")
        elif typ == "vignette":
            out.append(f"vignette=angle={0.3 + _f(e, 'amount', 0.4):.3f}")
        elif typ == "letterbox":
            bar = int(height * _f(e, "amount", 0.12) / 2)
            out.append(f"drawbox=x=0:y=0:w=iw:h={bar}:color=black:t=fill,"
                       f"drawbox=x=0:y=ih-{bar}:w=iw:h={bar}:color=black:t=fill")
    if bright_terms:
        out.insert(0, f"eq=brightness='{'+'.join(bright_terms)}':eval=frame")
    return out


def grade(name: str | dict | None) -> list[str]:
    if not name:
        return []
    if isinstance(name, dict):  # a measured colour match: {brightness, contrast, saturation, warmth}
        bad = set(name) - {"brightness", "contrast", "saturation", "warmth"}
        if bad:
            raise ValueError(f"Unknown grade keys {sorted(bad)}. Use brightness, contrast, saturation, warmth.")
        b = max(-0.3, min(0.3, float(name.get("brightness", 0.0))))
        c = max(0.5, min(2.0, float(name.get("contrast", 1.0))))
        sat = max(0.0, min(3.0, float(name.get("saturation", 1.0))))
        w = max(-0.3, min(0.3, float(name.get("warmth", 0.0))))
        out = [f"eq=contrast={c:.3f}:brightness={b:.3f}:saturation={sat:.3f}"]
        if abs(w) >= 0.005:  # warmth = mean(R - B): move red and blue half each, in 0..255 steps
            d = w * 255 / 2
            out.append(f"lutrgb=r='clip(val+{d:.1f},0,255)':b='clip(val-{d:.1f},0,255)'")
        return out
    if name.lower().endswith(".cube"):
        esc = name.replace("\\", "/").replace(":", "\\:").replace("'", "\\'")
        return [f"lut3d=file='{esc}'"]
    if name not in GRADES:
        raise ValueError(f"Unknown grade '{name}'. Use one of: {', '.join(GRADES)}")
    g = GRADES[name]
    return [g] if g else []


def validate(effects: list[Any]) -> None:
    for e in effects:
        if not isinstance(e, dict) or e.get("type") not in EFFECT_DOCS:
            raise ValueError(f"Bad effect {e!r}. Known types: {', '.join(EFFECT_DOCS)}")


# --- local preset libraries (usable directly without hand-writing EDL) ------

EFFECT_PRESETS: dict[str, dict[str, Any]] = {
    "cinematic_film": {
        "category": "cinematic",
        "description": "Teal-orange film look with subtle grain, vignette, and 2.35:1 letterbox bars.",
        "grade": "teal_orange",
        "effects": [
            {"type": "grain", "amount": 8},
            {"type": "vignette", "amount": 0.4},
            {"type": "letterbox", "amount": 0.12},
        ],
    },
    "vhs_retro": {
        "category": "retro",
        "description": "Vintage colour wash, chromatic aberration, heavy grain, and dark vignette.",
        "grade": "vintage",
        "effects": [
            {"type": "grain", "amount": 18},
            {"type": "rgb_split", "at": 0.0, "dur": 0.35, "amount": 12},
            {"type": "vignette", "amount": 0.5},
        ],
    },
    "cyber_glitch": {
        "category": "energy",
        "description": "Neon cyber grade with RGB split and digital glitch burst.",
        "grade": "cyber",
        "effects": [
            {"type": "glitch", "at": 0.0, "dur": 0.3, "amount": 1.0},
            {"type": "rgb_split", "at": 0.0, "dur": 0.3, "amount": 14},
        ],
    },
    "hype_punch": {
        "category": "energy",
        "description": "Punchy colours with a fast zoom punch and white flash hit.",
        "grade": "punchy",
        "effects": [
            {"type": "zoom_punch", "at": 0.0, "dur": 0.25, "amount": 0.18},
            {"type": "flash", "at": 0.0, "dur": 0.15, "amount": 0.75},
        ],
    },
    "shake_impact": {
        "category": "energy",
        "description": "Impact camera shake with brief motion blur and flash.",
        "grade": None,
        "effects": [
            {"type": "shake", "at": 0.0, "dur": 0.4, "amount": 22, "freq": 30},
            {"type": "motion_blur", "at": 0.0, "dur": 0.25, "amount": 4},
            {"type": "flash", "at": 0.0, "dur": 0.12, "amount": 0.65},
        ],
    },
    "dreamy_glow": {
        "category": "mood",
        "description": "Soft faded look with gentle blur pulse and vignette.",
        "grade": "faded",
        "effects": [
            {"type": "blur", "at": 0.0, "dur": 0.35, "amount": 5},
            {"type": "vignette", "amount": 0.35},
        ],
    },
    "noir_drama": {
        "category": "cinematic",
        "description": "High-contrast black & white with film grain, vignette, and letterbox.",
        "grade": "high_contrast_bw",
        "effects": [
            {"type": "grain", "amount": 12},
            {"type": "vignette", "amount": 0.55},
            {"type": "letterbox", "amount": 0.12},
        ],
    },
    "strobe_club": {
        "category": "energy",
        "description": "Cyber look with high-energy brightness strobe and camera shake.",
        "grade": "cyber",
        "effects": [
            {"type": "strobe", "at": 0.0, "dur": 0.6, "rate": 10, "amount": 0.65},
            {"type": "shake", "at": 0.0, "dur": 0.6, "amount": 16, "freq": 28},
        ],
    },
    "slow_push": {
        "category": "cinematic",
        "description": "Smooth slow push-in zoom with subtle vignette.",
        "grade": None,
        "effects": [
            {"type": "zoom", "at": 0.0, "from": 1.0, "to": 1.12},
            {"type": "vignette", "amount": 0.3},
        ],
    },
    "cold_thriller": {
        "category": "mood",
        "description": "Cold desaturated tint with dark vignette and fine grain.",
        "grade": "cold",
        "effects": [
            {"type": "grain", "amount": 10},
            {"type": "vignette", "amount": 0.5},
        ],
    },
    "warm_sunset": {
        "category": "mood",
        "description": "Warm golden boost with soft vignette.",
        "grade": "warm",
        "effects": [
            {"type": "vignette", "amount": 0.25},
        ],
    },
    "flash_invert": {
        "category": "energy",
        "description": "Quick negative colour flash for beat drops and transitions.",
        "grade": None,
        "effects": [
            {"type": "invert", "at": 0.0, "dur": 0.12},
            {"type": "flash", "at": 0.0, "dur": 0.15, "amount": 0.6},
        ],
    },
}

TRANSITION_PRESETS: dict[str, dict[str, Any]] = {
    "cut": {"type": "cut", "dur": 0.0, "category": "basic", "description": "Hard cut (no overlap)."},
    "flash": {"type": "flash", "dur": 0.25, "category": "energy", "description": "White flash cut between clips."},
    "zoom": {"type": "zoom", "dur": 0.3, "category": "energy", "description": "Punchy zoom-in cut."},
    "glitch": {"type": "glitch", "dur": 0.25, "category": "energy", "description": "RGB glitch cut."},
    "whip": {"type": "whip", "dur": 0.25, "category": "energy", "description": "Fast whip-pan blur cut."},
    "fade": {"type": "fade", "dur": 0.35, "category": "smooth", "description": "Classic crossfade dissolve."},
    "fadeblack": {"type": "fadeblack", "dur": 0.45, "category": "smooth", "description": "Dip to black between shots."},
    "fadewhite": {"type": "fadewhite", "dur": 0.4, "category": "smooth", "description": "Dip to white between shots."},
    "dissolve": {"type": "dissolve", "dur": 0.4, "category": "smooth", "description": "Organic pixel dissolve."},
    "slideleft": {"type": "slideleft", "dur": 0.35, "category": "slide", "description": "Incoming clip slides in from right."},
    "slideright": {"type": "slideright", "dur": 0.35, "category": "slide", "description": "Incoming clip slides in from left."},
    "slideup": {"type": "slideup", "dur": 0.35, "category": "slide", "description": "Incoming clip slides up from bottom."},
    "slidedown": {"type": "slidedown", "dur": 0.35, "category": "slide", "description": "Incoming clip slides down from top."},
    "smoothleft": {"type": "smoothleft", "dur": 0.35, "category": "slide", "description": "Soft-edge left wipe."},
    "wipeleft": {"type": "wipeleft", "dur": 0.35, "category": "wipe", "description": "Hard wipe left."},
    "wiperight": {"type": "wiperight", "dur": 0.35, "category": "wipe", "description": "Hard wipe right."},
    "circleopen": {"type": "circleopen", "dur": 0.4, "category": "shape", "description": "Circular iris reveal."},
    "circleclose": {"type": "circleclose", "dur": 0.4, "category": "shape", "description": "Circular iris close."},
    "radial": {"type": "radial", "dur": 0.4, "category": "shape", "description": "Clock-hand radial wipe."},
    "pixelize": {"type": "pixelize", "dur": 0.35, "category": "stylized", "description": "Retro mosaic pixel transition."},
    "hblur": {"type": "hblur", "dur": 0.3, "category": "stylized", "description": "Horizontal directional blur blend."},
    "zoomin": {"type": "zoomin", "dur": 0.35, "category": "energy", "description": "Smooth zoom-in crossfade."},
    "squeezeh": {"type": "squeezeh", "dur": 0.35, "category": "stylized", "description": "Horizontal squeeze transition."},
}

_WINDOWED_TYPES = {"zoom_punch", "zoom", "shake", "flash", "rgb_split", "glitch", "blur", "motion_blur", "invert", "strobe"}


def resolve_effect_preset(name: str, at: float = 0.0, dur: float | None = None) -> dict[str, Any]:
    """Return {'grade': str | None, 'effects': list[dict]} for a preset or grade name."""
    if name in EFFECT_PRESETS:
        spec = EFFECT_PRESETS[name]
        items: list[dict[str, Any]] = []
        for e in spec["effects"]:
            item = dict(e)
            if item["type"] in _WINDOWED_TYPES:
                item["at"] = round(float(at) + float(item.get("at", 0.0)), 4)
                if dur is not None and (item["type"] != "zoom" or "dur" in item):
                    item["dur"] = float(dur)
                elif dur is not None and item["type"] == "zoom":
                    item["dur"] = float(dur)
            items.append(item)
        return {"grade": spec.get("grade"), "effects": items}
    if name in GRADES and name != "none":
        return {"grade": name, "effects": []}
    allowed = list(EFFECT_PRESETS) + [g for g in GRADES if g != "none"]
    raise ValueError(f"Unknown effect preset {name!r}. Allowed presets: {', '.join(allowed)}")


def resolve_transition_preset(name: str, dur: float | None = None) -> dict[str, Any]:
    """Return {'type': str, 'dur': float} for a transition preset name."""
    if name not in TRANSITION_PRESETS:
        raise ValueError(
            f"Unknown transition preset {name!r}. Allowed transitions: {', '.join(TRANSITION_PRESETS)}"
        )
    spec = TRANSITION_PRESETS[name]
    out_dur = float(spec["dur"] if dur is None else dur)
    if out_dur < 0:
        raise ValueError(f"Transition duration must be >= 0, got {out_dur}")
    return {"type": spec["type"], "dur": out_dur}

