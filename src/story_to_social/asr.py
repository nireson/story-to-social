"""Speech recognition (optional) and aligning an untimed transcript to it.

`pip install "story-to-social[asr]"` adds faster-whisper. With it, a job can run without a transcript, or
with a plain-text one (a Word export, an Otter text file): the human text wins and ASR supplies the clocks.
"""

from __future__ import annotations

import difflib
from pathlib import Path

from .textnorm import norm_token
from .util import S2SError, log


def transcribe(video: str | Path, cfg: dict, transcript_name: str | None = None) -> list[dict]:
    try:
        from faster_whisper import WhisperModel  # type: ignore[import-not-found]
    except ImportError as e:
        if transcript_name:
            raise S2SError(
                f"{transcript_name} has no timestamps, so word timings must come from speech recognition, and "
                "faster-whisper is not installed: install the extra (`uv sync --extra asr`), or pass an "
                "SRT, VTT or JSON transcript"
            ) from e
        raise S2SError(
            "no transcript given and faster-whisper is not installed: pass --transcript, or "
            "install the extra with `uv sync --extra asr`"
        ) from e
    a = cfg["asr"]
    log(f"  transcribing {Path(video).name} with faster-whisper ({a['model']})...")
    model = WhisperModel(a["model"], device="auto", compute_type="int8")
    segments, _ = model.transcribe(str(video), language=a.get("language") or None, word_timestamps=True)
    words = [
        {"text": w.word.strip(), "start": float(w.start), "end": float(w.end), "speaker": None}
        for seg in segments
        for w in (seg.words or [])
        if w.word.strip()
    ]
    if not words:
        raise S2SError("speech recognition found no words in the video")
    return words


def align_words(human: list[dict], asr: list[dict]) -> list[dict]:
    """Give each human-transcript word the clock of the ASR word it matches; interpolate the rest.
    Speaker labels and spelling come from the human transcript."""
    a = [norm_token(w["text"]) for w in human]
    b = [norm_token(w["text"]) for w in asr]
    out = [dict(w) for w in human]
    sm = difflib.SequenceMatcher(None, a, b, autojunk=False)
    for blk in sm.get_matching_blocks():
        for k in range(blk.size):
            out[blk.a + k]["start"] = asr[blk.b + k]["start"]
            out[blk.a + k]["end"] = asr[blk.b + k]["end"]
    timed = [i for i, w in enumerate(out) if w.get("start") is not None]
    if len(timed) < max(3, len(out) // 5):
        raise S2SError("the transcript doesn't match the video's speech (under 20% of words aligned)")
    for i, w in enumerate(out):
        if w.get("start") is not None:
            continue
        lo = max((j for j in timed if j < i), default=None)
        hi = min((j for j in timed if j > i), default=None)
        t0 = out[lo]["end"] if lo is not None else max(0.0, out[hi]["start"] - 0.3 * (hi - i))
        t1 = out[hi]["start"] if hi is not None else t0 + 0.3 * (i - (lo or 0))
        span_n = (hi if hi is not None else i + 1) - (lo if lo is not None else i - 1) - 1
        pos = i - (lo if lo is not None else i - 1)
        step = max(0.05, (t1 - t0) / max(1, span_n + 1))
        w["start"] = round(t0 + step * (pos - 0.5), 3)
        w["end"] = round(w["start"] + step * 0.9, 3)
        w["interpolated"] = True
    return out
