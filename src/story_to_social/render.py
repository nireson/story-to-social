"""ffmpeg renderer: EDL -> finished vertical video.

1. every EDL item rendered to an exact frame count (reframed to the output aspect, alternating
   punch-in on jump cuts so they read as edits, 12 ms audio fades so word cuts don't click)
2. lossless concat of the pieces
3. one final encode: graphics and captions overlaid from PNGs, two-pass loudnorm to -14 LUFS / -1 dBTP
4. cover frame + measured QC (duration, streams, loudness, true peak)
"""

from __future__ import annotations

import json
import math
import re
import shutil
from fractions import Fraction
from pathlib import Path
from typing import Any

from . import captions as cap
from .graphics import caption_png, frame_size, overlay_png, tag_png
from .speakers import speaker_info
from .textnorm import numbers_in
from .util import S2SError, ffmpeg, probe, run

PUNCH_IN = 1.12
REFRAME_MAX = 0.10  # largest sideways slide on a punch-in, as a share of output width (x shift 0.5)


def _video_filter(W: int, H: int, fps: str, layout: str, zoom: float, shift: float = 0.0) -> str:
    tail = f"fps={fps},format=yuv420p,setsar=1"
    if layout == "fit":  # whole picture over a blurred, darkened fill of itself
        return (
            f"split=2[a][b];[a]scale={W}:{H}:force_original_aspect_ratio=increase,crop={W}:{H},"
            f"boxblur=20:2,eq=brightness=-0.12[bg];"
            f"[b]scale=w='trunc({W}*{zoom}/2)*2':h=-2[fg];"
            f"[bg][fg]overlay=(W-w)/2:(H-h)/2:shortest=1,{tail}"
        )
    zw, zh = int(math.ceil(W * zoom / 2) * 2), int(math.ceil(H * zoom / 2) * 2)
    # a punched-in shot also slides a little sideways, the way an operator reframes between answers. The
    # slide is capped at REFRAME_MAX of the output width: when a 16:9 source is cropped to 9:16 the crop
    # slack is ~1.3x the frame width, and a slide proportional to it pushed the speaker out of frame.
    x = f"(in_w-{W})/2+{shift:.4f}*min((in_w-{W})/2,{REFRAME_MAX * W:.1f})"
    return f"scale={zw}:{zh}:force_original_aspect_ratio=increase,crop={W}:{H}:x='{x}',{tail}"


def burned_in_overlap(spans: Any, start: float, end: float) -> bool:
    """True when the source stretch start..end overlaps a declared burned-in graphic span
    (render.burned_in: [[start_s, end_s], ...], source time)."""
    for sp in spans or []:
        try:
            a, b = float(sp[0]), float(sp[1])
        except (TypeError, ValueError, IndexError):
            continue
        if start < b and end > a:
            return True
    return False


def _render_item(
    it: dict, k: int, W: int, H: int, fps: Fraction, cfg: dict, dst: Path, zoom: float, shift: float = 0.0
) -> None:
    fps_s = f"{fps.numerator}/{fps.denominator}"
    dur = float(Fraction(it["frames"]) / fps)
    layout = cfg["render"].get("layout", "crop")
    if layout == "crop" and burned_in_overlap(cfg["render"].get("burned_in"), it["in"], it["in"] + dur):
        # the source's own name tag or lower third is on screen: a centre crop would cut it in half (it is wider
        # than a 9:16 slice), so this stretch keeps the whole picture over a blurred fill, with no punch-in
        layout, zoom, shift = "fit", 1.0, 0.0
    vf = _video_filter(W, H, fps_s, layout, zoom, shift)
    vf = f"[0:v]{vf},tpad=stop_mode=clone:stop_duration={dur + 1:.3f}[v]"
    fade = min(0.012, dur / 4)
    if it["audio"]:
        af = (
            f"[0:a]aresample=48000,aformat=channel_layouts=stereo,afade=t=in:d={fade:.3f},"
            f"afade=t=out:st={max(0.0, dur - fade):.3f}:d={fade:.3f},apad,atrim=0:{dur:.4f}[a]"
        )
        extra: list[str] = []
    else:  # scratch VO: silence until a recording exists
        af = f"[1:a]atrim=0:{dur:.4f}[a]"
        extra = ["-f", "lavfi", "-i", "anullsrc=r=48000:cl=stereo"]
    ffmpeg(
        "-ss",
        f"{max(0.0, it['in']):.4f}",
        "-t",
        f"{dur + 0.5:.4f}",
        "-i",
        it["src"],
        *extra,
        "-filter_complex",
        f"{vf};{af}",
        "-map",
        "[v]",
        "-map",
        "[a]",
        "-frames:v",
        str(it["frames"]),
        "-c:v",
        "libx264",
        "-preset",
        "veryfast",
        "-crf",
        "14",
        "-g",
        "15",
        "-c:a",
        "pcm_s16le",
        "-r",
        fps_s,
        str(dst),
    )


def _loudness(path: Path, target: float, tp: float) -> dict[str, float] | None:
    """loudnorm's measurement pass. None when the audio is silent (nothing to normalise)."""
    r = run(
        [
            "ffmpeg",
            "-hide_banner",
            "-nostdin",
            "-nostats",
            "-i",
            str(path),
            "-vn",
            "-af",
            f"loudnorm=I={target}:TP={tp}:LRA=11:print_format=json",
            "-f",
            "null",
            "-",
        ],
        check=False,
    )
    blobs = re.findall(r"\{[^{}]*\"input_i\"[^{}]*\}", r.stderr.decode(errors="replace"))
    if not blobs:
        return None
    m = json.loads(blobs[-1])
    try:
        vals = {k: float(m[k]) for k in ("input_i", "input_tp", "input_lra", "input_thresh", "target_offset")}
    except (ValueError, KeyError):
        return None
    if not math.isfinite(vals["input_i"]) or vals["input_i"] < -70:
        return None
    return vals


def _overlay_graph(
    n_inputs: list[tuple[float, float, int, int]], audio: str, tail_s: float = 0.0, speech_s: float = 0.0
) -> str:
    chain, last = [], "0:v"
    if tail_s > 0:  # hold the last frame under the end card, softened so the card reads
        chain.append(
            f"[0:v]tpad=stop_mode=clone:stop_duration={tail_s + 0.1:.3f},"
            f"boxblur=24:3:enable='gte(t,{speech_s:.3f})'[base]"
        )
        last = "base"
        audio = f"{audio},apad"
    for k, (t0, t1, x, y) in enumerate(n_inputs, start=1):
        out = f"v{k}"
        # half-open window so back-to-back layers (per-word caption highlights) never draw on the same frame
        chain.append(f"[{last}][{k}:v]overlay={x}:{y}:enable='gte(t,{t0:.3f})*lt(t,{t1:.3f})'[{out}]")
        last = out
    chain.append(f"[{last}]format=yuv420p[vout]")
    chain.append(f"[0:a]{audio}[aout]")
    return ";".join(chain)


def render_cut(edl: dict, cut: dict, cfg: dict, aspect: str, out_dir: Path, held: bool) -> dict[str, Any]:
    """Render one cut at one aspect. Returns {"video", "srt", "cover", "qc"}."""
    r = cfg["render"]
    W, H = frame_size(aspect, int(r["width"]))
    fps = Fraction(edl["fps"])
    stem = f"{cut['id']}_{aspect}" + ("_SCRATCH" if edl.get("scratch") else "")
    work = out_dir / f".work_{stem}"
    shutil.rmtree(work, ignore_errors=True)
    work.mkdir(parents=True)
    try:
        # 1. pieces
        seg_paths, prev, punch, n_punch = [], None, False, 0
        zoom_in = max(1.0, float(r.get("punch_in", PUNCH_IN) or 1.0))
        for k, it in enumerate(edl["items"]):
            # every new bite or jump cut from the same camera alternates wide / tight, so the edit reads as
            # an edit instead of a jump in the speaker's head
            if prev is not None and it["src"] == prev["src"] and (it.get("jump") or it["beat"] != prev["beat"]):
                punch = not punch
            else:
                punch = False if prev is None or it["src"] != prev["src"] else punch
            prev = it
            n_punch += punch
            dst = work / f"seg_{k:03d}.mkv"
            shift = (0.5 if n_punch % 2 else -0.5) if punch else 0.0
            _render_item(it, k, W, H, fps, cfg, dst, zoom_in if punch else 1.0, shift)
            seg_paths.append(dst)
        # 2. concat
        lst = work / "concat.txt"
        lst.write_text("".join(f"file '{p.name}'\n" for p in seg_paths), encoding="utf-8")
        joined = work / "joined.mkv"
        ffmpeg("-f", "concat", "-safe", "0", "-i", str(lst), "-c", "copy", str(joined))
        # 3. graphics + captions as PNG overlays
        total = edl["duration"]
        layers: list[tuple[Path, float, float, int, int]] = []
        accent = cfg["brand"].get("accent", "#E4572E")
        font_path = str(r.get("font") or "")
        held_label = "Held \u00b7 editorial review"
        if held:  # the watermark goes under the cards and captions, so it never runs through a headline
            layers.append((tag_png(held_label, W, H, work / "tag_mark.png", part="mark"), 0.0, total, 0, 0))
        for i, ov in enumerate(edl["overlays"]):
            ov = dict(ov)
            if ov["type"] == "lower_third":
                info = speaker_info(ov.get("speaker"), cfg["brand"]) or {}
                if not info.get("name"):
                    continue
                ov.update(name=info["name"], title=info.get("title", ""))
            band = str(cfg["graphics"].get("card_band") or "upper")
            png = overlay_png(ov, W, H, work / f"ov_{i:02d}.png", accent, font_path, band)
            layers.append((png, ov["t0"], ov["t1"], 0, 0))
        shown = {v for o in edl["overlays"] for v in numbers_in(f"{o.get('value', '')} {o.get('text', '')}")}
        cue_list = cap.cues(edl["words"], cfg, float(edl.get("speech_s", total)), shown)
        if cfg["captions"].get("enabled", True):
            hl = cfg["captions"].get("highlight", True)
            hl_col = str(cfg["captions"].get("highlight_color") or accent)
            for i, c in enumerate(cue_list):
                starts = c.get("words") if hl else None
                if not starts:
                    png, x, y = caption_png(c["text"], W, H, work / f"cap_{i:03d}.png", font_path)
                    layers.append((png, c["t0"], c["t1"], x, y))
                    continue
                # one image per spoken word, each held until the next word starts
                for k, ws in enumerate(starts):
                    a = c["t0"] if k == 0 else ws
                    b = starts[k + 1] if k + 1 < len(starts) else c["t1"]
                    if b - a < 0.02:
                        continue
                    png, x, y = caption_png(
                        c["text"], W, H, work / f"cap_{i:03d}_{k:02d}.png", font_path, highlight=k, accent=hl_col
                    )
                    layers.append((png, a, b, x, y))
        if held:  # the bands go over everything, end card included
            layers.append((tag_png(held_label, W, H, work / "tag_review.png", part="bands"), 0.0, total, 0, 0))
        if edl.get("scratch"):
            layers.append((tag_png("Scratch VO", W, H, work / "tag_scratch.png", "#B8860B"), 0.0, total, 0, 0))
        # 4. loudness (two-pass) + final encode
        target, tp = float(r["loudness_lufs"]), float(r["true_peak_db"])
        m = _loudness(joined, target, tp)
        if m:
            audio = (
                f"loudnorm=I={target}:TP={tp}:LRA=11:measured_I={m['input_i']}:measured_TP={m['input_tp']}:"
                f"measured_LRA={m['input_lra']}:measured_thresh={m['input_thresh']}:"
                f"offset={m['target_offset']}:linear=true,aresample=48000"
            )
        else:
            audio = "aresample=48000"
        video = out_dir / f"{stem}.mp4"
        inputs: list[str] = ["-i", str(joined)]
        for png, *_ in layers:
            inputs += ["-i", str(png)]
        tail = float(Fraction(edl.get("tail_frames", 0)) / fps)
        speech = float(edl.get("speech_s", total - tail))
        graph = _overlay_graph([(a, b, x, y) for _, a, b, x, y in layers], audio, tail, speech)
        ffmpeg(
            *inputs,
            "-filter_complex",
            graph,
            "-map",
            "[vout]",
            "-map",
            "[aout]",
            "-c:v",
            "libx264",
            "-preset",
            str(r.get("preset", "medium")),
            "-crf",
            str(r.get("crf", 20)),
            "-pix_fmt",
            "yuv420p",
            "-c:a",
            "aac",
            "-b:a",
            f"{int(r.get('audio_kbps', 192))}k",
            "-ar",
            "48000",
            "-r",
            f"{fps.numerator}/{fps.denominator}",
            "-t",
            f"{total:.4f}",
            "-movflags",
            "+faststart",
            str(video),
        )
        srt = cap.write_srt(cue_list, out_dir / f"{stem}.srt")
        cover = out_dir / f"{stem}_cover.jpg"
        ffmpeg("-ss", f"{min(1.0, total / 2):.3f}", "-i", str(video), "-frames:v", "1", "-q:v", "3", str(cover))
        result = {
            "video": video.name,
            "srt": srt.name,
            "cover": cover.name,
            "qc": qc(video, total, W, H, target, tp, expect_audio=m is not None),
            "width": W,
            "height": H,
        }
    finally:
        if not r.get("keep_work"):
            shutil.rmtree(work, ignore_errors=True)
    return result


def qc(video: Path, expected_s: float, W: int, H: int, target: float, tp: float, expect_audio: bool) -> dict:
    """Measured checks on the finished file. status is "pass" only when every check passes."""
    info = probe(video)
    checks: dict[str, Any] = {}
    problems: list[str] = []
    if not info.get("has_video") or not info.get("has_audio"):
        problems.append("missing a video or audio stream")
    checks["size"] = f"{info.get('width')}x{info.get('height')}"
    if (info.get("width"), info.get("height")) != (W, H):
        problems.append(f"frame size {checks['size']}, expected {W}x{H}")
    checks["duration_s"] = round(info.get("duration", 0.0), 3)
    if abs(info.get("duration", 0.0) - expected_s) > 0.15:
        problems.append(f"duration {checks['duration_s']}s, expected {expected_s:.2f}s")
    if expect_audio:
        m = _loudness(video, target, tp)
        if m is None:
            problems.append("audio is silent")
        else:
            checks["lufs"] = round(m["input_i"], 1)
            checks["true_peak_db"] = round(m["input_tp"], 1)
            if abs(m["input_i"] - target) > 1.0:
                problems.append(f"loudness {m['input_i']:.1f} LUFS, target {target}")
            if m["input_tp"] > tp + 0.5:
                problems.append(f"true peak {m['input_tp']:.1f} dBTP over {tp}")
    return {"status": "fail" if problems else "pass", "checks": checks, "problems": problems}


def check_ffmpeg() -> None:
    for b in ("ffmpeg", "ffprobe"):
        if not shutil.which(b):
            raise S2SError(f"{b} not found on PATH. Install ffmpeg: https://ffmpeg.org/download.html")
