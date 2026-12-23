---
name: blade-edit
description: Edit videos with the Blade Editor MCP server (local, free ffmpeg editor) - beat-synced edits, copying a reference edit's cuts, camera moves (sway, whip, rotation, zoom) and effects onto the user's footage, speed ramps, Persian/Arabic text, captions, jump cuts, overlays, Kinetograph motion graphics and Google Flow clips. Use when the user gives video/music files and asks for an edit, reel, short, montage, "edit like this reference", captions or silence removal.
---

# Blade Editor: how to edit well

Call `start_here` first. Use `blade-spec` for the workflow and `blade-ponytail` for the budget.

## 0. Beginner-first rule (first-try success)

Users may be complete beginners who only say "edit this folder", "make it viral", or "copy this
reference". Speak in plain, friendly language (their language) — never dump jargon (EDL, LUFS,
keyframes, ffmpeg) or ask technical questions.
1. If they point to a folder (or don't list exact files), call `inspect_folder` FIRST. It
   classifies every video, reference, talking-head clip, music track (with BPM), photo, logo and
   LUT, and gives the recommended workflow.
2. Pick the fastest winning lane immediately:
   - **Reference + user clips**: `auto_edit(sources, music, output, style=<ref_path>)` (clones shot
     rhythm, flashes, camera movement share, per-shot colour, transitions, and SFX), then refine
     with `reference_breakdown` camera keys or `motion_template` if needed.
   - **Reference + NO footage**: `remake_plan` -> Google Flow -> `remake_assemble`.
   - **Talking-head / YouTube / Reels / UGC**: `talking_edit` (voice cleanup to -14 LUFS, acoustic
     pause removal, alternating punch-in zooms, studio colour, hook title, ducked music, captions).
   - **Clips + music**: `auto_edit` with the best of the 14 presets (`preset_catalog`: `hype`,
     `velocity`, `aura`, `phonk`, `cinematic`, `travel`, `smooth`, `glitch`, `retro_vhs`, `sport`,
     `product_ad`, `anime`, `aesthetic`, `before_after`) — includes automatic drop detection,
     energy curve, and pro SFX layering!
3. Only ask a question if a critical creative choice is truly missing (at most 1 short plain
   question). Otherwise choose sensible defaults (9:16 1080x1920 30 fps for social, 16:9 for
   YouTube) and deliver ONE complete, polished edit on the first try.

## 1. Decide BEFORE the first render (the gate)

Never deliver half versions. Before any render:
1. `inspect_folder` (when given a folder), `reference_breakdown(ref)` (if there is a reference)
   and `view_frames` on the reference and on every source (12 frames each; `every=0.1` only on the
   1-2 seconds that matter).
2. Make a short internal map: each reference part -> the tool that rebuilds it (section 2) ->
   `native`, `kinetograph`, `flow` or `not possible`.
3. Tell the user in 3-5 plain lines what you will make (and any honest limits). Then do the full
   edit once, to the standard below. Do not ship a weak "first try".

## 2. Which tool for what

| The edit has | Use |
|---|---|
| A folder of unsorted clips/music/photos | `inspect_folder` first -> auto-classifies everything and picks the workflow |
| Browse viral styles / presets | `preset_catalog` (14 ready-to-run montage presets + 4 talking-head styles + saved recipes) |
| Talking-head / YouTube / Reels / UGC in one call | `talking_edit` (cleans voice, removes pauses with `snap_cuts`, alternating punch-in zooms, studio grade, hook title, ducked music, captions) |
| Cuts on the music + energy curve + auto SFX | `auto_edit` (14 presets: `hype`, `velocity`, `aura`, `phonk`, `cinematic`, `travel`, `smooth`, `glitch`, `retro_vhs`, `sport`, `product_ad`, `anime`, `aesthetic`, `before_after`) |
| Same rhythm/feel/colour as a reference, fast | `auto_edit(style=<ref path>)`, then refine its saved EDL |
| A camera move in a reference shot (sway, whip, pan, rotation, zoom) | `reference_breakdown` gives `camera_keys` per shot -> clip effect `{"type":"camera","keys":...}`; for one shot `extract_motion` |
| A move you design (360 spin with stops, sway, whip, zoom pulse, tilt swing) | `camera_preset` -> `camera` effect |
| A FAST SPIN noted by the breakdown | `camera_preset spin360_holds` / `tilt_swing` with the angles you see (measured angles are too low) |
| Long video (podcast, live, vlog) -> several shorts | `transcribe` + `fix_transcript` -> `find_highlights(transcript_path)` -> choose by meaning, write titles -> `make_shorts` |
| Text behind the person/object, cutout, background blur/replace | `texts[].behind_subject: true` (big bold title wider than the subject); `subject_cutout` (`model="birefnet_lite"` for clean hair edges; `keep=[[0,0.78,1,1]]` keeps a desk) |
| Dreamy halation/bloom, warm film burn, retro VHS, beat vignette pump | effects `glow`, `film_burn` (also a custom transition!), `vhs`, `vignette_pulse`, `sharpen` |
| Light leak, sparks, a title card made on black | `overlays[]` with `blend: "screen"` (black is invisible), `fade_in`, `fade_out` |
| Zoom to a face or object | `zoom` / `zoom_punch` with `anchor: [x, y]` |
| Animated title, name tag, counter, kinetic words, follow/subscribe CTA | `motion_template` (`title`, `lower_third`, `counter`, `kinetic_words`, `cta`) -> `overlays`; rules in `blade-motion` |
| 3D turn, card flip, orbit, perspective, designed titles, shapes, Lottie | `motion_graphic` (Kinetograph; templates in `examples/`) |
| Impact on a beat / musical drop | effects `zoom_punch` + `flash` + `vignette_pulse` + sfx `riser` -> `bass_drop`/`hit`/`boom` |
| Hand-held jitter | effect `shake` (to add) / clip `stabilize: true` (to remove) |
| Slow motion in one moment | clip `ramp` (optical-flow `slowmo: "flow"` automatic in final renders) |
| Colour of the reference or cinema look | `grade` (18 looks incl. `cinema_warm`, `neon_noir`, `film_kodak`, `bleach_bypass`, `golden_hour`, `anime_pop`, `clean_studio`, or `.cube` LUT) |
| Glitch / RGB look | effects `glitch`, `rgb_split` |
| Manual talking video control | `clean_voice` -> `speech_segments` / `snap_cuts` -> `transcribe` -> `fix_transcript` -> `make_caption_texts(keep=...)` |
| Pro sound design | `make_sfx` (12 built-in: `whoosh`, `hit`, `riser`, `click`, `glitch`, `boom`, `swish`, `pop`, `bass_drop`, `camera_shutter`, `tape_stop`, `ding`) |
| Logo, PiP, emoji sticker | `overlays` |
| A shot the user does not have | `flow_generate_video` (dry run first; ask before confirm=true) |
| Checking | preview `view_frames`, final `quality_check` + `compare_videos` |

Combine: one shot can have `camera` + `zoom_punch` + `flash` + `glow`; a Kinetograph title goes on
top as an overlay; a Flow clip is just another `src`.

## 3. Trust the measurements (no loops)

- `analyze_video` cuts are measured; do not overrule them from a guess. Doubt a few? Pass the
  low-`cut_confidence` ones to `verify_cuts` ONCE and look. Only then re-run once with
  `sensitivity` 'low' or 'high'. After that the result is final.
- Tools refuse a 3rd analysis of the same file (`limit_reached`): accept the earlier result and
  tell the user any remaining doubt in one line.
- At most 2 revision rounds after the first full render (see blade-ponytail).

## 4. Standard output

9:16 1080x1920 30 fps unless asked; music to -14 LUFS (automatic); `quality_check` without
issues; with a reference, `compare_videos` cuts/s and flashes/s within about 30% of the
reference. Report the path, what matches, and the honest limits.

- Kinetograph needs no setup: `motion_graphic` installs it by itself on first use (needs Node.js).
- Google Flow: through the Blade Bridge extension (loaded once from ~/.blade-editor/chrome-extension);
  Blade opens the Flow tab itself. If `flow_status` says it is not connected, give the user
  `flow_setup` steps.

## Velocity: check the slow shots by eye

`auto_edit(style="velocity")` returns `meta.slow_shots` (output start/end, src, in,
source_seconds). Numbers cannot tell a still subject from real movement (a face the camera
follows reads as "much motion"), so after the preview:
1. `view_frames(output, start, end, every=0.1)` for each slow shot (one sheet per shot).
2. Pass: the slow part shows movement that reads as speed - a jump, a turn, a kick of snow or
   water, a fast pass of the camera past things. Fail: a face, a person standing, a talking
   head, an empty landscape.
3. For each failed shot pick a moving moment (look at the sources with `view_frames`; choose a
   window inside one shot of the source, `in` + `source_seconds` before the next source cut).
   The slow part is only the first ~0.1 s of source: put `in` ON the peak (rider over the rail,
   top of the jump), not before it, and check that the subject is inside the 9:16 crop (a small
   subject at the frame edge of a 16:9 source is cut off). Change only that clip's `in` (or
   `src`) in the saved EDL (`edl_path`); keep its `ramp`.
4. `render_edl` once and check those shots again. One round only (blade-ponytail).

## Gotchas

- Clip effect times are from the clip start; `texts`, `sfx`, `overlays`, `global_effects` use output time.
- Persian/Arabic text: use the bundled styles; emoji become colour stickers. In Kinetograph use
  `<div dir="rtl">`, never `<Text>`.
- Big rotations zoom in to hide the corners; for 9:16 a 90-degree turn crops a lot - use
  Kinetograph for a full-frame spin if that matters.

## Captions: tool first, then your review

The recogniser (Whisper) makes mistakes, mostly in Persian/Arabic, with accents and noise. You
are the editor of its text:
0. Model: call `speech_models`. If nothing is saved, show the user the choices and the models found
   on their computer and ask which to use; pass it as `model` with `remember=true` (a `.pt` file
   needs `pip install openai-whisper` in Blade's venv - offer to run it).
1. `transcribe(path, language="fa", prompt="<names, brands, topic words>")`. Read `review`: one
   numbered line per segment, unsure words in [[ ]].
2. Correct each wrong line from the meaning and the context: misheard words, names, spelling
   (Persian: ی and ک, half-spaces in می‌شود), punctuation. Keep the spoken words and their order -
   captions must match the voice; do not summarise, translate or "improve" the style. Remove
   lines that are only noise or invented text (""). Call `fix_transcript` once with all fixes;
   word times are re-aligned to your words.
3. If a word is still unclear, ask the user once (list the line numbers) instead of guessing.
4. `make_caption_texts(transcript_path=<fixed file>, keep=<speech_segments keep pairs, when the
   video is jump-cut>)` and put its `texts_file` in the EDL `texts` list.

