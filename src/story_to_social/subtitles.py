"""Cut a caption file down to a clip of its video: `s2s trim-captions`.

Agency videos come with captions for the whole event; a job runs on a few minutes of it. Trimming shifts
every cue by the clip's start, drops cues outside the clip and clips the ones that straddle its edges, so the
captions never run past the end of the clip (the run checks that and stops if they do)."""

from __future__ import annotations

import contextlib
import json
import re
from pathlib import Path

from .util import S2SError

_TS = re.compile(r"(\d{1,2}):(\d{2}):(\d{2})[,.](\d{1,3})")
_CUE = re.compile(r"^\s*(\S+)\s*-->\s*(\S+)(.*)$")


def _secs(ts: str) -> float:
    m = _TS.fullmatch(ts.strip())
    if not m:
        raise S2SError(f"bad caption time {ts!r}")
    h, mi, s, frac = m.groups()
    return int(h) * 3600 + int(mi) * 60 + int(s) + int(frac) / (10 ** len(frac))


def _fmt(t: float) -> str:
    ms = max(0, round(t * 1000))
    h, ms = divmod(ms, 3_600_000)
    m, ms = divmod(ms, 60_000)
    s, ms = divmod(ms, 1000)
    return f"{h:02d}:{m:02d}:{s:02d},{ms:03d}"


def trim_srt(text: str, start: float, duration: float | None = None, edge_s: float = 0.5) -> tuple[str, int]:
    """Shift cues by -start and keep the ones inside [0, duration). Returns (srt text, cues kept).
    A cue that starts before the clip is dropped, not squeezed: its words were partly spoken before the clip,
    and squeezing them into what is left would put every word time wrong (and open the clip mid-sentence).
    At the end, an overhang of up to edge_s (caption timing slop) is clipped; a longer one is dropped."""
    if start < 0:
        raise S2SError("start must be 0 or later")
    blocks = re.split(r"\n\s*\n", text.replace("\r", "").lstrip("﻿"))
    out: list[str] = []
    for b in blocks:
        lines = [l for l in b.split("\n") if l.strip()]
        k = next((i for i, l in enumerate(lines) if "-->" in l), None)
        if k is None:
            continue
        m = _CUE.match(lines[k])
        if not m:
            continue
        t0, t1 = _secs(m.group(1)) - start, _secs(m.group(2)) - start
        body = lines[k + 1 :]
        if not body or t0 < -0.05 or (duration is not None and t1 > duration + edge_s):
            continue
        t0 = max(0.0, t0)
        if duration is not None:
            t1 = min(t1, duration)
        if t1 - t0 < 0.1:
            continue
        out.append(f"{len(out) + 1}\n{_fmt(t0)} --> {_fmt(t1)}\n" + "\n".join(body))
    if not out:
        raise S2SError("no captions fall inside that clip; check --start and --duration")
    return "\n\n".join(out) + "\n", len(out)


def trim_file(src: str | Path, dst: str | Path, start: float, duration: float | None) -> int:
    p = Path(src).expanduser()
    if not p.exists():
        raise S2SError(f"captions not found: {p}")
    if p.suffix.lower() != ".srt":
        raise S2SError("trim-captions reads SRT files")
    text, n = trim_srt(p.read_text(encoding="utf-8-sig", errors="replace"), start, duration)
    Path(dst).expanduser().write_text(text, encoding="utf-8")
    return n


def replay_from_log(log_dir: str | Path, about: str = "") -> dict:
    """Every model reply a job received, in order, keyed by task: a replay file that re-runs the job offline
    (`--replay`) and gets the same plan, as long as the inputs and config are the same."""
    d = Path(log_dir).expanduser()
    files = sorted(d.glob("*.json"), key=lambda f: int(f.name.split("_", 1)[0]) if f.name[0].isdigit() else 0)
    if not files:
        raise S2SError(f"no model exchanges in {d} (was the job run with --llm?)")
    out: dict = {"_about": about} if about else {}
    for f in files:
        rec = json.loads(f.read_text(encoding="utf-8"))
        reply = rec.get("reply", "")
        with contextlib.suppress(TypeError, ValueError):
            reply = json.loads(reply)
        out.setdefault(rec["task"], []).append(reply)
    return out
