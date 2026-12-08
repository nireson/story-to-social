"""What is in the video's transcript but not in the published story?

Per transcript unit:
  quoted   the story already quotes it (near-verbatim run of words)
  covered  the story says the same thing (weighted content-word recall over 1-2 story sentences)
  partial  some of it is in the story
  new      not in the story -> the material social should lead with
  minor    too little content to judge ("Yeah.", "Right, right.")
Numbers matter most: a unit whose figures are not in the story is new even if its words overlap.
Optional: one batched LLM call settles the borderline units (paraphrases the word overlap can't see).
"""

from __future__ import annotations

import math
import re
from collections import Counter
from difflib import SequenceMatcher

from .textnorm import content_stems, num_match, numbers_in, tokens
from .util import log


def _idf(docs: list[list[str]]) -> dict[str, float]:
    df = Counter()
    for d in docs:
        df.update(set(d))
    n = len(docs)
    return {t: math.log((n + 1) / (c + 0.5)) + 1 for t, c in df.items()}


def _windows(story: dict) -> list[tuple[str, list[str]]]:
    sents = story["sentences"]
    out = []
    for i, s in enumerate(sents):
        out.append((s["id"], content_stems(s["text"])))
        if i + 1 < len(sents) and sents[i + 1]["para"] == s["para"]:
            out.append((s["id"], content_stems(s["text"] + " " + sents[i + 1]["text"])))
    return out


def label_for(cov: float, th: dict) -> str:
    if cov >= th["covered"]:
        return "covered"
    if cov >= th["partial"]:
        return "partial"
    return "new"


def score(units: list[dict], story: dict | None, cfg: dict, llm=None) -> dict:
    th = cfg["analysis"]["thresholds"]
    if not story:
        res = {
            u["id"]: {"label": "repeat", "coverage": None, "novelty": None, "repeat_of": u["repeat_of"]}
            if u.get("repeat_of")
            else {"label": "n/a", "coverage": None, "novelty": None}
            for u in units
        }
        return {"has_story": False, "units": res, "summary": {}}
    windows = _windows(story)
    unit_stems = {u["id"]: content_stems(u["clean"]) for u in units}
    idf = _idf([w for _, w in windows] + list(unit_stems.values()))
    story_tokens = []
    story_tok_sid = []
    for s in story["sentences"]:
        for t in tokens(s["text"]):
            story_tokens.append(t)
            story_tok_sid.append(s["id"])
    story_nums = [n for s in story["sentences"] for n in numbers_in(s["text"])]
    sm = SequenceMatcher(None, story_tokens, [], autojunk=False)
    res = {}
    for u in units:
        st = unit_stems[u["id"]]
        r = {"label": "minor", "coverage": None, "novelty": None, "story_ref": None, "new_numbers": []}
        if u["n_content"] < 3:
            res[u["id"]] = r
            continue
        # verbatim quote check
        ut = tokens(u["clean"])
        sm.set_seq2(ut)
        m = sm.find_longest_match(0, len(story_tokens), 0, len(ut))
        if (
            m.size >= max(6, int(0.6 * len(ut)))
            or (m.size >= 5 and m.size >= 0.8 * len(ut))
            or (m.size >= 3 and m.size == len(ut))
        ):
            r.update(
                label="quoted",
                coverage=1.0,
                novelty=0.0,
                story_ref=story_tok_sid[m.a],
                method="verbatim run of %d words" % m.size,
            )
            res[u["id"]] = r
            continue
        su = Counter(st)
        tot = sum(idf.get(t, 1) * c for t, c in su.items()) or 1
        best, best_sid = 0.0, None
        for sid, wst in windows:
            ws = set(wst)
            got = sum(idf.get(t, 1) * c for t, c in su.items() if t in ws)
            if got / tot > best:
                best, best_sid = got / tot, sid
        cov = best
        nums = u["numbers"]
        if nums:
            hit = [n for n in nums if any(num_match(n, x, 0.02) for x in story_nums)]
            new_nums = [n for n in nums if n not in hit]
            r["new_numbers"] = new_nums
            num_cov = len(hit) / len(nums)
            cov = 0.55 * cov + 0.45 * num_cov
            if new_nums:
                cov = min(cov, th["covered"] - 0.01)
        r.update(coverage=round(cov, 3), story_ref=best_sid, method="lexical")
        res[u["id"]] = r
    for _uid, r in res.items():
        if r["coverage"] is not None and r["label"] not in ("quoted",):
            r["label"] = label_for(r["coverage"], th)
            r["novelty"] = round(1 - r["coverage"], 3)
    # optional LLM adjudication of the borderline band
    if llm is not None and llm.available and cfg["analysis"].get("llm_adjudicate"):
        border = [  # the reporter's questions are never material, so never worth a model call
            u
            for u in units
            if not u.get("reporter")
            and not u.get("repeat_of")
            and (
                res[u["id"]]["label"] == "partial"
                or (res[u["id"]]["label"] == "new" and (res[u["id"]]["coverage"] or 0) >= th["partial"] * 0.6)
            )
        ]
        if border:
            _adjudicate(border[:120], story, res, llm, th)
    for u in units:  # the reporter's own questions are not material the story "left out"
        if u.get("reporter"):
            res[u["id"]].update(label="question", novelty=None)
        elif u.get("repeat_of") and u["repeat_of"] in res:  # said again: the first take carries the label
            res[u["id"]].update(label="repeat", novelty=0.0, repeat_of=u["repeat_of"])
    counts = Counter(r["label"] for r in res.values())
    return {"has_story": True, "units": res, "summary": dict(counts)}


def _adjudicate(units, story, res, llm, th) -> None:
    from .prompts import adjudicate_prompt

    system, user = adjudicate_prompt(units, story)
    try:
        out = llm.json("adjudicate", system, user, validate=_validate_adj({u["id"] for u in units}))
    except Exception as e:  # the lexical labels stand if the model can't help
        log(f"  LLM adjudication skipped: {e}")
        return
    m = {"yes": 0.85, "partly": 0.5, "no": 0.08}
    for item in out.get("units") if isinstance(out, dict) and isinstance(out.get("units"), list) else []:
        if not isinstance(item, dict):
            continue
        r = res.get(_uid(item.get("id")))
        verdict = str(item.get("in_story") or "").strip().lower()
        if not r or verdict not in m:
            continue
        item = {
            "in_story": verdict,
            "what_is_new": str(item.get("what_is_new") or ""),
            "story_ref": str(item.get("story_ref") or "") or None,
        }
        lex = float(r["coverage"] or 0.0)
        cov = 0.35 * lex + 0.65 * m[item["in_story"]]
        if r.get("new_numbers") and item["in_story"] != "no":
            cov = min(cov, th["covered"] - 0.01)
        r.update(
            coverage=round(cov, 3),
            label=label_for(cov, th),
            novelty=round(1 - cov, 3),
            llm_in_story=item["in_story"],
            what_is_new=item.get("what_is_new", "")[:200],
            method=r.get("method", "lexical") + "+llm",
        )
        if item.get("story_ref"):
            r["story_ref"] = item["story_ref"]


def _uid(x) -> str:
    """'u21' and 'U021' are how small models write u021."""
    m = re.match(r"^\s*u0*(\d+)\s*$", str(x or ""), re.I)
    return f"u{int(m.group(1)):03d}" if m else str(x)


def _validate_adj(ids):
    def v(d):
        errs = []
        if not isinstance(d, dict) or not isinstance(d.get("units"), list):
            return ['top level must be {"units": [...]}']
        for it in d["units"]:
            if not isinstance(it, dict):
                errs.append("each entry must be an object")
                continue
            if _uid(it.get("id")) not in ids:
                errs.append(f"unknown unit id {it.get('id')!r}")
            if it.get("in_story") not in ("yes", "partly", "no"):
                errs.append(f"{it.get('id')}: in_story must be yes|partly|no")
        return errs

    return v


def packed(units: list[dict], nov: dict) -> str:
    """Human-readable novelty map for the review page and logs."""
    lines = []
    for u in units:
        r = nov["units"][u["id"]]
        tag = {
            "new": "NEW",
            "partial": "PART",
            "covered": "COV",
            "quoted": "QUOT",
            "minor": "  - ",
            "n/a": "    ",
            "question": " Q  ",
            "repeat": "REP ",
        }[r["label"]]
        lines.append(f"{u['id']} [{u['start']:7.2f}-{u['end']:7.2f}] {tag} {u.get('speaker') or ''}: {u['clean']}")
    return "\n".join(lines)
