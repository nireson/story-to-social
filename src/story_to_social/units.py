"""Split word-timed transcripts into units (sentences or clauses) that the planner picks from.
Each unit can be cut cleanly at both ends; the planner may trim inside one by word index."""

from __future__ import annotations

import difflib
import re

from .textnorm import (
    FILLERS,
    HOOK_WORDS,
    NUMWORDS,
    content_stems,
    ends_clause,
    ends_sentence,
    norm_token,
    numbers_in,
)

DANGLING = {
    "it",
    "that",
    "this",
    "they",
    "them",
    "he",
    "she",
    "those",
    "these",
    "and",
    "so",
    "because",
    "which",
    "also",
    "then",
    "there",
}
OPINION = re.compile(
    r"\b(i think|honestly|to be honest|the truth|i was|i'm|we were|i believe|frankly|the reality)\b", re.I
)


def _numeric(tok: str) -> bool:
    """'twenty', '7,500', '$40', 'fifty-fifty': repeated number words are never stutters ('by twenty twenty')."""
    if re.match(r"^[$\d]", tok):
        return True
    return all(p in NUMWORDS for p in tok.split("-") if p)


def join_split_numbers(words: list[dict]) -> list[dict]:
    """ASR sometimes splits one written token into two words: a decimal or thousands ("3" ".8", "$67" ",500"),
    a hyphenated word ("F" "-150", "top" "-selling") or an abbreviation ("U" ".S."). Join them so captions,
    numbers and soundbite text read "3.8", "$67,500", "F-150", "U.S."."""
    out: list[dict] = []
    for w in words:
        t = w.get("text", "")
        prev = out[-1].get("text", "") if out else ""
        glue = (
            (re.match(r"^[.,]\d", t) and re.search(r"\d$", prev))
            or (re.match(r"^-[A-Za-z0-9]", t) and re.search(r"[A-Za-z0-9]$", prev))
            or (re.match(r"^\.[A-Z]\.?", t) and re.fullmatch(r"[A-Z]", prev))
        )
        if out and glue and out[-1].get("speaker") == w.get("speaker") and w["start"] - out[-1]["end"] < 0.6:
            prev = dict(out[-1])
            prev["text"] = prev["text"] + t
            prev["end"] = w["end"]
            out[-1] = prev
            continue
        out.append(w)
    return out


_EDGE = re.compile(r"^([\"'(\[]*)(.*?)([.,!?;:\"')\]]*)$")


def _tok(t: str) -> str:
    return re.sub(r"[^\w'-]", "", t.lower()).strip("'-")


def _phrases(raw) -> list[list[str]]:
    items = raw if isinstance(raw, list) else [raw] if raw else []
    return [p for p in ([_tok(t) for t in str(x).split()] for x in items) if p and all(p)]


_SCALE = {"hundred", "thousand", "million", "billion", "trillion"}
_COUNTISH = {"a", "one", "few", "several", "many", "couple", "dozen", "per", "of"}


def _countish(tok: str) -> bool:
    return bool(re.match(r"^[$\d]", tok)) or tok in _COUNTISH or _numeric(tok)


def fix_words(words: list[dict], cfg: dict) -> list[dict]:
    """Spell names and fix mis-heard captions the way the newsroom does, everywhere downstream (novelty,
    planner, editorial review, captions, cards). captions.fixes maps a word or phrase as the captions have
    it to what was said ("lanner" -> "lander", "power decent" -> "powered descent"); a phrase can become
    more or fewer words, and the new words share the old words' time. Matching ignores case and
    punctuation; the punctuation around the phrase is kept.

    captions.unclear lists phrases nobody can fix from the tape ("tank wanties"): those words are flagged,
    the planner won't use a line that holds one, and a cut that plays one is held."""
    ccfg = cfg.get("captions") or {}
    fixes = []
    for a, b in (ccfg.get("fixes") or {}).items():
        src = [_tok(t) for t in str(a).split()]
        if src and all(src) and str(b).strip():
            fixes.append((src, str(b).split()))
    fixes.sort(key=lambda f: -len(f[0]))  # longest phrase first: "power decent" before "decent"
    unclear = _phrases(ccfg.get("unclear"))
    out: list[dict] = []
    i, n = 0, len(words)
    toks = [_tok(w.get("text", "")) for w in words]
    while i < n:
        hit = None
        for src, dst in fixes:
            k = len(src)
            if toks[i : i + k] == src and len({w.get("speaker") for w in words[i : i + k]}) == 1:
                hit = (k, dst)
                break
        if not hit:
            out.append(words[i])
            i += 1
            continue
        k, dst = hit
        span = words[i : i + k]
        lead = _EDGE.match(span[0]["text"]).group(1)
        trail = _EDGE.match(span[-1]["text"]).group(3)
        t0, t1 = float(span[0]["start"]), float(span[-1]["end"])
        weights = [len(t) + 2 for t in dst]
        tot = sum(weights)
        cap = i == 0 or ends_sentence(words[i - 1].get("text", ""))  # sentence start: keep the capital
        t = t0
        for j, txt in enumerate(dst):
            base = span[0] if j == 0 else span[-1] if j == len(dst) - 1 else {}
            w = {k2: v for k2, v in base.items() if k2 not in ("text", "start", "end")}
            if not base:
                w = {k2: span[0][k2] for k2 in ("speaker", "caps", "est") if k2 in span[0]}
            if j == 0 and len(dst) > 1:
                w.pop("cue_end", None)
                w.pop("snap_end", None)
            if j == len(dst) - 1 and len(dst) > 1:
                w.pop("cue_start", None)
                w.pop("snap_start", None)
            if j == 0 and cap and txt[:1].islower():
                txt = txt[:1].upper() + txt[1:]
            d = (t1 - t0) * weights[j] / tot
            w.update(
                text=(lead if j == 0 else "") + txt + (trail if j == len(dst) - 1 else ""),
                start=round(t, 3),
                end=round(t1 if j == len(dst) - 1 else t + d * 0.95, 3),
                fixed=True,
            )
            out.append(w)
            t += d
        i += k
    toks = [_tok(w.get("text", "")) for w in out]
    for j, t in enumerate(toks):
        # live captions drop numbers: "THAT IS THOUSAND MILES" was "that's about 600,000 miles". A scale word
        # with no number before it can't be put on screen or into a caption as said.
        if t in _SCALE and (j == 0 or not _countish(toks[j - 1])):
            for w in out[max(0, j - 1) : j + 2]:
                w["unclear"] = True
    if unclear:
        for ph in unclear:
            k = len(ph)
            for j in range(len(out) - k + 1):
                if toks[j : j + k] == ph:
                    for w in out[j : j + k]:
                        w["unclear"] = True
    return out


def is_junk(tok: str) -> bool:
    """A broken-off or nonsense word in a transcript: "-", "candi-", "l-l-l", "lalalala" (a presenter's
    frustrated sing-song after a flub). Real short words ("a", "I", "X" in "Zeekr X") are not junk."""
    t = (tok or "").strip().strip("\"'.,!?;:()[]…")
    if not t or re.fullmatch(r"[-–—_.]+", t):
        return True
    if (t[0] == "-" and not t[1:2].isdigit()) or t[-1] == "-":
        return True  # Whisper marks a cut-off word with a hyphen ("-30" is a number)
    low = t.lower()
    parts = [x for x in re.split(r"[-–—]", low) if x]
    if parts and all(len(x) == 1 for x in parts) and (len(parts) > 1 or (t.islower() and low not in ("a", "i", "o"))):
        return True
    return bool(re.fullmatch(r"(la|na|da|ba|blah|duh)\1+h?", low))


def _mark_restarts(out: list[dict]) -> None:
    """A presenter breaks off and starts the phrase again: "...the council will - v-v-v. The Riverton
    council will vote on the bus plan in March". The broken first attempt (from where the repeated words begin up to
    the restart) is flagged so the edit keeps only the clean retake. Anchored on a broken-off word, so
    deliberate repetition ("we wanted it small, we wanted it cheap") and separate complete takes are left alone."""
    toks = [norm_token(w["text"]) for w in out]
    n, k = len(out), 0
    while k < n:
        if not out[k].get("junk"):
            k += 1
            continue
        a = k
        while k < n and (out[k].get("junk") or out[k].get("filler")):
            k += 1
        if k >= n:
            break
        best = None
        for j in range(max(0, a - 30), a):
            m = 0
            while k + m < n and j + m < a and toks[j + m] and toks[j + m] == toks[k + m]:
                m += 1
            if m < 2 or out[k]["start"] - out[j]["start"] > 20:
                continue
            # the first attempt must really be broken off: no finished sentence between it and the restart
            if any(ends_sentence(out[x]["text"]) and not out[x].get("junk") for x in range(j, a)):
                continue
            if best is None or m > best[1] or (m == best[1] and j > best[0]):
                best = (j, m)
        if best:
            _cut_restart(out, best[0], k, best[1])
    _mark_quiet_restarts(out, toks)


def _cut_restart(out: list[dict], j: int, k: int, m: int) -> None:
    """Flag the abandoned first attempt (words j..k-1, restarted at k). When the first attempt runs straight
    on from what came before ("...on my story was how candid... | was how candid..."), splice at the matching
    word instead: keep its first word and pick up the retake one word in ("...my story was | how candid..."),
    so neither cut falls between two words that glide into each other."""
    connected = (
        j > 0
        and m >= 2
        and not out[j - 1].get("filler")
        and not ends_sentence(out[j - 1]["text"])
        and out[j]["start"] - out[j - 1]["end"] < 0.15
    )
    for x in range(j + 1, k + 1) if connected else range(j, k):
        out[x]["restart"] = True
        out[x]["filler"] = True


_BREAK_ON = {
    "and",
    "the",
    "a",
    "an",
    "of",
    "to",
    "for",
    "with",
    "but",
    "or",
    "that",
    "in",
    "on",
    "at",
    "their",
    "my",
    "his",
    "her",
    "its",
    "our",
    "your",
    "this",
    "is",
    "was",
    "it's",
    "so",
    "because",
}


def _mark_quiet_restarts(out: list[dict], toks: list[str]) -> None:
    """A restart with no broken-off word in the transcript: "...their passion for EVs and | was how candid
    they both were about their passion for EVs and the challenges...". Needs the signs of a break: the first
    attempt stops on a word that can't end a phrase ("and", "the") followed by a pause,
    then at least three words come again and the retake re-says most of the first
    attempt. Coordination ("the price of the truck and the price of the battery") has no pause there."""
    n = len(out)
    for k in range(3, n - 2):
        if out[k].get("restart") or out[k].get("filler") or not toks[k]:
            continue
        prev = k - 1
        while prev >= 0 and out[prev].get("filler") and not out[prev].get("restart"):
            prev -= 1
        if prev < 0 or out[prev].get("restart"):
            continue
        ptxt = out[prev]["text"].strip()
        if toks[prev] not in _BREAK_ON or re.search(r"[,;:.!?]$", ptxt):
            continue
        gap = out[k]["start"] - out[prev]["end"]
        if gap < 0.4:
            continue
        best = None
        for j in range(max(0, k - 25), prev):
            m = 0
            while k + m < n and j + m < k and toks[j + m] and toks[j + m] == toks[k + m]:
                m += 1
            if m < 3 or out[k]["start"] - out[j]["start"] > 20:
                continue
            if any(ends_sentence(out[x]["text"]) for x in range(j, k)):
                continue
            first = [toks[x] for x in range(j, k) if toks[x] and not out[x].get("filler")]
            again = [toks[x] for x in range(k, min(n, k + len(first) + 2)) if toks[x] and not out[x].get("filler")]
            if difflib.SequenceMatcher(a=first, b=again, autojunk=False).ratio() < 0.7:
                continue
            if best is None or m > best[1] or (m == best[1] and j > best[0]):
                best = (j, m)
        if best:
            _cut_restart(out, best[0], k, best[1])


def mark_words(words: list[dict]) -> list[dict]:
    """Index words and flag fillers, stutter repeats, broken-off words and abandoned first attempts
    (all removable in tightening)."""
    words = join_split_numbers(words)
    out = []
    for i, w in enumerate(words):
        w = dict(w)
        w["i"] = i
        k = norm_token(w["text"])
        w["filler"] = k in FILLERS
        if is_junk(w["text"]):
            w["junk"] = w["filler"] = True
        out.append(w)
    _mark_restarts(out)
    for i in range(len(out) - 1):
        a, b = norm_token(out[i]["text"]), norm_token(out[i + 1]["text"])
        # "the the", "I I" stutters (not "had had", "that that" which can be grammatical)
        if (
            a
            and a == b
            and a not in ("had", "that", "is", "do", "very", "really", "no", "bye", "so", "go", "knock")
            and not ends_clause(out[i]["text"])
            and not _numeric(a)
        ):
            out[i]["repeat"] = True
    return out


_MONTHS = re.compile(
    r"\b(january|february|march|april|may|june|july|august|september|october|november|december|monday|tuesday|"
    r"wednesday|thursday|friday|saturday|sunday|yesterday|tomorrow|last year|next year)\b",
    re.I,
)
_NEG = re.compile(r"\b(not|no|never|nobody|nothing|none|n't|won't|can't|didn't)\b|n't\b", re.I)


def _content_count(clean: str, real: list[dict]) -> int:
    """Content words, for 'is there enough here to judge?'. A short line can still be a fact the story
    doesn't have: "We asked for it in October and they said no." / "We are not laying anyone off." A line of
    five or more words with a date, a number, a name or a negation counts as at least three."""
    n = len(content_stems(clean))
    if n >= 3 or len(real) < 5:
        return n
    names = any(w["text"][:1].isupper() and k > 0 and norm_token(w["text"]) != "i" for k, w in enumerate(real))
    if _MONTHS.search(clean) or numbers_in(clean, significant=True) or _NEG.search(clean) or names:
        return 3
    return n


def build_units(words: list[dict], cfg: dict, reporter_labels: set[str] | None = None) -> list[dict]:
    maxw = int(cfg["analysis"]["max_unit_words"])
    pause = float(cfg["analysis"]["pause_split_s"])
    groups: list[list[dict]] = []
    cur: list[dict] = []
    for _i, w in enumerate(words):
        if cur:
            prev = cur[-1]
            gap = (w["start"] - prev["end"]) if w.get("start") is not None and prev.get("end") is not None else 0
            if (w.get("speaker") != prev.get("speaker")) or gap >= pause:
                groups.append(cur)
                cur = []
        cur.append(w)
        if ends_sentence(w["text"]) and not w.get("filler"):
            groups.append(cur)
            cur = []
    if cur:
        groups.append(cur)
    # split overlong groups at the clause boundary nearest the middle
    final: list[list[dict]] = []
    stack = list(reversed(groups))
    while stack:
        g = stack.pop()
        if len(g) <= maxw:
            final.append(g)
            continue
        mid = len(g) // 2
        cands = [k for k in range(3, len(g) - 3) if ends_clause(g[k]["text"])] or [
            k for k in range(3, len(g) - 3) if norm_token(g[k + 1]["text"]) in ("and", "but", "so", "because")
        ]
        k = min(cands, key=lambda c: abs(c - mid)) if cands else mid
        stack.append(g[k + 1 :])
        stack.append(g[: k + 1])
    units = []
    for g in final:
        real = [w for w in g if not w.get("filler") and not w.get("repeat")]
        # a stumble left in (a broken-off word outside an abandoned first attempt): this take is flubbed
        flubbed = any(w.get("junk") and not w.get("restart") for w in g)
        unclear = " ".join(w["text"] for w in g if w.get("unclear"))
        if not real:
            continue
        text = " ".join(w["text"] for w in g)
        clean = " ".join(w["text"] for w in real)
        spk = g[0].get("speaker")
        u = {
            "id": f"u{len(units) + 1:03d}",
            "w0": g[0]["i"],
            "w1": g[-1]["i"],
            "start": round(g[0]["start"], 3),
            "end": round(g[-1]["end"], 3),
            "dur": round(g[-1]["end"] - g[0]["start"], 3),
            "speaker": spk,
            "text": text,
            "clean": clean,
            "n_words": len(real),
            "n_content": _content_count(clean, real),
            "question": clean.rstrip().endswith("?"),
            "numbers": numbers_in(clean, significant=True),
            "complete": ends_sentence(real[-1]["text"]) and not (g[-1].get("junk") and not g[-1].get("restart")),
            "flubbed": flubbed,
            "unclear": unclear,  # caption words marked as mis-heard (captions.unclear); never played
            "timing_uncertain": len(real) >= 3 and sum(1 for w in real if w.get("interpolated")) / len(real) > 0.3,
            "reporter": bool(reporter_labels and spk and str(spk).lower() in reporter_labels),
            # cue-timed transcript and no pause found in the audio at this edge: the edit point is a guess
            "edge_estimated": bool(
                (g[0].get("est") and not g[0].get("snap_start")) or (g[-1].get("est") and not g[-1].get("snap_end"))
            ),
        }
        units.append(u)
    mark_repeats(units)
    return units


def mark_repeats(units: list[dict]) -> None:
    """A line the same speaker already said (a second take, a re-asked question, a talking point said twice)
    gets repeat_of = the first unit's id. The planner never plays both, and never offers the repeat as fill."""
    seen: list[tuple[str, set[str], str]] = []  # (speaker, tokens, first id)
    for u in units:
        toks = {norm_token(t) for t in u["clean"].split()} - {""}
        if len(toks) < 5 or u.get("reporter"):
            continue
        for spk, prev, uid in seen:
            if spk == u.get("speaker") and len(toks & prev) / len(toks | prev) >= 0.85:
                u["repeat_of"] = uid
                break
        else:
            seen.append((u.get("speaker"), toks, u["id"]))


def hook_score(u: dict, novelty: float | None, novelty_weight: float) -> float:
    """Rule-of-thumb 'would this open a short?' score, 0..~1.3. Used to pre-rank for the LLM
    and as the whole brain of the heuristic planner."""
    nov = 0.5 if novelty is None else novelty
    s = novelty_weight * nov + (1 - novelty_weight) * 0.5
    if u["numbers"]:
        s += 0.15
    toks = {norm_token(t) for t in u["clean"].split()}
    s += min(0.2, 0.05 * len(toks & HOOK_WORDS))
    if OPINION.search(u["clean"]):
        s += 0.05
    if u["question"]:
        s += 0.03
    d = u["dur"]
    if 2.5 <= d <= 9:
        s += 0.1
    elif d > 14:
        s -= 0.15
    elif d < 1.5:
        s -= 0.3
    first = norm_token(u["clean"].split()[0]) if u["clean"].split() else ""
    if first in DANGLING:
        s -= 0.1
    if u["n_content"] < 3:
        s -= 0.4
    if u.get("reporter"):
        s -= 0.3
    if not u["complete"]:
        s -= 0.05
    return round(s, 3)
