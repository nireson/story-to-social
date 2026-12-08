"""Angles, hooks and beat structure: from the LLM (validated, with repair rounds) or from rules.

A cut (schema s2s-cut/1) is what every later stage consumes:
  {"id": "a1-30", "angle": "a1", "title", "why", "target_s", "mode", "estimate_s",
   "beats": [{"type": "sot", "role", "units", "w0", "w1", "text", "speaker", "dur", "src_start"} |
             {"type": "vo", "role", "id", "text", "sources", "dur"}],
   "overlays": [...], "social": {...}, "editorial": {...}}
"""

from __future__ import annotations

import itertools
import json
import re

from .editorial import currency_mismatch, untraced_numbers
from .formats import rules as format_rules
from .llm import LLM, LLMError
from .prompts import plan_prompt
from .speakers import speaker_info
from .textnorm import FILLERS, content_stems, norm_token, num_match, numbers_in, split_sentences
from .timeline import span_duration
from .units import hook_score
from .util import S2SError, log

ROLES = {"hook", "context", "evidence", "tension", "turn", "payoff", "button"}
# labels small models invent instead of the allowed roles
ROLE_SYNONYMS = {
    **dict.fromkeys(["alternative", "contrast", "counterpoint", "conflict", "problem", "stakes"], "tension"),
    **dict.fromkeys(["background", "setup", "intro", "introduction", "explainer", "scope"], "context"),
    **dict.fromkeys(["fact", "facts", "proof", "data", "detail", "stat", "support", "example", "impact"], "evidence"),
    **dict.fromkeys(["pivot", "twist", "reveal", "but"], "turn"),
    **dict.fromkeys(["conclusion", "ending", "end", "close", "closer", "kicker", "outro", "resolution"], "payoff"),
    **dict.fromkeys(["cta", "call_to_action", "outro_card", "tag"], "button"),
}
OVERLAYS = {"hook_text", "subject", "stat", "label", "context", "lower_third"}
MODES = {"soundbite", "vo_sot", "vo"}


class Ctx:
    """Everything the planner and the editorial checks need, bundled."""

    def __init__(
        self,
        words: list[dict],
        units: list[dict],
        nov: dict | None,
        story: dict | None,
        cfg: dict,
        llm: LLM | None = None,
        fmt: str = "reported",
    ):
        self.words, self.units, self.nov, self.story, self.cfg, self.llm = words, units, nov, story, cfg, llm
        self.fmt = fmt  # presenter | montage | reported (formats.py)
        self.brand = cfg.get("brand") or {}
        self.by_id = {u["id"]: u for u in units}
        self.index = {u["id"]: i for i, u in enumerate(units)}
        self.story_by_id = {s["id"]: s for s in (story or {}).get("sentences", [])}
        self.speakers = sorted({u["speaker"] for u in units if u.get("speaker")})
        self.scores: dict[str, float] = {}

    def source_text(self, sid: str) -> str | None:
        sid = str(sid).split(":")[-1].strip()
        if sid in self.story_by_id:
            return self.story_by_id[sid]["text"]
        if sid in self.by_id:
            return self.by_id[sid]["clean"]
        return None

    def novelty(self, uid: str) -> float | None:
        return ((self.nov or {}).get("units", {}).get(uid) or {}).get("novelty")


# ------------------------------------------------------------------ phrase lookup
def _find_phrase(words, lo, hi, phrase: str, want_end: bool) -> int | None:
    """Word index where a start_at/end_at phrase begins/ends inside [lo, hi]. Tolerant of the small slips
    models make copying ("couple times a week" for "couple of times a week"): the best in-order match
    of at least 75 % of the phrase's words wins; end_at prefers the later of equal matches."""
    target = [norm_token(t) for t in phrase.split() if norm_token(t)]
    if not target:
        return None
    seq = [(i, norm_token(words[i]["text"])) for i in range(lo, hi + 1) if not words[i].get("filler")]
    toks = [t for _, t in seq]
    n = len(target)
    best, best_pos = 0.0, None
    for i in range(0, len(toks)):
        if toks[i] != target[0] and (i + 1 >= len(toks) or toks[i + 1] != target[min(1, n - 1)]):
            continue  # a match starts on (or right before) the phrase's first word
        win = toks[i : i + n + 2]
        # longest common subsequence, remembering where the match starts and ends
        m = len(win)
        L = [[0] * (n + 1) for _ in range(m + 1)]
        for x in range(m - 1, -1, -1):
            for y in range(n - 1, -1, -1):
                L[x][y] = L[x + 1][y + 1] + 1 if win[x] == target[y] else max(L[x + 1][y], L[x][y + 1])
        k = L[0][0]
        if not k:
            continue
        x = y = 0
        first = last = None
        while x < m and y < n:
            if win[x] == target[y]:
                first = x if first is None else first
                last = x
                x += 1
                y += 1
            elif L[x + 1][y] >= L[x][y + 1]:
                x += 1
            else:
                y += 1
        r = k / n
        if r > best + 1e-9 or (abs(r - best) < 1e-9 and want_end):
            best, best_pos = r, (i + first, i + last)
    if best_pos is None or best < 0.75:
        return None
    return seq[best_pos[1]][0] if want_end else seq[best_pos[0]][0]


def _spoken(words: list[dict], w0: int, w1: int) -> str:
    """The words of a bite as they will be heard (fillers and stutters are cut in the edit)."""
    return " ".join(w["text"] for w in words[w0 : w1 + 1] if not w.get("filler") and not w.get("repeat"))


def _trim_fillers(words, w0, w1):
    while w0 < w1 and (words[w0].get("filler") or norm_token(words[w0]["text"]) in FILLERS):
        w0 += 1
    while w1 > w0 and (words[w1].get("filler") or norm_token(words[w1]["text"]) in FILLERS):
        w1 -= 1
    return w0, w1


# ------------------------------------------------------------------ normalize + validate
def _root(ctx, uid: str) -> str:
    """The first take of a line the speaker said more than once (or the unit itself)."""
    u = ctx.by_id.get(uid) or {}
    return u.get("repeat_of") or uid


def _lead_in(ctx, uids: list[str], notes: list[str], where: str) -> tuple[list[str], bool]:
    """An opening bite that leans on the sentence before it ("Unless the loan comes through late...") starts
    one sentence earlier instead, when that sentence is the same speaker's, stands on its own, isn't already
    quoted in the story and the two together still make a short hook."""
    k0 = ctx.index.get(uids[0])
    if not k0 or not _leans_back(ctx, ctx.by_id[uids[0]]):
        return uids, False
    prev = ctx.units[k0 - 1]
    lab = ((ctx.nov or {}).get("units", {}).get(prev["id"]) or {}).get("label")
    span = ctx.by_id[uids[-1]]["end"] - prev["start"]
    if (
        prev.get("reporter")
        or prev.get("speaker") != ctx.by_id[uids[0]].get("speaker")
        or prev.get("question")
        or lab == "quoted"
        or _leans_back(ctx, prev)
        or span > 1.6 * float(ctx.cfg["edit"]["hook_max_s"])
    ):
        return uids, False
    first = ctx.by_id[uids[0]]["clean"].split()[0].strip(",.")
    notes.append(
        f'{where}: the hook opened on "{first}"; it now starts one sentence earlier ("{prev["clean"]}") so it has '
        "the line it depends on"
    )
    return [prev["id"], *uids], True


def _clean_in(words: list[dict], k: int) -> bool:
    """Can a bite start at word k without clipping it? Word-timed (ASR) starts can; a caption-timed start
    can only if a pause or a dip in the audio was found there."""
    w = words[k]
    return not w.get("est") or bool(w.get("snap_start"))


def _str(v) -> str:
    return v if isinstance(v, str) else ("" if v is None else str(v))


def _int(v, default=0):
    try:
        return int(v)
    except (TypeError, ValueError):
        m = re.search(r"-?\d+", _str(v))
        return int(m.group(0)) if m else default


def normalize(data: dict, ctx: Ctx) -> tuple[list[dict], list[str], list[dict]]:
    """Resolve and check a plan. Returns (cuts, errors, angles); each cut carries its own errors in
    cut['_errors'] so valid cuts can be kept when others fail."""
    cfg = ctx.cfg
    errs: list[str] = []
    cuts: list[dict] = []
    angles_out = []
    wps = float(cfg["vo"]["words_per_second"])
    tol = float(cfg["plan"]["duration_tolerance"])
    want_mode = cfg["plan"]["mode"]
    fr = format_rules(ctx.fmt)
    if not fr["vo"]:
        want_mode = "soundbite"
    hook_title_ok = fr["hook_title"]
    angles = data.get("angles") if isinstance(data, dict) else None
    if not isinstance(angles, list) or not angles:
        return [], ['top level must be {"angles": [...]} with at least one angle'], []
    seen = set()
    for ai, ang in enumerate(angles):
        if not isinstance(ang, dict):
            errs.append(f"angles[{ai}] must be an object")
            continue
        aid = re.sub(r"[^a-z0-9]", "", _str(ang.get("id") or f"a{ai + 1}").lower()) or f"a{ai + 1}"
        angles_out.append({"id": aid, "title": _str(ang.get("title")), "why": _str(ang.get("why"))})
        cut_list = ang.get("cuts") if isinstance(ang.get("cuts"), list) else []
        if not cut_list:
            errs.append(f"angle {aid}: cuts must be a non-empty list")
        for cut in cut_list:
            cerr: list[str] = []
            if not isinstance(cut, dict):
                errs.append(f"angle {aid}: each cut must be an object")
                continue
            # the job's configured lengths are the contract: a model can only pick among them
            allowed_t = sorted({int(t) for t in cfg["plan"]["targets"]}) or [30]
            try:
                asked = round(float(cut.get("target_s")))
            except (TypeError, ValueError):
                asked = None
            target = min(allowed_t, key=lambda t: abs(t - asked)) if asked is not None else allowed_t[0]
            if asked is not None and asked != target:
                errs.append(
                    f"angle {aid}: target_s {asked} is not a requested length; the job asks for "
                    f"{allowed_t} (treated as {target}s)"
                )
            cid = f"{aid}-{target}"
            while cid in seen:
                cid += "b"
            seen.add(cid)
            where = f"cut {cid}"
            mode = _str(cut.get("mode") or ("vo_sot" if want_mode == "auto" else want_mode)).strip()
            if mode not in MODES:
                cerr.append(f"{where}: mode must be one of {sorted(MODES)}")
                mode = "vo_sot"
            if want_mode != "auto" and mode != want_mode:
                cerr.append(f"{where}: the job requires mode {want_mode!r}")
            beats_out, total, soft_pre = [], 0.0, []
            beats_in = cut.get("beats") if isinstance(cut.get("beats"), list) else []
            bmap: dict[int, int] = {}  # input beat -> output beat, so overlays follow when a beat is dropped
            beats_in, remap, fixes = _split_beats(beats_in, ctx, where)
            soft_pre += fixes
            if remap and isinstance(cut.get("overlays"), list):
                cut = {
                    **cut,
                    "overlays": [
                        {**o, "beat": remap.get(_int(o.get("beat", 0), -1), o.get("beat"))}
                        if isinstance(o, dict)
                        else o
                        for o in cut["overlays"]
                    ],
                }
            for bi, b in enumerate(beats_in):
                bw = f"{where} beat {bi}"
                if not isinstance(b, dict):
                    cerr.append(f"{bw}: must be an object")
                    continue
                btype = b.get("type")
                role = _str(b.get("role")).lower()
                if role not in ROLES:  # cosmetic: map it in code, never spend a repair round on a label
                    role = "hook" if bi == 0 else ROLE_SYNONYMS.get(role, "evidence")
                if btype == "sot":
                    if mode == "vo":
                        cerr.append(f"{bw}: mode 'vo' cannot contain soundbites")
                    uids = b.get("units") or ([b["unit"]] if b.get("unit") else [])
                    if isinstance(uids, str):
                        uids = [u.strip() for u in re.split(r"[,\s]+", uids) if u.strip()]
                    uids = [_str(u) for u in uids] if isinstance(uids, list) else []
                    if not uids or any(u not in ctx.by_id for u in uids):
                        cerr.append(f"{bw}: unknown unit id(s) {uids}")
                        continue
                    led_in = False
                    if not beats_out and not b.get("start_at"):
                        uids, led_in = _lead_in(ctx, uids, soft_pre, bw)
                    played = {_root(ctx, x) for b_ in beats_out for x in b_.get("units", [])}
                    again = [u for u in uids if _root(ctx, u) in played]
                    if again:  # the same line twice in one cut: keep the first, drop the repeat in code
                        soft_pre.append(f"{bw}: {again} already play earlier in this cut (repeat dropped)")
                        continue
                    idx = [ctx.index[u] for u in uids]
                    if idx != list(range(idx[0], idx[0] + len(idx))):
                        cerr.append(f"{bw}: units {uids} must be consecutive (one continuous soundbite)")
                        continue
                    spk = {ctx.by_id[u].get("speaker") for u in uids}
                    if len(spk) > 1:
                        cerr.append(f"{bw}: units {uids} mix speakers; use one beat per speaker")
                        continue
                    shaky = [u for u in uids if ctx.by_id[u].get("timing_uncertain")]
                    if shaky:
                        cerr.append(
                            f"{bw}: units {shaky} were not clearly heard in the audio (timing uncertain); "
                            "pick other units"
                        )
                        continue
                    garbled = [u for u in uids if ctx.by_id[u].get("unclear")]
                    if garbled:
                        cerr.append(
                            f"{bw}: units {garbled} hold caption words marked as mis-heard "
                            f"('{ctx.by_id[garbled[0]]['unclear']}'); pick other units"
                        )
                        continue
                    w0, w1 = ctx.by_id[uids[0]]["w0"], ctx.by_id[uids[-1]]["w1"]
                    # a trim phrase that isn't in the cited units is a slip, not a reason to lose the beat:
                    # play the whole unit and say so (the repair round can still tighten it)
                    if b.get("start_at"):
                        k = _find_phrase(ctx.words, w0, w1, _str(b["start_at"]), False)
                        if k is None:
                            soft_pre.append(
                                f"{bw}: start_at {b['start_at']!r} is not in {uids}; the bite starts at the "
                                "beginning of the unit (copy words exactly to trim it)"
                            )
                        else:
                            k2 = k
                            while k2 > w0 and not _clean_in(ctx.words, k2):
                                k2 -= 1  # caption timing: back to the nearest edit point the audio confirms
                            if k2 != k:
                                soft_pre.append(
                                    f"{bw}: no gap in the audio before {ctx.words[k]['text']!r}, so the bite starts "
                                    f"at {ctx.words[k2]['text']!r} instead (cutting there would clip a word)"
                                )
                            # a trim that drops "in about one in twenty of the homes we tested," turns a
                            # limited claim into a general one: start at the sentence instead
                            from .editorial import scope_words

                            s0 = k2
                            while s0 > w0 and not re.search(r"[.!?][\"')\]]*$", ctx.words[s0 - 1]["text"]):
                                s0 -= 1
                            lost = scope_words(" ".join(w["text"] for w in ctx.words[s0:k2]))
                            if lost and s0 < k2 and _clean_in(ctx.words, s0):
                                soft_pre.append(
                                    f"{bw}: start_at {b['start_at']!r} would drop {', '.join(repr(x) for x in lost)} "
                                    "from the start of the sentence; the bite starts at the sentence instead"
                                )
                                k2 = s0
                            w0 = k2
                    if b.get("end_at"):
                        k = _find_phrase(ctx.words, w0, w1, _str(b["end_at"]), True)
                        if k is None:
                            soft_pre.append(
                                f"{bw}: end_at {b['end_at']!r} is not in {uids} after start_at; the bite runs "
                                "to the end of the unit"
                            )
                        else:
                            k2 = k
                            hi = ctx.by_id[uids[-1]]["w1"]
                            while k2 < hi and ctx.words[k2].get("est") and not ctx.words[k2].get("snap_end"):
                                k2 += 1  # same for the out point: forward to one the audio confirms
                            if k2 != k:
                                soft_pre.append(
                                    f"{bw}: no gap in the audio after {ctx.words[k]['text']!r}, so the bite runs "
                                    f"to {ctx.words[k2]['text']!r}"
                                )
                            w1 = k2
                    w0, w1 = _trim_fillers(ctx.words, w0, w1)
                    if role == "hook" or not beats_out:  # an opening bite never starts on "but"/"and"/"so"
                        k = w0
                        while k < w1 - 2 and (norm_token(ctx.words[k]["text"]) in _CONJ or ctx.words[k].get("filler")):
                            k += 1
                        if k != w0 and _clean_in(ctx.words, k):
                            w0, w1 = _trim_fillers(ctx.words, k, w1)
                        elif k != w0:  # no clean edit before the next word: cutting there clips it
                            soft_pre.append(
                                f"{bw}: kept the opening {ctx.words[w0]['text']!r}; the audio runs straight into "
                                f"{ctx.words[k]['text']!r} with no gap to cut on"
                            )
                    dur = span_duration(ctx.words, w0, w1, cfg["edit"])
                    text = _spoken(ctx.words, w0, w1)
                    bmap[bi] = len(beats_out)
                    beats_out.append(
                        {
                            "type": "sot",
                            "role": role,
                            "units": uids,
                            "w0": w0,
                            "w1": w1,
                            "text": text,
                            "speaker": spk.pop(),
                            "dur": round(dur, 2),
                            "src_start": ctx.words[w0]["start"],
                        }
                    )
                    if role == "hook" and not led_in and dur > float(cfg["edit"]["hook_max_s"]):
                        j = _hook_trim(ctx, w0, w1, float(cfg["edit"]["hook_max_s"]))
                        if j is not None:  # end the hook at its last clause break that fits
                            b_ = beats_out[-1]
                            b_["w1"] = j
                            b_["dur"] = round(span_duration(ctx.words, w0, j, cfg["edit"]), 2)
                            b_["text"] = _spoken(ctx.words, w0, j)
                            b_["hook_trimmed"] = True
                            dur = b_["dur"]
                        else:
                            soft_pre.append(
                                f"{bw}: hook soundbite is {dur:.1f}s; trim it to <= "
                                f"{cfg['edit']['hook_max_s']}s with end_at (or start_at)"
                            )
                    total += dur
                elif btype == "vo":
                    if mode == "soundbite":
                        cerr.append(
                            f"{bw}: no VO in this cut"
                            + (f" (a {ctx.fmt} video: use the speakers' own words)" if not fr["vo"] else "")
                        )
                    text = re.sub(r"\s+", " ", _str(b.get("text"))).strip()
                    if not text:
                        cerr.append(f"{bw}: VO text is empty")
                        continue
                    nw = len(text.split())
                    if nw > int(cfg["vo"]["max_line_words"]):
                        cerr.append(f"{bw}: VO line has {nw} words; max {cfg['vo']['max_line_words']} (split it)")
                    raw_src = b.get("sources") or []
                    if isinstance(raw_src, str):
                        raw_src = re.split(r"[,\s]+", raw_src)
                    srcs = [_str(x).split(":")[-1].strip() for x in raw_src if _str(x).strip()]
                    bad = [x for x in srcs if ctx.source_text(x) is None]
                    if bad:
                        cerr.append(f"{bw}: unknown sources {bad}")
                    if not srcs:
                        cerr.append(f"{bw}: cite the story sentence (sNNN) or unit (uNNN) behind this VO line")
                    miss = untraced_numbers(text, [ctx.source_text(x) or "" for x in srcs])
                    if miss["untraced"]:
                        cerr.append(f"{bw}: VO numbers {miss['untraced']} are not in its cited sources {srcs}")
                    dur = nw / wps + 0.3
                    vid = f"vo{sum(1 for x in beats_out if x['type'] == 'vo') + 1}"
                    bmap[bi] = len(beats_out)
                    beats_out.append(
                        {
                            "type": "vo",
                            "role": role,
                            "id": vid,
                            "text": text,
                            "sources": srcs,
                            "dur": round(dur, 2),
                            "words": nw,
                        }
                    )
                    if nw < 5:
                        soft_pre.append(f"{bw}: a VO line under 5 words is a voice switch for nothing; merge it")
                    total += dur
                else:
                    cerr.append(f"{bw}: type must be 'sot' or 'vo'")
            if not beats_out:
                errs += [*cerr, f"{where}: no usable beats"]
                continue
            total += _finish_on_sentence(beats_out, ctx, where, cerr, soft_pre)
            # craft problems: sent back for repair, but never the reason a cut is dropped
            csoft = soft_pre + _flow_issues(where, beats_out)
            switches = sum(1 for a, b2 in itertools.pairwise(beats_out) if {a["type"], b2["type"]} == {"sot", "vo"})
            allowed = round(fr["max_voice_switches"] * max(1.0, target / 30.0))
            if fr["vo"] and switches > allowed:
                csoft.append(
                    f"{where}: the voice switches {switches} times between VO and soundbites (max {allowed} "
                    f"for {target}s); group VO lines together"
                )
            if beats_out[0]["role"] != "hook":
                cerr.append(f"{where}: the first beat must have role 'hook'")
            bare = bare_answer(ctx, beats_out[0]) if beats_out[0]["type"] == "sot" else None
            if bare:
                cerr.append(f"{where}: {bare}; open on a line that states the fact itself")
            else:
                dep = dependent_opener(ctx, beats_out, 0)
                if dep:
                    csoft.append(f"{where}: the hook {dep}; open on a line that stands on its own")
            if beats_out[0]["type"] == "sot" and any(ctx.by_id[u].get("reporter") for u in beats_out[0]["units"]):
                cerr.append(
                    f"{where}: the hook is the reporter's question ({beats_out[0]['units'][0]}); open on the "
                    "speaker's answer instead"
                )
            if not (target * (1 - tol) <= total <= target * (1 + tol)):
                msg = (
                    f"{where}: estimated {total:.1f}s but target is {target}s (allowed "
                    f"{target * (1 - tol):.0f}-{target * (1 + tol):.0f}s); "
                    + _duration_hint(ctx, beats_out, total, target)
                )
                # a near miss still makes a usable cut; far off is a different video
                (csoft if abs(total - target) <= target * tol * 1.75 else cerr).append(msg)
            # graphics are optional: a bad one is dropped (and sent back in the repair round), never the cut
            ovs, csoft_ov = [], []
            ov_in = cut.get("overlays") if isinstance(cut.get("overlays"), list) else []
            if len(bmap) != len(beats_in):
                ov_in = [
                    {**o, "beat": bmap.get(_int(o.get("beat", 0), -1), -1)}
                    if isinstance(o, dict) and o.get("type") != "hook_text"
                    else o
                    for o in ov_in
                ]
            for oi, o in enumerate(ov_in):
                ow = f"{where} overlay {oi}"
                probs = _overlay_problems(o, beats_out, ctx, hook_title_ok)
                if probs is None:  # e.g. a title card in a format that doesn't use one
                    continue
                if probs and isinstance(o, dict) and o.get("type") == "hook_text":
                    # a title that says more than the speaker: use the speaker's own words, not no title
                    hook_b = next((b for b in beats_out if b["type"] == "sot"), None)
                    alt = (
                        _speaker_amount(_str(o.get("text")), [ctx.source_text(u) or "" for u in hook_b["units"]])
                        if hook_b
                        else None
                    )
                    if alt and _overlay_problems(
                        {**o, "text": alt, "sources": hook_b["units"]}, beats_out, ctx, hook_title_ok
                    ):
                        alt = None
                    alt = alt or (_rules_title({"clean": hook_b["text"]}) if hook_b else None)
                    o_alt = {**o, "text": alt, "sources": hook_b["units"]} if alt else None
                    if o_alt and not _overlay_problems(o_alt, beats_out, ctx, hook_title_ok):
                        csoft_ov.append(
                            f"{ow}: {probs[0]}; title replaced in code with {alt!r}, in the speaker's terms"
                        )
                        o, probs = o_alt, []
                if probs:
                    csoft_ov += [f"{ow}: {x} (graphic dropped)" for x in probs]
                    continue
                t = o["type"]
                beat = _int(o.get("beat", 0), -1)
                raw_src = o.get("sources") or []
                if isinstance(raw_src, str):
                    raw_src = re.split(r"[,\s]+", raw_src)
                srcs = [_str(x).split(":")[-1].strip() for x in raw_src if _str(x).strip()]
                o2 = {
                    k: (_str(v) if k in ("text", "value", "label", "speaker") else v)
                    for k, v in o.items()
                    if k != "sources"
                }
                if t == "lower_third":
                    o2["speaker"] = beats_out[beat].get("speaker")
                ovs.append({**o2, "beat": beat, "sources": srcs})
            hook_nums = [n for o in ovs if o["type"] == "hook_text" for n in numbers_in(_str(o.get("text")))]
            if hook_nums:
                for o in [o for o in ovs if o["type"] == "stat"]:
                    vals = numbers_in(_str(o.get("value")))
                    if vals and all(any(num_match(v, h, 0.01) for h in hook_nums) for v in vals):
                        ovs.remove(o)
                        csoft_ov.append(f"{where}: stat {o.get('value')!r} repeats the title card (graphic dropped)")
            csoft += csoft_ov
            fixed = keep_qualifiers(ovs, ctx, where)
            auto_id = _auto_lower_third(beats_out, ovs, ctx)
            if auto_id:
                ovs.append(auto_id)
            if hook_title_ok and fr["hook_title"] and not any(o["type"] == "hook_text" for o in ovs):
                csoft.append(f"{where}: add a hook_text overlay (muted viewers)")
            social = cut.get("social") if isinstance(cut.get("social"), dict) else {}
            tags = (
                social.get("hashtags")
                if isinstance(social.get("hashtags"), list)
                else [x for x in re.split(r"[\s,]+", _str(social.get("hashtags"))) if x]
            )
            titles = (
                social.get("title_options")
                if isinstance(social.get("title_options"), list)
                else ([_str(social.get("title_options"))] if social.get("title_options") else [])
            )
            errs += cerr + csoft
            cuts.append(
                {
                    "schema": "s2s-cut/1",
                    "id": cid,
                    "angle": aid,
                    "title": _str(ang.get("title")),
                    "why": editor_text(_str(ang.get("why"))),
                    "target_s": target,
                    "mode": mode,
                    "format": ctx.fmt,
                    "estimate_s": round(total, 1),
                    "beats": beats_out,
                    "overlays": ovs,
                    "social": {
                        "caption": clean_caption(
                            _str(social.get("caption")),
                            (htags := clean_hashtags(tags, ctx.brand, csoft, where)),
                            ctx.brand,
                            csoft,
                            where,
                        ),
                        "hashtags": htags,
                        "title_options": [_str(x) for x in titles],
                        "cover_text": _str(social.get("cover_text")),
                    },
                    "_errors": cerr,
                    "_soft": csoft,
                    "fixes": fixed,
                }
            )
    errs += _overlap_issues(cuts, ctx)
    return cuts, errs, angles_out


_APPROX_PARTS = {"more", "less", "fewer", "than", "up", "to", "at", "least", "close", "over", "under"}


def keep_qualifiers(ovs: list[dict], ctx: Ctx, where: str) -> list[str]:
    """The speaker said "about forty percent" and the card says "40%": put the qualifier back in code
    ("About 40%") instead of holding the cut. Small models drop "about" almost every time. Returns notes."""
    from .editorial import APPROX, dropped_approximation

    notes = []
    for o in ovs:
        if o.get("type") not in ("stat", "hook_text"):
            continue
        srcs = [ctx.source_text(x) or "" for x in o.get("sources", [])]
        text = f"{o.get('value', '')} {o.get('label', '')}" if o["type"] == "stat" else _str(o.get("text"))
        hit = dropped_approximation(text, srcs)
        if not hit:
            continue
        _shown, phrase = hit
        lead = []
        for w in phrase.split():
            t = norm_token(w)
            if t in APPROX or t in (
                "more",
                "less",
                "fewer",
                "than",
                "up",
                "to",
                "at",
                "least",
                "close",
                "over",
                "under",
            ):
                lead.append(t)
            else:
                break
        q = " ".join(lead) or "about"
        lab_toks = _str(o.get("label")).split()
        in_label = (
            o["type"] == "stat"
            and not any(num_match(v, x, 0.005) for v in numbers_in(_str(o.get("value"))) for x in numbers_in(_shown))
            and any(numbers_in(t) for t in lab_toks)
        )
        if in_label:
            # the estimate is the label's number ("5,000 mph" / "to 6 mph" over "touched down at about 6"):
            # the qualifier goes there, not on the value the speaker said plainly
            k = next(i for i, t in enumerate(lab_toks) if numbers_in(t))
            old = " ".join(lab_toks)
            lab_toks.insert(k, q if k else q.capitalize())
            o["label"] = " ".join(lab_toks)
            notes.append(f'{where}: stat label {old!r} -> {o["label"]!r}: kept the speaker\'s qualifier ("{phrase}")')
            continue
        if o["type"] == "stat":
            old = _str(o.get("value"))
            compact = re.sub(r"\s*percent\b", "%", old, flags=re.I)
            new = f"{q.capitalize()} {compact}"
            if len(new) > 12:  # a stat value has to fit the card: a short form of the qualifier
                m_ = re.match(r"^([^\d]*[\d.,]+)(.*)$", compact)
                if q in ("over", "more than", "at least") and m_:
                    new = f"{m_.group(1)}+{m_.group(2)}"  # "over 20 minutes" -> "20+ minutes"
                elif q in ("under", "less than", "fewer than", "up to"):
                    new = "<" + compact
                else:
                    new = "~" + compact
            o["value"] = new
            what = f"stat {old!r} -> {new!r}"
        else:
            toks = _str(o.get("text")).split()
            k = next((i for i, t in enumerate(toks) if numbers_in(t)), None)
            if k is None:
                continue
            old = " ".join(toks)
            toks.insert(k, q if k else q.capitalize())
            o["text"] = " ".join(toks)
            what = f"title {old!r} -> {o['text']!r}"
        notes.append(f'{where}: {what}: kept the speaker\'s qualifier ("{phrase}")')
    return notes


def clean_hashtags(tags: list, brand: dict, notes: list[str], where: str) -> list[str]:
    """One of each, '#'-prefixed, and only the outlet's own list unless brand.extra_hashtags is set: a model
    adding #TransitCrisis is taking an editorial position the story didn't."""
    allowed = {str(t).lstrip("#").lower(): "#" + str(t).lstrip("#") for t in brand.get("hashtags") or []}
    out: list[str] = []
    dropped = []
    for t in tags:
        tag = "#" + re.sub(r"[^\w]", "", _str(t).lstrip("#"))
        if len(tag) < 2 or tag.lower() in (x.lower() for x in out):
            continue
        if allowed and not brand.get("extra_hashtags") and tag[1:].lower() not in allowed:
            dropped.append(tag)
            continue
        out.append(allowed.get(tag[1:].lower(), tag))
    if dropped:
        notes.append(f"{where}: hashtags {dropped} are not in brand.hashtags (dropped)")
    return out or list(allowed.values())


def clean_caption(caption: str, hashtags: list[str], brand: dict, notes: list[str], where: str) -> str:
    """Hashtags written into the post text get the same rules as the hashtag list: tags outside
    brand.hashtags are taken out, and a tag the hashtag list already carries isn't posted twice."""
    allowed = {str(t).lstrip("#").lower() for t in brand.get("hashtags") or []}
    listed = {t.lstrip("#").lower() for t in hashtags}
    seen: set[str] = set()
    dropped: list[str] = []

    def fix(m: re.Match) -> str:
        tag = m.group(1)
        key = tag.lower()
        if allowed and not brand.get("extra_hashtags") and key not in allowed:
            dropped.append("#" + tag)
            return ""
        if key in listed or key in seen:
            return ""
        seen.add(key)
        return m.group(0)

    out = re.sub(r"(?<![\w&])#(\w+)", fix, caption or "")
    out = re.sub(r"\s{2,}", " ", out).strip()
    out = re.sub(r"\s+([.,!?;:])", r"\1", out)
    if dropped:
        notes.append(f"{where}: caption hashtags {dropped} are not in brand.hashtags (taken out of the post text)")
    return out


_ID = r"[us]\d{3}"


def editor_text(text: str) -> str:
    """An angle summary is read by an editor: take out unit and sentence ids (a small model often gets
    them wrong, and the beat table already shows the real ones)."""
    # a sentence that is only a list of ids ("Uses s001, s003 for context.") says nothing to an editor
    t = re.sub(rf"\s*\((?:[^()]*\b{_ID}\b[^()]*)\)", "", text)  # "(u009, u010 NEW)"
    keep = []
    for sent in re.split(r"(?<=[.!?])\s+", t):
        ids = re.findall(rf"\b{_ID}\b", sent)
        rest = re.sub(
            rf"\b{_ID}\b|\b(and|units?|lines?|sentences?|for|from|uses?|cites?|see)\b|[,&\-\u2013]",
            " ",
            sent,
            flags=re.I,
        )
        if len(ids) >= 2 and len(rest.split()) <= 3:
            continue
        keep.append(sent)
    t = " ".join(keep)
    t = re.sub(rf"\b(?:units?\s+)?{_ID}\s*(?:[-\u2013]|to|through)\s*{_ID}\b", "these lines", t)
    t = re.sub(rf"\b(?:units?|lines?)\s+{_ID}(?:\s*(?:,|and)\s*{_ID})*\b", "these lines", t)
    t = re.sub(r"\bs\d{3}\b", "the story", t)
    t = re.sub(r"\bu\d{3}\b", "an interview line", t)
    t = re.sub(r"\b(the story|an interview line)(?:\s*(?:,|and)\s*\1)+", r"\1", t)
    # the prompt's tags are shorthand; an editor reads plain words
    for tag, plain in (
        (r"\bNEW\b", "new"),
        (r"\bCOV(?:ERED)?\b", "covered"),
        (r"\bQUOT(?:ED)?\b", "quoted"),
        (r"\bPART\b", "partly covered"),
    ):
        t = re.sub(rf"\(\s*{tag}\s*\)", "", t)
        t = re.sub(rf"\b(the|a|an) {tag} (claim|line|lines|data|material|point)", rf"\1 {plain} \2", t)
        t = re.sub(rf"(?<![A-Za-z]){tag}(?![A-Za-z])", f"{plain}", t)
    t = re.sub(r"\b(new|covered|quoted|partly covered) these lines\b", r"these \1 lines", t)
    return re.sub(r"\s+([,.;:])", r"\1", re.sub(r"\s{2,}", " ", t)).strip()


def _split_beats(beats_in: list, ctx: Ctx, where: str) -> tuple[list, dict[int, int], list[str]]:
    """Mechanical slips a small model makes, fixed in code rather than costing the angle a repair round:
    a soundbite citing units that aren't consecutive (["u009", "u012"]) becomes one beat per continuous
    run, in source order. Returns (beats, old->new index map for overlays, notes)."""
    out: list = []
    remap: dict[int, int] = {}
    notes: list[str] = []
    for bi, b in enumerate(beats_in):
        remap[bi] = len(out)
        uids = b.get("units") if isinstance(b, dict) and b.get("type") == "sot" else None
        if isinstance(uids, str):
            uids = [u.strip() for u in re.split(r"[,\s]+", uids) if u.strip()]
        if not isinstance(uids, list) or len(uids) < 2 or any(_str(u) not in ctx.index for u in uids):
            out.append(b)
            continue
        idx = sorted({ctx.index[_str(u)] for u in uids})
        runs: list[list[int]] = [[idx[0]]]
        for k in idx[1:]:
            if k == runs[-1][-1] + 1:
                runs[-1].append(k)
            else:
                runs.append([k])
        if len(runs) == 1:
            out.append({**b, "units": [ctx.units[k]["id"] for k in runs[0]]})
            continue
        for ri, run in enumerate(runs):
            nb = {**b, "units": [ctx.units[k]["id"] for k in run]}
            if ri > 0:
                nb.pop("start_at", None)
                nb["role"] = b.get("role") if b.get("role") != "hook" else "evidence"
            if ri < len(runs) - 1:
                nb.pop("end_at", None)
            out.append(nb)
        notes.append(
            f"{where} beat {bi}: units {[_str(u) for u in uids]} are not one continuous soundbite; split into "
            f"{len(runs)} beats in source order"
        )
    return out, (remap if len(out) != len(beats_in) else {}), notes


_REPLY = {"yes", "no", "yeah", "yep", "nope", "honestly", "absolutely", "definitely", "sure", "not", "right"}


def bare_answer(ctx, beat: dict) -> str | None:
    """A hook that is only a reply ("Honestly, no, not yet.") means nothing without the question before it."""
    if beat.get("type") != "sot" or not beat.get("units"):
        return None
    u = ctx.by_id.get(beat["units"][0])
    k = ctx.index.get(beat["units"][0])
    if not u or k is None or k == 0:
        return None
    prev = ctx.units[k - 1]
    if not prev.get("reporter") or not prev["clean"].rstrip().endswith("?"):
        return None
    toks = [norm_token(t) for t in beat.get("text", u["clean"]).split() if norm_token(t)]
    if len(toks) <= 6 and ((toks[:1] and toks[0] in _REPLY) or u.get("n_content", 9) < 3):
        return f'the hook "{beat.get("text", u["clean"])}" only answers the reporter\'s question ({prev["id"]})'
    return None


# a sentence that opens on one of these only makes sense after the line it answers or continues
DEPENDENT_OPENERS = {
    "yes",
    "no",
    "yeah",
    "yep",
    "nope",
    "unless",
    "because",
    "which",
    "and",
    "or",
    "except",
    "although",
    "though",
}


# pronouns that need a name or noun said earlier; a hook that opens on one never says who it means
_REFERRING = {"they", "them", "those", "these", "he", "she", "him", "her", "their", "his"}


def dependent_opener(ctx, beats: list[dict], bi: int) -> str | None:
    """Beat `bi` opens on "Yes, but...", "Unless we hire...", "Because..." and the line it depends on is not
    the beat right before it. Returns the problem, naming the missing line."""
    b = beats[bi]
    if b.get("type") != "sot" or not b.get("units"):
        return None
    k0 = ctx.index.get(b["units"][0])
    if k0 is None or k0 == 0:
        return None
    u0 = ctx.units[k0]
    if b.get("w0", u0["w0"]) != u0["w0"]:
        return None  # the bite already starts past the opener
    raw = (b.get("text") or u0["clean"]).split()
    toks = [norm_token(t) for t in raw]
    toks = [t for t in toks if t]
    if not toks:
        return None
    opener = raw[0].strip(",.;:")
    if toks[0] not in DEPENDENT_OPENERS:
        # a hook that leans on a pronoun ("Most of them come in on foot") never says who it is about
        if bi != 0:
            return None
        k = next((i for i, t in enumerate(toks[:4]) if t in _REFERRING), None)
        if k is None or any(w[:1].isupper() for w in raw[1:k]):
            return None
        opener = " ".join(x.strip(",.;:") for x in raw[: k + 1])
    prev = beats[bi - 1] if bi > 0 else None
    if prev and prev.get("type") == "sot" and prev.get("units") and ctx.index.get(prev["units"][-1]) == k0 - 1:
        return None
    before = ctx.units[k0 - 1]
    if before.get("reporter") and before["clean"].rstrip().endswith("?"):
        q = before["clean"]
        return f'opens on "{opener}", which answers the reporter\'s question "{q}" that the cut leaves out'
    return f'opens on "{opener}", which depends on the sentence before it ("{before["clean"]}") that the cut leaves out'


def _leans_back(ctx, u: dict) -> bool:
    """Unit u, played on its own, opens on a word that needs the line before it ("Yes, but...")."""
    return bool(dependent_opener(ctx, [{"type": "sot", "units": [u["id"]], "w0": u["w0"]}], 0))


def _overlap_issues(cuts: list[dict], ctx: Ctx, soft: float = 0.3, hard: float = 0.6) -> list[str]:
    """Angles must be different stories: flag a cut that reuses much of another angle's soundbites.
    Over `soft` (share of the smaller cut's soundbite time) it goes back for repair; over `hard` the later
    cut is dropped unless the repair fixes it."""

    def dur(uid: str) -> float:
        u = ctx.by_id.get(uid) or {}
        return float(u.get("dur_tight", u.get("dur", 0.0)) or 0.0)

    def units(c: dict) -> set[str]:
        return {u for b in c["beats"] if b["type"] == "sot" for u in b["units"]}

    out = []
    for i, a in enumerate(cuts):
        for b in cuts[i + 1 :]:
            if a["angle"] == b["angle"]:
                continue  # the same angle at two lengths is meant to share material
            ua, ub = units(a), units(b)
            shared = ua & ub
            if not shared:
                continue
            base = min(sum(dur(u) for u in ua), sum(dur(u) for u in ub)) or 1.0
            share = sum(dur(u) for u in shared) / base
            if share <= soft:
                continue
            msg = (
                f"cut {b['id']}: {share:.0%} of its soundbite time ({', '.join(sorted(shared))}) is also in "
                f"{a['id']}; angles must be different stories, so pick other units for one of them"
            )
            out.append(msg)
            (b["_errors"] if share > hard else b["_soft"]).append(msg)
    return out


def _auto_lower_third(beats_out: list[dict], ovs: list[dict], ctx: Ctx) -> dict | None:
    """Every named on-camera speaker gets a name tag on their first soundbite, whether or not the plan
    asked for one: an unidentified speaker is a standards miss, not a style choice."""
    first = next((i for i, b in enumerate(beats_out) if b["type"] == "sot"), None)
    if first is None:
        return None
    spk = beats_out[first].get("speaker")
    info = speaker_info(spk, ctx.brand)
    if not info or not info.get("name") or info.get("is_reporter"):
        return None
    if any(o["type"] == "lower_third" and o.get("speaker") == spk for o in ovs):
        return None
    return {"type": "lower_third", "beat": first, "speaker": spk, "sources": [], "auto": True}


def _overlay_problems(o, beats_out: list[dict], ctx: Ctx, hook_title_ok: bool) -> list[str] | None:
    """What is wrong with one planned graphic ([] = fine, None = silently not used)."""
    if not isinstance(o, dict):
        return ["must be an object"]
    t = o.get("type")
    if t not in OVERLAYS:
        return [f"type must be one of {sorted(OVERLAYS)}"]
    if t == "hook_text" and not hook_title_ok:
        return None
    beat = _int(o.get("beat", 0), -1)
    if not 0 <= beat < len(beats_out):
        return [f"beat {o.get('beat')!r} out of range (0-{len(beats_out) - 1})"]
    raw_src = o.get("sources") or []
    if isinstance(raw_src, str):
        raw_src = re.split(r"[,\s]+", raw_src)
    srcs = [_str(x).split(":")[-1].strip() for x in raw_src if _str(x).strip()]
    text = _str(o.get("text")).strip()
    n = len(text.split())
    limits = {
        "subject": (1, 6, "subject must be 1-6 words (what is on screen, e.g. '2026 Honda Accord')"),
        "hook_text": (1, 7, "hook_text must be 1-7 words"),
        "label": (1, 3, "label must be 1-3 words"),
        "context": (1, 14, "context must be 1-14 words"),
    }
    if t in limits and not limits[t][0] <= n <= limits[t][1]:
        return [limits[t][2]]
    if t == "stat":
        text = f"{_str(o.get('value'))} {_str(o.get('label'))}".strip()
        if not numbers_in(_str(o.get("value"))):
            return ["stat value must contain a number (use stat only when a number carries the story)"]
    if t == "lower_third":
        bt = beats_out[beat]
        if bt["type"] != "sot":
            return [f"a lower third must sit on a soundbite beat (beat {beat} is {bt['type']})"]
        same = _str(o.get("speaker")).strip().lower() == _str(bt.get("speaker")).strip().lower() or (
            speaker_info(o.get("speaker"), ctx.brand) is not None
            and speaker_info(o.get("speaker"), ctx.brand) is speaker_info(bt.get("speaker"), ctx.brand)
        )
        if o.get("speaker") and not same:
            return [f"lower third names {o['speaker']!r} but beat {beat} is {bt.get('speaker')!r} speaking"]
        return []
    out = []
    if not srcs:
        out.append("cite sources for on-screen text")
    bad = [x for x in srcs if ctx.source_text(x) is None]
    if bad:
        out.append(f"unknown sources {bad}")
    if srcs and not bad and currency_mismatch(text, [ctx.source_text(x) or "" for x in srcs]):
        out.append(f"{text.strip()!r} has a currency sign but its source isn't money")
    miss = untraced_numbers(text, [ctx.source_text(x) or "" for x in srcs])
    if miss["untraced"]:
        # models often cite the unit next to the right one: look in this cut's soundbites and their neighbours
        near: list[str] = []
        for b in beats_out:
            if b["type"] != "sot":
                continue
            for u in b["units"]:
                k = ctx.index.get(u) if getattr(ctx, "index", None) else None
                for j in [k - 1, k, k + 1] if k is not None else []:
                    if 0 <= j < len(ctx.units) and ctx.units[j]["id"] not in near:
                        near.append(ctx.units[j]["id"])
        hit = [u for u in near if not untraced_numbers(text, [ctx.source_text(u) or ""])["untraced"]]
        if hit:
            o["sources"] = hit[:1]
            srcs = hit[:1]
        else:
            out.append(f"numbers {miss['untraced']} not found in cited sources {srcs}")
    if not out and t in ("stat", "hook_text", "context", "label", "subject"):
        from .editorial import _AMOUNT_DRIFT, card_issues, dropped_approximation, qualifier_drift

        st = [ctx.source_text(x) or "" for x in srcs]
        card = {
            **o,
            "type": t,
            "text": _str(o.get("text")),
            "value": _str(o.get("value")),
            "label": _str(o.get("label")),
        }
        if not dropped_approximation(text, st):  # a dropped "about" is put back in code, not sent for repair
            out += [p for sev, p, _fix in card_issues(card, st) if sev == "block"]
        if t == "hook_text":  # the editorial check holds a title that says "most" or "free" its sources don't
            drift = qualifier_drift(text, st)
            if drift:
                out.append(
                    f'title card "{text}" says {", ".join(repr(d) for d in drift)} but its sources don\'t'
                    + ("; keep the speaker's own amount" if set(drift) & _AMOUNT_DRIFT else "")
                )
    if t == "stat" and not out:
        value = _str(o.get("value")).strip()
        if len(value) > 12:
            out.append(
                f"stat value {value!r} is too long for a stat card; keep the value to the number and its unit "
                "(e.g. '12 min', '$4.2M', '40%') and put the rest in label"
            )
        # the number on screen must be the one being heard: put the card on the beat that says it
        heard = [u for u in srcs if u.startswith("u")]
        home = [i for i, b in enumerate(beats_out) if b["type"] == "sot" and set(heard) & set(b["units"])]
        if heard and not home:
            out.append(
                f"stat cites {heard} but no soundbite in this cut plays it; a stat card must sit on the bite that "
                "says the number"
            )
        elif home and beat not in home:
            o["beat"] = home[0]
    return out


def _hook_trim(ctx: Ctx, w0: int, w1: int, max_s: float) -> int | None:
    """Last word of a long hook where it can stop: a sentence or clause break (or a pause) inside max_s,
    at least 2.5 s in, and not right before a word that would qualify it ("but", "unless", "not")."""
    from .editorial import COND
    from .textnorm import NEGATIONS, QUALIFIERS

    words = ctx.words
    best = None
    for j in range(w0 + 3, w1):
        d = span_duration(words, w0, j, ctx.cfg["edit"])
        if d > max_s:
            break
        if d < 2.5:
            continue
        brk = re.search(r"[.!?,;:]$", words[j]["text"]) or words[j + 1]["start"] - words[j]["end"] >= 0.3
        nxt = norm_token(words[j + 1]["text"])
        if (
            brk
            and nxt not in QUALIFIERS
            and nxt not in NEGATIONS
            and nxt not in COND
            and norm_token(words[j]["text"]) not in _END_STOP
        ):
            score = (2 if re.search(r"[.!?]$", words[j]["text"]) else 1, d)
            if best is None or score > best[0]:
                best = (score, j)
    return best[1] if best else None


def _punctuated(words: list[dict]) -> bool:
    if not words:
        return False
    n = sum(1 for w in words if re.search(r"[.!?]$", w.get("text", "")))
    return n >= max(2, len(words) // 40)


def _finish_on_sentence(beats: list[dict], ctx: Ctx, where: str, cerr: list[str], soft: list[str]) -> float:
    """The last soundbite must finish its thought: extend it to the end of its sentence (up to 3 s, same
    speaker). If ASR punctuation gives no sentence end nearby, a bite that ends on a complete phrase
    (a pause or the speaker stopping) is accepted with a note; one that ends on a dangling word
    ("the", "of", "and"...) is rejected. Returns the added duration."""
    if not beats or beats[-1]["type"] != "sot" or not _punctuated(ctx.words):
        return 0.0
    b = beats[-1]
    words = ctx.words
    if re.search(r"[.!?][\"')\]]*$", words[b["w1"]]["text"]):
        return 0.0
    j = b["w1"]
    while (
        j + 1 < len(words)
        and words[j + 1].get("speaker") == words[b["w1"]].get("speaker")
        and words[j + 1]["end"] - words[b["w1"]]["end"] <= 3.0
    ):
        j += 1
        if re.search(r"[.!?][\"')\]]*$", words[j]["text"]):
            old = b["dur"]
            b["w1"] = j
            b["dur"] = round(span_duration(words, b["w0"], j, ctx.cfg["edit"]), 2)
            b["text"] = _spoken(words, b["w0"], j)
            b["extended_to_sentence_end"] = True
            return b["dur"] - old
    tail = " ".join(w["text"] for w in words[max(b["w0"], b["w1"] - 4) : b["w1"] + 1])
    last = norm_token(words[b["w1"]]["text"])
    nxt = words[b["w1"] + 1] if b["w1"] + 1 < len(words) else None
    gap = (nxt["start"] - words[b["w1"]]["end"]) if nxt else 9.0
    raw_last = words[b["w1"]]["text"].strip()
    dangling = (
        last in _DANGLING
        or (last.endswith("'s") and last != "it's")
        or _neg(last)
        or raw_last.endswith("-")
        or raw_last in ("-", "--", "—")
    )  # a cut-off word ("f-")
    if dangling:  # step back to the last phrase end inside the bite (at most 4 s back)
        for j in range(b["w1"] - 1, b["w0"] + 2, -1):
            if words[b["w1"]]["end"] - words[j]["end"] > 4.0:
                break
            lj = norm_token(words[j]["text"])
            if words[j]["text"].strip().endswith("-") or not lj:
                continue
            ok_end = re.search(r"[.!?,;:]$", words[j]["text"]) or words[j + 1]["start"] - words[j]["end"] >= 0.3
            if ok_end and lj not in _DANGLING and not _neg(lj) and norm_token(words[j + 1]["text"]) not in _CONJ_QUAL:
                old, old_last = b["dur"], words[b["w1"]]["text"]
                b["w1"] = j
                b["dur"] = round(span_duration(words, b["w0"], j, ctx.cfg["edit"]), 2)
                b["text"] = _spoken(words, b["w0"], j)
                b["trimmed_to_phrase_end"] = True
                soft.append(
                    f"{where}: the last soundbite ended on {old_last!r}; trimmed back to "
                    f'"...{" ".join(w["text"] for w in words[max(b["w0"], j - 4) : j + 1])}"'
                )
                return b["dur"] - old
    if dangling:
        cerr.append(
            f'{where}: the cut ends mid-sentence ("...{tail}"); end the last soundbite where a sentence '
            "ends (or pick a different button)"
        )
    elif gap < 0.35 and nxt.get("speaker") == words[b["w1"]].get("speaker"):
        soft.append(
            f'{where}: the last soundbite may stop mid-sentence ("...{tail}"); prefer ending where a sentence ends'
        )
    return 0.0


_CONJ = {"but", "and", "so", "because", "or", "plus", "also", "then"}
_CONJ_QUAL = {"but", "unless", "except", "although", "though", "however", "only", "until", "not", "never"}


def _flow_issues(where: str, beats: list[dict]) -> list[str]:
    """A hook that opens on a conjunction, and VO that just restates the soundbite beside it."""
    out = []
    for i, b in enumerate(beats):
        if b["type"] == "sot" and b["role"] == "hook":
            first = norm_token((b["text"].split() or [""])[0])
            if first in _CONJ:
                out.append(f"{where} beat {i}: the hook opens on {first!r}; start the bite after it (start_at)")
        if b["type"] != "vo":
            continue
        hit = None
        for sent in split_sentences(b["text"]) or [b["text"]]:
            vs = _gist(sent)
            if len(vs) < 4:
                continue
            for j in (i - 1, i + 1):
                if (
                    0 <= j < len(beats)
                    and beats[j]["type"] == "sot"
                    and len(vs & _gist(beats[j]["text"])) / len(vs) >= 0.5
                ):
                    hit = j
                    break
            if hit is not None:
                break
        if hit is not None:
            out.append(
                f"{where} beat {i}: this VO repeats the soundbite in beat {hit}; VO must add what the "
                "subject doesn't say (context or a fact from the story, a transition) or be dropped"
            )
    return out


def _gist(text: str) -> set:
    """Content stems with numbers normalized, so '240' and 'two hundred forty' match."""
    from .textnorm import NUMWORDS

    words = {t for t in content_stems(text) if t not in NUMWORDS and not re.match(r"^\d", t)}
    return words | {f"#{n:g}" for n in numbers_in(text)}


def _soft_weight(note: str) -> float:
    """How much a craft note costs when picking the best of several model rounds: a cut outside the allowed
    length is a worse edit than a dropped graphic, which is worse than a hashtag the code already removed."""
    n = note.lower()
    if "but target is" in n or "too long" in n or "short:" in n:
        return 4.0
    if "angles must be different" in n or "the hook opens on" in n:
        return 3.0
    if "graphic dropped" in n or "hook_text" in n:
        return 1.0
    if "hashtag" in n:
        return 0.1
    return 0.5


def _plan_score(result) -> float:
    cuts = result[0]
    good = [c for c in cuts if not c["_errors"]]
    return 10 * len(good) - sum(_soft_weight(x) for c in good for x in (c.get("_soft") or []))


def _duration_hint(ctx: Ctx, beats: list[dict], total: float, target: int) -> str:
    """Concrete fix for the model: which unused units would fill the gap, or which beats to cut."""
    if total < target:
        need = target - total
        used = {u for b in beats if b["type"] == "sot" for u in b["units"]}
        nov = (ctx.nov or {}).get("units", {})
        cands = [
            u
            for u in ctx.units
            if u["id"] not in used
            and not u.get("reporter")
            and not u.get("repeat_of")
            and not u.get("unclear")
            and u["n_content"] >= 3
            and not u.get("timing_uncertain")
        ]
        scores = getattr(ctx, "scores", {})
        cands.sort(key=lambda u: (nov.get(u["id"], {}).get("label") != "new", -scores.get(u["id"], 0)))
        # presenter/montage keep the speaker's order: first offer the sentence after (or before) a chosen bite
        ext, got = [], 0.0
        if not format_rules(ctx.fmt)["reorder_body"] or not format_rules(ctx.fmt)["vo"]:
            idx = getattr(ctx, "index", {}) or {}
            for bi, b in enumerate(beats):
                if b["type"] != "sot" or got >= need:
                    continue
                k = idx.get(b["units"][-1])
                nxt = ctx.units[k + 1] if k is not None and k + 1 < len(ctx.units) else None
                if (
                    nxt
                    and nxt["id"] not in used
                    and nxt.get("speaker") == b.get("speaker")
                    and not nxt.get("timing_uncertain")
                    and nxt["id"] in {u["id"] for u in cands}
                ):
                    d = nxt.get("dur_tight", nxt["dur"])
                    ext.append(f"beat {bi} + {nxt['id']} ({d:.1f}s)")
                    used.add(nxt["id"])
                    got += d
        pick = []
        for u in cands:
            if got >= need:
                break
            if u["id"] in used:
                continue
            d = u.get("dur_tight", u["dur"])
            pick.append(f"{u['id']} ({d:.1f}s)")
            got += d
        vo_ok = format_rules(ctx.fmt)["vo"] and (ctx.cfg.get("plan") or {}).get("mode", "auto") != "soundbite"
        parts = []
        if ext:
            parts.append("extend soundbites into the next sentence: " + ", ".join(ext[:4]))
        if pick:
            parts.append("add soundbites such as " + ", ".join(pick[:6]) + (" or more VO lines" if vo_ok else ""))
        return f"about {need:.0f}s short: " + "; or ".join(parts or ["add soundbites"]) + "; keep beats in source order"
    over = total - target
    longest = sorted((b for b in beats), key=lambda b: -b["dur"])[:3]
    return f"about {over:.0f}s too long: drop or trim (end_at/start_at) beats such as " + ", ".join(
        f"beat {beats.index(b)} ({b['dur']:.1f}s)" for b in longest
    )


def fill_short_cuts(data: dict, ctx: Ctx) -> dict[str, list[str]]:
    """After the last repair round, a cut that still runs under its allowed length gets unused NEW lines
    added in code, in source order, instead of shipping short. Only lines no other cut uses, that stand on
    their own and that keep the cut inside its allowed range. Changes `data` in place; returns notes by
    cut id."""
    if not isinstance(data, dict) or not isinstance(data.get("angles"), list):
        return {}
    cuts, _errs, _ = safe_normalize(data, ctx)
    raw = [c for a in data["angles"] if isinstance(a, dict) for c in (a.get("cuts") or []) if isinstance(c, dict)]
    if len(raw) != len(cuts):
        return {}
    tol = float(ctx.cfg["plan"]["duration_tolerance"])
    nov = (ctx.nov or {}).get("units", {})
    idx = getattr(ctx, "index", None) or {u["id"]: i for i, u in enumerate(ctx.units)}
    # lines in cuts that will ship (a cut that still fails validation is dropped, so its lines are free)
    used_all = {u for c in cuts if not c["_errors"] for b in c["beats"] if b["type"] == "sot" for u in b["units"]}
    notes: dict[str, list[str]] = {}
    for c, rc in zip(cuts, raw, strict=True):
        tgt = float(c["target_s"])
        lo, hi = tgt * (1 - tol), tgt * (1 + tol)
        total = float(c["estimate_s"])
        other = [e for e in c["_errors"] if "but target is" not in e]  # too short is what this fixes
        if other or total >= lo or not isinstance(rc.get("beats"), list) or not rc["beats"]:
            continue
        mine = {u for b in c["beats"] if b["type"] == "sot" for u in b["units"]}
        cands = [
            u
            for u in ctx.units
            if u["id"] not in used_all | mine
            and not u.get("reporter")
            and u.get("n_content", 0) >= 3
            and not u.get("timing_uncertain")
            and not u.get("repeat_of")
            and not u.get("unclear")
            and _root(ctx, u["id"]) not in {_root(ctx, x) for x in used_all | mine}
            and (not ctx.story or (nov.get(u["id"]) or {}).get("label") == "new")
            and not _leans_back(ctx, u)
        ]
        trial = json.loads(json.dumps(rc))
        added: list[str] = []
        for u in sorted(cands, key=lambda u: idx[u["id"]]):
            if total >= lo:
                break
            d = float(u.get("dur_tight", u["dur"]))
            if total + d > hi:
                continue
            k = idx[u["id"]]
            beats = trial["beats"]
            pos = len(beats)
            for bi in range(1, len(beats)):
                b = beats[bi]
                first = (b.get("units") or [None])[0] if isinstance(b, dict) else None
                if first in idx and idx[first] > k:
                    pos = bi
                    break
            beats.insert(pos, {"type": "sot", "role": "evidence", "units": [u["id"]]})
            for o in trial.get("overlays") or []:
                if isinstance(o, dict) and o.get("type") != "hook_text" and _int(o.get("beat", 0), -1) >= pos:
                    o["beat"] = _int(o["beat"]) + 1
            added.append(f"{u['id']} ({d:.1f}s)")
            total += d
        if not added:
            continue
        before = dict(rc)
        rc.clear()
        rc.update(trial)
        new = safe_normalize(data, ctx)[0]
        nc = next((x for x in new if x["id"] == c["id"]), None)
        if nc is None or not lo <= nc["estimate_s"] <= hi or len(nc["_errors"]) > len(other):
            rc.clear()
            rc.update(before)
            continue
        used_all |= {a.split()[0] for a in added}
        notes[c["id"]] = [
            f"cut {c['id']}: ran {c['estimate_s']:.0f}s against an allowed {lo:.0f}-{hi:.0f}s after the repair "
            f"rounds; added unused NEW lines {', '.join(added)} in source order (now {nc['estimate_s']:.0f}s)"
        ]
    return notes


def safe_normalize(data, ctx):
    try:
        return normalize(data, ctx)
    except Exception as e:  # never let malformed model output crash the stage
        return [], [f"plan structure invalid ({type(e).__name__}: {e}); follow the schema exactly"], []


# ------------------------------------------------------------------ entry
def feasible_targets(ctx: Ctx) -> tuple[list[int], str]:
    """Drop targets the video can't fill with soundbites (always keep the shortest)."""
    p = ctx.cfg["plan"]
    targets = sorted({int(t) for t in p["targets"]})
    mode = p.get("mode", "auto")
    if mode == "vo" or not targets:
        return targets, ""
    sot_share = 1.0 if mode == "soundbite" else 0.7
    avail = sum(
        u.get("dur_tight", u["dur"])
        for u in ctx.units
        if u["n_content"] >= 3 and not u.get("reporter") and not u.get("timing_uncertain")
    )
    limit = float(p.get("max_speech_share", p.get("max_interview_share", 0.6))) * avail
    keep = [t for t in targets if sot_share * t <= limit] or targets[:1]
    skipped = [t for t in targets if t not in keep]
    note = f"skipped {skipped}s cuts: the video has about {avail:.0f}s of usable soundbites" if skipped else ""
    return keep, note


def make_plan(ctx: Ctx) -> dict:
    keep, skip_note = feasible_targets(ctx)
    if skip_note:
        log(f"  {skip_note}")
        ctx.cfg = {**ctx.cfg, "plan": {**ctx.cfg["plan"], "targets": keep}}
    result = _make_plan(ctx)
    if skip_note:
        result["warnings"] = [skip_note, *list(result.get("warnings") or [])]
    return result


def _make_plan(ctx: Ctx) -> dict:
    cfg = ctx.cfg
    nw = float(cfg["plan"]["novelty_weight"])
    scores = {
        u["id"]: hook_score(u, ctx.novelty(u["id"]) if ctx.story else None, nw if ctx.story else 0.0) for u in ctx.units
    }
    ctx.scores = scores
    fallback_reason = ""
    if ctx.llm is not None and ctx.llm.available:
        system, user = plan_prompt(ctx.units, ctx.nov, ctx.story, cfg, scores, speakers_line(ctx), ctx.fmt)
        data = None
        try:
            data = ctx.llm.json(
                "plan",
                system,
                user,
                validate=lambda d: safe_normalize(d, ctx)[1],
                score=lambda d: _plan_score(safe_normalize(d, ctx)),
            )
        except LLMError as e:
            data = getattr(e, "data", None)
            fallback_reason = str(e)
        if data is not None:
            filled = fill_short_cuts(data, ctx)
            for msg in (m for ms in filled.values() for m in ms):
                log(f"  {msg}")
            cuts, errs, angles = safe_normalize(data, ctx)
            good = [c for c in cuts if not c["_errors"]]
            why = {c["id"]: _first_error(c["_errors"]) for c in cuts if c["_errors"]}
            if good:
                dropped = list(why)
                for c in good:
                    c.pop("_errors", None)
                    notes = (c.pop("_soft", None) or []) + (c.pop("fixes", None) or []) + filled.get(c["id"], [])
                    if notes:
                        c["plan_notes"] = notes
                warn = errs + [f"dropped cut {k}: {v}" for k, v in why.items()]
                if dropped:
                    log(
                        f"  kept {len(good)} valid model cut{'s' if len(good) != 1 else ''}; dropped "
                        + "; ".join(f"{k} ({v})" for k, v in why.items())
                    )
                extra = _rules_backfill(ctx, scores, good)
                for c in extra:
                    log(f"  added rules-planned cut {c['id']} from unused lines (the model's angle was dropped)")
                if dropped and not extra and len({c["angle"] for c in good}) < int(cfg["plan"]["angles"]):
                    log("  no rules-planned replacement: the lines no kept cut uses are too few for another angle")
                return {"source": "llm", "angles": angles, "cuts": good + extra, "warnings": warn, "raw": data}
        if not fallback_reason:
            fallback_reason = "every cut the model planned failed validation: " + "; ".join(
                (safe_normalize(data, ctx)[1] if data is not None else [])[:3]
            )
        if cfg["llm"].get("require"):
            raise S2SError(
                f"the {ctx.llm.label} planner produced no usable cuts ({fallback_reason[:300]}). Nothing was "
                "rendered. Fix the backend, or add --allow-fallback to accept rules-only cuts (not air-ready)."
            )
        log(f"  planner LLM produced no usable cuts ({fallback_reason[:200]}); using the rules-only planner")
    data = heuristic_plan(ctx, scores)
    cuts, errs, angles = safe_normalize(data, ctx)
    for c in cuts:
        c.pop("_errors", None)
        c.pop("_soft", None)
        if c.get("fixes"):
            c["plan_notes"] = c.pop("fixes")
        c.pop("fixes", None)
    return {
        "source": "heuristic",
        "angles": angles,
        "cuts": cuts,
        "warnings": errs,
        "raw": data,
        "fallback_reason": fallback_reason,
    }


def _first_error(errs: list[str]) -> str:
    """The first validation error, without the 'cut a2-30 beat 1:' prefix, short enough for one log line."""
    e = re.sub(r"^cut [\w-]+(?: (?:beat|overlay) \d+)?: ", "", errs[0]) if errs else "invalid"
    e = e.split("; ")[0]
    return e if len(e) <= 110 else e[:107].rsplit(" ", 1)[0] + "..."


def _rules_backfill(ctx: Ctx, scores: dict, good: list[dict]) -> list[dict]:
    """The model's plan lost an angle in validation: plan the missing angle by rules from lines no kept cut
    uses, so the editor gets a second option (labelled rules-planned) instead of nothing."""
    want = int(ctx.cfg["plan"]["angles"])
    have = sorted({c["angle"] for c in good})
    if len(have) >= want or not good:
        return []
    used = {_root(ctx, u) for c in good for b in c["beats"] if b["type"] == "sot" for u in b["units"]}
    data = heuristic_plan(ctx, scores, exclude=used, max_angles=want - len(have))
    n = max((int(a[1:]) for a in have if a[1:].isdigit()), default=0)
    for a in data.get("angles", []):
        n += 1
        a["id"] = f"a{n}"
    cuts, _errs, _ = safe_normalize(data, ctx)
    out = []
    for c in cuts:
        if c["_errors"]:
            continue
        c.pop("_errors", None)
        c.pop("_soft", None)
        notes = c.pop("fixes", None) or []
        c["planned_by"] = "rules"
        c["plan_notes"] = ["the model's second angle failed validation; this cut was planned by rules", *notes]
        out.append(c)
    return out


def speakers_line(ctx: Ctx) -> str:
    parts = []
    for s in ctx.speakers:
        info = speaker_info(s, ctx.brand)
        if info:
            parts.append(
                f"{s} = {info.get('name')} ({info.get('title', '')})"
                + (" [reporter]" if info.get("is_reporter") else "")
            )
        else:
            parts.append(f"{s} = unnamed")
    return "; ".join(parts) or "single unlabeled speaker"


# ------------------------------------------------------------------ rules-only planner
_END_STOP = {
    "the",
    "a",
    "an",
    "our",
    "of",
    "to",
    "in",
    "at",
    "for",
    "with",
    "and",
    "but",
    "your",
    "my",
    "is",
    "was",
    "that",
    "which",
    "we",
    "i",
    "it",
    "their",
    "his",
    "her",
    "on",
    "by",
    "from",
}
# a sentence can't stop on these ("...charge it kind of as", "...the best part is the")
_DANGLING = (
    _END_STOP
    | {
        "as",
        "so",
        "like",
        "than",
        "or",
        "if",
        "because",
        "about",
        "into",
        "kind",
        "sort",
        "gonna",
        "going",
        "wanna",
        "want",
        "just",
        "really",
        "very",
        "more",
        "most",
        "are",
        "were",
        "be",
        "been",
        "have",
        "has",
        "had",
        "will",
        "would",
        "can",
        "could",
        "should",
        "this",
        "these",
        "those",
        "you're",
        "they're",
        "we're",
        "i'm",
        "it's",
        "that's",
        "there's",
        "here's",
        "what's",
        "where",
        "when",
        "how",
        "why",
        "what",
        "who",
        "our",
        "its",
        "an",
        "some",
        "any",
        "every",
        "each",
        "no",
        "not",
        "quite",
        "pretty",
        "super",
        "even",
        "also",
        "then",
        "plus",
        "get",
        "got",
        "gets",
    }
) - {"it", "that", "which"}


def _neg(t: str) -> bool:
    from .textnorm import NEGATIONS

    return t in NEGATIONS or t.endswith("n't") or t in ("unless", "except", "only")


def _hook_text(u: dict) -> str:
    ws = [w for w in u["clean"].split() if norm_token(w) not in FILLERS]
    while len(ws) > 4 and norm_token(ws[0]) in ("and", "so", "but", "well", "yeah", "look", "honestly", "frankly"):
        ws = ws[1:]
    # never cut through a number: if the 7-word prefix ends inside one, slide the window to end after it
    norm = [norm_token(w) for w in ws]
    run_end = None
    for k, t in enumerate(norm[:12]):
        if _is_num(t) and (k + 1 >= len(norm) or not _is_num(norm[k + 1])):
            run_end = k
            if any(_is_num(x) for x in norm[max(0, k - 1) : k + 1]) and k >= 6:
                break
    if run_end is not None and run_end >= 6:
        end = min(len(ws), run_end + 2)  # keep the noun after the number ("4,000 units")
        start = max(0, end - 7)
        if any(_neg(t) for t in norm[:start]):
            ws = ws[: min(len(ws), 12)]  # never slide past a negation ("will not tow more than...")
        else:
            ws = ws[start:end]
    out = []
    limit = 9 if any(_neg(norm_token(w)) for w in ws[:9]) else 7
    # "Nobody loses a job, but about twelve staff will lose shifts": the clause after "but" is the news, and
    # a title that stops at the comma says the opposite of the bite
    turn = next(
        (k for k in range(min(len(ws) - 3, 12)) if re.search(r",$", ws[k]) and norm_token(ws[k + 1]) == "but"), None
    )
    if turn is not None:
        ws = ws[turn + 2 :]
        ws[0] = ws[0][:1].upper() + ws[0][1:]
        limit = 9 if any(_neg(norm_token(w)) for w in ws[:9]) else 7
    for w in ws:
        out.append(w)
        if len(out) >= limit or (len(out) >= 4 and re.search(r"[,.;:!?]$", w)):
            break
    # never end inside a number: finish it (up to 12 words) or stop before it
    k = len(out)
    while k < len(ws) and out and _is_num(norm_token(out[-1])) and _is_num(norm_token(ws[k])) and len(out) < 12:
        out.append(ws[k])
        k += 1
    if out and k < len(ws) and _is_num(norm_token(out[-1])) and _is_num(norm_token(ws[k])):
        while out and _is_num(norm_token(out[-1])):
            out.pop()
    elif out and _is_num(norm_token(out[-1])) and k < len(ws) and len(out) < 12 and not _is_num(norm_token(ws[k])):
        out.append(ws[k])  # the unit after the number ("pounds")
    while len(out) > 3 and norm_token(out[-1]) in _END_STOP:
        out.pop()
    return re.sub(r"[,;:]$", "", " ".join(out)).rstrip(".")


_PREPS = {"in", "on", "at", "for", "of", "among", "with", "from", "by", "after", "before", "during", "since", "across"}


def _cap(t: str) -> str:
    return t[:1].upper() + t[1:] if t else t


def _rules_title(u: dict) -> str | None:
    """Rules-only title card: the hook's opening clause in numerals, or None when the 7-word limit would stop
    inside an introductory phrase ("in about one in twenty") and leave a title that says nothing."""
    from .captions import numerals_text
    from .editorial import card_issues, qualifier_drift

    t = _hook_text(u)
    toks = [norm_token(w) for w in t.split()]
    if not toks or (toks[0] in _PREPS and "," not in t and len(t.split()) < len(u["clean"].split())):
        return None
    # a title starts where the sentence or a clause starts ("We have given out...", not "Have given out...")
    ws = u["clean"].split()
    pos = next((i for i in range(len(ws)) if ws[i : i + len(toks)] and norm_token(ws[i]) == toks[0]), None)
    lead = [norm_token(w) for w in ws[: pos or 0]]
    clause_start = (
        not pos
        or re.search(r"[,;:]$", ws[pos - 1])
        or set(lead) <= _CONJ | FILLERS
        or (lead[-1] in _CONJ and (pos == 1 or re.search(r"[,;:]$", ws[pos - 2])))
        # headline style drops a subject and "is/are": "We're still short..." -> "Still short..."
        or (len(lead) == 1 and re.fullmatch(r"\w+'(?:re|s|m)", lead[0]))
    )
    if pos is None or not clause_start:
        return None
    ts = t.split()
    while len(ts) > 3 and norm_token(ts[-1]) in _CONJ | {"so", "then", "that", "which", "who"}:
        ts.pop()
    t = _cap(numerals_text(" ".join(ts)))
    src = [u["clean"]]
    if qualifier_drift(t, src) or any(
        sev == "block" for sev, _p, _f in card_issues({"type": "hook_text", "text": t}, src)
    ):
        return None  # e.g. "We raised starting pay to $24" leaves out "an hour"
    return t


def _speaker_amount(title: str, sources: list[str]) -> str | None:
    """'Most riders have no car' over 'about forty percent of the people...': put the speaker's own amount
    where the title overstates it ('About 40% of riders have no car')."""
    from .captions import numerals_text
    from .editorial import _AMOUNT_DRIFT, _approx_phrase, qualifier_drift

    drift = set(qualifier_drift(title, sources)) & _AMOUNT_DRIFT
    said = _approx_phrase(sources)
    if not drift or not said:
        return None
    ws = title.split()
    k = next((i for i, w in enumerate(ws) if norm_token(w) in drift), None)
    if k is None:
        return None
    rep = numerals_text(said).split()
    if k + 1 < len(ws) and norm_token(ws[k + 1]) != "of":
        rep.append("of")
    out = ws[:k] + rep + ws[k + 1 :]
    return _cap(" ".join(out)) if len(out) <= 7 else None


def _rules_line(u: dict, max_words: int = 16) -> str:
    """The hook as a sentence for post copy and the angle summary: fillers and a leading "But/So" dropped,
    numerals, capitalized, cut at a clause break when it runs long."""
    from .captions import numerals_text

    ws = [w for w in u["clean"].split() if norm_token(w) not in FILLERS]
    while len(ws) > 4 and norm_token(ws[0]) in ("and", "so", "but", "well", "yeah", "look", "honestly"):
        ws = ws[1:]
    if len(ws) > max_words:
        cut = max((i for i, w in enumerate(ws[:max_words]) if re.search(r"[,;:]$", w)), default=max_words - 1)
        ws = ws[: cut + 1]
    t = re.sub(r"[,;:]$", "", " ".join(ws))
    return _cap(numerals_text(t)).rstrip(".") + "."


_NUMWORD = set(
    "zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen "
    "sixteen seventeen eighteen nineteen twenty thirty forty fifty sixty seventy eighty ninety hundred "
    "thousand million billion point minus".split()
)


def _is_num(t: str) -> bool:
    if re.match(r"^[$\d][\d.,%$-]*$", t):
        return True
    parts = [x for x in t.split("-") if x]
    return bool(parts) and all(x in _NUMWORD - {"minus"} for x in parts)


def _stat_from(u: dict) -> dict | None:
    """Rules-only stat card: the first number in the unit plus the 1-2 words after it as its label."""
    toks = u["clean"].split()
    norm = [norm_token(t) for t in toks]
    i = next((k for k, t in enumerate(norm) if _is_num(t) and t != "point"), None)
    if i is None:
        return None
    j = i
    while j < len(norm) and (_is_num(norm[j]) or (norm[j] == "and" and j + 1 < len(norm) and _is_num(norm[j + 1]))):
        j += 1
    phrase = " ".join(toks[i:j])
    vals = numbers_in(phrase, significant=True)
    if not vals:
        return None
    v = vals[0]
    neg = i > 0 and norm[i - 1] == "minus"
    value = ("-" if neg else "") + (f"{int(v):,}" if float(v).is_integer() else f"{v:g}")
    nxt = norm[j] if j < len(norm) else ""
    if "$" in phrase or nxt in ("dollars", "dollar"):
        value = "$" + value.lstrip("$")
        j += 1 if nxt in ("dollars", "dollar") else 0
    elif nxt == "percent" or phrase.endswith("%"):
        value = value.rstrip("%") + "%"
        j += 1 if nxt == "percent" else 0
    label = " ".join(
        t.strip(".,;:!?").lower() for t in toks[j : j + 2] if norm_token(t) and norm_token(t) not in _END_STOP
    )[:24]
    if not label and not value.startswith("$") and not value.endswith("%"):
        return None
    return {"type": "stat", "value": value, "label": label, "sources": [u["id"]]}


def heuristic_plan(ctx: Ctx, scores: dict, exclude: set[str] | None = None, max_angles: int | None = None) -> dict:
    cfg = ctx.cfg
    p, e = cfg["plan"], cfg["edit"]
    fr = format_rules(ctx.fmt)
    mode_req = p["mode"] if fr["vo"] else "soundbite"
    wps = float(cfg["vo"]["words_per_second"])
    tol = float(p["duration_tolerance"])
    usable = [
        u
        for u in ctx.units
        if u["n_content"] >= 3
        and not u.get("reporter")
        and not u.get("repeat_of")
        and not u.get("unclear")
        and u["id"] not in (exclude or set())
        and ((ctx.nov or {}).get("units", {}).get(u["id"], {}).get("label") not in ("quoted",))
    ]
    hooks = sorted(
        [u for u in usable if 1.2 <= u["dur"] <= float(e["hook_max_s"]) and not _leans_back(ctx, u)],
        key=lambda u: -scores[u["id"]],
    )
    if ctx.story:  # lead with what the story left out: NEW lines first, then partly covered; never covered
        lab = {u["id"]: ((ctx.nov or {}).get("units", {}).get(u["id"]) or {}).get("label") for u in hooks}
        hooks = [h for h in hooks if lab[h["id"]] == "new"] + [h for h in hooks if lab[h["id"]] == "partial"]
    if ctx.fmt == "presenter" and hooks:
        # a presenter's opening line names the subject: use it unless it's weak
        cut_off = sorted(scores[u["id"]] for u in hooks)[len(hooks) // 2]
        early = [
            u for u in usable if 1.2 <= u["dur"] <= float(e["hook_max_s"]) and u["start"] <= usable[0]["start"] + 15
        ]
        opener = next((u for u in early if scores[u["id"]] >= cut_off), None)
        if opener:
            hooks = [opener] + [h for h in hooks if h is not opener]
    angles, used_hooks, used_units = [], [], set()
    angle_units: list[dict[str, float]] = []
    for ai in range(int(max_angles if max_angles is not None else p["angles"])):
        hook = next((h for h in hooks if all(abs(h["start"] - x["start"]) > 25 for x in used_hooks)), None) or next(
            (h for h in hooks if h not in used_hooks), None
        )
        if not hook:
            break
        used_hooks.append(hook)
        cuts = []
        for target in p["targets"]:
            mode = mode_req if mode_req != "auto" else ("vo_sot" if ctx.story else "soundbite")
            beats = []
            skip = False
            total = 0.0
            title = _rules_title(hook)
            ovs = [{"type": "hook_text", "text": title, "sources": [hook["id"]]}] if fr["hook_title"] and title else []
            if mode != "vo":
                beats.append({"type": "sot", "role": "hook", "units": [hook["id"]]})
                total += span_duration(ctx.words, hook["w0"], hook["w1"], e)
            vo_lines = _story_vo(ctx, cfg) if mode in ("vo_sot", "vo") else []
            if mode == "vo":
                for i, (txt, sid) in enumerate(vo_lines):
                    d = len(txt.split()) / wps + 0.3
                    if total + d > target * (1 + tol * 0.8):
                        break
                    beats.append({"type": "vo", "role": "hook" if i == 0 else "context", "text": txt, "sources": [sid]})
                    total += d
            else:
                if vo_lines:
                    txt, sid = vo_lines[0]
                    beats.append({"type": "vo", "role": "context", "text": txt, "sources": [sid]})
                    total += len(txt.split()) / wps + 0.3
                body = sorted(
                    [
                        u
                        for u in usable
                        if u["id"] != hook["id"]
                        and u["dur"] <= 14
                        and not _leans_back(ctx, u)
                        and (fr["reorder_body"] or u["start"] > hook["start"])
                    ],
                    key=lambda u: (u["id"] in used_units, -scores[u["id"]]),  # other angles' bites last
                )
                chosen = []
                for u in body:
                    d = span_duration(ctx.words, u["w0"], u["w1"], e)
                    if total + d > target * (1 + tol * 0.8):
                        continue
                    chosen.append(u)
                    total += d
                    if total >= target * (1 - tol * 0.5):
                        break
                chosen.sort(key=lambda u: u["start"])
                mine = {u["id"]: u.get("dur_tight", u["dur"]) for u in [hook, *chosen]}
                for prev in angle_units:  # same measure as _overlap_issues
                    shared = sum(d for k, d in mine.items() if k in prev)
                    if shared > 0.6 * min(sum(mine.values()), sum(prev.values()) or 1.0):
                        skip = True  # not enough different material for another angle: skip it, don't repeat one
                if not skip:
                    angle_units.append(mine)
                used_units.update(mine)
                for k, u in enumerate(chosen):
                    beats.append(
                        {"type": "sot", "role": "payoff" if k == len(chosen) - 1 else "evidence", "units": [u["id"]]}
                    )
                stat_src = next((u for u in [hook, *chosen] if u["numbers"]), None)
                if stat_src:
                    st = _stat_from(stat_src)
                    if st:
                        bidx = next((i for i, b in enumerate(beats) if b.get("units") == [stat_src["id"]]), 0)
                        ovs.append({**st, "beat": bidx})
                first_sot = next((i for i, b in enumerate(beats) if b["type"] == "sot"), None)
                spk = hook.get("speaker")
                if first_sot is not None and spk and speaker_info(spk, ctx.brand):
                    ovs.append({"type": "lower_third", "beat": first_sot, "speaker": spk})
            if skip or (len(beats) < 2 and mode != "vo"):
                continue
            stems = [s for s in content_stems(hook["clean"]) if len(s) > 3][:2]
            tags = list(ctx.brand.get("hashtags") or []) + ["#" + s.capitalize() for s in stems]
            line = _rules_line(hook)
            cuts.append(
                {
                    "target_s": target,
                    "mode": mode,
                    "beats": beats,
                    "overlays": ovs,
                    "social": {
                        "caption": f"{line} "
                        + (
                            f"More in our story: {ctx.story.get('title')}"
                            if ctx.story and ctx.story.get("title")
                            else ""
                        ),
                        "hashtags": tags[:5],
                        "title_options": [_rules_title(hook) or _rules_line(hook, 10).rstrip(".")],
                    },
                }
            )
        if not cuts:
            continue
        angles.append(
            {
                "id": f"a{ai + 1}",
                "title": _rules_line(hook, 12).rstrip("."),
                "why": "Rules-based (no model): opens on the strongest line "
                + (
                    "the story didn't use."
                    if ((ctx.nov or {}).get("units", {}).get(hook["id"]) or {}).get("label") == "new"
                    else "in the interview."
                ),
                "cuts": cuts,
            }
        )
    return {"angles": angles}


def _story_vo(ctx: Ctx, cfg: dict) -> list[tuple[str, str]]:
    """Rules-only VO: the story's own sentences, trimmed to the line limit (always cited)."""
    out = []
    maxw = int(cfg["vo"]["max_line_words"])
    for s in [x for x in (ctx.story or {}).get("sentences", []) if not x.get("headline")][:12]:
        t = s["text"]
        if '"' in t:
            continue
        parts = split_sentences(t)
        t = parts[0] if parts else t
        ws = t.split()
        if len(ws) > maxw:
            cut_at = max((i for i, w in enumerate(ws[:maxw]) if w.endswith(",")), default=maxw - 1)
            t = " ".join(ws[: cut_at + 1]).rstrip(",") + "."
        out.append((t, s["id"]))
    return out
