"""Find real edit points for cue-timed transcripts (SRT, VTT, timestamped text).

A caption cue says when a block of speech starts and ends, not when each word does. Word times inside a
cue are spread by word length, so a sentence that ends mid-cue can be off by a quarter second either way:
cut there and the last word is clipped, or the next bite opens on the tail of the sentence before.

Here the audio decides. ffmpeg's silencedetect finds the pauses; every sentence end and cue end is moved
to the nearest pause within a short window, and the words between two such anchors are spread again
inside the corrected span. A boundary with no pause nearby keeps its estimate and is flagged, so the
editorial check can say which edit points to listen to.
"""

from __future__ import annotations

import re
from pathlib import Path

from .textnorm import ends_sentence
from .util import run

_SIL = re.compile(r"silence_(start|end):\s*(-?[\d.]+)")


def find_silences(media: str | Path, noise_db: float, min_dur: float) -> list[tuple[float, float]]:
    r = run(
        [
            "ffmpeg",
            "-hide_banner",
            "-nostdin",
            "-i",
            str(media),
            "-vn",
            "-af",
            f"silencedetect=n={noise_db}dB:d={min_dur}",
            "-f",
            "null",
            "-",
        ],
        check=False,
    )
    out: list[tuple[float, float]] = []
    start = None
    for kind, val in _SIL.findall(r.stderr.decode(errors="replace")):
        if kind == "start":
            start = max(0.0, float(val))
        elif start is not None:
            out.append((start, float(val)))
            start = None
    return out


def _boundaries(words: list[dict]) -> list[int]:
    """Word indices after which an edit can fall: each sentence end and each cue end."""
    return [
        i
        for i, w in enumerate(words)
        if w.get("est") and (w.get("cue_end") or ends_sentence(w["text"]) or i == len(words) - 1)
    ]


def _respread(words: list[dict], a: int, b: int, t0: float, t1: float) -> None:
    """Spread words a..b over [t0, t1] by length (the same rule the cue splitter uses)."""
    seg = words[a : b + 1]
    if not seg or t1 <= t0:
        return
    weights = [len(w["text"]) + 2 for w in seg]
    total = sum(weights)
    t = t0
    for k, (w, wt) in enumerate(zip(seg, weights, strict=True)):
        d = (t1 - t0) * wt / total
        w["start"] = round(t, 3)
        w["end"] = round(t1 if k == len(seg) - 1 else t + d * 0.92, 3)
        t += d


def snap_to_pauses(
    words: list[dict], silences: list[tuple[float, float]], window: float = 0.5
) -> tuple[list[dict], dict]:
    """Move estimated sentence/cue boundaries onto real pauses. Returns (words, stats)."""
    words = [dict(w) for w in words]
    bounds = _boundaries(words)
    used: set[int] = set()
    snapped = 0
    for i in bounds:
        w = words[i]
        nxt = words[i + 1] if i + 1 < len(words) else None
        same_cue = nxt is not None and nxt.get("est") and not w.get("cue_end")
        est = w["end"]
        lo = words[i]["start"] + 0.05  # a pause can't start before the word does
        hi = est + window
        best, best_d = None, None
        for k, (s, e) in enumerate(silences):
            if k in used or s < lo or s > hi:
                continue
            d = 0.0 if s <= est <= e else min(abs(s - est), abs(e - est))
            if d > window:
                continue
            if best_d is None or d < best_d:
                best, best_d = k, d
        if best is None:
            continue
        s, e = silences[best]
        used.add(best)
        w["end"] = round(s, 3)
        w["snap_end"] = True
        if same_cue and nxt is not None:
            nxt["start"] = round(max(e, s + 0.02), 3)
            nxt["snap_start"] = True
        snapped += 1
    # a cue end with no pause found (the recording stops, or room noise): the captioner's time stands
    for w in words:
        if w.get("est") and w.get("cue_end"):
            w["snap_end"] = True
    # a cue's first word: its start is the cue start, trust it unless a pause ends just after it
    for w in words:
        if w.get("est") and w.get("cue_start") and not w.get("snap_start"):
            for s, e in silences:
                if s - 0.05 <= w["start"] <= e + 0.05 and e - w["start"] < window:
                    w["start"] = round(e, 3)
                    break
            w["snap_start"] = True
    # spread the words between anchors again inside the corrected span
    a = 0
    for i, w in enumerate(words):
        if not w.get("est"):
            a = i + 1
            continue
        if w.get("snap_end") or w.get("cue_end") or i == len(words) - 1:
            if words[a].get("est"):
                _respread(words, a, i, words[a]["start"], w["end"])
            a = i + 1
    return words, {"boundaries": len(bounds), "snapped": snapped}


def snap_cue_words(words: list[dict], media: str | Path, cfg: dict) -> tuple[list[dict], dict]:
    """Try a few silence thresholds (quiet studio first, then noisier rooms) and keep the one that anchors
    the most sentence ends."""
    acfg = cfg.get("analysis", {})
    window = float(acfg.get("snap_window_s", 0.5))
    best_words = snap_to_pauses(words, [], window)[0]
    best = {"boundaries": len(_boundaries(words)), "snapped": 0, "noise_db": None}
    for db in (-40, -34, -28):
        sil = find_silences(media, db, 0.08)
        if not sil:
            continue
        w2, st = snap_to_pauses(words, sil, window)
        if st["snapped"] > best["snapped"]:
            best_words, best = w2, {**st, "noise_db": db}
        if best["boundaries"] and best["snapped"] >= 0.8 * best["boundaries"]:
            break
    return best_words, best
