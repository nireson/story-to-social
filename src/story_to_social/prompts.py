"""User messages for each model task. System prompts live in prompts/*.md so they can be tuned without
touching code."""

from __future__ import annotations

import json
from importlib import resources
from typing import Any

from .formats import rules
from .util import tc

LABEL_TAG = {
    "new": "NEW",
    "partial": "PART",
    "covered": "COV",
    "quoted": "QUOT",
    "minor": "-",
    "n/a": "",
    "question": "Q",
    "repeat": "REPEAT",
}


def system(name: str) -> str:
    return resources.files("story_to_social").joinpath("prompts", f"{name}.md").read_text(encoding="utf-8")


def story_block(story: dict | None, max_sents: int = 160) -> str:
    if not story:
        return "PUBLISHED STORY: none provided. Build the strongest standalone social story from the video.\n"
    sents = story["sentences"]
    lines = [
        f'PUBLISHED STORY: "{story.get("title") or "(untitled)"}" ({story["words"]} words)',
        "(Numbered sentences; cite them as sNNN.)",
    ]
    lines += [f"{s['id']} {s['text']}" for s in sents[:max_sents]]
    if len(sents) > max_sents:
        lines.append(f"... ({len(sents) - max_sents} more sentences omitted)")
    return "\n".join(lines) + "\n"


def _fmt_num(n: float) -> str:
    return f"{int(n):,}" if float(n).is_integer() else f"{n:g}"


def unit_line(u: dict, nov_units: dict | None) -> str:
    r = (nov_units or {}).get(u["id"], {})
    tag = LABEL_TAG.get(r.get("label", "n/a"), "")
    extra = ""
    if r.get("new_numbers"):
        extra = f" [new numbers: {', '.join(_fmt_num(n) for n in r['new_numbers'][:4])}]"
    if r.get("repeat_of"):
        extra += f" [said earlier as {r['repeat_of']}; do not use]"
    if u.get("unclear"):
        extra += " [captions mis-heard here; do not use]"
    if r.get("what_is_new"):
        extra += f" [new: {r['what_is_new']}]"
    rep = " (reporter)" if u.get("reporter") else ""
    return (
        f"{u['id']} [{tc(u['start'])} {u.get('dur_tight', u['dur']):.1f}s] {u.get('speaker') or 'S0'}{rep} "
        f"{tag}: {u['clean']}{extra}"
    )


def select_units(units: list[dict], scores: dict[str, float], limit: int) -> list[dict | str]:
    """All units if they fit; otherwise the strongest plus their neighbours, in order, with '...' markers."""
    if len(units) <= limit:
        return list(units)
    pos = {u["id"]: i for i, u in enumerate(units)}
    keep: set[int] = set()
    for u in sorted(units, key=lambda u: -scores.get(u["id"], 0)):
        if len(keep) >= limit:
            break
        i = pos[u["id"]]
        keep.update(j for j in (i - 1, i, i + 1) if 0 <= j < len(units))
    out: list[dict | str] = []
    skipped: list[str] = []
    for i, u in enumerate(units):
        if i in keep:
            if skipped:
                out.append(f"... ({skipped[0]}-{skipped[-1]} omitted: low relevance)")
                skipped = []
            out.append(u)
        else:
            skipped.append(u["id"])
    if skipped:
        out.append(f"... ({skipped[0]}-{skipped[-1]} omitted)")
    return out


PLAN_SCHEMA: dict[str, Any] = {
    "angles": [
        {
            "id": "a1",
            "title": "short working title",
            "why": "the one claim or question this video is about, and what it adds beyond the published story "
            "(cite NEW unit ids)",
            "cuts": [
                {
                    "target_s": 30,
                    "mode": "soundbite | vo_sot | vo",
                    "beats": [
                        {
                            "type": "sot",
                            "role": "hook",
                            "units": ["u045"],
                            "start_at": "(optional) exact words",
                            "end_at": "(optional) exact words",
                        },
                        {
                            "type": "vo",
                            "role": "context",
                            "text": "One VO line, written for the ear.",
                            "sources": ["s003"],
                        },
                        {"type": "sot", "role": "payoff", "units": ["u046", "u047"]},
                    ],
                    "overlays": [
                        {"type": "subject", "beat": 0, "text": "Riverton bus plan", "sources": ["s001"]},
                        {"type": "hook_text", "text": "max 7 words", "sources": ["u045"]},
                        {"type": "stat", "beat": 1, "value": "$4.2 million", "label": "approved", "sources": ["s003"]},
                        {"type": "lower_third", "beat": 0, "speaker": "S1"},
                    ],
                    "social": {
                        "caption": "post copy, first line under 125 characters",
                        "hashtags": ["#Tag"],
                        "title_options": ["three", "title", "options"],
                    },
                }
            ],
        }
    ]
}


def _schema_for(targets: list) -> dict[str, Any]:
    """The example schema with a target_s the job actually asked for (models copy the example)."""
    sch = json.loads(json.dumps(PLAN_SCHEMA))
    sch["angles"][0]["cuts"][0]["target_s"] = int(sorted(int(t) for t in targets)[0]) if targets else 30
    return sch


def plan_prompt(
    units: list[dict],
    nov: dict | None,
    story: dict | None,
    cfg: dict,
    scores: dict[str, float],
    speakers_info: str,
    fmt: str,
) -> tuple[str, str]:
    p, v = cfg["plan"], cfg["vo"]
    fr = rules(fmt)
    brand = cfg["brand"]
    wps = float(v["words_per_second"])
    targets = ", ".join(f"{t}s (~{int(t * wps)} spoken words)" for t in p["targets"])
    mode = p["mode"] if fr["vo"] else "soundbite"
    rep = brand.get("reporter") or {}
    job = [
        "JOB",
        f"- Outlet: {brand.get('name') or '(unnamed)'}.",
        f"- FORMAT: {fr['brief']}",
        (
            f"- Reporter (speaks all VO): {rep.get('name') or 'the reporter'}."
            if fr["vo"] and mode != "soundbite"
            else "- No VO: every word heard comes from the people in the video."
        ),
        f"- Speakers: {speakers_info}",
        f"- Propose {p['angles']} distinct angles. For EACH angle make one cut per target: {targets}. "
        f"target_s must be exactly one of {sorted(int(t) for t in p['targets'])} (seconds, not words).",
        "- The hook is a speaker's answer, never the reporter's question. Different angles use different "
        "soundbites: do not reuse the same units across angles.",
        f"- Duration tolerance: +/-{int(float(p['duration_tolerance']) * 100)}% of target."
        + (f" VO pace: {wps} words/second; max VO line {v['max_line_words']} words." if mode != "soundbite" else ""),
        f"- Mode: {mode}. Hook soundbite max {cfg['edit']['hook_max_s']} s.",
        "- Order: the hook may come from anywhere; "
        + (
            "keep the body in source order unless clarity demands otherwise."
            if fr["reorder_body"]
            else "keep everything else in source order."
        ),
        "- Beat roles: hook, context, evidence, tension, turn, payoff, button.",
        (
            "- Graphics: hook_text is this format's title card."
            if fr["hook_title"]
            else "- Graphics: no title card in this format; use a subject tag instead."
        ),
    ]
    tx = [
        "TRANSCRIPT UNITS",
        "(id [start, duration as it will play after tightening] speaker NOVELTY-vs-story: text). "
        "NEW = not in the published story.",
    ]
    nov_units = nov.get("units") if nov else None
    for u in select_units(units, scores, int(p["max_units_in_prompt"])):
        tx.append(u if isinstance(u, str) else unit_line(u, nov_units))
    user = (
        "\n".join(job)
        + "\n\n"
        + story_block(story)
        + "\n"
        + "\n".join(tx)
        + "\n\nRETURN JSON exactly in this shape (values are examples):\n"
        + json.dumps(_schema_for(p["targets"]), indent=1)
    )
    return system("plan"), user


def adjudicate_prompt(units: list[dict], story: dict) -> tuple[str, str]:
    user = story_block(story, 220) + "\nEXCERPTS:\n" + "\n".join(f"{u['id']}: {u['clean']}" for u in units)
    return system("adjudicate"), user


def review_prompt(cut_texts: list[str]) -> tuple[str, str]:
    return system("review"), "CUTS TO REVIEW\n\n" + "\n\n".join(cut_texts)


def cards_prompt(cards: list[tuple[str, str, str]]) -> tuple[str, str]:
    """cards: (id, card text, the speaker's sentence(s) it cites)."""
    body = "\n\n".join(f'{cid}\nCARD: "{text}"\nSPEAKER SAID: "{said}"' for cid, text, said in cards)
    return system("cards"), "CARDS TO CHECK\n\n" + body
