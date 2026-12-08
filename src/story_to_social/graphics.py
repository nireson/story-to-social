"""On-screen graphics and burned-in captions as transparent full-frame PNGs (Pillow).

One house style: a translucent dark card, sentence case, a thin accent bar; captions in sentence case
with a soft shadow, two balanced lines at most. Rendering text with Pillow instead of ffmpeg's
drawtext/subtitles filters means any ffmpeg build works.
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


@cache
def font(size: int, path: str = "") -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    if path and Path(path).exists():
        return ImageFont.truetype(path, size)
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


def _shadowed_text(
    im: Image.Image,
    lines: list[str],
    f: ImageFont.FreeTypeFont | ImageFont.ImageFont,
    cx: float,
    top: float,
    line_h: float,
    fill: tuple[int, int, int, int],
) -> None:
    layer = _canvas(*im.size)
    d = ImageDraw.Draw(layer)
    for k, line in enumerate(lines):
        d.text(
            (cx, top + k * line_h),
            line,
            font=f,
            fill=fill,
            anchor="ma",
            stroke_width=max(1, int(line_h * 0.03)),
            stroke_fill=fill,
        )
    shadow = layer.split()[-1].filter(ImageFilter.GaussianBlur(line_h * 0.09))
    sh = Image.new("RGBA", im.size, (0, 0, 0, 0))
    sh.putalpha(shadow.point(lambda p: min(255, int(p * 1.4))))
    im.alpha_composite(sh)
    im.alpha_composite(layer)


def caption_png(text: str, W: int, H: int, out: Path, font_path: str = "") -> Path:
    u = min(W, H) / 1080
    size = int(58 * u)
    f = font(size, font_path)
    lines = wrap(text, f, W * 0.82)
    im = _canvas(W, H)
    line_h = size * 1.22
    cy = H * (0.735 if H > W else 0.84)
    _shadowed_text(im, lines, f, W / 2, cy - line_h * len(lines) / 2, line_h, (255, 255, 255, 255))
    im.save(out)
    return out


def _card(
    im: Image.Image,
    lines: list[tuple[str, int, tuple[int, int, int, int]]],
    x: float,
    y: float,
    accent: str,
    font_path: str,
    center: bool = False,
) -> None:
    """A translucent dark card with a thin accent bar on the left; lines are (text, size, colour)."""
    W, H = im.size
    pad = int(min(W, H) * 0.028)
    d = ImageDraw.Draw(im)
    widths = [_text_w(d, t, font(s, font_path)) for t, s, _ in lines]
    hs = [s * 1.2 for _, s, _ in lines]
    cw, ch = max(widths) + pad * 2 + pad // 2, sum(hs) + pad * 1.6
    if center:
        x = (W - cw) / 2
    layer = _canvas(W, H)
    ld = ImageDraw.Draw(layer)
    ld.rounded_rectangle((x, y, x + cw, y + ch), radius=int(pad * 0.5), fill=(12, 12, 14, 190))
    ld.rectangle((x, y + pad * 0.5, x + max(4, pad // 4), y + ch - pad * 0.5), fill=hex_rgba(accent))
    ty = y + pad * 0.8
    for (t, s, col), h in zip(lines, hs, strict=True):
        ld.text((x + pad + pad // 2, ty), t, font=font(s, font_path), fill=col)
        ty += h
    im.alpha_composite(layer)


def overlay_png(ov: dict, W: int, H: int, out: Path, accent: str, font_path: str = "") -> Path:
    """Render one planned graphic. Graphics sit in the upper band, away from captions and faces."""
    u = min(W, H) / 1080
    im = _canvas(W, H)
    white, grey = (255, 255, 255, 255), (215, 215, 220, 255)
    top = H * (0.12 if H > W else 0.08)
    t = ov["type"]
    maxw = W * 0.78
    if t == "hook_text":
        size = int(76 * u)
        lines = wrap(sentence_case(ov.get("text", "")), font(size, font_path), maxw)
        _card(im, [(x, size, white) for x in lines], 0, top, accent, font_path, center=True)
    elif t == "stat":
        _card(
            im,
            [(str(ov.get("value", "")), int(96 * u), white), (str(ov.get("label", "")), int(40 * u), grey)],
            W * 0.08,
            top,
            accent,
            font_path,
        )
    elif t == "lower_third":
        name, title = ov.get("name") or ov.get("speaker") or "", ov.get("title") or ""
        rows = [(name, int(52 * u), white)] + ([(title, int(36 * u), grey)] if title else [])
        _card(im, rows, W * 0.06, H * (0.56 if H > W else 0.6), accent, font_path)
    else:  # subject, label, context
        size = int({"subject": 52, "label": 50, "context": 44}.get(t, 48) * u)
        lines = wrap(sentence_case(ov.get("text", "")), font(size, font_path), maxw)
        _card(im, [(x, size, white) for x in lines], W * 0.06, top, accent, font_path)
    im.save(out)
    return out


def tag_png(text: str, W: int, H: int, out: Path, color: str = "#D7263D") -> Path:
    """Small corner tag: 'Editorial review' on held cuts, 'Scratch VO' on cuts awaiting a recording."""
    u = min(W, H) / 1080
    im = _canvas(W, H)
    d = ImageDraw.Draw(im)
    f = font(int(30 * u))
    pad = int(14 * u)
    tw = _text_w(d, text, f)
    x1, y0 = W - int(40 * u), int(40 * u)
    d.rounded_rectangle(
        (x1 - tw - pad * 2, y0, x1, y0 + 30 * u + pad * 2), radius=int(8 * u), fill=hex_rgba(color, 230)
    )
    d.text((x1 - tw - pad, y0 + pad), text, font=f, fill=(255, 255, 255, 255))
    im.save(out)
    return out
