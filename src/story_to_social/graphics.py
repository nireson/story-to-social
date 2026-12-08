"""On-screen graphics and burned-in captions as transparent PNGs (Pillow).

One house style: near-opaque dark cards with a solid accent bar, sentence case; heavy outlined captions
with the spoken word picked out in the accent colour, two balanced lines at most. Rendering text with
Pillow instead of ffmpeg's drawtext/subtitles filters means any ffmpeg build works.
"""

from __future__ import annotations

import itertools
import re
from functools import cache
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter, ImageFont

ASPECT_RATIOS = {"9x16": (9, 16), "4x5": (4, 5), "1x1": (1, 1), "16x9": (16, 9)}


def frame_size(aspect: str, width: int) -> tuple[int, int]:
    if aspect not in ASPECT_RATIOS:
        raise ValueError(f"unknown aspect {aspect!r} (use one of {sorted(ASPECT_RATIOS)})")
    a, b = ASPECT_RATIOS[aspect]
    short = int(width) // 2 * 2  # render.width is the short edge, so 16:9 comes out 1920x1080
    if a <= b:
        return short, int(round(short * b / a / 2) * 2)
    return int(round(short * a / b / 2) * 2), short


# Bold and regular faces to look for when render.font isn't set: macOS, then Linux, then Windows.
FONT_CANDIDATES = {
    "bold": [
        ("/System/Library/Fonts/Avenir Next.ttc", 0),
        ("/System/Library/Fonts/HelveticaNeue.ttc", 1),
        ("/System/Library/Fonts/Supplemental/Arial Bold.ttf", 0),
        ("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf", 0),
        ("/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf", 0),
        ("/usr/share/fonts/dejavu/DejaVuSans-Bold.ttf", 0),
        ("C:/Windows/Fonts/arialbd.ttf", 0),
    ],
    "regular": [
        ("/System/Library/Fonts/Avenir Next.ttc", 5),
        ("/System/Library/Fonts/HelveticaNeue.ttc", 10),
        ("/System/Library/Fonts/Supplemental/Arial.ttf", 0),
        ("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf", 0),
        ("/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf", 0),
        ("/usr/share/fonts/dejavu/DejaVuSans.ttf", 0),
        ("C:/Windows/Fonts/arial.ttf", 0),
    ],
}


@cache
def font(size: int, path: str = "", weight: str = "bold") -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    """render.font if given, else the first system face found for the weight, else Pillow's built-in."""
    if path and Path(path).exists():
        return ImageFont.truetype(path, size)
    for cand, idx in FONT_CANDIDATES.get(weight, FONT_CANDIDATES["bold"]):
        if Path(cand).exists():
            try:
                return ImageFont.truetype(cand, size, index=idx)
            except OSError:
                continue
    return ImageFont.load_default(size=size)


def hex_rgba(h: str, a: int = 255) -> tuple[int, int, int, int]:
    h = h.lstrip("#")
    return int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16), a


def _text_w(draw: ImageDraw.ImageDraw, text: str, f: ImageFont.FreeTypeFont | ImageFont.ImageFont) -> float:
    return draw.textlength(text, font=f)


_GLUE_NEXT = {"million", "billion", "thousand", "trillion", "percent", "%", "am", "pm", "a.m.", "p.m."}


def _glue(words: list[str]) -> list[str]:
    """Figures that must not break across lines: "$4.2 million", "11 of 32", "40 percent" (joined with a
    no-break space; turned back into a space when the line is drawn)."""
    out, i = [], 0
    while i < len(words):
        w = words[i]
        if (
            re.search(r"\d", w)
            and i + 2 < len(words)
            and words[i + 1].lower() == "of"
            and re.search(r"\d", words[i + 2])
        ):
            w = f"{w}\u00a0of\u00a0{words[i + 2]}"
            i += 2
        if re.search(r"\d", w) and i + 1 < len(words) and words[i + 1].lower().strip(",.;:") in _GLUE_NEXT:
            w = f"{w}\u00a0{words[i + 1]}"
            i += 1
        out.append(w)
        i += 1
    return out


def wrap(text: str, f: ImageFont.FreeTypeFont | ImageFont.ImageFont, maxw: float, max_lines: int = 2) -> list[str]:
    """Balanced lines: the fewest lines (up to max_lines) that fit, split so the longest line is as short
    as possible. No lone word on the last line, and no figure split from its unit."""
    d = ImageDraw.Draw(Image.new("L", (1, 1)))
    if _text_w(d, text, f) <= maxw or len(text.split()) < 2:
        return [text]
    toks = _glue(text.split())
    if len(toks) < 2:
        return [text]
    memo: dict[tuple[int, int], float] = {}

    def width(a: int, b: int) -> float:
        if (a, b) not in memo:
            memo[(a, b)] = _text_w(d, " ".join(toks[a:b]).replace("\u00a0", " "), f)
        return memo[(a, b)]

    best = None
    for n in range(2, min(max(2, max_lines), len(toks)) + 1):
        best = None
        for cuts in itertools.combinations(range(1, len(toks)), n - 1):
            bounds = list(zip((0, *cuts), (*cuts, len(toks)), strict=True))
            ws = [width(a, b) for a, b in bounds]
            mean = sum(ws) / len(ws)
            # among splits that fit, the most even; if none fits, the one with the shortest longest line
            key = (0.0, sum((w - mean) ** 2 for w in ws)) if max(ws) <= maxw else (1.0, max(ws))
            if best is None or key < best[0]:
                best = (key, bounds)
        if best and best[0][0] == 0.0:
            break
    assert best is not None
    return [" ".join(toks[a:b]).replace("\u00a0", " ") for a, b in best[1]]


def sentence_case(text: str) -> str:
    """Sentence case for SHOUTED model output; keeps acronyms and numbers."""
    t = " ".join(str(text).split())
    letters = [c for c in t if c.isalpha()]
    if letters and sum(c.isupper() for c in letters) / len(letters) > 0.7:
        out = []
        for i, w in enumerate(t.split()):
            core = "".join(c for c in w if c.isalpha())
            keep = (len(core) <= 3 and core.isupper()) or any(ch.isdigit() for ch in w)
            out.append(w if keep else (w.capitalize() if i == 0 else w.lower()))
        t = " ".join(out)
    return t[:1].upper() + t[1:] if t else t


def _canvas(W: int, H: int) -> Image.Image:
    return Image.new("RGBA", (W, H), (0, 0, 0, 0))


def caption_top(W: int, H: int) -> float:
    """Top edge of a two-line caption band (see caption_png)."""
    u = min(W, H) / 1080
    size = int(74 * u)
    band_h = int(size * 1.18) * 2 + max(2, int(size * 0.1)) * 6
    return H * (0.735 if H > W else 0.84) - band_h / 2


def caption_png(
    text: str,
    W: int,
    H: int,
    out: Path,
    font_path: str = "",
    highlight: int | None = None,
    accent: str = "#FFD400",
) -> tuple[Path, int, int]:
    """One caption: heavy white type with a dark outline and soft shadow, sized for a phone held at arm's
    length. `highlight` colours the word being spoken. Returns (png, x, y): the image is only the caption
    band, so the renderer overlays a small picture instead of a full frame."""
    u = min(W, H) / 1080
    size = int(74 * u)
    f = font(size, font_path, "bold")
    lines = wrap(text, f, W * 0.84)
    line_h = int(size * 1.18)
    stroke = max(2, int(size * 0.1))
    pad = stroke * 3
    band_h = line_h * len(lines) + pad * 2
    cy = H * (0.735 if H > W else 0.84)
    y0 = int(cy - band_h / 2)
    layer = Image.new("RGBA", (W, band_h), (0, 0, 0, 0))
    d = ImageDraw.Draw(layer)
    hi = hex_rgba(accent)
    k = 0
    for li, line in enumerate(lines):
        words = line.split(" ")
        space = _text_w(d, " ", f)
        widths = [_text_w(d, w, f) for w in words]
        x = (W - (sum(widths) + space * (len(words) - 1))) / 2
        y = pad + li * line_h
        for w, ww in zip(words, widths, strict=True):
            col = hi if highlight is not None and k == highlight else (255, 255, 255, 255)
            d.text((x, y), w, font=f, fill=col, stroke_width=stroke, stroke_fill=(10, 10, 12, 255))
            x += ww + space
            k += 1
    shadow = layer.split()[-1].filter(ImageFilter.GaussianBlur(size * 0.12))
    im = Image.new("RGBA", (W, band_h), (0, 0, 0, 0))
    sh = Image.new("RGBA", (W, band_h), (0, 0, 0, 0))
    sh.putalpha(shadow.point(lambda p: min(255, int(p * 0.7))))
    im.alpha_composite(sh, (0, int(stroke * 0.8)))
    im.alpha_composite(layer)
    im.save(out)
    return out, 0, y0


def _card(
    im: Image.Image,
    lines: list[tuple[str, int, tuple[int, int, int, int], str]],
    x: float,
    y: float,
    accent: str,
    font_path: str,
    center: bool = False,
    bottom: float | None = None,
) -> None:
    """A near-opaque dark card with a solid accent bar on the left; lines are (text, size, colour, weight).
    Opaque, so the card reads the same over bright or busy footage."""
    W, H = im.size
    pad = int(min(W, H) * 0.034)
    bar = max(6, int(min(W, H) * 0.012))
    d = ImageDraw.Draw(im)
    widths = [_text_w(d, t, font(s, font_path, wt)) for t, s, _, wt in lines]
    hs = [s * 1.18 for _, s, _, _ in lines]
    cw, ch = max(widths) + pad * 2 + bar, sum(hs) + pad * 1.5
    if center:
        x = (W - cw) / 2
    if bottom is not None:
        y = bottom - ch
    layer = _canvas(W, H)
    ld = ImageDraw.Draw(layer)
    sh = _canvas(W, H)
    ImageDraw.Draw(sh).rounded_rectangle(
        (x, y + pad * 0.3, x + cw, y + ch + pad * 0.3), radius=int(pad * 0.45), fill=(0, 0, 0, 110)
    )
    im.alpha_composite(sh.filter(ImageFilter.GaussianBlur(pad * 0.5)))
    ld.rounded_rectangle((x, y, x + cw, y + ch), radius=int(pad * 0.45), fill=(17, 17, 19, 236))
    ld.rounded_rectangle((x, y, x + bar, y + ch), radius=int(bar * 0.5), fill=hex_rgba(accent))
    ty = y + pad * 0.72
    for (t, sz, col, wt), h in zip(lines, hs, strict=True):
        ld.text((x + bar + pad, ty), t, font=font(sz, font_path, wt), fill=col)
        ty += h
    im.alpha_composite(layer)


def fit_font(
    text: str, size: int, floor: int, maxw: float, font_path: str, weight: str = "bold"
) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    """The largest face from `size` down to `floor` that fits `text` on one line within `maxw`."""
    d = ImageDraw.Draw(Image.new("L", (1, 1)))
    s = size
    while s > floor and _text_w(d, text, font(s, font_path, weight)) > maxw:
        s = max(floor, int(s * 0.92))
    return font(s, font_path, weight)


def _fit_lines(text: str, size: int, floor: int, maxw: float, font_path: str, weight: str, max_lines: int):
    """Shrink, then wrap: (lines, size). Used for anything a model wrote, which can be any length."""
    s = size
    while True:
        f = font(s, font_path, weight)
        lines = wrap(text, f, maxw, max_lines)
        d = ImageDraw.Draw(Image.new("L", (1, 1)))
        if (len(lines) <= max_lines and all(_text_w(d, x, f) <= maxw for x in lines)) or s <= floor:
            return lines, s
        s = max(floor, int(s * 0.9))


def _title_card(im: Image.Image, text: str, kicker: str, accent: str, font_path: str) -> None:
    """The hook: a full-width headline panel, centred, heavier than any other graphic so the first second
    reads as a headline, not a lower third. The outlet sits above it in small caps."""
    W, H = im.size
    u = min(W, H) / 1080
    margin = W * 0.08
    maxw = W - 2 * margin - 2 * int(44 * u)
    lines, size = _fit_lines(sentence_case(text), int(92 * u), int(60 * u), maxw, font_path, "bold", 3)
    f = font(size, font_path, "bold")
    line_h = int(size * 1.12)
    pad_y = int(40 * u)
    kf = font(int(30 * u), font_path, "bold")
    k_h = int(30 * u * 1.9) if kicker else 0
    ph = pad_y * 2 + line_h * len(lines) + k_h
    y0 = int(H * (0.24 if H > W else 0.2))
    layer = _canvas(W, H)
    d = ImageDraw.Draw(layer)
    sh = _canvas(W, H)
    ImageDraw.Draw(sh).rectangle((margin, y0 + 10 * u, W - margin, y0 + ph + 10 * u), fill=(0, 0, 0, 120))
    im.alpha_composite(sh.filter(ImageFilter.GaussianBlur(18 * u)))
    d.rectangle((margin, y0, W - margin, y0 + ph), fill=(14, 14, 16, 240))
    d.rectangle((margin, y0 + ph - int(10 * u), W - margin, y0 + ph), fill=hex_rgba(accent))
    y = y0 + pad_y
    if kicker:
        k = kicker.upper()
        spaced = " ".join(k) if len(k) <= 22 else k
        kw = _text_w(d, spaced, kf)
        d.text(((W - kw) / 2, y - 6 * u), spaced, font=kf, fill=hex_rgba(accent))
        y += k_h
    for line in lines:
        lw = _text_w(d, line, f)
        d.text(((W - lw) / 2, y), line, font=f, fill=(255, 255, 255, 255))
        y += line_h
    im.alpha_composite(layer)


def _end_card(im: Image.Image, ov: dict, accent: str, font_path: str) -> None:
    """Closing slate, sending viewers back to the story: outlet wordmark, the story's headline, then a
    call to action in an accent pill. The held last frame shows through a heavy dark veil (the renderer
    blurs it), so the card belongs to the video instead of cutting to black."""
    W, H = im.size
    u = min(W, H) / 1080
    d = ImageDraw.Draw(im)
    d.rectangle((0, 0, W, H), fill=(10, 10, 12, 214))
    margin = W * (0.1 if H >= W else 0.16)
    maxw = W - 2 * margin
    outlet = str(ov.get("outlet") or "").upper()
    head = str(ov.get("headline") or "")
    site = str(ov.get("site") or "")
    of = fit_font(" ".join(outlet) if len(outlet) <= 22 else outlet, int(40 * u), int(26 * u), maxw, font_path)
    lines, hs = _fit_lines(head, int(76 * u), int(46 * u), maxw, font_path, "bold", 4)
    hf = font(hs, font_path, "bold")
    cta = "Read the full story"
    cf = font(int(48 * u), font_path, "bold")
    sf = fit_font(site, int(36 * u), int(24 * u), maxw, font_path, "regular") if site else None
    line_h = int(hs * 1.14)
    pill_h = int(48 * u * 2.1)
    gap = int(44 * u)
    block = (int(40 * u) + gap if outlet else 0) + line_h * len(lines) + gap + pill_h + (int(36 * u) + gap if sf else 0)
    y = max(H * 0.12, H * 0.46 - block / 2)
    if outlet:
        spaced = " ".join(outlet) if len(outlet) <= 22 else outlet
        ow = _text_w(d, spaced, of)
        d.text(((W - ow) / 2, y), spaced, font=of, fill=hex_rgba(accent))
        y += int(40 * u) + gap * 0.55
        d.rectangle((W / 2 - 60 * u, y, W / 2 + 60 * u, y + 6 * u), fill=hex_rgba(accent))
        y += gap * 0.9
    for line in lines:
        lw = _text_w(d, line, hf)
        d.text(((W - lw) / 2, y), line, font=hf, fill=(255, 255, 255, 255))
        y += line_h
    y += gap
    cw = _text_w(d, cta, cf) + 2 * int(48 * u)
    d.rounded_rectangle(((W - cw) / 2, y, (W + cw) / 2, y + pill_h), radius=pill_h // 2, fill=hex_rgba(accent))
    d.text(((W - cw) / 2 + int(48 * u), y + (pill_h - 48 * u * 1.2) / 2), cta, font=cf, fill=(255, 255, 255, 255))
    y += pill_h + gap * 0.7
    if sf:
        sw = _text_w(d, site, sf)
        d.text(((W - sw) / 2, y), site, font=sf, fill=(220, 220, 226, 255))
    credit = str(ov.get("credit") or "")
    if credit:  # source credit and terms: small, at the foot, above the platform's caption area
        cl, cs = _fit_lines(credit, int(30 * u), int(22 * u), maxw, font_path, "regular", 3)
        crf = font(cs, font_path, "regular")
        ch = int(cs * 1.3)
        cy = H * (0.80 if H > W else 0.86) - ch * len(cl)
        cy = max(cy, y + int(36 * u) + gap * 0.5)
        for line in cl:
            lw = _text_w(d, line, crf)
            d.text(((W - lw) / 2, cy), line, font=crf, fill=(200, 200, 206, 235))
            cy += ch


def _badge(im: Image.Image, text: str, font_path: str) -> None:
    """A fixed source tag, top left, opposite the outlet mark: "Courtesy WXYZ", "File video". Same size and
    place on every frame, end card included. Cap height is about 2.2% of the short edge, so it stays
    readable on a phone."""
    W, H = im.size
    u = min(W, H) / 1080
    fs = int(34 * u)
    f = font(fs, font_path, "bold")
    d = ImageDraw.Draw(im)
    label = text.upper()
    tw = _text_w(d, label, f)
    x0 = W * 0.06
    y = _top_y(W, H, u)
    pad = 18 * u
    d.rounded_rectangle(
        (x0, y - pad * 0.7, x0 + tw + pad * 2, y + fs * 1.18 + pad * 0.8), radius=int(10 * u), fill=(10, 10, 12, 180)
    )
    d.text((x0 + pad, y + 2 * u), label, font=f, fill=(255, 255, 255, 225))


def _top_y(W: int, H: int, u: float) -> float:
    """Top edge for the outlet mark and badge: below the Reels/TikTok header on vertical video."""
    return H * (0.085 if H > W else 0.06) + 10 * u


def _bug(im: Image.Image, name: str, accent: str, font_path: str) -> None:
    """A small outlet wordmark, top right inside the platform safe area."""
    W, H = im.size
    u = min(W, H) / 1080
    fs = int(38 * u)
    f = font(fs, font_path, "bold")
    d = ImageDraw.Draw(im)
    text = name.upper()
    tw = _text_w(d, text, f)
    x1 = W - W * 0.06
    y = _top_y(W, H, u)
    pad = 18 * u
    top, bot = y - pad * 0.7, y + fs * 1.18 + pad * 0.8
    left = x1 - tw - pad * 2 - 10 * u
    d.rounded_rectangle((left, top, x1, bot), radius=int(10 * u), fill=(10, 10, 12, 160))
    d.rectangle((left, top, left + 7 * u, bot), fill=hex_rgba(accent))
    d.text((x1 - tw - pad, y), text, font=f, fill=(255, 255, 255, 240))


def overlay_png(ov: dict, W: int, H: int, out: Path, accent: str, font_path: str = "", band: str = "upper") -> Path:
    """Render one planned graphic. Graphics sit in the upper band, away from captions; the name tag sits
    just above the caption band, where news IDs usually go. band="lower" puts stat and text cards there too:
    for a tight head-and-shoulders shot (a news conference), where the upper band covers the speaker's face."""
    u = min(W, H) / 1080
    im = _canvas(W, H)
    white, grey = (255, 255, 255, 255), (206, 206, 212, 255)
    top = H * (0.135 if H > W else 0.15)  # below the platform header and the outlet mark
    t = ov["type"]
    maxw = W * 0.74
    if t == "hook_text":
        _title_card(im, ov.get("text", ""), str(ov.get("kicker") or ""), accent, font_path)
    elif t == "end_card":
        _end_card(im, ov, accent, font_path)
    elif t == "bug":
        _bug(im, str(ov.get("text") or ""), accent, font_path)
    elif t == "badge":
        _badge(im, str(ov.get("text") or ""), font_path)
    elif t == "stat":
        vw = W * 0.8
        value, label = str(ov.get("value", "")), str(ov.get("label", ""))
        vf = fit_font(value, int(124 * u), int(72 * u), vw, font_path, "bold")
        vsize = getattr(vf, "size", int(124 * u))
        vlines = wrap(value, vf, vw, 2) if vsize <= int(72 * u) else [value]
        llines, lsize = _fit_lines(label, int(46 * u), int(34 * u), vw, font_path, "regular", 2)
        rows = [(x, vsize, white, "bold") for x in vlines] + [(x, lsize, grey, "regular") for x in llines if x]
        if band == "lower":
            _card(im, rows, W * 0.07, 0, accent, font_path, bottom=caption_top(W, H) - 30 * u)
        else:
            _card(im, rows, W * 0.07, top, accent, font_path)
    elif t == "lower_third":
        name, title = ov.get("name") or ov.get("speaker") or "", ov.get("title") or ""
        nf = fit_font(name, int(58 * u), int(40 * u), W * 0.78, font_path, "bold")
        rows = [(name, getattr(nf, "size", int(58 * u)), white, "bold")]
        if title:
            tf = fit_font(title, int(40 * u), int(30 * u), W * 0.78, font_path, "regular")
            rows.append((title, getattr(tf, "size", int(40 * u)), grey, "regular"))
        # just above the tallest (two-line) caption, with a clear gap, in every aspect
        _card(im, rows, W * 0.06, 0, accent, font_path, bottom=caption_top(W, H) - 30 * u)
    else:  # subject, label, context
        size = int({"subject": 58, "label": 54, "context": 48}.get(t, 50) * u)
        lines, size = _fit_lines(sentence_case(ov.get("text", "")), size, int(size * 0.7), maxw, font_path, "bold", 3)
        rows = [(x, size, white, "bold") for x in lines]
        if band == "lower":
            _card(im, rows, W * 0.06, 0, accent, font_path, bottom=caption_top(W, H) - 30 * u)
        else:
            _card(im, rows, W * 0.06, top, accent, font_path)
    im.save(out)
    return out


def tag_png(text: str, W: int, H: int, out: Path, color: str = "#D7263D", part: str = "all") -> Path:
    """A held or scratch render must be impossible to mistake for a final, even as a cropped screenshot:
    a full-width band at the top and bottom of the frame, plus a diagonal watermark across the middle.
    part="mark" draws only the watermark (the renderer lays it under the cards and captions so it never
    crosses a headline), part="bands" only the bands (on top of everything)."""
    u = min(W, H) / 1080
    im = _canvas(W, H)
    label = text.upper()
    if part == "bands":
        _tag_bands(im, label, color, u)
        im.save(out)
        return out
    wm = Image.new("RGBA", (int(max(W, H) * 1.2), int(170 * u)), (0, 0, 0, 0))
    wd = ImageDraw.Draw(wm)
    # the same share of the frame in every aspect: a square frame has less room along its diagonal
    wf = fit_font(label, int(104 * u), int(48 * u), (0.95 if H > W else 0.8) * min(W, H) * 1.25, "")
    ww = _text_w(wd, label, wf)
    wd.text(
        ((wm.width - ww) / 2, 18 * u),
        label,
        font=wf,
        fill=(255, 255, 255, 64),
        stroke_width=max(1, int(3 * u)),
        stroke_fill=(0, 0, 0, 40),
    )
    wm = wm.rotate(58 if H > W else 24, expand=True, resample=Image.BICUBIC)
    # crop the rotated text to the frame, then composite (paste with itself as the mask squares the alpha)
    ox, oy = (W - wm.width) // 2, (H - wm.height) // 2
    box = (max(0, -ox), max(0, -oy), max(0, -ox) + min(W, wm.width), max(0, -oy) + min(H, wm.height))
    im.alpha_composite(wm.crop(box), dest=(max(0, ox), max(0, oy)))
    if part == "all":
        _tag_bands(im, label, color, u)
    im.save(out)
    return out


def _tag_bands(im: Image.Image, label: str, color: str, u: float) -> None:
    W, H = im.size
    d = ImageDraw.Draw(im)
    f = font(int(34 * u), "", "bold")
    band = int(64 * u)
    for y in (0, H - band):
        d.rectangle((0, y, W, y + band), fill=hex_rgba(color, 235))
        tw = _text_w(d, label, f)
        d.text(((W - tw) / 2, y + (band - 34 * u) / 2 - 2 * u), label, font=f, fill=(255, 255, 255, 255))
