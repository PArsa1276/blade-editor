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
    "cinema_warm": "colorbalance=rs=-0.06:bs=0.08:rh=0.10:gh=0.03:bh=-0.08,curves=all='0/0.03 0.5/0.49 1/0.97',eq=contrast=1.12:saturation=1.08",
    "neon_noir": "eq=brightness=-0.06:contrast=1.24:saturation=1.18,colorbalance=rs=-0.04:gs=-0.02:bs=0.08:rm=-0.02:bm=0.04:rh=0.02:bh=0.04",
    "film_kodak": "colorbalance=rs=-0.03:gs=0.04:bs=-0.02:rm=0.06:bm=-0.05:rh=0.05:bh=-0.04,curves=all='0/0.04 1/0.95',eq=contrast=1.06:saturation=1.08",
    "bleach_bypass": "eq=contrast=1.35:saturation=0.45:brightness=-0.04,unsharp=5:5:0.5",
    "golden_hour": "colorbalance=rm=0.12:gm=0.04:bm=-0.12:rh=0.10:bh=-0.08,curves=all='0/0.04 1/1',eq=saturation=1.18:contrast=1.05",
    "anime_pop": "eq=contrast=1.18:saturation=1.42:brightness=0.02,unsharp=5:5:0.7",
    "clean_studio": "eq=contrast=1.06:saturation=1.05:brightness=0.02,colorbalance=rm=0.02:bm=-0.02,unsharp=5:5:0.45",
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
    "vignette_pulse": "Beat-synced vignette pump that darkens edges on impact and decays. Keys: at, dur(0.35), amount(0.65).",
    "letterbox": "Black bars. Keys: amount(0.12 of height).",
    "invert": "Invert colors inside a window. Keys: at, dur(0.1).",
    "strobe": "Brightness strobe at a rate. Keys: at, dur, rate(8 per s), amount(0.6).",
    "glow": "Dreamy highlight bloom / film halation (screen-blended soft glow). Keys: amount(0.45), radius(16), optional at/dur.",
    "film_burn": "Warm orange/red light leak / film burn flash on cuts or beats (no external overlay needed). Keys: at, dur(0.32), amount(0.75).",
    "vhs": "Retro VHS/CRT tape texture (chroma shift, scanlines, tape grain). Keys: amount(1.0), optional at/dur.",
    "sharpen": "Crisp studio clarity sharpening on the whole span. Keys: amount(0.7).",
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
    """Color, flash, split, blur, light-leak, VHS and texture effects."""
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
        elif typ == "film_burn":
            dur, amt = _f(e, "dur", 0.24), max(0.1, min(1.5, _f(e, "amount", 0.65)))
            bright_terms.append(f"{0.26 * amt:.3f}*{_bell(at, dur)}")
            w = _win(at, dur)
            out.append(f"colorbalance=rh={min(1.0, 0.30 * amt):.2f}:gh={min(1.0, 0.08 * amt):.2f}:"
                       f"bh={max(-1.0, -0.22 * amt):.2f}:rm={min(1.0, 0.18 * amt):.2f}:"
                       f"bm={max(-1.0, -0.15 * amt):.2f}:enable='{w}'")
            out.append(f"gblur=sigma={max(1, int(3 * amt))}:enable='{w}'")
        elif typ == "rgb_split":
            dur, amt = _f(e, "dur", 0.2), int(_f(e, "amount", 10.0) * width / 1080)
            out.append(f"rgbashift=rh={amt}:bh=-{amt}:enable='{_win(at, dur)}'")
        elif typ == "glitch":
            dur, amt = _f(e, "dur", 0.25), _f(e, "amount", 1.0)
            px = max(2, int(14 * amt * width / 1080))
            out.append(f"rgbashift=rh={px}:bv={px // 2}:gh=-{px // 2}:enable='{_win(at, dur)}'")
            out.append(f"noise=alls={int(40 * amt)}:allf=t:enable='{_win(at, dur)}'")
            out.append(f"hue=H='{2.5 * amt:.2f}*sin(t*90)':enable='{_win(at, dur)}'")
        elif typ == "vhs":
            amt = max(0.2, min(2.0, _f(e, "amount", 1.0)))
            px = max(2, int(4 * amt * width / 1080))
            en = f":enable='{_win(at, _f(e, 'dur', span))}'" if e.get("dur") is not None else ""
            out.append(f"rgbashift=rh={px}:bh=-{px}{en}")
            out.append(f"noise=alls={int(14 * amt)}:allf=t{en}")
            out.append(f"drawgrid=y=0:h=4:t=1:c=black@0.20{en}")
        elif typ == "blur":
            dur, amt = _f(e, "dur", 0.3), max(1, int(_f(e, "amount", 8.0)))
            out.append(f"gblur=sigma={amt}:enable='{_win(at, dur)}'")
        elif typ == "motion_blur":
            out.append(f"tmix=frames={max(2, int(_f(e, 'amount', 4)))}:enable='{_win(at, _f(e, 'dur', 0.3))}'")
        elif typ == "invert":
            out.append(f"negate=enable='{_win(at, _f(e, 'dur', 0.1))}'")
        elif typ == "grain":
            out.append(f"noise=alls={int(_f(e, 'amount', 10))}:allf=t")
        elif typ == "sharpen":
            amt = max(0.1, min(2.0, _f(e, "amount", 0.7)))
            out.append(f"unsharp=5:5:{amt:.2f}:5:5:0.0")
        elif typ == "vignette":
            out.append(f"vignette=angle={0.3 + _f(e, 'amount', 0.4):.3f}")
        elif typ == "vignette_pulse":
            dur, amt = _f(e, "dur", 0.35), max(0.1, min(1.2, _f(e, "amount", 0.65)))
            out.append(f"vignette=angle='0.28+{amt:.3f}*{_decay(at, dur, 1.5)}':eval=frame")
        elif typ == "letterbox":
            bar = int(height * _f(e, "amount", 0.12) / 2)
            out.append(f"drawbox=x=0:y=0:w=iw:h={bar}:color=black:t=fill,"
                       f"drawbox=x=0:y=ih-{bar}:w=iw:h={bar}:color=black:t=fill")
    if bright_terms:
        out.insert(0, f"eq=brightness='{'+'.join(bright_terms)}':eval=frame")
    return out


def graph_effects(effects: list[dict], src: str, width: int, height: int, span: float,
                  prefix: str = "gx") -> tuple[list[str], str]:
    """Multi-branch filtergraph effects (such as highlight bloom / halation `glow`).
    Returns (graph_nodes, new_stream_label)."""
    nodes: list[str] = []
    cur = src
    scale_ref = min(width, height) / 1080.0
    for i, e in enumerate(effects):
        if e.get("type") != "glow":
            continue
        amt = max(0.05, min(1.0, _f(e, "amount", 0.45)))
        rad = max(2.0, _f(e, "radius", 16.0) * scale_ref)
        en = f":enable='{_win(_f(e, 'at', 0.0), _f(e, 'dur', span))}'" if e.get("dur") is not None else ""
        a, b, bl, nxt = f"{prefix}a{i}", f"{prefix}b{i}", f"{prefix}bl{i}", f"{prefix}o{i}"
        nodes.append(f"[{cur}]format=gbrp,split[{a}][{b}]")
        nodes.append(f"[{b}]lutrgb=r='clip((val-35)*1.35,0,255)':g='clip((val-35)*1.35,0,255)':b='clip((val-35)*1.35,0,255)',gblur=sigma={rad:.1f}[{bl}]")
        nodes.append(f"[{a}][{bl}]blend=all_mode=screen:all_opacity={amt:.3f}{en}[{nxt}]")
        cur = nxt
    return nodes, cur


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
