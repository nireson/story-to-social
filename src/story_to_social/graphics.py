"""On-screen graphics and burned-in captions as transparent PNGs (Pillow).

One house style: near-opaque dark cards with a solid accent bar, sentence case; heavy outlined captions
with the spoken word picked out in the accent colour, two balanced lines at most. Rendering text with
Pillow instead of ffmpeg's drawtext/subtitles filters means any ffmpeg build works.
"""

from __future__ import annotations

from functools import cache
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter, ImageFont

ASPECT_RATIOS = {"9x16": (9, 16), "4x5": (4, 5), "1x1": (1, 1), "16x9": (16, 9)}


def frame_size(aspect: str, width: int) -> tuple[int, int]:
    if aspect not in ASPECT_RATIOS:
        raise ValueError(f"unknown aspect {aspect!r} (use one of {sorted(ASPECT_RATIOS)})")
    a, b = ASPECT_RATIOS[aspect]
    w = int(width) // 2 * 2
    return w, int(round(w * b / a / 2) * 2)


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


def wrap(text: str, f: ImageFont.FreeTypeFont | ImageFont.ImageFont, maxw: float, max_lines: int = 2) -> list[str]:
    """Balanced lines: the split that makes the longest line shortest (no long line over a one-word line)."""
    d = ImageDraw.Draw(Image.new("L", (1, 1)))
    words = text.split()
    if _text_w(d, text, f) <= maxw or len(words) < 2:
        return [text]
    if max_lines == 2:
        best = min(
            range(1, len(words)),
            key=lambda k: max(_text_w(d, " ".join(words[:k]), f), _text_w(d, " ".join(words[k:]), f)),
        )
        return [" ".join(words[:best]), " ".join(words[best:])]
    lines, cur = [], ""
    for w in words:
        t = f"{cur} {w}".strip()
        if cur and _text_w(d, t, f) > maxw:
            lines.append(cur)
            cur = w
        else:
            cur = t
    return [*lines, cur]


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


def overlay_png(ov: dict, W: int, H: int, out: Path, accent: str, font_path: str = "") -> Path:
    """Render one planned graphic. Graphics sit in the upper band, away from captions and faces; the
    name tag sits just above the caption band, where news IDs usually go."""
    u = min(W, H) / 1080
    im = _canvas(W, H)
    white, grey = (255, 255, 255, 255), (206, 206, 212, 255)
    top = H * (0.11 if H > W else 0.08)
    t = ov["type"]
    maxw = W * 0.74
    if t == "hook_text":
        size = int(84 * u)
        lines = wrap(sentence_case(ov.get("text", "")), font(size, font_path, "bold"), maxw)
        _card(im, [(x, size, white, "bold") for x in lines], 0, top, accent, font_path, center=True)
    elif t == "stat":
        _card(
            im,
            [
                (str(ov.get("value", "")), int(124 * u), white, "bold"),
                (str(ov.get("label", "")), int(46 * u), grey, "regular"),
            ],
            W * 0.07,
            top,
            accent,
            font_path,
        )
    elif t == "lower_third":
        name, title = ov.get("name") or ov.get("speaker") or "", ov.get("title") or ""
        rows = [(name, int(58 * u), white, "bold")] + ([(title, int(40 * u), grey, "regular")] if title else [])
        _card(im, rows, W * 0.06, H * (0.53 if H > W else 0.6), accent, font_path)
    else:  # subject, label, context
        size = int({"subject": 58, "label": 54, "context": 48}.get(t, 50) * u)
        lines = wrap(sentence_case(ov.get("text", "")), font(size, font_path, "bold"), maxw)
        _card(im, [(x, size, white, "bold") for x in lines], W * 0.06, top, accent, font_path)
    im.save(out)
    return out


def tag_png(text: str, W: int, H: int, out: Path, color: str = "#D7263D") -> Path:
    """A held or scratch render must be impossible to mistake for a final, even as a cropped screenshot:
    a full-width band at the top and bottom of the frame, plus a faint diagonal watermark."""
    u = min(W, H) / 1080
    im = _canvas(W, H)
    d = ImageDraw.Draw(im)
    f = font(int(34 * u), "", "bold")
    band = int(64 * u)
    label = text.upper()
    for y in (0, H - band):
        d.rectangle((0, y, W, y + band), fill=hex_rgba(color, 235))
        tw = _text_w(d, label, f)
        d.text(((W - tw) / 2, y + (band - 34 * u) / 2 - 2 * u), label, font=f, fill=(255, 255, 255, 255))
    wm = Image.new("RGBA", (int(W * 1.6), int(150 * u)), (0, 0, 0, 0))
    wd = ImageDraw.Draw(wm)
    wf = font(int(96 * u), "", "bold")
    ww = _text_w(wd, label, wf)
    wd.text(((wm.width - ww) / 2, 10 * u), label, font=wf, fill=(255, 255, 255, 46))
    wm = wm.rotate(58 if H > W else 30, expand=True, resample=Image.BICUBIC)
    full = _canvas(W, H)
    full.paste(wm, ((W - wm.width) // 2, (H - wm.height) // 2), wm)
    im = Image.alpha_composite(full, im)
    im.save(out)
    return out
