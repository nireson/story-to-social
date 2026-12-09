"""Draw the README media and the per-source artefact sets from the real NASA jobs. Run by scripts/make_demo.sh,
which builds the jobs first (jobs/replay-{x59,iceland,im1}/ and jobs/edited-im1/).

Writes:
  docs/demo.gif            IM-1 cut a2-30 after the editor's fix: name tag, subject tag, stat card, the
                           speaker's numbers, then the end card with NASA's credit
  docs/frames.png          five labelled frames from real cuts
  docs/source-vs-cut.png   the same instant in NASA's 16:9 video and in the 9:16 cut
  docs/review.png          the IM-1 review page, top through the first cut
  docs/review-phone.png    the same page at phone width
  docs/held.png            the held IM-1 cut on its own: why it is held, the findings, the approve command
  docs/real/<source>/      review page screenshot, plan and cut JSON, edit plans, cut captions, the novelty
                           report, post copy and 4 derived frames, per source

Every image says on it that the frames are derived from NASA video and that NASA does not endorse the edit.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

from PIL import Image, ImageDraw

from story_to_social.graphics import font

REPO = Path(__file__).resolve().parent.parent
JOBS = REPO / "jobs"
DOCS = REPO / "docs"
TMP = Path(tempfile.mkdtemp(prefix="s2s-media-"))
BG = (244, 243, 239)
INK = (40, 40, 46)
MUTED = (96, 96, 104)
CREDIT = (
    "Derived frames: cuts of NASA video (public domain), made by story-to-social. NASA does not endorse these "
    "edits. Titles and card text were written by a language model (qwen3.5:9b), except one stat card corrected "
    "by hand (docs/real/README.md)."
)
SOURCES = {
    "x59": "X-59 team reflects on first flight (NASA Armstrong)",
    "iceland": "Artemis II crew geology training in Iceland (NASA Johnson)",
    "im1": "IM-1 landing news conference, 340-640 s (NASA HQ)",
}


def sh(*cmd: str) -> None:
    subprocess.run(cmd, check=True)


def plan(job: str, cut: str) -> dict:
    return json.loads((JOBS / job / "editplans" / f"{cut}_9x16.json").read_text())


def mid(job: str, cut: str, kind: str) -> float:
    g = next(x for x in plan(job, cut)["graphics"] if x["type"] == kind)
    return round((g["t0"] + g["t1"]) / 2, 2)


def grab(video: Path, t: float, w: int, h: int) -> Image.Image:
    out = TMP / f"g{abs(hash((str(video), t, w, h)))}.png"
    sh(
        "ffmpeg",
        "-v",
        "error",
        "-y",
        "-ss",
        f"{t:.3f}",
        "-i",
        str(video),
        "-frames:v",
        "1",
        "-vf",
        f"scale={w}:{h}:flags=lanczos",
        str(out),
    )
    return Image.open(out).convert("RGB")


def cut_frame(job: str, cut: str, t: float, w: int = 360, h: int = 640) -> Image.Image:
    return grab(JOBS / job / "render" / f"{cut}_9x16.mp4", t, w, h)


def rounded(img: Image.Image, r: int = 16) -> Image.Image:
    mask = Image.new("L", img.size, 0)
    ImageDraw.Draw(mask).rounded_rectangle((0, 0, img.width - 1, img.height - 1), radius=r, fill=255)
    return mask


def wrap(d: ImageDraw.ImageDraw, text: str, f, width: int) -> list[str]:
    lines, line = [], ""
    for word in text.split():
        trial = f"{line} {word}".strip()
        if d.textlength(trial, font=f) <= width or not line:
            line = trial
        else:
            lines.append(line)
            line = word
    return [*lines, line] if line else lines


def strip(shots: list[tuple[Image.Image, str]], footer: str, gut: int = 18) -> Image.Image:
    """Frames side by side, a label under each (wrapped to the frame's width), the credit line underneath."""
    w = sum(im.width for im, _ in shots) + gut * (len(shots) + 1)
    h = max(im.height for im, _ in shots)
    lf, ff = font(19, "", "bold"), font(15, "", "regular")
    probe = ImageDraw.Draw(Image.new("RGB", (1, 1)))
    lab_lines = max(len(wrap(probe, lab, lf, im.width - 8)) for im, lab in shots)
    foot = wrap(probe, footer, ff, w - 2 * gut)
    H = gut + h + 10 + lab_lines * 24 + 12 + len(foot) * 20 + gut
    out = Image.new("RGB", (w, H), BG)
    d = ImageDraw.Draw(out)
    x = gut
    for im, lab in shots:
        out.paste(im, (x, gut), rounded(im))
        for i, ln in enumerate(wrap(d, lab, lf, im.width - 8)):
            tw = d.textlength(ln, font=lf)
            d.text((x + (im.width - tw) / 2, gut + h + 10 + i * 24), ln, font=lf, fill=INK)
        x += im.width + gut
    y = gut + h + 10 + lab_lines * 24 + 12
    for i, ln in enumerate(foot):
        d.text((gut, y + i * 20), ln, font=ff, fill=MUTED)
    return out


def save_png(img: Image.Image, path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    img.save(path, optimize=True)


def save_jpg(img: Image.Image, path: Path, q: int = 82) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    img.save(path, quality=q, optimize=True, progressive=True)


# ---------------------------------------------------------------- GIF


def demo_gif() -> None:
    """IM-1 a2-30 (edited): the whole hook sentence (name tag, subject tag, stat card), then the end card.
    Real footage is noisy, so the GIF is denoised, 8 fps and 300 px wide to stay under 3 MB."""
    job, cut = "edited-im1", "a2-30"
    p = plan(job, cut)
    hook = next(c for c in p["clips"] if c["kind"] == "sot" and c["beat"] == 0)
    cut_at = hook["record_out"]  # the end of the speaker's sentence: "...about 2 miles per hour."
    end = next(g for g in p["graphics"] if g["type"] == "end_card")
    start = 0.4  # the first frame already has a caption and the name tag
    fade = 0.3
    out = DOCS / "demo.gif"
    sh(
        "ffmpeg",
        "-v",
        "error",
        "-y",
        "-i",
        str(JOBS / job / "render" / f"{cut}_9x16.mp4"),
        "-filter_complex",
        f"[0:v]trim={start}:{cut_at:.3f},setpts=PTS-STARTPTS[a];[0:v]trim=start={end['t0']:.3f},setpts=PTS-STARTPTS[b];"
        f"[a][b]xfade=transition=fade:duration={fade}:offset={cut_at - start - fade:.3f},hqdn3d=6:6:14:14,fps=8,"
        "scale=300:-2:flags=lanczos,split[x][y];[x]palettegen=max_colors=64:stats_mode=diff[p];"
        "[y][p]paletteuse=dither=bayer:bayer_scale=5:diff_mode=rectangle",
        str(out),
    )
    dur = cut_at - start + p["duration"] - end["t0"] - fade
    print(f"docs/demo.gif: {dur:.1f} s, {out.stat().st_size / 1e6:.2f} MB")


# ---------------------------------------------------------------- README stills


def readme_frames() -> None:
    e = "edited-im1"
    shots = [
        (cut_frame(e, "a2-30", mid(e, "a2-30", "lower_third")), "Name tag (IM-1)"),
        (cut_frame(e, "a2-30", mid(e, "a2-30", "stat")), "Stat card from the speaker's numbers"),
        (cut_frame("replay-x59", "a1-30", mid("replay-x59", "a1-30", "subject")), "Subject tag over b-roll (X-59)"),
        (cut_frame(e, "a2-30", mid(e, "a2-30", "end_card") + 0.6), "End card with NASA credit"),
        (cut_frame("replay-im1", "a1-30", mid("replay-im1", "a1-30", "subject")), "Held for editorial review"),
    ]
    save_png(strip(shots, CREDIT), DOCS / "frames.png")
    print("docs/frames.png")


def source_vs_cut() -> None:
    job, cut = "edited-im1", "a2-30"
    p = plan(job, cut)
    t = mid(job, cut, "stat")
    clip = next(c for c in p["clips"] if c["kind"] == "sot" and c["record_in"] <= t < c["record_out"])
    src_t = clip["source_in"] + (t - clip["record_in"])
    src = grab(REPO / "inputs/real/im1/im1.mp4", src_t, 1138, 640)
    dst = cut_frame(job, cut, t)
    img = strip(
        [
            (src, f"Source: NASA news conference, 16:9, at {src_t + 340:.0f} s into the full video"),
            (dst, "Cut: 9:16, same instant"),
        ],
        "Left: a frame from NASA's video. Right: the derived frame from the cut at the same instant: a 9:16 crop, "
        "the stat card (numbers from the speaker's sentence, card wording by qwen3.5:9b), the word-by-word caption "
        "and the 'Video: NASA' tag. NASA does not endorse this edit.",
    )
    save_png(img, DOCS / "source-vs-cut.png")
    print("docs/source-vs-cut.png")


# ---------------------------------------------------------------- review page screenshots


def chrome() -> str:
    for c in [
        os.environ.get("CHROME", ""),
        "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
        shutil.which("chromium") or "",
        shutil.which("chromium-browser") or "",
        shutil.which("google-chrome") or "",
    ]:
        if c and Path(c).exists():
            return c
    sys.exit("Chrome/Chromium not found: set CHROME=/path/to/chrome")


def headless_shell() -> str | None:
    if os.environ.get("HEADLESS_SHELL"):
        return os.environ["HEADLESS_SHELL"]
    found = sorted(Path.home().glob("Library/Caches/ms-playwright/chromium_headless_shell-*/*/chrome-headless-shell"))
    found += sorted(Path.home().glob(".cache/ms-playwright/chromium_headless_shell-*/*/chrome-headless-shell"))
    return str(found[-1]) if found else None


POSTERS = (
    '<script>document.querySelectorAll("video").forEach(function(v){var i=new Image();i.src=v.getAttribute("poster");'
    'i.style.cssText="width:100%;aspect-ratio:9/16;object-fit:cover;border-radius:12px;display:block";v.replaceWith(i)})'
    "</script>"
)


def page_copy(job: str, extra_js: str = "") -> Path:
    """The review page with posters in place of the video players (no player chrome or spinner in a still)."""
    html = (JOBS / job / "review.html").read_text()
    out = JOBS / job / f"_shot{abs(hash(extra_js))}.html"
    out.write_text(html.replace("</html>", POSTERS + (f"<script>{extra_js}</script>" if extra_js else "") + "</html>"))
    return out


def measure(browser: str, page: Path, width: int, js: str, shell: bool = False) -> int:
    """Height in px of a JS expression, read back from a DOM dump with the answer in the title."""
    m = page.with_suffix(".m.html")
    m.write_text(page.read_text().replace("</html>", f"<script>document.title='H'+Math.ceil({js})</script></html>"))
    args = [browser] + ([] if shell else ["--headless=new"])
    dom = subprocess.run(
        [*args, f"--window-size={width},900", "--virtual-time-budget=4000", "--dump-dom", f"file://{m}"],
        capture_output=True,
        text=True,
    ).stdout
    m.unlink()
    hit = re.search(r"<title>H(\d+)</title>", dom)
    return int(hit.group(1)) if hit else 2000


def shoot(browser: str, page: Path, width: int, height: int, out: Path, scale: int = 1, shell: bool = False) -> None:
    args = [browser] + ([] if shell else ["--headless=new"])
    subprocess.run(
        [
            *args,
            "--hide-scrollbars",
            f"--force-device-scale-factor={scale}",
            f"--window-size={width},{height}",
            "--virtual-time-budget=4000",
            f"--screenshot={out}",
            f"file://{page}",
        ],
        check=True,
        capture_output=True,
    )


def review_shots() -> None:
    ch = chrome()
    job = "replay-im1"
    page = page_copy(job)
    # desktop: the top of the page through the first cut's beat table
    h = measure(ch, page, 1280, 'document.querySelector(".cut .tbl").getBoundingClientRect().bottom+28')
    shoot(ch, page, 1280, h, TMP / "review.png")
    sh(
        "ffmpeg",
        "-v",
        "error",
        "-y",
        "-i",
        str(TMP / "review.png"),
        "-compression_level",
        "9",
        str(DOCS / "review.png"),
    )
    # phone: 390 px wide (2x), the top of the page down to the first cut's held line
    hs = headless_shell()
    js = 'document.querySelector(".cut .heldwhy").getBoundingClientRect().bottom+20'
    if hs:
        h = measure(hs, page, 390, js, shell=True)
        shoot(hs, page, 390, h, TMP / "phone.png", scale=2, shell=True)
        save_png(Image.open(TMP / "phone.png").convert("RGB"), DOCS / "review-phone.png")
        print("docs/review-phone.png")
    else:
        print(
            "chrome-headless-shell not found: skipped docs/review-phone.png (set HEADLESS_SHELL=...)", file=sys.stderr
        )
    # the held cut on its own
    held_js = (
        'var c=document.getElementById("cut-a1-30");document.querySelectorAll(".wrap>*").forEach(function(e){if(e!==c)'
        'e.style.display="none"});c.querySelectorAll(".tbl,.gfx,.social,details").forEach(function(e){e.style.display="none"});'
        'document.body.style.padding="24px 0";document.body.style.margin="0";c.style.marginTop="0"'
    )
    held = page_copy(job, held_js)
    h = measure(ch, held, 1280, 'document.getElementById("cut-a1-30").getBoundingClientRect().bottom+24')
    shoot(ch, held, 1280, h, TMP / "held.png")
    sh("ffmpeg", "-v", "error", "-y", "-i", str(TMP / "held.png"), "-compression_level", "9", str(DOCS / "held.png"))
    for f in (page, held):
        f.unlink()
    print("docs/review.png, docs/held.png")


# ---------------------------------------------------------------- docs/real/<source>/


PER_SOURCE = {
    # (job, cut, time or graphic kind, label)
    "x59": [
        ("replay-x59", "a1-30", "subject", "Hook with subject tag"),
        ("replay-x59", "a1-30", 12.0, "B-roll under the pilot's line"),
        ("replay-x59", "a1-30", 17.5, '"I knew the team had my back" (not in the story)'),
        ("replay-x59", "a1-30", "end_card", "End card with NASA credit"),
    ],
    "iceland": [
        ("replay-iceland", "a1-30", "subject", "a1: subject tag (model-written)"),
        (
            "replay-iceland",
            "a1-30",
            13.45,
            "a1: NASA's burned-in name tag kept whole (whole frame over a blurred fill)",
        ),
        ("replay-iceland", "a2-30", 9.0, 'a2: held (bite drops "the bottom of that ten meters")'),
        ("replay-iceland", "a1-30", "end_card", "End card with NASA credit"),
    ],
    "im1": [
        ("replay-im1", "a1-30", 2.0, 'a1 held: hook opens on "And"'),
        ("replay-im1", "a1-30", 30.0, "a1: the lander model on its side"),
        ("edited-im1", "a2-30", "stat", "a2 after the editor's fix: stat card"),
        ("edited-im1", "a2-30", "end_card", "End card with NASA credit"),
    ],
}


def per_source() -> None:
    ch = chrome()
    for src, shots in PER_SOURCE.items():
        out = DOCS / "real" / src
        if out.exists():
            shutil.rmtree(out)
        out.mkdir(parents=True)
        job = JOBS / f"replay-{src}"
        # the review page, whole, as a JPEG (GitHub shows images, not HTML)
        page = page_copy(f"replay-{src}")
        h = measure(ch, page, 1280, "document.documentElement.scrollHeight")
        shoot(ch, page, 1280, h, TMP / f"{src}_review.png")
        page.unlink()
        save_jpg(Image.open(TMP / f"{src}_review.png").convert("RGB"), out / "review.jpg", q=72)
        # frames
        imgs = []
        for jb, cut, when, label in shots:
            t = mid(jb, cut, when) + (0.6 if when == "end_card" else 0) if isinstance(when, str) else when
            imgs.append((cut_frame(jb, cut, t, 405, 720), label))
        save_jpg(strip(imgs, CREDIT), out / "frames.jpg", q=85)
        # the job's text record
        for f in ("plan.json", "social_copy.md", "analysis/novelty.md"):
            shutil.copy(job / f, out / Path(f).name)
        for sub, pat in (("cuts", "*.json"), ("editplans", "*.json"), ("render", "*.srt")):
            for f in sorted((job / sub).glob(pat)):
                (out / sub).mkdir(exist_ok=True)
                shutil.copy(f, out / sub / f.name)
        if src == "im1":
            ed = out / "edited"
            for sub, name in (("cuts", "a2-30.json"), ("editplans", "a2-30_9x16.json"), ("render", "a2-30_9x16.srt")):
                (ed / sub).mkdir(parents=True, exist_ok=True)
                shutil.copy(JOBS / "edited-im1" / sub / name, ed / sub / name)
        # nothing from this machine's paths goes into the repo
        for f in out.rglob("*"):
            if f.suffix in (".json", ".md", ".srt") and str(REPO) in f.read_text():
                f.write_text(f.read_text().replace(str(REPO) + "/", "").replace(str(REPO), "."))
            if f.suffix in (".json", ".md", ".srt"):
                assert "/Users/" not in f.read_text() and "/home/" not in f.read_text(), f
        print(f"docs/real/{src}/: {sum(1 for _ in out.rglob('*') if _.is_file())} files")


def review_views() -> None:
    """docs/review-views.webp: the IM-1 review page at desktop and phone width, side by side, small."""
    desk, phone = Image.open(DOCS / "review.png").convert("RGB"), Image.open(DOCS / "review-phone.png").convert("RGB")
    dw = 860
    desk = desk.crop((0, 0, desk.width, min(desk.height, 1240))).resize(
        (dw, round(min(desk.height, 1240) * dw / desk.width))
    )
    phone = phone.crop((0, 0, phone.width, min(phone.height, 1560)))
    phone = phone.resize((phone.width // 2, phone.height // 2))
    pad, top = 24, 40
    canvas = Image.new("RGB", (dw + phone.width + pad * 3, max(desk.height, phone.height) + top + pad), BG)
    canvas.paste(desk, (pad, top))
    canvas.paste(phone, (dw + pad * 2, top))
    d = ImageDraw.Draw(canvas)
    f = font(15)
    d.text((pad, 12), "Review page, desktop", font=f, fill=MUTED)
    d.text((dw + pad * 2, 12), "and phone", font=f, fill=MUTED)
    canvas.save(DOCS / "review-views.webp", quality=80, method=6)
    print(f"docs/review-views.webp: {(DOCS / 'review-views.webp').stat().st_size // 1024} KB")


if __name__ == "__main__":
    try:
        demo_gif()
        readme_frames()
        source_vs_cut()
        review_shots()
        review_views()
        per_source()
    finally:
        shutil.rmtree(TMP, ignore_errors=True)
