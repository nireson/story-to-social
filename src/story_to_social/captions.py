"""Captions from the EDL's output-timeline words: phrase-aware chunks, SRT sidecar.

Chunks break where the phrase breaks: sentences, pauses and beats always; inside a sentence at commas
and before conjunctions, never between a number and its unit, and not after a word the phrase
continues from ("in", "the"). Burn-in is done by the renderer from PNGs (see graphics.py), so any
ffmpeg build works, with or without libass.
"""

from __future__ import annotations

import re
from pathlib import Path

from .textnorm import NUMWORDS, _words_to_number

# words a caption should not end on, because the phrase continues ("in | between", "the | budget")
GLUE = {
    "a",
    "an",
    "the",
    "of",
    "in",
    "on",
    "at",
    "to",
    "for",
    "with",
    "from",
    "by",
    "into",
    "onto",
    "as",
    "and",
    "or",
    "but",
    "so",
    "if",
    "than",
    "is",
    "are",
    "was",
    "were",
    "be",
    "been",
    "being",
    "have",
    "has",
    "had",
    "can",
    "could",
    "will",
    "would",
    "should",
    "may",
    "might",
    "must",
    "do",
    "does",
    "did",
    "my",
    "your",
    "his",
    "her",
    "our",
    "their",
    "its",
    "this",
    "these",
    "those",
    "i",
    "you",
    "we",
    "they",
    "he",
    "she",
    "it's",
    "that's",
    "there's",
    "here's",
    "what's",
    "i'm",
    "you're",
    "we're",
    "they're",
    "not",
    "no",
    "some",
    "any",
    "every",
    "each",
    "both",
    "how",
    "what",
    "which",
    "who",
    "where",
    "when",
    "why",
    "gonna",
    "wanna",
    "s",
    "kind",
    "sort",
    "lot",
    "it",
}
# weaker: usually lead into the next word ("really | fast")
SOFT_GLUE = {
    "very",
    "really",
    "quite",
    "pretty",
    "too",
    "more",
    "most",
    "less",
    "about",
    "like",
    "just",
    "much",
    "fully",
    "all",
    "one",
    "two",
    "three",
    "four",
    "five",
    "six",
    "seven",
    "eight",
    "nine",
    "ten",
    "that",
    "nearly",
    "almost",
    "such",
    "got",
    "get",
    "gets",
    "getting",
    "going",
    "super",
    "even",
}
UNITS = re.compile(
    r"^(inch|inches|seconds?|secs?|mph|km|kph|hp|horsepower|kw|kwh|miles?|percent|%|"
    r"liters?|minutes?|hours?|days?|weeks?|months?|years?|dollars?|grand|thousand|million|billion|"
    r"feet|foot|ft|meters?|mm|cm|kg|pounds?|tons?|people|riders|drivers|buses|homes)[.,!?]?$",
    re.I,
)
_BREAK_BEFORE = {
    "and",
    "but",
    "so",
    "because",
    "which",
    "that",
    "when",
    "while",
    "if",
    "or",
    "then",
    "who",
    "where",
    "although",
    "though",
    "unless",
}


def _bare(t: str) -> str:
    return re.sub(r"[^\w'%/.-]", "", t.lower()).strip(".")


def _end_score(seg: list[dict], j: int) -> float:
    """How good it is to end a caption after seg[j-1] (the next starts with seg[j])."""
    last, nxt = seg[j - 1]["text"], seg[j]["text"]
    sc = 0.0
    if re.search(r"[.!?]$", last):
        sc += 4
    elif re.search(r"[,;:]$", last):
        sc += 3
    elif _bare(last) in GLUE:
        sc -= 2.5
    elif _bare(last) in SOFT_GLUE:
        sc -= 1.2
    if _bare(nxt) in _BREAK_BEFORE:
        sc += 1.2
    elif _bare(nxt) in ("of", "'s", "enough", "too", "though", "them", "him", "us", "me", "it", "an", "a"):
        sc -= 1.5  # "hire | them by February", "an | hour": the object belongs with its verb
    if (re.search(r"\d", last) or _bare(last) in NUMWORDS) and UNITS.match(_bare(nxt) or nxt):
        sc -= 4  # "14 | minutes"
    if seg[j]["t0"] - seg[j - 1]["t1"] >= 0.2:
        sc += 1.0
    return sc


def _split_phrase(seg: list[dict], max_words: int, max_chars: int) -> list[list[dict]]:
    """Best split of one run of speech into captions (dynamic programming over break points)."""
    n = len(seg)
    if n == 0:
        return []
    inf = float("inf")
    best, prev = [0.0] + [inf] * n, [0] * (n + 1)
    for j in range(1, n + 1):
        for i in range(j - 1, -1, -1):
            piece = seg[i:j]
            k = j - i
            if k > 1 and (k > max_words or len(" ".join(x["text"] for x in piece)) > max_chars):
                break
            c = 1.0 + 0.15 * max(0, 4 - k)
            if k == 1 and n > 1:
                c += 3.0  # a one-word caption flashes by
            elif k == 2 and n > 3:
                c += 0.8  # so does a two-word scrap ("an hour,") when a longer chunk could hold it
            if piece[-1]["t1"] - piece[0]["t0"] < 0.5 and n > k:
                c += 1.0
            if j < n:
                c -= _end_score(seg, j)
            if best[i] + c < best[j]:
                best[j], prev[j] = best[i] + c, i
    out, j = [], n
    while j > 0:
        out.append(seg[prev[j] : j])
        j = prev[j]
    return out[::-1]


_DECADES = {"twenties": 20, "thirties": 30, "forties": 40, "fifties": 50, "sixties": 60, "seventies": 70}
_DECADES |= {"eighties": 80, "nineties": 90}
_NUMERAL_WORDS = (NUMWORDS - {"half", "quarter", "minus"}) | {"and"}


def _fmt_num(v: float) -> str:
    return f"{int(v):,}" if v == int(v) else f"{v:g}"


_DIGITS = {"zero": 0, "oh": 0, "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8}
_DIGITS |= {"nine": 9}
_SCALE = {"thousand": 1e3, "million": 1e6, "billion": 1e9}


def _fmt_big(v: float) -> str:
    """ "1.1 million", "4.2 billion", "12,500": large round figures read the way a card shows them."""
    for word, sc in (("billion", 1e9), ("million", 1e6)):
        if v >= sc and round(v / sc, 2) * sc == round(v):
            return f"{v / sc:g} {word}"
    return _fmt_num(v)


def numerals(words: list[dict], card_values: set[float] | None = None) -> list[dict]:
    """Spoken numbers as the title card and stat card show them: "eleven of the thirty-two" -> "11 of the
    32", "twenty-four dollars" -> "$24", "forty percent" -> "40%". One to nine stay words (news style),
    unless they are money or a percentage. Years and decades ("the nineteen nineties") are left alone.
    Each run of number words becomes one caption word timed from its first to its last word."""
    out: list[dict] = []
    i, n = 0, len(words)
    while i < n:
        toks = [t for t in re.split(r"-", _bare(words[i]["text"])) if t]
        if not toks or not all(t in _NUMERAL_WORDS - {"and"} for t in toks):
            out.append(words[i])
            i += 1
            continue
        j, parts = i, []
        while j < n:
            tk = [t for t in re.split(r"-", _bare(words[j]["text"])) if t]
            if (
                not tk
                or not all(t in _NUMERAL_WORDS for t in tk)
                or (j > i and words[j].get("beat") != words[i].get("beat"))
            ):
                break
            parts += tk
            j += 1
            if re.search(r"[,.;:!?]$", words[j - 1]["text"]):
                break
        while parts and parts[-1] == "and":  # "eleven and" -> the "and" belongs to the sentence
            parts.pop()
            j -= 1
        v = _words_to_number(parts)
        # "one point one million": the decimal part and its scale belong to the same figure
        if (
            v is not None
            and j + 1 < n
            and _bare(words[j]["text"]) == "point"
            and _bare(words[j + 1]["text"]) in _DIGITS
            and not re.search(r"[,.;:!?]$", words[j - 1]["text"])
        ):
            k, frac = j + 1, ""
            while k < n and _bare(words[k]["text"]) in _DIGITS:
                frac += str(_DIGITS[_bare(words[k]["text"])])
                k += 1
                if re.search(r"[,.;:!?]$", words[k - 1]["text"]):
                    break
            dec = float(f"{int(v)}.{frac}")
            if k < n and _bare(words[k]["text"]) in _SCALE and not re.search(r"[,.;:!?]$", words[k - 1]["text"]):
                dec *= _SCALE[_bare(words[k]["text"])]
                k += 1
            v, j = dec, k
        nxt = _bare(words[j]["text"]) if j < n else ""
        if v is None or parts[0] in ("hundred", "thousand", "million", "billion", "grand"):  # "a half million"
            out.extend(words[i:j])
            i = j
            continue
        year = 1000 <= v <= 2099 and len(parts) >= 2 and "thousand" not in parts and "hundred" not in parts
        money = nxt in ("dollars", "dollar", "bucks")
        pct = nxt == "percent"
        if nxt in _DECADES and 10 <= v <= 20:  # "the nineteen nineties" -> "the 1990s"
            text, last = f"{int(v) * 100 + _DECADES[nxt]}s", j + 1
        elif year:  # "twenty twenty-five" -> "2025"
            text, last = str(int(v)), j
        elif v < 10 and v == int(v) and not (money or pct) and not (card_values and v in card_values):
            out.extend(words[i:j])  # news style spells out one to nine, unless a card shows the figure
            i = j
            continue
        else:
            text = ("$" if money else "") + (_fmt_num(v) if pct else _fmt_big(v)) + ("%" if pct else "")
            last = j + (1 if money or pct else 0)
        tail = re.search(r"[,.;:!?\"')\]]*$", words[last - 1]["text"]).group(0)
        out.append({**words[i], "text": text + tail, "t1": words[last - 1]["t1"]})
        i = last
    # a ratio reads as one figure: "one in 20" -> "1 in 20", "two of the 32" -> "2 of the 32"
    for k in range(len(out) - 2):
        small = _bare(out[k]["text"])
        if small not in _DIGITS or small == "oh" or re.search(r"[,.;:!?]$", out[k]["text"]):
            continue
        rest = [_bare(w["text"]) for w in out[k + 1 : k + 4]]
        for gap in (["in"], ["of"], ["out", "of"], ["of", "the"], ["out", "of", "the"]):
            m = len(gap)
            if rest[:m] == gap and k + 1 + m < len(out) and re.match(r"^\d", out[k + 1 + m]["text"]):
                out[k] = {**out[k], "text": str(_DIGITS[small]) + out[k]["text"][len(small) :]}
                break
    return out


def numerals_text(text: str) -> str:
    """numerals() for a line of written text (a title, a post caption)."""
    ws = [{"text": w, "t0": 0.0, "t1": 0.0} for w in (text or "").split()]
    return " ".join(w["text"] for w in numerals(ws))


def chunk(words: list[dict], max_words: int = 7, max_chars: int = 32, gap: float = 0.35) -> list[list[dict]]:
    runs: list[list[dict]] = []
    cur: list[dict] = []
    prev_beat: object = object()
    for w in words:
        if w.get("beat") != prev_beat:  # a bite that starts mid-sentence still reads as a sentence
            prev_beat = w.get("beat")
            t = w.get("text", "")
            if t[:1].islower() and t.isascii():
                w = dict(w, text=t[:1].upper() + t[1:])
        if cur:
            hard = (
                w["t0"] - cur[-1]["t1"] >= gap
                or w.get("beat") != cur[-1].get("beat")
                or re.search(r"[.!?]$", cur[-1]["text"])
            )
            if hard:
                runs.append(cur)
                cur = []
        cur.append(w)
    if cur:
        runs.append(cur)
    out: list[list[dict]] = []
    for r in runs:
        out += _split_phrase(r, max_words, max_chars)
    return out


def apply_fixes(text: str, fixes: dict) -> str:
    for a, b in (fixes or {}).items():
        text = re.sub(rf"(?<![\w-]){re.escape(a)}(?![\w-])", b, text, flags=re.I)
    return text


def cues(words: list[dict], cfg: dict, total: float, card_values: set[float] | None = None) -> list[dict]:
    """[{"t0", "t1", "text"}] in output time. Each cue holds until the next starts (up to 0.6 s later).
    card_values: figures shown on this cut's cards, so the caption under "8 weeks" says 8, not eight."""
    c = cfg["captions"]
    out = []
    if c.get("numerals", True):
        words = numerals(words, card_values)
    chunks = chunk(words, int(c.get("max_words", 7)), int(c.get("max_chars", 32)))
    for k, ch in enumerate(chunks):
        text = apply_fixes(" ".join(w["text"] for w in ch), c.get("fixes") or {})
        text = re.sub(r"\s+([,.;:!?])", r"\1", text).strip()
        t0 = ch[0]["t0"]
        nxt = chunks[k + 1][0]["t0"] if k + 1 < len(chunks) else total
        t1 = min(nxt, max(ch[-1]["t1"] + 0.6, t0 + 0.8), total)
        cue = {"t0": round(t0, 3), "t1": round(t1, 3), "text": text}
        if len(text.split()) == len(ch):  # word timings line up with the text: allow per-word highlight
            cue["words"] = [round(w["t0"], 3) for w in ch]
        out.append(cue)
    return out


def _srt_ts(t: float) -> str:
    ms = round(max(0.0, t) * 1000)
    return f"{ms // 3600000:02d}:{(ms // 60000) % 60:02d}:{(ms // 1000) % 60:02d},{ms % 1000:03d}"


def write_srt(cue_list: list[dict], path: Path) -> Path:
    blocks = [f"{i}\n{_srt_ts(c['t0'])} --> {_srt_ts(c['t1'])}\n{c['text']}\n" for i, c in enumerate(cue_list, 1)]
    path.write_text("\n".join(blocks), encoding="utf-8")
    return path
