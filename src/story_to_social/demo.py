"""Synthetic demo inputs: a fictional local-news interview and the story that was published from it.

Nothing here is real footage or a real person. The "video" is two drawn plates (a head-and-shoulders
silhouette in a soft-focus office for the subject, another for the reporter) with a slow camera drift,
labelled as synthetic; the "speech" is a tone per word, pitched by speaker, so cuts, captions and
loudness can be checked by eye and ear. The transcript carries the words and timings, exactly as a real
word-timed transcript would.

The story covers the council vote and quotes two of the director's lines about frequency. The interview has
what the story left out: the driver shortage that could delay the start date, and who depends on the route.
That gap is what the cuts should lead with, and the lines the story already quoted are what they skip.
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

"The biggest change is frequency," said Dana Reyes, director of Riverton Transit. Buses on Route 9 now come
every thirty minutes. "Under this plan it comes every twelve minutes, all day," Reyes said.

The plan also extends evening hours on the route, which connects the east side to downtown and the regional
hospital. Service under the new schedule is set to begin in March.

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
  site: "rivertonledger.example"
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


W0, H0 = 1920, 1080  # source frame
MARGIN = 1.05  # plates are drawn larger so the camera can drift


def _plate(path: Path, look: str, seed: int) -> Path:
    """A soft-focus interview set: graded backdrop, bokeh, a lit silhouette in the centre third."""
    from PIL import Image, ImageDraw, ImageFilter, ImageFont

    W, H = int(W0 * MARGIN) // 2 * 2, int(H0 * MARGIN) // 2 * 2
    rnd = random.Random(seed)
    top, bot, bokeh, body, rim = {
        "subject": (
            (38, 52, 72),
            (14, 18, 26),
            [(255, 190, 120), (120, 170, 255), (255, 230, 190)],
            (22, 26, 34),
            (255, 196, 140),
        ),
        "reporter": (
            (70, 52, 44),
            (20, 16, 16),
            [(255, 210, 150), (255, 160, 110), (200, 220, 255)],
            (30, 26, 26),
            (170, 200, 255),
        ),
    }[look]
    bg = Image.new("RGB", (W, H))
    px = ImageDraw.Draw(bg)
    for y in range(H):
        k = y / H
        px.line([(0, y), (W, y)], fill=tuple(int(a + (b - a) * k) for a, b in zip(top, bot, strict=True)))
    # a lit window band and shelving shapes, thrown out of focus
    shapes = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    sd = ImageDraw.Draw(shapes)
    sd.rectangle((int(W * 0.06), int(H * 0.12), int(W * 0.30), int(H * 0.62)), fill=(*bokeh[2], 24))
    sd.rectangle((int(W * 0.72), int(H * 0.18), int(W * 0.95), int(H * 0.70)), fill=(*bokeh[1], 18))
    for k in range(60):
        r = rnd.uniform(14, 64)
        # a third of the lights fall inside the 9:16 centre crop, so vertical cuts get them too
        x = rnd.uniform(W * 0.34, W * 0.66) if k % 3 == 0 else rnd.uniform(0, W)
        y = rnd.uniform(H * 0.05, H * 0.75)
        sd.ellipse((x - r, y - r, x + r, y + r), fill=(*rnd.choice(bokeh), int(rnd.uniform(30, 95))))
    bg = Image.alpha_composite(bg.convert("RGBA"), shapes.filter(ImageFilter.GaussianBlur(22)))
    # desk edge
    dk = ImageDraw.Draw(bg)
    dk.rectangle((0, int(H * 0.9), W, H), fill=(10, 11, 14, 255))
    # the speaker: head, neck and shoulders as one soft shape, shaded, with a rim light from one side
    cx = W / 2
    fig = Image.new("L", (W, H), 0)
    fd = ImageDraw.Draw(fig)
    hw, hh, hy = W * 0.056, H * 0.27, H * 0.38
    fd.ellipse((cx - hw, hy - hh / 2, cx + hw, hy + hh / 2), fill=255)
    fd.polygon(
        [
            (cx - hw * 0.55, hy + hh * 0.25),
            (cx + hw * 0.55, hy + hh * 0.25),
            (cx + hw * 0.8, H * 0.6),
            (cx - hw * 0.8, H * 0.6),
        ],
        fill=255,
    )

    # shoulders: a smooth slope from the neck out to the arms (quadratic curves), then straight down
    def slope(side: int) -> list[tuple[float, float]]:
        p0, p1, p2 = (
            (cx + side * hw * 0.75, H * 0.575),
            (cx + side * W * 0.16, H * 0.59),
            (cx + side * W * 0.23, H * 0.8),
        )
        return [
            (
                (1 - t) ** 2 * p0[0] + 2 * (1 - t) * t * p1[0] + t * t * p2[0],
                (1 - t) ** 2 * p0[1] + 2 * (1 - t) * t * p1[1] + t * t * p2[1],
            )
            for t in (k / 24 for k in range(25))
        ]

    left, right = slope(-1), slope(1)
    fd.polygon([*left[::-1], *right, (cx + W * 0.25, H * 1.1), (cx - W * 0.25, H * 1.1)][::1], fill=255)
    fig = fig.filter(ImageFilter.GaussianBlur(3))
    shade = Image.new("RGBA", (W, H))
    sd2 = ImageDraw.Draw(shade)
    for x in range(0, W, 4):  # lit from the left: lighter on that side
        k = max(0.0, min(1.0, (x - (cx - W * 0.23)) / (W * 0.46)))
        c = tuple(int(b + 22 * (1 - k)) for b in body)
        sd2.rectangle((x, 0, x + 4, H), fill=(*c, 255))
    rim_mask = fig.filter(ImageFilter.GaussianBlur(7))
    inner = Image.new("L", (W, H), 0)
    inner.paste(fig, (int(W * 0.004), int(H * 0.003)))
    rim_mask = Image.eval(Image.composite(Image.new("L", (W, H), 0), rim_mask, inner), lambda p: min(200, p * 2))
    bg.paste(Image.new("RGBA", (W, H), (*rim, 255)), (0, 0), rim_mask)
    bg.paste(shade, (0, 0), fig)
    # label, centred low in the frame so every crop carries it, clear of titles and captions
    lab = ImageDraw.Draw(bg)
    try:
        from .graphics import font

        f = font(20, "", "bold")
    except Exception:  # pragma: no cover - Pillow without FreeType
        f = ImageFont.load_default()
    tw = lab.textlength("SYNTHETIC DEMO FOOTAGE", font=f)
    lab.text(((W - tw) / 2, int(H * 0.885)), "SYNTHETIC DEMO FOOTAGE", font=f, fill=(255, 255, 255, 110))
    bg.convert("RGB").save(path)
    return path


def _video(words: list[dict], total: float, wav: Path, out: Path, work: Path) -> None:
    """Cut between the two plates on speaker changes, each with a slow drift so the picture is alive."""
    subj = _plate(work / "plate_subject.png", "subject", 3)
    rep = _plate(work / "plate_reporter.png", "reporter", 5)
    spans, cur = [], None
    for w in words:
        if w["speaker"] == "REPORTER":
            if cur and w["start"] - cur[1] < 1.5:
                cur[1] = w["end"]
            else:
                cur = [max(0.0, w["start"] - 0.3), w["end"]]
                spans.append(cur)
    on = "+".join(f"between(t,{a:.2f},{b + 0.4:.2f})" for a, b in spans) or "0"
    dx, dy = int(W0 * (MARGIN - 1)), int(H0 * (MARGIN - 1))
    drift = f"crop={W0}:{H0}:x='{dx / 2:.0f}+{dx / 2 - 2:.0f}*sin(t/9)':y='{dy / 2:.0f}+{dy / 2 - 2:.0f}*cos(t/13)'"
    ffmpeg(
        "-loop",
        "1",
        "-framerate",
        "30",
        "-t",
        f"{total}",
        "-i",
        str(subj),
        "-loop",
        "1",
        "-framerate",
        "30",
        "-t",
        f"{total}",
        "-i",
        str(rep),
        "-i",
        str(wav),
        "-filter_complex",
        f"[0:v]{drift}[a];[1:v]{drift}[b];[a][b]overlay=0:0:enable='{on}',format=yuv420p[v]",
        "-map",
        "[v]",
        "-map",
        "2:a",
        "-c:v",
        "libx264",
        "-preset",
        "veryfast",
        "-tune",
        "stillimage",
        "-crf",
        "20",
        "-g",
        "30",
        "-c:a",
        "aac",
        "-b:a",
        "96k",
        "-ar",
        "48000",
        "-t",
        f"{total}",
        str(out),
    )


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
    _video(words, total, wav, video, out)
    wav.unlink()
    for p in out.glob("plate_*.png"):
        p.unlink()
    return {
        "video": video,
        "transcript": out / "interview.json",
        "story": out / "story.md",
        "brand": out / "brand.yaml",
    }
