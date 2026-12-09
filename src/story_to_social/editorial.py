"""Standards checks. Rules catch the mechanical failures every time; an optional model pass reads
each cut in context for meaning, fairness and attribution. Any 'block' issue keeps the cut in
review (rendered with a visible tag) until a person approves it with `s2s approve`."""

from __future__ import annotations

import itertools
import re

from .prompts import cards_prompt, review_prompt
from .speakers import speaker_info
from .textnorm import (
    NEGATIONS,
    NUMWORDS,
    QUALIFIERS,
    STOPWORDS,
    content_stems,
    ends_sentence,
    norm_token,
    num_match,
    numbers_in,
    stem,
)
from .util import log, tc, text_fingerprint

COND = {"if", "unless", "whether"}
# a speaker demonstrating with their hands or a model: the words alone don't say what happened
GESTURE = re.compile(
    r"\b(like this|like that|this way|that way|this direction|right here|over here|this much|this big|"
    r"you can see (?:here|this|that)|as you can see)\b",
    re.I,
)
CONTRAST = {"but", "however", "although", "though", "yet"}


def untraced_numbers(text: str, sources: list[str]) -> dict:
    """Numbers in `text` that are not in any source. Within 1.5% counts as 'rounded' (a warning)."""
    nums = numbers_in(text, significant=True)
    pool = [n for s in sources if s for n in numbers_in(s)]
    pool += [round(n * 100, 4) for n in pool if 0 < abs(n) < 1]  # "a quarter" supports "25%"
    untraced, rounded = [], []
    for n in nums:
        if any(num_match(n, p, 0.005) for p in pool):
            continue
        if any(num_match(n, p, 0.015) for p in pool):
            rounded.append(n)
        else:
            untraced.append(n)
    return {"untraced": [_f(x) for x in untraced], "rounded": [_f(x) for x in rounded]}


def _f(x: float) -> str:
    return f"{int(x):,}" if float(x).is_integer() else f"{x:g}"


def _next_real(words, i, step):
    j = i + step
    while 0 <= j < len(words) and words[j].get("filler"):
        j += step
    return j if 0 <= j < len(words) else None


def _is_num_word(w: dict) -> bool:
    t = norm_token(w["text"])
    return bool(t) and (t[0].isdigit() or t[0] == "$" or all(p in NUMWORDS for p in t.split("-") if p))


def _danger(tok: str) -> bool:
    return tok in NEGATIONS or tok in QUALIFIERS or tok.endswith("n't")


def lookahead(words, w1, speaker, max_words=8, max_s=3.0):
    """The same speaker's words right after a bite, skipping fillers and short interjections by others
    (someone off camera saying "Right."), up to the end of the sentence or max_words / max_s."""
    out, j, t_end = [], w1 + 1, words[w1]["end"]
    other = 0
    while j < len(words) and len(out) < max_words:
        w = words[j]
        if w.get("junk") and not w.get("restart"):
            break  # broke off: nothing after it continues the bite
        if w.get("filler"):
            j += 1
            continue
        if w.get("speaker") != speaker:
            other += 1
            if other > 3:
                break
            j += 1
            continue
        if w["start"] - t_end > max_s and not out:
            break
        out.append(w)
        if ends_sentence(w["text"]):
            break
        j += 1
    return out


def lookbehind(words, w0, speaker, max_words=6):
    out, j = [], w0 - 1
    while j >= 0 and len(out) < max_words:
        w = words[j]
        if w.get("junk") and not w.get("restart"):
            break  # the speaker broke off there: what follows is a fresh start
        if w.get("filler"):
            j -= 1
            continue
        if w.get("speaker") != speaker or ends_sentence(w["text"]):
            break
        out.insert(0, w)
        j -= 1
    return out


# words that open a sentence by pointing back at the one before it
BACK_REF = {"that", "this", "it", "those", "these", "which", "thats", "that's", "its", "it's"}


def _second_words(cfg: dict):
    path = (cfg.get("captions") or {}).get("second_transcript")
    if not path:
        return None
    from .crosscheck import load_second

    return load_second(str(path))


def rule_issues(cut: dict, ctx) -> list[dict]:
    ecfg = ctx.cfg["editorial"]
    words = ctx.words
    issues = []
    block_neg = "block" if ecfg.get("block_on_dropped_negation", True) else "warn"

    def add(sev, kind, beat, problem, fix=""):
        issues.append({"severity": sev, "kind": kind, "beat": beat, "problem": problem, "fix": fix, "by": "rules"})

    beats = cut["beats"]

    def joined(a: dict, b: dict) -> bool:
        """b carries straight on from a in the source (nothing but fillers between): no words dropped."""
        if a["type"] != "sot" or b["type"] != "sot" or b["w0"] <= a["w1"]:
            return False
        if words[a["w1"]].get("speaker") != words[b["w0"]].get("speaker"):
            return False
        return not [w for w in words[a["w1"] + 1 : b["w0"]] if not w.get("filler")]

    last_src = None
    for bi, b in enumerate(beats):
        if b["type"] == "sot":
            w0, w1 = b["w0"], b["w1"]
            # a stumble the edit can't cut around (a garbled word before the broken-off one)
            stum = [k for k in range(w0, w1 + 1) if words[k].get("junk") and not words[k].get("restart")]
            if stum:
                k = stum[0]
                around = " ".join(w["text"] for w in words[max(w0, k - 3) : min(w1, k + 2) + 1])
                add(
                    "warn",
                    "delivery",
                    bi,
                    f"the speaker stumbles in this bite ('{around}')",
                    "use another take of the line or trim before the stumble",
                )
            garbled = [w["text"] for w in words[w0 : w1 + 1] if w.get("unclear")]
            if garbled:
                add(
                    "block",
                    "captions",
                    bi,
                    f"this bite plays caption words marked as mis-heard ('{' '.join(garbled)}'); "
                    "they would be burned into the video as written",
                    "listen to the tape and add a captions.fixes entry, or use another line",
                )
            second = _second_words(ctx.cfg)
            if second:
                from .crosscheck import compare, fmt_number

                d = compare(words, w0, w1, second)
                if d["numbers"]:
                    nums = ", ".join(fmt_number(n) for n in d["numbers"])
                    add(
                        "block",
                        "captions",
                        bi,
                        f"the captions give a number the second transcript doesn't have ({nums}); "
                        "one of the two mis-heard it, and it would be burned into the video",
                        "listen to the tape; fix it in captions.fixes or use another line",
                    )
                if d["words"]:
                    add(
                        "warn",
                        "captions",
                        bi,
                        f"words the second transcript doesn't have: {', '.join(d['words'][:6])}",
                        "listen to the tape; add a captions.fixes entry if the caption is wrong",
                    )
            if bi == 0 or (bi == 1 and beats[0]["type"] != "sot"):
                spoken = " ".join(w["text"] for w in words[w0 : min(w1, w0 + 14) + 1])
                gm = GESTURE.search(spoken)
                if gm:
                    add(
                        "warn",
                        "meaning",
                        bi,
                        f"the hook leans on something the speaker shows rather than says ('{gm.group(0)}'): "
                        f'"{spoken}"',
                        "check the picture carries it (a hand or a model in frame), or open on a line that "
                        "stands on its own",
                    )
            spk = words[w1].get("speaker")
            last = norm_token(words[w1]["text"])
            hard_stop = ends_sentence(words[w1]["text"])
            cont_next = bi + 1 < len(beats) and joined(b, beats[bi + 1])
            cont_prev = bi > 0 and joined(beats[bi - 1], b)
            ahead = [] if cont_next else lookahead(words, w1, spk)
            # only what comes straight after can reverse the bite: the first few words, before a comma
            near = []
            for w in ahead:
                near.append(w)
                if len(near) >= 3 or re.search(r"[,;:.!?]$", w["text"]):
                    break
            if cont_next:
                pass
            elif not hard_stop and (_danger(last) or last in COND):
                # "...on time and not." finishes its sentence; only a bite cut off on the word is a problem
                add(block_neg, "meaning", bi, f"soundbite ends on '{words[w1]['text']}'", "end at a full stop")
            elif not hard_stop and ahead:
                hit = next((w for w in near if _danger(norm_token(w["text"])) or norm_token(w["text"]) in COND), None)
                rest = " ".join(w["text"] for w in ahead)
                if hit:
                    add(
                        block_neg,
                        "meaning",
                        bi,
                        f'soundbite stops mid-sentence; the speaker goes on: "{rest}" '
                        f"('{hit['text']}' may qualify or reverse it)",
                        "extend the bite through the qualifier, or end at a full stop",
                    )
                elif _is_num_word(words[w1]) and _is_num_word(ahead[0]):
                    add(
                        "block",
                        "fact",
                        bi,
                        f'soundbite cuts a number in half ("{words[w1]["text"]} | {ahead[0]["text"]}")',
                        "end after the whole number",
                    )
                else:
                    # "we came down, | That is walking speed.": with the rest of the sentence gone, a next bite
                    # that opens by pointing back ("That", "It") points at the wrong thing
                    nxt = beats[bi + 1] if bi + 1 < len(beats) else None
                    first = (
                        next((w for w in words[nxt["w0"] : nxt["w1"] + 1] if not w.get("filler")), None)
                        if nxt and nxt["type"] == "sot"
                        else None
                    )
                    ptr = norm_token(first["text"]) if first else ""
                    if ptr in BACK_REF:
                        add(
                            "block",
                            "meaning",
                            bi,
                            f'soundbite ends mid-sentence (speaker continues: "{rest}") and the next bite opens '
                            f"on '{first['text']}', which now points back at the wrong words",
                            "extend the bite through what the next bite refers to, or reorder",
                        )
                    else:
                        add(
                            "warn",
                            "meaning",
                            bi,
                            f'soundbite ends mid-sentence (speaker continues: "{rest}")',
                            "check the bite still says what the speaker meant",
                        )
            elif (
                hard_stop
                and ahead
                and norm_token(ahead[0]["text"]) in ("but", "except", "unless", "however", "although", "though")
            ):
                add(
                    "warn",
                    "meaning",
                    bi,
                    f"the speaker's next sentence starts with '{ahead[0]['text']}'; "
                    "check it doesn't walk back this bite",
                )
            behind = [] if cont_prev else lookbehind(words, w0, words[w0].get("speaker"))
            if behind and all(
                norm_token(w["text"]) in ("so", "and", "but", "now", "well", "okay", "ok") or w.get("filler")
                for w in behind
            ):
                behind = []  # only a leading "So"/"And" was left off
            if behind:
                prv = norm_token(behind[-1]["text"])
                said = " ".join(w["text"] for w in behind)
                # "...two seconds but | this car has 422 horsepower": a contrast word before the bite doesn't
                # change what the bite says; "not / unless / almost | ..." does
                if (
                    (_danger(prv) and prv not in CONTRAST)
                    or prv in COND
                    or any(norm_token(w["text"]) in NEGATIONS or norm_token(w["text"]).endswith("n't") for w in behind)
                ):
                    add(
                        block_neg,
                        "meaning",
                        bi,
                        f'soundbite starts mid-sentence after "{said}", dropping a negation or condition',
                        "start the bite at the beginning of the sentence",
                    )
                elif _is_num_word(behind[-1]) and _is_num_word(words[w0]):
                    add(
                        "block",
                        "fact",
                        bi,
                        f'soundbite starts in the middle of a number ("{behind[-1]["text"]} | {words[w0]["text"]}")',
                        "start before the number",
                    )
                elif scope_words(said):
                    add(
                        "block",
                        "meaning",
                        bi,
                        f'soundbite starts mid-sentence and drops "{said}", which limits the claim '
                        f"({', '.join(repr(x) for x in scope_words(said))})",
                        "start the bite at the beginning of the sentence",
                    )
                else:
                    add(
                        "warn",
                        "meaning",
                        bi,
                        f'soundbite starts mid-sentence (after "{said}")',
                        "check the bite still says what the speaker meant",
                    )
            edge = [w for w in (words[w0], words[w1]) if w.get("interpolated")]
            if edge:
                add(
                    "warn",
                    "meaning",
                    bi,
                    f"the bite's {'first' if edge[0] is words[w0] else 'last'} word "
                    f"('{edge[0]['text']}') wasn't heard by speech recognition; its timing is estimated",
                    "watch the edit point",
                )
            else:
                guess = [
                    w
                    for w, flag in ((words[w0], "snap_start"), (words[w1], "snap_end"))
                    if w.get("est") and not w.get(flag)
                ]
                if guess:
                    add(
                        "warn",
                        "meaning",
                        bi,
                        f"the edit at '{guess[0]['text']}' comes from caption timing and no pause was found in the "
                        "audio there; the cut may clip a word",
                        "listen to the edit point, or use a word-timed transcript",
                    )
            if b.get("speaker") and (speaker_info(b["speaker"], ctx.cfg["brand"]) or {}).get("is_reporter"):
                add("warn", "attribution", bi, "soundbite is the reporter speaking; make sure it is clearly a question")
            if bi > 0 and last_src is not None and b["src_start"] < last_src:
                add(
                    "warn",
                    "meaning",
                    bi,
                    f"soundbite from {tc(b['src_start'])} plays after later material "
                    f"({tc(last_src)}); confirm the juxtaposition doesn't imply a link the speaker didn't make",
                )
            if bi > 0:
                last_src = b["src_start"]
        elif b["type"] == "vo":
            srcs = [ctx.source_text(s) or "" for s in b.get("sources", [])]
            m = untraced_numbers(b["text"], srcs)
            if m["untraced"]:
                add(
                    "block" if ecfg.get("block_on_untraced_numbers", True) else "warn",
                    "fact",
                    bi,
                    f"VO numbers {m['untraced']} not found in cited sources {b.get('sources')}",
                )
            if m["rounded"]:
                add("warn", "fact", bi, f"VO numbers {m['rounded']} are rounded from the source")
    named = unverified_names(cut, ctx)
    for o, who in named:
        add(
            "block",
            "identity",
            o.get("beat"),
            f'{_card(o)} "{o.get("text", "")}" names {who}, but nothing in the job says who is speaking: the '
            "captions carry no names and no speaker is set in brand.speakers",
            f"confirm it is {who} on screen and add them under brand.speakers, or take the name off the card",
        )
    for o in cut.get("overlays", []):
        if o["type"] == "lower_third":
            continue
        text = f"{o.get('value', '')} {o.get('label', '')}" if o["type"] == "stat" else o.get("text", "")
        srcs = [ctx.source_text(s) or "" for s in o.get("sources", [])]
        m = untraced_numbers(text, srcs)
        if m["untraced"]:
            add(
                "block" if ecfg.get("block_on_untraced_numbers", True) else "warn",
                "fact",
                o.get("beat"),
                f"{_card(o)} numbers {m['untraced']} not in cited sources {o.get('sources')}",
            )
        if m["rounded"]:
            add("warn", "fact", o.get("beat"), f"{_card(o)} rounds {m['rounded']} from its source")
        # only when the card is about the negated sentence (shares content words with it)
        card_stems = {stem(norm_token(x)) for x in text.split() if len(norm_token(x)) > 3}
        # judged per clause: "Nobody loses a job, but twelve staff lose shifts" has a negation, but not in the
        # clause a "Twelve staff lose shifts" card is about
        clauses = [c for st in srcs for c in re.split(r"[,;]\s+but\b|;", st)]

        def _cl_danger(cl: str) -> bool:
            # a sentence-initial "But"/"However" links to the line before; it doesn't qualify the claim
            toks = [norm_token(x) for x in cl.split()]
            while toks and (toks[0] in ("but", "however", "yet", "and", "so") or not toks[0]):
                toks = toks[1:]
            return any(_danger(t) for t in toks)

        src_neg = any(
            _cl_danger(cl)
            and len(card_stems & {stem(norm_token(x)) for x in cl.split() if len(norm_token(x)) > 3})
            >= (1 if len(clauses) == len(srcs) else 2)
            for cl in clauses
        )
        txt_neg = any(
            _danger(norm_token(x)) or norm_token(x) in ("only", "no") or norm_token(x) in APPROX or "~" in x
            for x in text.split()
        )
        if src_neg and not txt_neg and o["type"] in ("hook_text", "context", "label"):
            add(
                "warn",
                "meaning",
                o.get("beat"),
                f'{_card(o)} "{text}" has no negation/qualifier but '
                "its source does; check it doesn't flip the meaning",
            )
        if currency_mismatch(text, srcs):
            add(
                "block",
                "fact",
                o.get("beat"),
                f'{_card(o)} "{text.strip()}" shows a currency sign, but its source isn\'t about money',
                "remove the currency sign",
            )
        approx = dropped_approximation(text, srcs)
        if approx and o["type"] in ("stat", "hook_text", "context", "label"):
            add(
                "block",
                "fact",
                o.get("beat"),
                f'{_card(o)} "{text.strip()}" states {approx[0]!r} as exact, '
                f'but the source says "{approx[1]}" (an estimate)',
                f'keep the qualifier on screen ("{approx[1]}") or attribute the figure',
            )
        if not approx:
            for sev, prob, fix in card_issues(o, srcs):
                add(sev, "fact", o.get("beat"), prob, fix)
        drift = qualifier_drift(text, srcs)
        if drift:
            add(
                "block" if o["type"] == "hook_text" else "warn",
                "fact",
                o.get("beat"),
                f'{_card(o)} "{text.strip()}" says {", ".join(repr(d) for d in drift)} but its sources don\'t'
                + (
                    f'; the speaker said "{said_approx}"'
                    if set(drift) & _AMOUNT_DRIFT and (said_approx := _approx_phrase(srcs))
                    else ""
                )
                + "; check the wording doesn't change the facts",
                "use the source's own words",
            )
    if cut["beats"] and getattr(ctx, "index", None) is not None:
        from .planner import bare_answer, dependent_opener

        bare = bare_answer(ctx, cut["beats"][0])
        if bare:
            add("block", "meaning", 0, bare, "open on a line that states the fact, or put the question on screen")
        else:
            dep = dependent_opener(ctx, cut["beats"], 0)
            if dep:
                add(
                    "block",
                    "meaning",
                    0,
                    f"the hook {dep}",
                    "open on a line that stands on its own, or play the line it depends on first",
                )
    if ctx.story and cut["beats"] and cut["beats"][0]["type"] == "sot":
        lab = ((ctx.nov or {}).get("units", {}).get(cut["beats"][0]["units"][0]) or {}).get("label")
        if lab in ("covered", "quoted"):
            add("warn", "fairness", 0, "the hook is already in the published story (not new to readers)")
    if getattr(ctx, "index", None) is not None:
        for sev, kind, bi, prob, fix in order_issues(cut, ctx):
            add(sev, kind, bi, prob, fix)
    tgt, tol = float(cut.get("target_s") or 0), float(ctx.cfg["plan"]["duration_tolerance"])
    est = float(cut.get("estimate_s") or 0)
    if tgt and est and not tgt * (1 - tol) <= est <= tgt * (1 + tol):
        add(
            "warn",
            "length",
            None,
            f"the cut runs about {est:.0f} s against a {tgt:.0f} s target (allowed {tgt * (1 - tol):.0f}-"
            f"{tgt * (1 + tol):.0f} s)",
            "add or trim a bite, or render it as a different length",
        )
    for sev, kind, prob, fix in social_issues(cut, ctx):
        add(sev, kind, None, prob, fix)
    return issues


_REPLYISH = {
    "yes",
    "no",
    "yeah",
    "yep",
    "nope",
    "not",
    "yet",
    "honestly",
    "well",
    "um",
    "uh",
    "absolutely",
    "definitely",
    "sure",
    "right",
    "okay",
    "ok",
    "i",
    "think",
    "so",
    "it",
    "is",
    "that",
    "thats",
    "that's",
    "correct",
    "exactly",
    "of",
    "course",
    "maybe",
    "probably",
    "really",
    "oh",
}
_ANAPHORA = {"but", "so", "and", "that", "it", "this", "they", "which", "those", "these", "he", "she", "also"}
MULTIPLIERS = re.compile(r"\b(doubl\w*|tripl\w*|quadrupl\w*|halv\w*|twice|\d+(?:\.\d+)?x)\b", re.I)


def order_issues(cut: dict, ctx) -> list[tuple]:
    """Problems in how bites are put together: a question after its own answer, a bite that leans on a line
    the cut left out ("But it takes eight weeks..."), a short answer that set the scope of the bite after it
    ("In kindergarten, yes." / "We expect classes of twenty-eight"), and lines the story already quoted."""
    from .planner import dependent_opener

    out: list[tuple] = []
    beats = cut["beats"]
    units = ctx.units
    nov = (ctx.nov or {}).get("units", {})
    used = {u for b in beats if b["type"] == "sot" for u in b.get("units", [])}
    for bi, b in enumerate(beats):
        if b["type"] != "sot" or not b.get("units"):
            continue
        k0 = ctx.index.get(b["units"][0])
        if k0 is None:
            continue
        u0 = units[k0]
        if u0.get("reporter"):
            # the answers to this question run until the next reporter line
            ans = set()
            j = k0 + 1
            while j < len(units) and not units[j].get("reporter"):
                ans.add(units[j]["id"])
                j += 1
            early = [x for prev in beats[:bi] if prev["type"] == "sot" for x in prev.get("units", []) if x in ans]
            if early:
                out.append(
                    (
                        "block",
                        "meaning",
                        bi,
                        f'the reporter\'s question "{u0["clean"]}" plays after its own answer ({early[0]})',
                        "put the question before the answer, or drop it",
                    )
                )
            continue
        prev = beats[bi - 1] if bi > 0 else None
        prev_last = ctx.index.get(prev["units"][-1]) if prev and prev["type"] == "sot" and prev.get("units") else None
        follows_source = prev_last is not None and prev_last == k0 - 1
        first = norm_token((b.get("text") or "").split()[0] if b.get("text") else "")
        dep = dependent_opener(ctx, beats, bi) if bi > 0 else None
        if dep:
            out.append(
                (
                    "warn",
                    "meaning",
                    bi,
                    f"this bite {dep}",
                    "add the line before it, start the bite after the opener, or move it next to what it answers",
                )
            )
        elif bi > 0 and first in _ANAPHORA and not follows_source and b["w0"] == u0["w0"]:
            before = units[k0 - 1]["clean"] if k0 > 0 else ""
            out.append(
                (
                    "warn",
                    "meaning",
                    bi,
                    f"this bite opens on '{b['text'].split()[0]}', which leans on a line the cut leaves out"
                    + (f' ("{before}")' if before else ""),
                    "add the line before it, start the bite after the opener, or move it next to what it answers",
                )
            )
        # a short answer right before this bite, by the same speaker, that the cut leaves out
        if k0 > 0 and not follows_source:
            pu = units[k0 - 1]
            scope = [
                t
                for t in (norm_token(x) for x in pu["clean"].split())
                if t and t not in _REPLYISH and not t.endswith("n't")
            ]
            toks = {norm_token(x) for x in pu["clean"].split()}
            replied = bool(toks & {"yes", "no", "yeah", "nope", "not", "only", "mostly", "partly"})
            if (
                scope
                and replied
                and pu["id"] not in used
                and not pu.get("reporter")
                and pu.get("speaker") == u0.get("speaker")
                and len(pu["clean"].split()) <= 6
                and k0 > 1
                and units[k0 - 2].get("reporter")
                and units[k0 - 2]["clean"].rstrip().endswith("?")
            ):
                out.append(
                    (
                        "warn",
                        "meaning",
                        bi,
                        f'the short answer before this bite ("{pu["clean"]}") may set its scope, and the cut '
                        "leaves it out",
                        "include it, or make sure the bite and any card say the same scope",
                    )
                )
        if bi > 0 and ctx.story and (nov.get(b["units"][0]) or {}).get("label") == "quoted":
            out.append(
                (
                    "warn",
                    "fairness",
                    bi,
                    "the published story already quotes this line; the cut is stronger with tape readers haven't seen",
                    "swap it for a NEW line if one makes the same point",
                )
            )
    return out


# post-copy words that promise more than a speaker usually said ("New telemetry reveals the true orientation")
OVERCLAIM = re.compile(
    r"\b(reveals?|revealed|true|truth|secrets?|shocking|exclusive|confirms?|confirmed|proves?|proven|"
    r"breaking|hidden|bombshell|stunning|finally|never[- ]before[- ]seen|game[- ]chang\w*)\b",
    re.I,
)


def _hashtag_words(tag: str) -> list[str]:
    """#MoonLanding -> [moonlanding, moon, landing]. A tag with a one- or two-letter part (#SpaceX) is a
    name, not words: only the whole tag counts -> [spacex]."""
    body = tag.lstrip("#")
    parts = re.findall(r"[A-Z]?[a-z]+|[A-Z]+(?![a-z])|\d+", body)
    if any(len(p) < 3 and not p.isdigit() for p in parts):
        return [body.lower()]
    return [body.lower(), *[p.lower() for p in parts if not p.isdigit()]]


_PERSON = re.compile(
    r"\bsaid ([A-Z][a-z]+(?: [A-Z]\.)? [A-Z][a-z'\-]+)|([A-Z][a-z]+(?: [A-Z]\.)? [A-Z][a-z'\-]+),? said\b|"
    r"\b(?:pilot|astronaut|geologist|administrator|director|scientist|engineer|officer|CEO|lead) "
    r"([A-Z][a-z]+ [A-Z][a-z'\-]+)"
)


def story_people(story: dict | None) -> list[str]:
    """People the story names as speakers ("said Angela Garcia", "test pilot Nils Larson")."""
    out: list[str] = []
    for sent in (story or {}).get("sentences", []):
        for m in _PERSON.finditer(sent["text"]):
            name = next(g for g in m.groups() if g)
            if name not in out:
                out.append(name)
    return out


def unverified_names(cut: dict, ctx) -> list[tuple[dict, str]]:
    """Cards that name a person from the story when nothing in the job ties that person to a voice. A small
    model reads 'test pilot Nils Larson' in the story and writes 'Pilot Nils Larson' over whoever is talking."""
    brand = ctx.cfg.get("brand") or {}
    known = " ".join(
        f"{k} {v.get('name', '')}" for k, v in (brand.get("speakers") or {}).items() if isinstance(v, dict)
    ).lower()
    out = []
    for o in cut.get("overlays", []):
        if o["type"] in ("lower_third", "stat"):
            continue
        text = str(o.get("text") or "")
        for name in story_people(getattr(ctx, "story", None)):
            last = name.split()[-1]
            if re.search(rf"\b{re.escape(last)}\b", text) and last.lower() not in known:
                out.append((o, name))
                break
    return out


def social_issues(cut: dict, ctx) -> list[tuple]:
    """Post copy goes out under the outlet's name too: its numbers must trace to the cut or the story."""
    s = cut.get("social") or {}
    texts = [("post caption", s.get("caption") or "")] + [("title option", t) for t in s.get("title_options") or []]
    srcs = [b.get("text", "") for b in cut["beats"]]
    srcs += [u["clean"] for b in cut["beats"] if b["type"] == "sot" for u in ctx.units if u["id"] in b.get("units", [])]
    srcs += [x["text"] for x in (ctx.story or {}).get("sentences", [])]
    out = []
    for what, t in texts:
        if not t:
            continue
        m = untraced_numbers(t, srcs)
        if m["untraced"]:
            out.append(
                (
                    "warn",
                    "fact",
                    f'{what} numbers {m["untraced"]} aren\'t in the cut or the story: "{t}"',
                    "use the figures the speaker or the story gives",
                )
            )
        src_stems = {stem(norm_token(x)) for x in " ".join(srcs).split()}
        loud = sorted({m.group(0) for m in OVERCLAIM.finditer(t) if stem(m.group(0).lower()) not in src_stems})
        if loud:
            out.append(
                (
                    "warn",
                    "fact",
                    f"{what} says {', '.join(repr(x) for x in loud)}, which neither the speaker nor the story "
                    f'says: "{t}"',
                    "describe what the speaker said, in their terms",
                )
            )
        mm = MULTIPLIERS.search(t)
        if mm:
            out.append(
                (
                    "warn",
                    "fact",
                    f"{what} says '{mm.group(0)}': check the arithmetic against the source figures (\"{t}\")",
                    "state the before and after figures instead",
                )
            )
    s_tags = list(s.get("hashtags") or []) + re.findall(r"(?<![\w&])#\w+", s.get("caption") or "")
    allowed = {str(t).lstrip("#").lower() for t in ((ctx.cfg.get("brand") or {}).get("hashtags") or [])}
    blob = fold_lower(" ".join(srcs))
    flat = re.sub(r"[^a-z0-9]", "", blob)
    have = {stem(norm_token(x)) for x in blob.split()}
    stray = []
    for tag in dict.fromkeys(s_tags):
        words_ = _hashtag_words(tag)
        if words_[0] in allowed or words_[0] in flat:
            continue
        if len(words_) == 1 or not all(stem(w) in have for w in words_[1:]):
            stray.append(tag)
    if stray:
        out.append(
            (
                "warn",
                "fact",
                f"hashtags {stray} name something neither the cut nor the story mentions",
                "drop them, or list the outlet's own tags in brand.hashtags",
            )
        )
    return out


# words that change a fact when a paraphrase adds them ("8 months early" for "eight months before launch")
DRIFT_WORDS = {
    "early",
    "earlier",
    "late",
    "later",
    "ahead",
    "behind",
    "first",
    "last",
    "only",
    "never",
    "always",
    "all",
    "every",
    "most",
    "least",
    "best",
    "worst",
    "fastest",
    "slowest",
    "cheapest",
    "priciest",
    "record",
    "double",
    "doubled",
    "triple",
    "half",
    "halved",
    "twice",
    "free",
    "banned",
    "ban",
    "recall",
    "recalled",
    "cancel",
    "cancelled",
    "canceled",
    "delay",
    "delayed",
    "kill",
    "kills",
    "killed",
    "dead",
    "dies",
    "fail",
    "fails",
    "failed",
    "secret",
    "illegal",
    "lawsuit",
    "sued",
}


# drift words about how many or how much: only these are answered by quoting the speaker's estimate
_AMOUNT_DRIFT = {"most", "all", "every", "only", "least", "half", "halved", "double", "doubled", "triple", "twice"}

APPROX = {"about", "around", "roughly", "nearly", "almost", "approximately", "some", "estimated", "maybe", "perhaps"}
APPROX2 = {("more", "than"), ("less", "than"), ("fewer", "than"), ("up", "to"), ("at", "least"), ("close", "to")}


def _approx_before(toks: list[str], i: int) -> str | None:
    """The approximation word(s) right before token i ("about", "more than"), if any."""
    if i >= 1 and toks[i - 1] in APPROX | {"over", "under"}:
        return toks[i - 1]
    if i >= 2 and (toks[i - 2], toks[i - 1]) in APPROX2:
        return f"{toks[i - 2]} {toks[i - 1]}"
    return None


_MONEY = re.compile(r"[$€£¥]|\b(dollars?|cents?|euros?|pounds? sterling|bucks)\b", re.I)


def scope_words(text: str) -> list[str]:
    """Words that limit how far a claim reaches: a figure, an estimate, "most/some/only"."""
    out = []
    for w in (text or "").split():
        t = norm_token(w)
        if t in APPROX or t in SCOPE_STAT or t in ("only", "few") or _is_num_word({"text": w}):
            out.append(t)
    return list(dict.fromkeys(out))


def _num_run_end(raw: list[str], toks: list[str], i: int) -> int:
    """End (exclusive) of the figure that starts at token i: "forty percent", "one point two", and a ratio
    read as one figure ("one in twenty", "two out of three")."""
    j = i
    while j < len(toks) and not (j > i and re.search(r"[,.;:]$", raw[j - 1])):
        if _is_num_word({"text": raw[j]}) or toks[j] in ("percent", "and", "point"):
            j += 1
            continue
        ratio = (
            toks[j] in ("in", "of", "out")
            and j + 1 < len(toks)
            and (
                _is_num_word({"text": raw[j + 1]})
                or (toks[j + 1] == "of" and j + 2 < len(toks) and _is_num_word({"text": raw[j + 2]}))
            )
        )
        if not ratio:
            break
        j += 1
    return j


def _approx_phrase(sources: list[str]) -> str | None:
    """The first estimate in the sources, as said ("about forty percent")."""
    for src in sources:
        raw = (src or "").split()
        toks = [norm_token(x) for x in raw]
        for i in range(len(toks)):
            q = _approx_before(toks, i)
            if q and _is_num_word({"text": raw[i]}):
                j = _num_run_end(raw, toks, i)
                return " ".join(x.strip(",.;:") for x in raw[i - len(q.split()) : j]).lower()
    return None


def currency_mismatch(text: str, sources: list[str]) -> bool:
    """On-screen money sign on a figure no cited source gives as money ("$8 weeks")."""
    return bool(re.search(r"[$€£¥]", text)) and not any(_MONEY.search(s or "") for s in sources)


def dropped_approximation(text: str, sources: list[str]) -> tuple[str, str] | None:
    """On-screen text that turns an estimate into a fact: the source says "about forty percent", the card
    says "40%". Returns (number as shown, source phrase) for the first one found."""
    shown = numbers_in(text, significant=True)
    if not shown:
        return None
    ttoks = [norm_token(x) for x in text.split()]
    if (
        "~" in text
        or any(t in APPROX | {"over", "under"} for t in ttoks)
        or any(pair in APPROX2 for pair in itertools.pairwise(ttoks))
    ):
        return None  # the card keeps a qualifier (or the bound: "kids under 6")
    for src in sources:
        raw = (src or "").split()
        toks = [norm_token(x) for x in raw]
        for i in range(len(toks)):
            q = _approx_before(toks, i)
            if not q:
                continue
            j = _num_run_end(raw, toks, i)
            vals = numbers_in(" ".join(raw[i:j])) if j > i else []
            for v in shown:
                if any(num_match(v, x, 0.005) for x in vals):
                    phrase = " ".join(x.strip(",.;:") for x in raw[i - len(q.split()) : j])
                    return (_f(v) + ("%" if "%" in text else ""), phrase)
    return None


def qualifier_drift(text: str, sources: list[str]) -> list[str]:
    """Fact-changing words in on-screen text that none of its sources contain (by stem)."""
    src = {stem(norm_token(w)) for s in sources for w in s.split()}
    out = []
    for w in text.split():
        t = norm_token(w)
        if t in DRIFT_WORDS and stem(t) not in src and t not in src:
            out.append(t)
    return list(dict.fromkeys(out))


_TIME_WORDS = {
    "today", "tonight", "tomorrow", "now", "soon", "immediately", "imminent", "urgent", "deadline", "expire",
    "expires", "expiring", "expired", "ends", "ending", "yesterday", "overnight", "weekend", "midnight",
}  # fmt: skip
_TIME_PHRASE = re.compile(
    r"\b(?:this|next|by) (?:week|month|year|weekend|spring|summer|fall|winter|monday|tuesday|wednesday|thursday|"
    r"friday|saturday|sunday|january|february|march|april|may|june|july|august|september|october|november|"
    r"december|\d{4})\b|\bin (?:\w+ )?(?:days|weeks|hours)\b|\bby (?:the )?end of\b",
    re.I,
)


def added_time(text: str, sources: list[str]) -> list[str]:
    """When or by-when words on a card that its sources never say ("Grant expires today" over "free this year
    only, because of the grant"): a deadline the speaker didn't give is a new claim."""
    src_low = " ".join(s or "" for s in sources).lower()
    src = {stem(norm_token(w)) for w in src_low.split()} | {norm_token(w) for w in src_low.split()}
    out = [
        t
        for t in (norm_token(w) for w in (text or "").split())
        if t in _TIME_WORDS and t not in src and stem(t) not in src
    ]
    out += [m.group(0).lower() for m in _TIME_PHRASE.finditer(text or "") if m.group(0).lower() not in src_low]
    return list(dict.fromkeys(out))


def _alike(a: str, b: str) -> bool:
    """Two words with the same root ("saved"/"saves", "hour"/"hourly", "rider"/"riders")."""
    sa, sb = stem(a), stem(b)
    if sa == sb:
        return True
    n = min(len(sa), len(sb))
    return n >= 3 and sa[:n] == sb[:n] and abs(len(sa) - len(sb)) <= 3


# label words that only name the measure ("3 / total", "$24 / pay"): they make no claim of their own
_MEASURE_WORDS = {
    "total", "people", "residents", "cost", "costs", "price", "wage", "wages", "pay", "salary", "rate", "share",
    "number", "count", "amount", "budget", "figure", "per", "each", "a", "an", "of", "the", "in", "on", "for",
    "to", "and", "with", "at", "by", "from", "than", "up", "about", "over", "under", "more", "less", "%",
    "percent", "pct", "hr", "hrs", "min", "mins", "yr", "yrs", "wk", "wks", "mo", "k", "m", "mln", "bn",
    "mph", "kph", "km/h", "mpg", "ft", "lbs",  # unit abbreviations: "mph" is the speaker's "miles per hour"
}  # fmt: skip


# a label may name the counted group in other words ("riders" for "the people on that route")
_KIN = [
    {"people", "person", "residents", "riders", "passengers", "users", "customers", "patients", "students",
     "workers", "staff", "employees", "families", "households", "voters", "members", "folks", "kids", "children"},
    {"pay", "wage", "wages", "salary", "dollars", "hourly", "hour"},
    {"given", "gave", "give", "distributed", "handed", "delivered", "provided", "supplied", "issued"},
]  # fmt: skip


def _kin(a: str, b: str) -> bool:
    return _alike(a, b) or any(stem(a) in {stem(x) for x in g} and stem(b) in {stem(x) for x in g} for g in _KIN)


def _claimish(t: str) -> bool:
    """A label word that asserts something happened ("saved", "cut", "lost") rather than naming a thing."""
    return t.endswith(("ed", "ing")) or t in {
        "cut", "cuts", "lost", "loses", "lose", "gain", "gains", "rise", "rises", "drop", "drops", "fell", "more",
        "fewer", "extra", "new", "saves", "save", "short", "late", "early", "over", "behind", "waits", "wait",
    }  # fmt: skip


def _number_spans(raw: list[str]) -> list[tuple[int, int, list[float]]]:
    """(start, end, values) for each run of number tokens in a sentence ("one point one million")."""
    out, i = [], 0
    while i < len(raw):
        if not _is_num_word({"text": raw[i]}) and not numbers_in(raw[i]):
            i += 1
            continue
        j = i
        while j < len(raw) and (
            _is_num_word({"text": raw[j]}) or numbers_in(raw[j]) or norm_token(raw[j]) in ("point", "and", "percent")
        ):
            j += 1
        vals = numbers_in(" ".join(raw[i:j]))
        if vals:
            out.append((i, j, vals))
        i = max(j, i + 1)
    return out


def stat_label_drift(value: str, label: str, sources: list[str]) -> tuple[list[str], list[str]]:
    """A stat card is a number plus what it counts. The speaker said "three days a week" and the card says
    "3 / days saved": the 3 traces, but "saved" is a claim nobody made. Returns (label words found nowhere
    in the cited sources, label words in the sources but not next to the number)."""
    vals = numbers_in(value)
    words = [norm_token(x) for x in re.split(r"[\s/]+", label)]
    content = [
        t for t in words if t and len(t) > 2 and t not in _MEASURE_WORDS and t not in STOPWORDS and not numbers_in(t)
    ]
    if not vals or not content:
        return [], []
    best: tuple[list[str], list[str]] | None = None
    for src in sources:
        for sent in re.split(r"(?<=[.!?;])\s+", src or ""):
            raw = sent.split()
            toks = [norm_token(x) for x in raw]
            for i, j, got in _number_spans(raw):
                if not any(num_match(v, g, 0.01) for v in vals for g in got):
                    continue
                near = toks[max(0, i - 8) : j + 10]
                # a label word from another sentence ("That saves...") describes a different number
                absent = [t for t in content if not any(_kin(t, x) for x in toks)]
                far = [t for t in content if t not in absent and not any(_kin(t, x) for x in near)]
                if best is None or len(absent) + len(far) < len(best[0]) + len(best[1]):
                    best = (absent, far)
    return best or ([], [])


# words that set how far a claim reaches: dropping them turns "averages four hours" into "hit four hours"
SCOPE_STAT = {
    "average", "averages", "averaged", "median", "typical", "typically", "usually", "often", "sometimes",
    "mostly", "generally", "most", "many", "some", "several", "partly", "occasionally", "rarely",
}  # fmt: skip
_SCOPE_WHEN = re.compile(
    r"\b(?:on (?:a|an|the) (?:\w+ )?(?:night|day|morning|evening|afternoon|weekend|weekday|shift)s?|"
    r"(?:at|during) (?:the )?(?:night|peak|rush hour|weekends?)|weekends?|overnight|"
    r"(?:a|an|per|each) (?:day|week|month|year|night|shift|hour)|"
    r"(?:last|this|next) (?:year|month|week|spring|summer|fall|winter)|"
    r"(?:past|near|outside|inside|behind|around) the \w+)\b",
    re.I,
)
_UNIT_SHORT = {
    "hour": ("hr", "/h", "mph", "kph", "km/h"),
    "week": ("wk", "/w"),
    "year": ("yr", "/y"),
    "month": ("mo",),
    "day": ("/d",),
}


def _card_clause(text: str, sources: list[str]) -> str | None:
    """The source clause a card is about: the one sharing the most content words (and numbers) with it."""
    card = {stem(t) for t in content_stems(text)}
    nums = numbers_in(text)
    best, score = None, 0
    for src in sources:
        for cl in re.split(r"(?<=[.!?;])\s+|,?\s+(?=(?:but|so|because|which|while|although|though)\b)", src or ""):
            sc = len(card & set(content_stems(cl))) + 2 * sum(
                1 for v in nums if any(num_match(v, x, 0.01) for x in numbers_in(cl))
            )
            if sc > score:
                best, score = cl, sc
    return best if score >= 2 else None


def dropped_scope(text: str, sources: list[str]) -> tuple[list[str], list[str], str] | None:
    """Words in the card's source clause that limit the claim and that the card leaves out. Returns
    (dropped statistical qualifiers like "averages", dropped when/where scope like "on a weekend night",
    the clause) or None."""
    clause = _card_clause(text, sources)
    if not clause:
        return None
    low = fold_lower(text)
    ctoks = [norm_token(x) for x in text.split()]
    stat = []
    for w in clause.split():
        t = norm_token(w)
        if t in SCOPE_STAT and not any(_alike(t, c) for c in ctoks) and t not in stat:
            stat.append(t)
    when = []
    for m in _SCOPE_WHEN.finditer(clause):
        ph = m.group(0)
        key = norm_token(ph.split()[-1])
        alts = (key, *_UNIT_SHORT.get(stem(key), ()))
        if any(a in low for a in alts) or any(_alike(key, c) for c in ctoks if len(c) > 2):
            continue
        when.append(ph)
    if not stat and not when:
        return None
    return stat, when, clause


def fold_lower(t: str) -> str:
    return (t or "").lower()


def card_issues(o: dict, sources: list[str]) -> list[tuple[str, str, str]]:
    """Paraphrase checks for one card: (severity, problem, fix). The card may not say more than the line it
    cites: a stat label must describe what the number counts, and a title may not drop "averages",
    "most", "on a weekend night" or "past the clinic" from the claim."""
    out = []
    if o["type"] == "stat":
        absent, far = stat_label_drift(str(o.get("value", "")), str(o.get("label", "")), sources)
        val, lab = str(o.get("value", "")).strip(), str(o.get("label", "")).strip()
        if absent:
            out.append(
                (
                    # "saved" asserts something; a noun in other words ("buses" for "vehicles") is a note
                    "block" if any(_claimish(a) for a in absent) else "warn",
                    f'stat card "{val} / {lab}" says {", ".join(repr(a) for a in absent)}, which the speaker '
                    f'did not say about this number; it counts something else ("{_around_number(val, sources)}")',
                    "label the number with the speaker's own words for what it counts",
                )
            )
        elif far:
            out.append(
                (
                    "warn",
                    f'stat card label "{lab}" uses {", ".join(repr(a) for a in far)} from elsewhere in the line, '
                    f'not what the number counts ("{_around_number(val, sources)}")',
                    "check the label describes the number",
                )
            )
        text = f"{val} {lab}"
    else:
        text = str(o.get("text", ""))
    when_added = added_time(text, sources)
    if when_added:
        out.append(
            (
                "block" if o["type"] == "hook_text" else "warn",
                f'{_card(o)} "{text.strip()}" says {", ".join(repr(x) for x in when_added)}, a time or deadline '
                "the speaker didn't give",
                "drop the time word, or use the speaker's own when",
            )
        )
    if o["type"] in ("hook_text", "context", "label", "stat", "subject"):
        hit = dropped_scope(text, sources)
        if hit:
            stat, when, clause = hit
            if stat:
                out.append(
                    (
                        "block",
                        f'{_card(o)} "{text.strip()}" drops {", ".join(repr(x) for x in stat)} from what '
                        f'the speaker said ("{clause.strip()}"), so it claims more than the speaker did',
                        f"keep {stat[0]!r} on the card, or quote the speaker",
                    )
                )
            if when:
                out.append(
                    (
                        # a headline is the biggest claim in the cut: dropping its scope holds it
                        "block" if o["type"] == "hook_text" else "warn",
                        f'{_card(o)} "{text.strip()}" leaves out {", ".join(repr(x) for x in when)} '
                        f'("{clause.strip()}"); check the card isn\'t broader than the claim',
                        "keep the when/where on the card if it limits the claim",
                    )
                )
    return out


def _around_number(value: str, sources: list[str]) -> str:
    vals = numbers_in(value)
    for src in sources:
        for sent in re.split(r"(?<=[.!?;])\s+", src or ""):
            raw = sent.split()
            for i, j, got in _number_spans(raw):
                if any(num_match(v, g, 0.01) for v in vals for g in got):
                    return " ".join(raw[max(0, i - 3) : j + 4]).strip(",.;:")
    return value


def review_text(cut: dict, ctx) -> str:
    """The cut as an editor would read it, with context around every bite and every cited source."""
    words = ctx.words
    lines = [f"CUT {cut['id']} ({cut['mode']}, ~{cut['estimate_s']}s) — {cut.get('title', '')}"]
    for bi, b in enumerate(cut["beats"]):
        if b["type"] == "sot":
            lo = max(0, b["w0"] - 30)
            hi = min(len(words), b["w1"] + 31)
            before = " ".join(w["text"] for w in words[lo : b["w0"]] if not w.get("filler"))
            after = " ".join(w["text"] for w in words[b["w1"] + 1 : hi] if not w.get("filler"))
            who = b.get("speaker") or "speaker"
            lines.append(f'[{bi}] SOT {b["role"]} — {who} at {tc(b["src_start"])}: "{b["text"]}"')
            lines.append(f'    context before: "...{before}"')
            lines.append(f'    context after: "{after}..."')
        else:
            lines.append(f'[{bi}] VO {b["role"]} (reporter): "{b["text"]}"')
            for s in b.get("sources", []):
                lines.append(f'    source {s}: "{ctx.source_text(s)}"')
    for o in cut.get("overlays", []):
        if o["type"] == "lower_third":
            continue
        txt = f"{o.get('value', '')} {o.get('label', '')}".strip() if o["type"] == "stat" else o.get("text", "")
        lines.append(f'ON SCREEN ({o["type"]}, beat {o.get("beat", 0)}): "{txt}"')
        for s in o.get("sources", []):
            lines.append(f'    source {s}: "{ctx.source_text(s)}"')
    return "\n".join(lines)


_CARD_NAME = {"hook_text": "title card", "stat": "stat card", "post_caption": "post caption", "subject": "subject card"}
_CARD_NAME |= {"context": "context card", "label": "label"}


def _card(o: dict) -> str:
    return _CARD_NAME.get(o["type"], o["type"].replace("_", " "))


def card_check(cuts: list[dict], ctx) -> dict[str, list[dict]]:
    """A second, narrow model pass: for each card, "does this card say more than the sentence it cites?"
    One yes/no per card is a question a small local model answers far more reliably than an open review.
    A yes is a warning that names the card; the rules decide holds."""
    items: list[tuple[str, str, dict, str]] = []
    for c in cuts:
        for o in c.get("overlays", []):
            if o["type"] not in ("hook_text", "stat", "context", "label"):
                continue
            said = " ".join(ctx.source_text(x) or "" for x in o.get("sources", [])).strip()
            if not said:
                continue
            text = f"{o.get('value', '')} / {o.get('label', '')}" if o["type"] == "stat" else o.get("text", "")
            items.append((c["id"], text.strip(" /"), o, said))
        # the post copy goes out under the outlet's name too: check it against everything the cut plays
        cap = ((c.get("social") or {}).get("caption") or "").strip()
        said = " ".join(b["text"] for b in c["beats"] if b["type"] == "sot").strip()
        if cap and said:
            items.append((c["id"], cap, {"type": "post_caption", "beat": None}, said))
    if not items:
        return {}
    ids = [f"c{i + 1}" for i in range(len(items))]

    def validate(d):
        if not isinstance(d, dict) or not isinstance(d.get("cards"), list):
            return ['top level must be {"cards": [...]}']
        got = {str(x.get("id")) for x in d["cards"] if isinstance(x, dict)}
        miss = [i for i in ids if i not in got]
        return [f"answer every card; missing {miss}"] if miss else []

    system, user = cards_prompt([(ids[i], it[1], it[3]) for i, it in enumerate(items)])
    try:
        d = ctx.llm.json("cards", system, user, validate=validate)
    except Exception as e:
        log(f"  card check unavailable ({str(e)[:120]}); rules only")
        return {}
    out: dict[str, list[dict]] = {}
    for x in d.get("cards", []):
        if not isinstance(x, dict) or str(x.get("id")) not in ids:
            continue
        flag = x.get("says_more")
        if not (flag is True or str(flag).strip().lower() in ("true", "yes")):
            continue
        cid, text, o, said = items[ids.index(str(x["id"]))]
        what = _shorten(str(x.get("what") or "").strip(), 200)
        out.setdefault(cid, []).append(
            {
                "severity": "warn",
                "kind": "fact",
                "beat": o.get("beat"),
                "problem": f'the {_CARD_NAME.get(o["type"], o["type"])} "{text}" may say more than the speaker did'
                + (f' ("{_shorten(said, 240)}")' if o["type"] != "post_caption" else " in this cut")
                + (f": {what}" if what else ""),
                "fix": "match the card to the speaker's words",
                "by": "model",
                "card": text,
            }
        )
    return out


def llm_review(cuts: list[dict], ctx) -> dict[str, list[dict]]:
    out: dict[str, list[dict]] = {}
    ids = {c["id"] for c in cuts}

    def validate(d, only: str | None = None):
        if not isinstance(d, dict) or not isinstance(d.get("cuts"), list):
            return ['top level must be {"cuts": [...]}']
        errs = []
        for c in d["cuts"]:
            if not isinstance(c, dict):
                errs.append("each entry in cuts must be an object")
                continue
            if only and not c.get("id"):  # one cut in the batch: a small model often leaves its id out
                c["id"] = only
            if c.get("id") not in ids:
                errs.append(f"unknown cut id {c.get('id')!r}")
            for i in c.get("issues", []):
                if i.get("severity") not in ("block", "warn"):
                    errs.append(f"{c.get('id')}: severity must be block|warn")
        return errs

    texts = {c["id"]: review_text(c, ctx) for c in cuts}
    for k in range(0, len(cuts), 4):
        batch = cuts[k : k + 4]
        system, user = review_prompt([texts[c["id"]] for c in batch])
        try:
            only = batch[0]["id"] if len(batch) == 1 else None
            d = ctx.llm.json("review", system, user, validate=lambda d, only=only: validate(d, only))
        except Exception as e:
            log(f"  editorial model review unavailable ({e}); rules only")
            for c in batch:
                out.setdefault(c["id"], []).append(
                    {
                        "severity": "warn",
                        "kind": "process",
                        "beat": None,
                        "problem": "model review did not run; read this cut yourself",
                        "fix": "",
                        "by": "system",
                    }
                )
            continue
        for c in d.get("cuts", []):
            for i in c.get("issues", []):
                if not isinstance(i, dict):
                    continue
                beat = i.get("beat")
                try:
                    beat = int(beat) if beat is not None else None
                except (TypeError, ValueError):
                    m = re.search(r"\d+", str(beat))
                    beat = int(m.group(0)) if m else None
                found = {
                    "severity": i.get("severity", "warn"),
                    "kind": i.get("kind", ""),
                    "beat": beat,
                    "problem": str(i.get("problem", "")),
                    "fix": str(i.get("fix", "") or ""),
                    "quote": str(i.get("quote", "") or ""),
                    "by": "model",
                }
                cut = next((x for x in cuts if x["id"] == c.get("id")), None)
                if cut and off_target(found, cut):
                    continue
                vetted = vet_finding(found, texts.get(c.get("id"), ""), *(_written(cut) if cut else ("", set())))
                if vetted:
                    out.setdefault(c["id"], []).append(vetted)
    return out


_THINKING = re.compile(
    r"\b(wait[,.]|let me|let's re-?(read|check)|re-?read(ing)? the|checking the (user|input)|hmm|"
    r"on second thought|i think|actually,? (the|wait)|the user('s)? (input|provided))",
    re.I,
)


def _squash(t: str) -> str:
    return re.sub(r"[^a-z0-9%$]+", " ", t.lower()).strip()


def _written(cut: dict) -> tuple[str, set[str]]:
    """What the tool wrote (cards, VO, post copy) and which interview lines the cut uses."""
    parts = [f"{o.get('text', '')} {o.get('value', '')} {o.get('label', '')}" for o in cut.get("overlays", [])]
    parts += [b["text"] for b in cut.get("beats", []) if b["type"] == "vo"]
    s = cut.get("social") or {}
    parts += [s.get("caption") or "", *(s.get("title_options") or [])]
    used = {u for b in cut.get("beats", []) if b["type"] == "sot" for u in b.get("units", [])}
    return " ".join(parts), used


# words a real objection uses: a contradiction, a difference, an overstatement, something missing
_OBJECTION = re.compile(
    r"\b(but|not|no|n't|never|claims?|implies|implied|suggests?|overstat\w*|understat\w*|exaggerat\w*|"
    r"misleading|mislead\w*|wrong|incorrect|inaccurate|error|differs?|different|mismatch\w*|contradict\w*|"
    r"unsupported|untraced|missing|omit\w*|drops?|dropped|leaves? out|out of context|changes?|rather than|"
    r"instead|only|should|must|unclear|ambiguous|hangs?|exact|estimate|rounded|turns?|makes? it sound)\b",
    re.I,
)


_STYLE = re.compile(
    r"\b(grammatic\w*|awkward\w*|phrasing|wording|word choice|punctuation|capitali[sz]\w*|spelled out|"
    r"stylistic|style|clunky|flows? (better|poorly)|reads? (oddly|awkwardly)|tone)\b",
    re.I,
)


def off_target(f: dict, cut: dict) -> bool:
    """Model findings that can't apply to this cut: about a VO the cut doesn't have, or about style (the
    review prompt asks for neither). Dropped before they reach the editor."""
    text = f"{f.get('problem', '')} {f.get('fix', '')}"
    has_vo = any(b["type"] == "vo" for b in cut.get("beats", []))
    if not has_vo and re.search(r"\b(VO|voice-?over|narrat\w*)\b", text, re.I):
        return True
    return bool(_STYLE.search(text)) and not _FACTY.search(f.get("problem", ""))


_FACTY = re.compile(r"\b(overstat\w*|misrepresent\w*|wrong|incorrect|inaccurate|contradict\w*|not (say|said))\b", re.I)


def _shorten(t: str, n: int = 300) -> str:
    """Clip at a sentence (or clause) boundary, never mid-word."""
    if len(t) <= n:
        return t
    cut = max(t.rfind(". ", 0, n), t.rfind("; ", 0, n))
    if cut > n // 3:
        return t[: cut + 1]
    return t[:n].rsplit(" ", 1)[0].rstrip(",;:") + " ..."


def vet_finding(f: dict, cut_text: str, written: str | None = None, used: set[str] | None = None) -> dict | None:
    """A model finding holds a cut only when it reads as a finished judgment and quotes the words it is
    about. Small local models sometimes return their reasoning ("Wait, checking the input again...") or
    contradict themselves; those findings drop to a warning (or are discarded when empty) so a rambling
    reviewer can't hold a clean cut."""
    problem = f["problem"].strip()
    if not problem:
        return None
    if _THINKING.search(problem) or len(problem) > 420:
        f["full"] = problem if len(problem) > 300 else None
        f["problem"] = _shorten(problem)
        if f["severity"] == "block":
            f["severity"] = "warn"
            f["note"] = "model reasoning was unclear, so this is a warning, not a hold"
        return f
    if f["severity"] == "block" and not _OBJECTION.search(problem + " " + (f.get("fix") or "")):
        # "Speaker Maria states the commissioners cut $200,000" describes the bite; it names no error
        f["severity"] = "warn"
        f["note"] = "the model described the line but named no error in it, so this is a warning, not a hold"
    if f["severity"] == "block":
        q = _squash(f.get("quote") or "")
        if not q or q not in _squash(cut_text):
            f["severity"] = "warn"
            f["note"] = "the model did not quote the words at issue, so this is a warning, not a hold"
        elif written is not None:
            # a hold must point at something the tool wrote (a card, VO, post copy) or at a line the cut
            # leaves out; a speaker's own complete words, quoted back, are a note for the editor
            omitted = [
                u for u in re.findall(r"\bu\d{3}\b", f["problem"] + " " + f.get("fix", "")) if u not in (used or set())
            ]
            if q not in _squash(written) and not omitted:
                f["severity"] = "warn"
                f["note"] = (
                    "the quoted words are the speaker's own and the model named no line the cut leaves out, "
                    "so this is a warning, not a hold"
                )
    return f


def overlap_issues(cuts: list[dict], ctx, soft: float = 0.3) -> dict[str, list[dict]]:
    """Two angles that share much of their tape are one story told twice: say so on the later cut."""
    by_id = getattr(ctx, "by_id", None) or {u["id"]: u for u in ctx.units}

    def dur(uid: str) -> float:
        u = by_id.get(uid) or {}
        return float(u.get("dur_tight", u.get("dur", 0.0)) or 0.0)

    def units(c: dict) -> set[str]:
        return {u for b in c["beats"] if b["type"] == "sot" for u in b.get("units", [])}

    out: dict[str, list[dict]] = {}
    for i, a in enumerate(cuts):
        for b in cuts[i + 1 :]:
            if a.get("angle") == b.get("angle"):
                continue
            ua, ub = units(a), units(b)
            shared = ua & ub
            base = min(sum(map(dur, ua)), sum(map(dur, ub))) or 1.0
            share = sum(map(dur, shared)) / base
            if shared and share > soft:
                out.setdefault(b["id"], []).append(
                    {
                        "severity": "warn",
                        "kind": "overlap",
                        "beat": None,
                        "problem": f"{share:.0%} of this cut's soundbite time ({', '.join(sorted(shared))}) is also "
                        f"in {a['id']}; posted together they repeat the same tape",
                        "fix": "swap the shared lines for unused ones, or post only one of the two",
                        "by": "rules",
                    }
                )
    return out


def cut_fingerprint(cut: dict) -> str:
    """What an approval vouches for: every word on air and on screen, and where it comes from."""
    beats = [{k: b.get(k) for k in ("type", "w0", "w1", "text", "sources", "speaker")} for b in cut.get("beats", [])]
    ovs = [
        {k: o.get(k) for k in ("type", "text", "value", "label", "speaker", "beat", "sources")}
        for o in cut.get("overlays", [])
    ]
    return text_fingerprint(beats, ovs)


def review_cuts(cuts: list[dict], ctx) -> None:
    """Attach cut['editorial'] = {status, issues, approved, ...}. An approval is kept only while the
    cut's content is exactly what was approved (any edit to words, trims, VO or overlays clears it)."""
    model = {}
    if ctx.cfg["editorial"].get("llm_review", True) and ctx.llm is not None and ctx.llm.available:
        model = llm_review(cuts, ctx)
        for cid, found in card_check(cuts, ctx).items():
            model.setdefault(cid, []).extend(found)
    overlap = overlap_issues(cuts, ctx)
    for c in cuts:
        rules = rule_issues(c, ctx)
        # the card check agreeing with a rule that already names the card adds nothing
        extra = [
            m for m in model.get(c["id"], []) if not (m.get("card") and any(m["card"] in r["problem"] for r in rules))
        ]
        issues = rules + overlap.get(c["id"], []) + extra
        issues.sort(key=lambda i: {"block": 0, "warn": 1}.get(i["severity"], 2))  # stable: rules before model
        sev = {i["severity"] for i in issues}
        prev = c.get("editorial") or {}
        still = bool(prev.get("approved")) and prev.get("approved_fp") == cut_fingerprint(c)
        c["editorial"] = {
            "status": "blocked" if "block" in sev else ("warn" if "warn" in sev else "ok"),
            "issues": issues,
            "approved": still,
            "approved_by": prev.get("approved_by") if still else None,
            "approved_at": prev.get("approved_at") if still else None,
            "approved_fp": prev.get("approved_fp") if still else None,
            "approval_note": prev.get("approval_note") if still else None,
        }
        if prev.get("approved") and not still:
            c["editorial"]["approval_cleared"] = "cut changed after approval"


def approve(cut: dict, by: str, note: str = "") -> None:
    """Record a person's approval. It vouches for this exact content: any later edit clears it."""
    import datetime as dt

    ed = cut.setdefault("editorial", {"status": "ok", "issues": []})
    ed.update(
        approved=True,
        approved_by=by,
        approval_note=note or None,
        approved_at=dt.datetime.now().isoformat(timespec="seconds"),
        approved_fp=cut_fingerprint(cut),
    )
    ed.pop("approval_cleared", None)


def held(cut: dict) -> bool:
    """Blocked and not approved: renders with the review tag and must not be published."""
    ed = cut.get("editorial") or {}
    return ed.get("status") == "blocked" and not ed.get("approved")
