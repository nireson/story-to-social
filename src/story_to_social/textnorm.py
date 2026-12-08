"""Text normalization shared by alignment, novelty scoring and editorial checks:
tokenizing, a light stemmer, stopwords, sentence splitting, and number parsing that
understands both "$42,995" and "forty-two thousand nine hundred ninety-five"."""

from __future__ import annotations

import re
import unicodedata

STOPWORDS = set(
    """
a about above after again against all am an and any are aren't as at be because been before being below
between both but by can can't cannot could couldn't did didn't do does doesn't doing don't down during each
few for from further had hadn't has hasn't have haven't having he he'd he'll he's her here here's hers herself
him himself his how how's i i'd i'll i'm i've if in into is isn't it it's its itself let's me more most mustn't
my myself no nor not of off on once only or other ought our ours ourselves out over own same shan't she she'd
she'll she's should shouldn't so some such than that that's the their theirs them themselves then there there's
these they they'd they'll they're they've this those through to too under until up very was wasn't we we'd
we'll we're we've were weren't what what's when when's where where's which while who who's whom why why's with
won't would wouldn't you you'd you'll you're you've your yours yourself yourselves
yeah yes okay ok oh um uh er erm ah hmm mm like just really know gonna wanna gotta kinda sorta thing things
lot lots get got go going went say said says think thought mean means well also even still something
""".split()
)

FILLERS = {"um", "uh", "er", "erm", "ah", "hmm", "mm", "mhm", "uhh", "umm", "eh"}
NEGATIONS = {
    "not",
    "no",
    "never",
    "n't",
    "nor",
    "none",
    "nothing",
    "nobody",
    "neither",
    "without",
    "cannot",
    "can't",
    "won't",
    "don't",
    "doesn't",
    "didn't",
    "isn't",
    "aren't",
    "wasn't",
    "weren't",
    "shouldn't",
    "wouldn't",
    "couldn't",
    "haven't",
    "hasn't",
    "hadn't",
}
QUALIFIERS = {
    "but",
    "except",
    "unless",
    "although",
    "though",
    "however",
    "only",
    "if",
    "until",
    "maybe",
    "probably",
    "might",
    "almost",
    "nearly",
    "allegedly",
    "reportedly",
    "yet",
}
HOOK_WORDS = {
    "but",
    "actually",
    "surprising",
    "surprised",
    "never",
    "first",
    "only",
    "most",
    "best",
    "worst",
    "secret",
    "truth",
    "problem",
    "mistake",
    "wrong",
    "nobody",
    "everyone",
    "nothing",
    "biggest",
    "fastest",
    "cheapest",
    "honestly",
    "shocked",
    "crazy",
    "insane",
    "why",
    "how",
    "won't",
    "can't",
    "didn't",
    "real",
    "really",
    "finally",
    "killed",
    "dead",
    "risk",
    "warning",
    "hidden",
    "missing",
    "free",
    "price",
    "cost",
    "money",
    "dollars",
    "percent",
    "faster",
    "slower",
    "cheaper",
    "better",
    "worse",
    "instead",
    "except",
    "catch",
}
ABBREV = {
    "mr",
    "mrs",
    "ms",
    "dr",
    "prof",
    "sr",
    "jr",
    "st",
    "vs",
    "etc",
    "inc",
    "co",
    "corp",
    "ltd",
    "approx",
    "est",
    "dept",
    "gen",
    "gov",
    "sen",
    "rep",
    "u.s",
    "e.g",
    "i.e",
    "jan",
    "feb",
    "mar",
    "apr",
    "jun",
    "jul",
    "aug",
    "sep",
    "sept",
    "oct",
    "nov",
    "dec",
    "mt",
    "ft",
    "lbs",
    "hp",
    "mph",
}

_WORD_RX = re.compile(r"[A-Za-z0-9$%][A-Za-z0-9$%'.,\-]*[A-Za-z0-9%]|[A-Za-z0-9$%]")


def fold(s: str) -> str:
    """Unicode fold: curly quotes -> straight, accents stripped, dashes normalized, BOM removed."""
    s = s.replace("﻿", "").replace("​", "")  # BOM / zero-width space (Google Docs exports)
    s = s.replace("’", "'").replace("‘", "'").replace("“", '"').replace("”", '"')
    s = s.replace("—", " - ").replace("–", "-").replace(" ", " ")
    s = unicodedata.normalize("NFKD", s)
    return "".join(c for c in s if not unicodedata.combining(c))


def norm_token(t: str) -> str:
    """Lowercase a word and strip surrounding punctuation (keeps internal ' . , - for numbers)."""
    t = fold(t).lower().strip()
    t = re.sub(r"^[^a-z0-9$%]+|[^a-z0-9%]+$", "", t)
    return t


def tokens(text: str) -> list[str]:
    out = []
    for m in _WORD_RX.finditer(fold(text)):
        t = norm_token(m.group(0))
        if not t:
            continue
        # split hyphenated words for matching ("all-wheel" -> all, wheel) but keep numeric ranges whole
        if "-" in t and not re.match(r"^[\d$.,%-]+$", t):
            out.extend(p for p in t.split("-") if p)
        else:
            out.append(t)
    return out


def stem(t: str) -> str:
    t = t.lower()
    if t.endswith("'s"):
        t = t[:-2]
    t = t.rstrip("'")
    if re.match(r"^[\d$.,%]+$", t):
        return t
    if len(t) > 4 and t.endswith("ies"):
        return t[:-3] + "y"
    if t.endswith(("sses", "shes", "ches", "xes", "zes")) or t in ("buses", "gases"):
        return t[:-2]
    if len(t) > 3 and t.endswith("s") and not t.endswith(("ss", "us", "is")):
        t = t[:-1]
    if len(t) > 5 and t.endswith("ing"):
        t = t[:-3]
        if len(t) > 3 and t[-1] == t[-2]:
            t = t[:-1]
    elif len(t) > 4 and t.endswith("ed"):
        t = t[:-2]
        if len(t) > 3 and t[-1] == t[-2]:
            t = t[:-1]
    if len(t) > 4 and t.endswith("ly"):
        t = t[:-2]
    return t


def content_stems(text: str) -> list[str]:
    return [stem(t) for t in tokens(text) if (t not in STOPWORDS and len(t) > 1) or re.match(r"^\d", t)]


# ------------------------------------------------------------------ numbers
_UNITS = {
    "zero": 0,
    "oh": 0,
    "one": 1,
    "two": 2,
    "three": 3,
    "four": 4,
    "five": 5,
    "six": 6,
    "seven": 7,
    "eight": 8,
    "nine": 9,
    "ten": 10,
    "eleven": 11,
    "twelve": 12,
    "thirteen": 13,
    "fourteen": 14,
    "fifteen": 15,
    "sixteen": 16,
    "seventeen": 17,
    "eighteen": 18,
    "nineteen": 19,
}
_TENS = {
    "twenty": 20,
    "thirty": 30,
    "forty": 40,
    "fourty": 40,
    "fifty": 50,
    "sixty": 60,
    "seventy": 70,
    "eighty": 80,
    "ninety": 90,
}
_SCALES = {
    "hundred": 100,
    "thousand": 1_000,
    "grand": 1_000,
    "k": 1_000,
    "million": 1_000_000,
    "billion": 1_000_000_000,
}
_NUMWORDS = set(_UNITS) | set(_TENS) | set(_SCALES) | {"and", "a", "point"}
NUMWORDS = (set(_UNITS) | set(_TENS) | set(_SCALES) | {"half", "quarter", "minus"}) - {"k", "oh"}


def _parse_digit_token(t: str) -> list[float]:
    """'$42,995' -> [42995]; '45K' -> [45000]; '$1.5M' -> [1500000]; '0-60' -> [0, 60]; '40%' -> [40]."""
    t = t.lower().replace("$", "").replace(",", "")
    out = []
    for part in re.split(r"(?<=\d)-(?=\d)|/|(?<=\d)to(?=\d)", t):
        m = re.match(r"^(\d+(?:\.\d+)?)(k|m|mm|b|bn|%)?$", part) or re.match(r"^(\d+(?:\.\d+)?)", part)
        if m:
            v = float(m.group(1))
            suf = m.group(2) if m.lastindex and m.lastindex >= 2 else ""
            mult = {"k": 1e3, "m": 1e6, "mm": 1e6, "b": 1e9, "bn": 1e9}.get(suf or "", 1)
            out.append(v * mult)
    return out


_FRACTIONS = {"half": 0.5, "quarter": 0.25, "third": 1 / 3, "quarters": 0.25, "thirds": 1 / 3, "halves": 0.5}
_JOIN_AFTER = {"hundred", "thousand", "million", "billion"}  # "and" continues a number only after these


def _words_to_number(ws: list[str]) -> float | None:
    """'forty two thousand nine hundred ninety five' -> 42995; 'twenty twenty seven' -> 2027;
    'five point two' -> 5.2; 'half a million' -> 500000; 'one and a half million' -> 1500000."""
    ws = [w for w in ws if w]
    if not ws:
        return None
    # "one and a half million", "two and a half"
    if "half" in ws and "and" in ws and ws.index("and") < ws.index("half"):
        i = ws.index("and")
        whole = _words_to_number(ws[:i])
        rest = [w for w in ws[i + 1 :] if w not in ("a", "half")]
        scale = 1.0
        for w in rest:
            if w in _SCALES:
                scale *= _SCALES[w]
        if whole is not None:
            return (whole + 0.5) * scale
    # bare fractions: "a quarter" -> 0.25, "three quarters" -> 0.75, "half" -> 0.5
    if any(w in _FRACTIONS for w in ws) and not any(w in _SCALES for w in ws):
        frac = next(_FRACTIONS[w] for w in ws if w in _FRACTIONS)
        mult = next((_UNITS[w] for w in ws if w in _UNITS and w != "one"), 1)
        return round(frac * mult, 4)
    # "half a million", "a quarter million", "three quarters of a million"
    if any(w in _FRACTIONS for w in ws) and any(w in _SCALES for w in ws):
        frac = next(_FRACTIONS[w] for w in ws if w in _FRACTIONS)
        scale = 1.0
        for w in ws:
            if w in _SCALES:
                scale *= _SCALES[w]
        return frac * scale
    ws = [w for w in ws if w not in ("and", "of")]
    if "point" in ws:
        i = ws.index("point")
        whole = _words_to_number(ws[:i]) if i else 0
        tail, scale = ws[i + 1 :], 1.0
        while tail and tail[-1] in _SCALES:  # "four point two million"
            scale *= _SCALES[tail[-1]]
            tail = tail[:-1]
        dec = "".join(str(_UNITS.get(w, "")) for w in tail if w in _UNITS)
        if whole is None or not dec:
            return None
        return round(float(f"{int(whole)}.{dec}") * scale, 6)
    if not any(w in _SCALES for w in ws):
        groups, cur = [], None
        for w in ws:
            if w in _TENS:
                if cur is not None:
                    groups.append(cur)
                cur = _TENS[w]
            elif w in _UNITS:
                if cur is not None and cur % 10 == 0 and cur >= 20 and _UNITS[w] < 10:
                    cur += _UNITS[w]
                else:
                    if cur is not None:
                        groups.append(cur)
                    cur = _UNITS[w]
            elif w == "a":
                continue
            else:
                return None
        if cur is not None:
            groups.append(cur)
        if len(groups) == 2 and 10 <= groups[0] <= 99 and groups[1] <= 99:
            y = groups[0] * 100 + groups[1]  # year style: "nineteen eighty seven", "twenty twenty-seven"
            return float(y) if 1000 <= y <= 2099 else None
        if len(groups) == 1:
            return float(groups[0])
        return None
    total, cur = 0, 0
    for w in ws:
        if w == "a":
            cur = cur or 1
        elif w in _UNITS:
            cur += _UNITS[w]
        elif w in _TENS:
            cur += _TENS[w]
        elif w == "hundred":
            cur = (cur or 1) * 100
        elif w in _SCALES:
            total += (cur or 1) * _SCALES[w]
            cur = 0
        else:
            return None
    return float(total + cur)


_NUM_ALL = _NUMWORDS | set(_FRACTIONS) | {"of"}


def numbers_in(text: str, significant: bool = False) -> list[float]:
    """All numeric values mentioned in text, spoken or written ('minus thirty' -> -30).
    significant=True drops lone "one"/"oh"/"zero" (pronoun "one", "oh" interjection) that are rarely facts."""
    src = fold(text)
    toks = re.findall(
        r"(?:(?<=\s)|^)-(?=\$?\d)"
        # a k/m/b suffix is a scale ("$4.2M"), not the start of a unit ("6mph", "40mm" stays as written)
        r"|\$?\d[\d,]*(?:\.\d+)?(?:(?:[kKmMbB]|bn)(?![A-Za-z])|%|mm)?(?:-\d[\d,]*(?:\.\d+)?)?|[A-Za-z]+",
        src,
    )
    out: list[float] = []
    low = [t.lower() for t in toks]
    i = 0
    neg = False
    while i < len(toks):
        t, lt = toks[i], low[i]
        negative = (
            lt == "negative"
            and i + 1 < len(low)
            and (low[i + 1] in _NUMWORDS or bool(re.match(r"^\$?\d", toks[i + 1])))
        )
        if t == "-" or lt == "minus" or negative:
            neg = True
            i += 1
            continue
        if re.match(r"^\$?\d", t):
            vals = _parse_digit_token(t)
            if i + 1 < len(low) and low[i + 1] in ("million", "billion", "thousand", "grand") and vals:
                vals = [vals[-1] * _SCALES[low[i + 1]]]
                i += 1
            if neg and vals:
                vals[0] = -vals[0]
            out.extend(vals)
            neg = False
            i += 1
            continue
        nxt = low[i + 1] if i + 1 < len(low) else ""
        starts = (
            lt in _NUMWORDS - {"and", "point", "k"}
            or lt in _FRACTIONS
            or (lt in ("a", "half", "quarter") and (nxt in _SCALES or nxt in _FRACTIONS or nxt == "a"))
        )
        if (starts and lt != "a") or (lt == "a" and (nxt in ("half", "quarter") or nxt in _SCALES)):
            j = i
            while j < len(low):
                w = low[j]
                if w == "and":
                    prev = low[j - 1] if j > i else ""
                    nxt = low[j + 1] if j + 1 < len(low) else ""
                    if prev in _JOIN_AFTER and nxt in _NUM_ALL - {"and", "of"}:
                        j += 1
                        continue
                    if nxt in ("a",) and j + 2 < len(low) and low[j + 2] == "half":
                        j += 1
                        continue
                    break
                if w == "of" and j + 1 < len(low) and low[j + 1] == "a" and any(x in _FRACTIONS for x in low[i:j]):
                    j += 1
                    continue
                if w in _NUM_ALL - {"of"}:
                    j += 1
                    continue
                break
            k = j
            while k > i and low[k - 1] in ("and", "a", "point", "of"):
                k -= 1
            phrase = low[i:k]
            v = _words_to_number(phrase)
            if v is None and len(phrase) > 1:
                # unparseable run ("fifty fifty", "seven eight"): emit the pieces
                for w in phrase:
                    pv = _words_to_number([w])
                    if pv is not None:
                        out.append(pv)
            elif v is not None:
                small = len(phrase) == 1 and phrase[0] in ("one", "oh", "zero")
                if not (significant and small):
                    out.append(-v if neg else v)
            neg = False
            i = max(j, i + 1)
            continue
        neg = False
        i += 1
    return out


def has_number(text: str) -> bool:
    return bool(numbers_in(text))


def num_match(a: float, b: float, rel: float = 0.005) -> bool:
    if a == b:
        return True
    return abs(a - b) <= max(abs(a), abs(b)) * rel + 1e-9


# ------------------------------------------------------------------ sentences
def split_sentences(text: str) -> list[str]:
    """Sentence splitter that respects abbreviations, decimals, initials and quotes."""
    text = re.sub(r"\s+", " ", fold(text)).strip()
    if not text:
        return []
    out, start = [], 0
    for m in re.finditer(r'[.!?]+["\')\]]*\s+(?=["\'(\[]?[A-Z0-9$])', text):
        end = m.end()
        before = text[start : m.start() + 1]
        last = re.findall(r"([A-Za-z.]+)\.$", before)
        if last:
            w = last[0].lower().rstrip(".")
            if w in ABBREV or (len(w) == 1 and w.isalpha()):
                continue
            if w in ("no", "nos", "vol", "pt", "fig") and re.match(r"\d", text[end : end + 1]):
                continue
        seg = text[start:end].strip()
        if seg:
            out.append(seg)
        start = end
    tail = text[start:].strip()
    if tail:
        out.append(tail)
    return out


def ends_sentence(word: str) -> bool:
    return bool(re.search(r"[.!?][\"')\]]*$", word.strip()))


def ends_clause(word: str) -> bool:
    return bool(re.search(r"[.!?,;:—-][\"')\]]*$", word.strip()))
