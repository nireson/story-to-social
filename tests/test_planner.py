from typing import Any

from conftest import words_from
from story_to_social.planner import Ctx, heuristic_plan, make_plan, normalize
from story_to_social.units import build_units, mark_words

LINES = [
    ("REPORTER", "Is the March start date safe?"),
    ("DANA", "Honestly, no, not yet."),
    ("DANA", "We are still short eleven of the thirty-two drivers we need to run the new schedule."),
    ("DANA", "Unless we hire them by February, the start date slips into the spring."),
    ("DANA", "We raised starting pay to twenty-four dollars an hour, and we have had about sixty applications."),
    ("DANA", "But it takes eight weeks to train a driver, so the math is tight for everyone involved."),
]


def _ctx(cfg: dict, targets: list[int] | None = None) -> Ctx:
    ws, t = [], 0.0
    for spk, line in LINES:
        ws += words_from(line, spk, t, step=0.38)
        t = ws[-1]["end"] + 0.9
    words = mark_words(ws)
    cfg["plan"]["targets"] = targets or [15]
    cfg["brand"]["speakers"] = {
        "DANA": {"name": "Dana Reyes", "title": "Director"},
        "REPORTER": {"name": "Reporter", "is_reporter": True},
    }
    units = build_units(words, cfg, {"reporter"})
    for u in units:
        u["dur_tight"] = u["dur"]
    return Ctx(words, units, None, None, cfg, fmt="reported")


def _plan(beats: list[dict], overlays: list[dict] | None = None, target: int = 15) -> dict[str, Any]:
    return {
        "angles": [
            {
                "id": "a1",
                "title": "t",
                "why": "w",
                "cuts": [{"target_s": target, "mode": "soundbite", "beats": beats, "overlays": overlays or []}],
            }
        ]
    }


def test_valid_plan_with_trim_and_graphics(cfg: dict) -> None:
    ctx = _ctx(cfg)
    plan = _plan(
        [
            {"type": "sot", "role": "hook", "units": ["u003"], "end_at": "thirty-two drivers"},
            {"type": "sot", "role": "payoff", "units": ["u004"]},
        ],
        [
            {"type": "stat", "beat": 0, "value": "11", "label": "drivers short", "sources": ["u003"]},
            {"type": "hook_text", "text": "Short 11 drivers", "sources": ["u003"]},
        ],
    )
    cuts, _errs, _ = normalize(plan, ctx)
    assert cuts and not cuts[0]["_errors"], cuts[0]["_errors"]
    hook = cuts[0]["beats"][0]
    assert hook["text"].endswith("thirty-two drivers")
    assert {o["type"] for o in cuts[0]["overlays"]} == {"stat", "hook_text", "lower_third"}
    assert next(o for o in cuts[0]["overlays"] if o["type"] == "lower_third").get("auto")  # IDs are not optional


def test_invented_number_drops_the_graphic_not_the_cut(cfg: dict) -> None:
    ctx = _ctx(cfg)
    plan = _plan(
        [{"type": "sot", "role": "hook", "units": ["u003"]}, {"type": "sot", "role": "payoff", "units": ["u004"]}],
        [{"type": "stat", "beat": 0, "value": "15", "label": "drivers short", "sources": ["u003"]}],
    )
    cuts, errs, _ = normalize(plan, ctx)
    assert not cuts[0]["_errors"] and not [o for o in cuts[0]["overlays"] if o["type"] == "stat"]
    assert any("graphic dropped" in e for e in errs)


def test_unknown_units_and_vo_in_soundbite_mode_are_errors(cfg: dict) -> None:
    ctx = _ctx(cfg)
    plan = _plan(
        [
            {"type": "sot", "role": "hook", "units": ["u999"]},
            {"type": "vo", "role": "context", "text": "The council approved it.", "sources": ["u001"]},
        ]
    )
    _cuts, errs, _ = normalize(plan, ctx)
    assert any("unknown unit" in e for e in errs)
    assert any("no VO in this cut" in e for e in errs)


def test_hook_never_opens_on_a_conjunction(cfg: dict) -> None:
    ctx = _ctx(cfg)
    cuts, _, _ = normalize(
        _plan(
            [{"type": "sot", "role": "hook", "units": ["u006"]}, {"type": "sot", "role": "payoff", "units": ["u003"]}]
        ),
        ctx,
    )
    assert cuts[0]["beats"][0]["text"].startswith("it takes")


def test_rules_planner_without_a_model(cfg: dict) -> None:
    ctx = _ctx(cfg)
    result = make_plan(ctx)
    assert result["source"] == "heuristic" and result["cuts"]
    for c in result["cuts"]:
        assert all(b["type"] == "sot" for b in c["beats"])
        assert not any(b.get("speaker") == "REPORTER" for b in c["beats"])


def test_heuristic_plan_is_valid_input_for_normalize(cfg: dict) -> None:
    ctx = _ctx(cfg)
    scores = {u["id"]: 0.5 for u in ctx.units}
    cuts, _, _ = normalize(heuristic_plan(ctx, scores), ctx)
    assert cuts and all(not c["_errors"] for c in cuts), [c["_errors"] for c in cuts]
