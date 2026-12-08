"""Turn a cut (beats + overlays) into an exact edit decision list (EDL).

Soundbites are cut on word boundaries, tightened (fillers, stutters, long pauses) and padded so breaths
and word attacks survive. VO beats are timed from the script and play silent over the source picture
until a recording exists (the render is marked SCRATCH). Every item is frame-quantized at the output
rate, so audio, captions and overlays can't drift.
"""

from __future__ import annotations

import itertools
from fractions import Fraction
from typing import Any

from .textnorm import NUMWORDS, norm_token, num_match, numbers_in


# ------------------------------------------------------------------ soundbite tightening
def tighten_span(words: list[dict], w0: int, w1: int, ecfg: dict) -> list[dict]:
    """Source pieces for words[w0..w1]: [{"in", "out", "words": [idx...], "jump": bool}]."""
    span = words[w0 : w1 + 1]
    keep = [
        w
        for w in span
        if not (ecfg.get("remove_fillers", True) and w.get("filler"))
        and not (ecfg.get("remove_repeats", True) and w.get("repeat"))
        and not w.get("junk")
        and not w.get("restart")
    ]  # stumbles and abandoned first attempts always go
    if not keep:
        return []
    max_pause = float(ecfg.get("max_pause_s", 0.45))
    keep_pause = float(ecfg.get("keep_pause_s", 0.16))
    pad_in, pad_out = float(ecfg.get("pad_in_s", 0.06)), float(ecfg.get("pad_out_s", 0.12))
    groups, cur = [], [keep[0]]
    for prev, w in itertools.pairwise(keep):
        if w["i"] == prev["i"] + 1 and (w["start"] - prev["end"]) <= max_pause:
            cur.append(w)
        else:
            groups.append(cur)
            cur = [w]
    groups.append(cur)
    pieces = []
    n = len(words)
    for k, g in enumerate(groups):
        first, last = g[0], g[-1]
        prev_w = words[first["i"] - 1] if first["i"] > 0 else None
        next_w = words[last["i"] + 1] if last["i"] + 1 < n else None
        # a long pause inside the bite keeps a short breath; an edge of the bite gets the normal pad
        pi = pad_in if k == 0 else min(pad_in, keep_pause / 2) + 0.02
        po = pad_out if k == len(groups) - 1 else keep_pause / 2
        a = first["start"] - pi
        if prev_w is not None:
            a = max(a, min(first["start"], prev_w["end"] + 0.02))
        b = last["end"] + po
        if next_w is not None:
            b = min(b, max(last["end"], next_w["start"] - 0.02))
        pieces.append({"in": round(max(0.0, a), 3), "out": round(b, 3), "words": [w["i"] for w in g], "jump": k > 0})
    # merge pieces too short to stand alone (re-include what was removed between them)
    min_piece = float(ecfg.get("min_piece_s", 0.35))
    merged: list[dict] = []
    for p in pieces:
        if (
            merged
            and (p["out"] - p["in"] < min_piece or merged[-1]["out"] - merged[-1]["in"] < min_piece)
            and p["in"] - merged[-1]["out"] < 1.2
        ):
            merged[-1]["out"] = p["out"]
            merged[-1]["words"] += p["words"]
        else:
            merged.append(dict(p))
    if merged:
        merged[0]["jump"] = False
    return merged


def span_duration(words: list[dict], w0: int, w1: int, ecfg: dict) -> float:
    return sum(p["out"] - p["in"] for p in tighten_span(words, w0, w1, ecfg))


def vo_duration(text: str, wps: float) -> float:
    return round(len(text.split()) / wps + 0.3, 3)


class Quantizer:
    """Accumulates durations on a frame grid so the sum of items never drifts."""

    def __init__(self, fps: Fraction):
        self.fps = fps
        self.t = Fraction(0)
        self.frames = 0

    def add(self, seconds: float) -> tuple[int, float, float]:
        """Advance by `seconds`; returns (frames, start_s, end_s) on the frame grid."""
        self.t += Fraction(seconds).limit_denominator(100000)
        end_f = round(self.t * self.fps)
        n = max(1, end_f - self.frames)
        t0 = Fraction(self.frames) / self.fps
        self.frames += n
        if self.frames > end_f:
            self.t = Fraction(self.frames) / self.fps
        return n, float(t0), float(Fraction(self.frames) / self.fps)


# ------------------------------------------------------------------ EDL
def build_edl(cut: dict, words: list[dict], cfg: dict, video: str, video_dur: float) -> dict[str, Any]:
    fps = Fraction(cfg["render"]["fps"]).limit_denominator(1001)
    ecfg = cfg["edit"]
    wps = float(cfg["vo"]["words_per_second"])
    q = Quantizer(fps)
    items: list[dict] = []
    cap_words: list[dict] = []
    beat_spans: list[tuple[float, float]] = []
    scratch = False
    for bi, b in enumerate(cut["beats"]):
        b_start = None
        if b["type"] == "sot":
            for p in tighten_span(words, b["w0"], b["w1"], ecfg):
                n, t0, t1 = q.add(p["out"] - p["in"])
                items.append(
                    {
                        "beat": bi,
                        "type": "sot",
                        "src": video,
                        "in": p["in"],
                        "frames": n,
                        "t0": t0,
                        "t1": t1,
                        "jump": p["jump"],
                        "audio": True,
                    }
                )
                for wi in p["words"]:
                    w = words[wi]
                    a = t0 + max(0.0, w["start"] - p["in"])
                    cap_words.append(
                        {
                            "text": w["text"],
                            "t0": round(a, 3),
                            "t1": round(min(t1, t0 + max(0.05, w["end"] - p["in"])), 3),
                            "beat": bi,
                        }
                    )
                b_start = t0 if b_start is None else b_start
        else:  # VO: silent scratch over the source picture until it's recorded
            scratch = True
            d = vo_duration(b["text"], wps)
            n, t0, t1 = q.add(d)
            nxt = next((x for x in cut["beats"][bi + 1 :] if x["type"] == "sot"), None)
            pic = max(0.0, (nxt["src_start"] - d) if nxt else video_dur * 0.5)
            pic = min(pic, max(0.0, video_dur - d - 0.1))
            items.append(
                {
                    "beat": bi,
                    "type": "vo",
                    "src": video,
                    "in": round(pic, 3),
                    "frames": n,
                    "t0": t0,
                    "t1": t1,
                    "jump": False,
                    "audio": False,
                    "text": b["text"],
                }
            )
            toks = b["text"].split()
            step = (t1 - t0 - 0.3) / max(1, len(toks))
            for k, tok in enumerate(toks):
                cap_words.append(
                    {
                        "text": tok,
                        "t0": round(t0 + 0.15 + k * step, 3),
                        "t1": round(t0 + 0.15 + (k + 1) * step, 3),
                        "beat": bi,
                    }
                )
            b_start = t0
        end = items[-1]["t1"] if items else 0.0
        beat_spans.append((b_start if b_start is not None else end, end))
    total = float(Fraction(q.frames) / fps)
    overlays = place_overlays(cut, beat_spans, cap_words, cfg, total) if beat_spans else []
    return {
        "cut": cut["id"],
        "fps": f"{fps.numerator}/{fps.denominator}",
        "frames": q.frames,
        "duration": round(total, 3),
        "items": items,
        "words": cap_words,
        "overlays": overlays,
        "scratch": scratch,
    }


# ------------------------------------------------------------------ graphics timing
def _find_number_time(value: str, cap_words: list[dict], t_lo: float, t_hi: float) -> float | None:
    """Time of the first word of the spoken number that matches `value` within [t_lo, t_hi]."""
    vals = numbers_in(value)
    if not vals:
        return None
    window = [w for w in cap_words if t_lo - 0.01 <= w["t0"] <= t_hi]

    def numeric(w: dict) -> bool:
        t = norm_token(w["text"])
        return bool(t) and (
            t[0].isdigit()
            or t[0] == "$"
            or all(p in NUMWORDS for p in t.split("-") if p)
            or t in ("a", "half", "minus")
        )

    for i in range(len(window)):
        if not numeric(window[i]) or (i > 0 and numeric(window[i - 1]) and norm_token(window[i - 1]["text"]) != "a"):
            continue  # only start at the first word of a number run
        j = i
        while j + 1 < len(window) and (numeric(window[j + 1]) or norm_token(window[j + 1]["text"]) == "and"):
            j += 1
        got = numbers_in(" ".join(w["text"] for w in window[i : j + 1]))
        if got and any(num_match(v, g, 0.01) for v in vals for g in got):
            return window[i]["t0"]
    return None


PRIORITY = {"hook_text": 0, "subject": 1, "lower_third": 2, "stat": 3, "label": 4, "context": 5}
EXEMPT = ("hook_text", "subject", "lower_third")  # outside graphics.max_per_30s


def place_overlays(
    cut: dict, beat_spans: list[tuple[float, float]], cap_words: list[dict], cfg: dict, total: float
) -> list[dict]:
    """Time every graphic, then enforce the house rule: one graphic on screen at a time (captions aside),
    and no more than graphics.max_per_30s per 30 seconds besides the title, subject tag and name tag."""
    g = cfg["graphics"]
    out = []
    for ov in cut.get("overlays", []):
        t = ov["type"]
        bi = min(max(int(ov.get("beat", 0) or 0), 0), len(beat_spans) - 1)
        b0, b1 = beat_spans[bi]
        o = dict(ov)
        if t == "hook_text":
            o["t0"], o["t1"] = 0.0, min(total, max(float(g["hook_text_s"]), min(beat_spans[0][1], 3.5)))
        elif t == "subject":
            o["t0"] = max(b0 + 0.4, 0.5)
            o["t1"] = min(total, o["t0"] + float(g["subject_s"]))
        elif t == "stat":
            at = _find_number_time(str(ov.get("value", "")), cap_words, b0, b1)
            o["t0"] = at if at is not None else b0 + 0.25
            # long enough to read a number and its label (2 s), even if the bite ends sooner
            o["t1"] = min(total, max(o["t0"] + float(g["stat_s"]), o["t0"] + 2.0), max(o["t0"] + 2.0, b1 + 0.4))
        elif t == "label":
            o["t0"], o["t1"] = b0, min(total, b0 + 1.8, b1 + 0.6)
        elif t == "context":
            o["t0"] = b0 + 0.15
            o["t1"] = min(total, max(o["t0"] + 2.2, min(b1, o["t0"] + 3.6)))
        elif t == "lower_third":
            # the name can stay up while the same person keeps talking; if the title card leaves no room on
            # this run of bites, the later runs by the same speaker are fallbacks (an ID must not vanish)
            runs = _speaker_runs(cut.get("beats", []), beat_spans, bi)
            b0, b1 = runs[0]
            o["t0"] = b0 + 0.35
            o["t1"] = min(total, o["t0"] + float(g["lower_third_s"]), b1)
            o["_fallbacks"] = runs[1:]
        else:
            continue
        if o["t1"] - o["t0"] < 0.5:
            continue
        o["_beat_end"] = b1
        out.append(o)
    out.sort(key=lambda o: (o["t0"], PRIORITY.get(o["type"], 9)))
    cap = max(1, round(float(g["max_per_30s"]) * max(total, 15.0) / 30.0))
    counted = [o for o in out if o["type"] not in EXEMPT]
    dropped = {id(o) for o in sorted(counted, key=lambda o: (PRIORITY.get(o["type"], 9), o["t0"]))[cap:]}
    busy_until, keep = 0.0, []
    pending = [o for o in out if id(o) not in dropped]
    while pending:
        # of the graphics already due, the one whose moment ends first goes next: a stat tied to a short
        # hook comes before a name tag that can stay up for the speaker's whole run
        start = max(busy_until, min(x["t0"] for x in pending))
        due = [x for x in pending if x["t0"] <= start + 1e-6]
        o = min(due, key=lambda x: (x["type"] != "hook_text", x["_beat_end"], PRIORITY.get(x["type"], 9)))
        pending.remove(o)
        if o["t0"] < busy_until:  # delay it, but it must still sit on the moment it belongs to
            d = o["t1"] - o["t0"]
            o["t0"] = busy_until + 0.15
            o["t1"] = min(total, o["t0"] + d, o["_beat_end"] + (0.0 if o["type"] == "lower_third" else 0.6))
            if o["t1"] - o["t0"] < 1.2:
                placed = False
                for f0, f1 in o.get("_fallbacks") or []:  # name tag: the speaker's next run of bites
                    t0 = max(f0 + 0.2, busy_until + 0.15)
                    t1 = min(total, t0 + float(g["lower_third_s"]), f1)
                    if t1 - t0 >= 1.2:
                        o["t0"], o["t1"], o["moved"] = t0, t1, True
                        placed = True
                        break
                if not placed:
                    continue
        busy_until = o["t1"]
        keep.append(o)
    keep.sort(key=lambda o: o["t0"])
    for o in keep:
        o.pop("_beat_end", None)
        o.pop("_fallbacks", None)
        o["t0"], o["t1"] = round(o["t0"], 3), round(o["t1"], 3)
    return keep


def _speaker_runs(beats: list[dict], beat_spans: list[tuple[float, float]], bi: int) -> list[tuple[float, float]]:
    """(start, end) of each run of consecutive soundbites by the speaker of beat `bi`, from `bi` on."""
    if not beats or bi >= len(beats):
        return [beat_spans[bi]]
    who = beats[bi].get("speaker")
    runs: list[tuple[float, float]] = []
    j = bi
    while j < min(len(beats), len(beat_spans)):
        if beats[j].get("type") == "sot" and beats[j].get("speaker") == who:
            k = j
            while (
                k + 1 < min(len(beats), len(beat_spans))
                and beats[k + 1].get("type") == "sot"
                and beats[k + 1].get("speaker") == who
            ):
                k += 1
            runs.append((beat_spans[j][0], beat_spans[k][1]))
            j = k + 1
        else:
            j += 1
    return runs or [beat_spans[bi]]


def add_branding(edl: dict, cfg: dict, headline: str | None) -> dict:
    """The outlet's mark for the length of the cut, then an end card pointing back to the story.
    The end card adds graphics.end_card_s of held last frame (and silence) after the last word."""
    brand, g = cfg.get("brand") or {}, cfg["graphics"]
    speech = float(edl["duration"])
    edl["speech_s"] = speech
    name = str(brand.get("name") or "").strip()
    for o in edl["overlays"]:
        if o["type"] == "hook_text" and name:
            o["kicker"] = name
    if name and g.get("outlet_mark", True):  # the title card already carries the name
        start = max([o["t1"] for o in edl["overlays"] if o["type"] == "hook_text"] or [0.0])
        if speech - start > 1.0:
            edl["overlays"].append({"type": "bug", "text": name, "t0": round(start, 3), "t1": round(speech, 3)})
    tail = float(g.get("end_card_s", 0) or 0)
    # an editor's own end-card line (brand.headline) beats the story's page title
    headline = str(brand.get("headline") or "").strip() or headline
    if tail > 0 and (name or headline):
        fps = Fraction(edl["fps"])
        frames = round(Fraction(tail).limit_denominator(1000) * fps)
        total = float(Fraction(edl["frames"] + frames) / fps)
        edl["overlays"].append(
            {
                "type": "end_card",
                "outlet": name,
                "headline": headline or "",
                "site": str(brand.get("site") or ""),
                "credit": str(brand.get("credit") or "").strip(),
                "text": headline or name,
                "t0": round(speech, 3),
                "t1": round(total, 3),
            }
        )
        edl["tail_frames"] = frames
        edl["duration"] = round(total, 3)
    badge = str(brand.get("badge") or "").strip()
    if badge:  # last, so it draws over the end card too
        edl["overlays"].append({"type": "badge", "text": badge, "t0": 0.0, "t1": round(float(edl["duration"]), 3)})
    return edl
