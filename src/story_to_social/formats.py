"""Edit formats, and how a job is matched to one.

High-performing outlet Shorts mostly fall into a few shapes:

  presenter  one voice walks the viewer through the subject: a host on camera or a journalist narrating.
             Cuts are trims of what they say, in order. No VO, no title card.
  montage    short soundbites from one or two voices, each one idea, over moving pictures. No VO.
  reported   a reported explainer: soundbites from named sources, number cards, a title card, and
             (optionally) reporter VO bridging between bites. The only format with VO.

Every rule that differs by format lives in FORMATS so the planner prompt, plan validation, the
rules-only planner and the renderer agree.
"""

from __future__ import annotations

from typing import Any

FORMATS: dict[str, dict[str, Any]] = {
    "presenter": {
        "vo": False,
        "reorder_body": False,
        "hook_title": False,
        "max_voice_switches": 0,
        "brief": (
            "PRESENTER: one person walks the viewer through the subject. Use only their words (no VO). "
            "Open on their strongest line. Keep their order; trim, don't rearrange. Prefer longer "
            "continuous stretches over many fragments. End on their verdict or their question to viewers."
        ),
    },
    "montage": {
        "vo": False,
        "reorder_body": True,
        "hook_title": False,
        "max_voice_switches": 0,
        "brief": ("MONTAGE: short soundbites carry the story. No VO. Each soundbite is one idea, 2-6 seconds."),
    },
    "reported": {
        "vo": True,
        "reorder_body": True,
        "hook_title": True,
        "max_voice_switches": 5,
        "brief": (
            "REPORTED: soundbites from the people in the video carry claims, opinions and reactions; "
            "on-screen cards (and VO, when the mode allows it) carry facts from the story. Few voice "
            "switches: group VO lines together rather than alternating every line."
        ),
    },
}


def detect(units: list[dict], duration: float, has_story: bool, reporter_present: bool) -> tuple[str, list[str]]:
    """Pick a format from the speech alone: (format, reasons)."""
    speech = sum(u["dur"] for u in units if not u.get("reporter"))
    if not speech:
        return "reported", ["no usable speech found"]
    by_spk: dict[str, float] = {}
    for u in units:
        if not u.get("reporter"):
            key = u.get("speaker") or "S0"
            by_spk[key] = by_spk.get(key, 0.0) + u["dur"]
    main_share = max(by_spk.values()) / speech
    cover = speech / duration if duration else 1.0
    why = [f"speech covers {cover:.0%} of the video; the main voice has {main_share:.0%} of it"]
    if reporter_present:
        return "reported", [*why, "an interviewer's questions are in the transcript"]
    if main_share >= 0.75:
        return "presenter", [*why, "one voice carries the video"]
    if has_story:
        return "reported", [*why, "several voices and a published story"]
    return "montage", [*why, "several voices, no story"]


def rules(fmt: str) -> dict[str, Any]:
    return FORMATS.get(fmt, FORMATS["reported"])
