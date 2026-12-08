"""Synthetic demo inputs: a fictional local-news interview and the story that was published from it.

Nothing here is real footage or a real person. The "video" is ffmpeg's test pattern; the "speech" is a
tone per word, pitched by speaker, so cuts, captions and loudness can be checked by eye and ear. The
transcript carries the words and timings, exactly as a real word-timed transcript would.

The story covers the council vote. The interview has what the story left out: the driver shortage that
could delay the start date, and who depends on the route. That gap is what the cuts should lead with.
"""

from __future__ import annotations

import json
import math
import random
import struct
import wave
from pathlib import Path

from .util import ffmpeg

INTERVIEW: list[tuple[str, str]] = [
    ("REPORTER", "What does the new plan actually change for riders?"),
    ("DANA", "The biggest change is frequency. Right now the Route 9 bus comes every thirty minutes."),
    ("DANA", "Under this plan it comes every twelve minutes, all day."),
    (
        "DANA",
        "About forty percent of the people on that route don't have a car, so for them that's the "
        "difference between getting to work on time and not.",
    ),
    ("REPORTER", "The council approved the money. Is the March start date safe?"),
    ("DANA", "Honestly, um, no, not yet. We're still short eleven of the thirty-two drivers we need to run it."),
    ("DANA", "Unless we hire them by February, the start date slips."),
    (
        "DANA",
        "We raised starting pay to twenty-four dollars an hour, and we've had about sixty applications since January.",
    ),
    ("DANA", "But it takes eight weeks to train a driver, so the the math is tight."),
    ("DANA", "If it works, this is the most service that corridor has had since the nineteen nineties."),
]

STORY = """# Riverton council approves $4.2 million plan for more frequent buses

By Staff Reporter

The Riverton City Council voted 6-1 on Tuesday to approve a $4.2 million plan to expand bus service on the
Route 9 corridor, the city's busiest transit line.

The plan, proposed by Riverton Transit, adds buses and extends evening hours on the route, which connects
the east side to downtown and the regional hospital. Service under the new schedule is set to begin in March.

"This is a good day for riders," Dana Reyes, director of Riverton Transit, said after the vote.

The money comes from the city's share of a state transit grant and does not require a fare increase.
The lone vote against the plan came from a council member who said the city should first study demand on
other routes.
"""

BRAND = """# Demo brand config (fictional outlet and people)
brand:
  name: "Riverton Ledger"
  accent: "#E4572E"
  reporter: {name: "Staff Reporter", title: "Transit reporter"}
  speakers:
    DANA: {name: "Dana Reyes", title: "Director, Riverton Transit"}
    REPORTER: {name: "Staff Reporter", title: "Riverton Ledger", is_reporter: true}
  hashtags: ["#Riverton", "#Transit"]
"""

RATE = 24000
PITCH = {"DANA": 165.0, "REPORTER": 230.0}


def _timed_words(seed: int = 7) -> list[dict]:
    rnd = random.Random(seed)
    words, t = [], 0.6
    for speaker, line in INTERVIEW:
        for w in line.split():
            d = 0.16 + 0.045 * len(w.strip(",.?")) + rnd.uniform(-0.03, 0.03)
            words.append({"text": w, "start": round(t, 3), "end": round(t + d, 3), "speaker": speaker})
            t += d + (0.34 if w.endswith((".", "?")) else 0.16 if w.endswith(",") else 0.07)
        t += 0.55
    return words


def _write_tones(words: list[dict], total: float, path: Path) -> None:
    """A voiced tone per word (fundamental + two harmonics, soft attack and release)."""
    n = int(total * RATE)
    buf = [0.0] * n
    for k, w in enumerate(words):
        f0 = PITCH.get(w["speaker"], 180.0) * (1.0 + 0.04 * math.sin(k))
        a, b = int(w["start"] * RATE), min(n, int(w["end"] * RATE))
        span = max(1, b - a)
        amp = 0.32 + 0.08 * math.sin(k * 1.7)
        for i in range(a, b):
            x = (i - a) / span
            env = min(1.0, x / 0.12, (1 - x) / 0.2)
            ph = 2 * math.pi * f0 * i / RATE
            buf[i] += amp * env * (math.sin(ph) + 0.4 * math.sin(2 * ph) + 0.2 * math.sin(3 * ph)) / 1.6
    with wave.open(str(path), "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(RATE)
        wf.writeframes(b"".join(struct.pack("<h", int(max(-1.0, min(1.0, s)) * 32767)) for s in buf))


def make_inputs(out_dir: str | Path) -> dict[str, Path]:
    """Write interview.mp4, interview.json (word-timed transcript), story.md and brand.yaml."""
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    words = _timed_words()
    total = round(words[-1]["end"] + 1.2, 2)
    (out / "interview.json").write_text(json.dumps({"words": words}, indent=1), encoding="utf-8")
    (out / "story.md").write_text(STORY, encoding="utf-8")
    (out / "brand.yaml").write_text(BRAND, encoding="utf-8")
    wav = out / "speech.wav"
    _write_tones(words, total, wav)
    video = out / "interview.mp4"
    ffmpeg(
        "-f",
        "lavfi",
        "-i",
        f"testsrc2=size=960x540:rate=30:duration={total}",
        "-i",
        str(wav),
        "-c:v",
        "libx264",
        "-preset",
        "veryfast",
        "-crf",
        "32",
        "-pix_fmt",
        "yuv420p",
        "-c:a",
        "aac",
        "-b:a",
        "96k",
        "-ar",
        "48000",
        "-shortest",
        str(video),
    )
    wav.unlink()
    return {
        "video": video,
        "transcript": out / "interview.json",
        "story": out / "story.md",
        "brand": out / "brand.yaml",
    }
