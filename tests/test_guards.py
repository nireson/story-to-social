"""Guards added after real runs: a small local model inventing its own target length, a rambling model
review holding a clean cut, a reporter's question used as the hook, near-duplicate angles, a missing
backend falling back silently, and bad config input."""

from pathlib import Path

import pytest

from conftest import words_from
from story_to_social.cli import main
from story_to_social.config import load_config
from story_to_social.editorial import currency_mismatch, dropped_approximation, vet_finding
from story_to_social.planner import Ctx, normalize
from story_to_social.timeline import build_edl
from story_to_social.units import build_units, mark_words
from story_to_social.util import S2SError

LINES = [
    ("REPORTER", "Is the March start date safe?"),
    ("DANA", "Honestly, no, not yet."),
    ("DANA", "We are still short eleven of the thirty-two drivers we need to run the new schedule."),
    ("DANA", "Unless we hire them by February, the start date slips into the spring."),
    ("DANA", "We raised starting pay to twenty-four dollars an hour, and we have had about sixty applications."),
    ("DANA", "But it takes eight weeks to train a driver, so the math is tight for everyone involved."),
]


def _ctx(cfg: dict, targets: list[int]) -> Ctx:
    ws, t = [], 0.0
    for spk, line in LINES:
        ws += words_from(line, spk, t, step=0.38)
        t = ws[-1]["end"] + 0.9
    cfg["plan"]["targets"] = targets
    cfg["brand"]["speakers"] = {
        "DANA": {"name": "Dana Reyes", "title": "Director"},
        "REPORTER": {"name": "Reporter", "is_reporter": True},
    }
    words = mark_words(ws)
    units = build_units(words, cfg, {"reporter"})
    for u in units:
        u["dur_tight"] = u["dur"]
    return Ctx(words, units, None, None, cfg, fmt="reported")


def _cut(target, beats, aid="a1"):
    return {"id": aid, "title": "t", "why": "w", "cuts": [{"target_s": target, "mode": "soundbite", "beats": beats}]}


def test_model_cannot_choose_its_own_target_length(cfg: dict) -> None:
    ctx = _ctx(cfg, [15])
    beats = [{"type": "sot", "role": "hook", "units": ["u003"]}, {"type": "sot", "role": "payoff", "units": ["u004"]}]
    cuts, errs, _ = normalize({"angles": [_cut(54, beats)]}, ctx)
    assert cuts[0]["target_s"] == 15 and cuts[0]["id"] == "a1-15"
    assert any("target_s 54 is not a requested length" in e for e in errs)


def test_reporter_question_cannot_be_the_hook(cfg: dict) -> None:
    ctx = _ctx(cfg, [15])
    beats = [{"type": "sot", "role": "hook", "units": ["u001"]}, {"type": "sot", "role": "payoff", "units": ["u003"]}]
    cuts, _, _ = normalize({"angles": [_cut(15, beats)]}, ctx)
    assert any("reporter's question" in e for e in cuts[0]["_errors"])


def test_angles_that_reuse_the_same_bites_are_flagged(cfg: dict) -> None:
    ctx = _ctx(cfg, [15])
    a = [{"type": "sot", "role": "hook", "units": ["u003"]}, {"type": "sot", "role": "payoff", "units": ["u004"]}]
    b = [{"type": "sot", "role": "hook", "units": ["u004"]}, {"type": "sot", "role": "payoff", "units": ["u003"]}]
    cuts, errs, _ = normalize({"angles": [_cut(15, a, "a1"), _cut(15, b, "a2")]}, ctx)
    assert any("angles must be different stories" in e for e in errs)
    assert cuts[1]["_errors"]  # all of a2 is a1's material: dropped unless repaired


def test_estimate_shown_as_fact_is_caught() -> None:
    src = ["About forty percent of the people on that route don't have a car."]
    assert dropped_approximation("40% of riders have no car", src) == ("40%", "About forty percent")
    assert dropped_approximation("About 40% have no car", src) is None
    assert dropped_approximation("8 weeks to train", ["It takes eight weeks to train a driver."]) is None
    assert currency_mismatch("$8 weeks training time", ["It takes eight weeks to train a driver."])
    assert not currency_mismatch("$24 an hour", ["We raised starting pay to twenty-four dollars an hour."])


def test_sentence_final_not_is_not_a_cut_off_negation(cfg: dict) -> None:
    from story_to_social.editorial import rule_issues

    ws = words_from("It is the difference between getting to work on time and not.", "DANA", 0.0)
    ws += words_from("Next sentence here.", "DANA", ws[-1]["end"] + 0.5)
    words = mark_words(ws)
    ctx = Ctx(words, [], None, None, cfg)
    beat = {"type": "sot", "role": "hook", "units": [], "w0": 0, "w1": 12, "src_start": 0.0, "speaker": "DANA"}
    issues = rule_issues({"beats": [beat], "overlays": []}, ctx)
    assert not [i for i in issues if i["severity"] == "block"], issues


def test_rambling_model_findings_do_not_hold_a_cut() -> None:
    cut = 'ON SCREEN (stat, beat 1): "40% of riders have no car"'
    ramble = {
        "severity": "block",
        "problem": "The VO script claims X. However... Wait, checking the user input again. Let's re-read it.",
        "quote": "",
    }
    assert vet_finding(dict(ramble), cut)["severity"] == "warn"
    unquoted = {"severity": "block", "problem": "The stat overstates the share.", "quote": "half of riders"}
    assert vet_finding(dict(unquoted), cut)["severity"] == "warn"
    quoted = {"severity": "block", "problem": "The stat drops 'about'.", "quote": "40% of riders"}
    assert vet_finding(dict(quoted), cut)["severity"] == "block"


def test_lower_third_on_the_first_beat_is_timed(cfg: dict) -> None:
    words = mark_words(words_from("We are still short eleven drivers today. That is the problem.", "DANA", 0.0))
    cut = {
        "id": "x",
        "beats": [
            {"type": "sot", "w0": 0, "w1": 6, "speaker": "DANA"},
            {"type": "sot", "w0": 7, "w1": 10, "speaker": "DANA"},
        ],
        "overlays": [{"type": "lower_third", "beat": 0, "speaker": "DANA"}],
    }
    edl = build_edl(cut, words, cfg, "v.mp4", 10.0)
    assert [o["type"] for o in edl["overlays"]] == ["lower_third"]
    assert edl["overlays"][0]["t0"] < 1.0


def test_config_errors_are_clear(tmp_path: Path) -> None:
    bad = tmp_path / "bad.yaml"
    bad.write_text("plan: [unclosed\n")
    with pytest.raises(S2SError, match=r"bad.yaml.*not valid YAML"):
        load_config([bad])
    with pytest.raises(S2SError, match="list of numbers"):
        load_config(sets=["plan.targets=abc"])
    assert load_config(sets=["plan.targets=20"])["plan"]["targets"] == [20]
    with pytest.raises(S2SError, match="must be a number"):
        load_config(sets=["plan.angles=two"])


def test_explicit_backend_that_is_down_stops_the_run(demo_inputs: dict[str, Path], tmp_path: Path) -> None:
    args = [
        "run",
        "--video",
        str(demo_inputs["video"]),
        "--transcript",
        str(demo_inputs["transcript"]),
        "--story",
        str(demo_inputs["story"]),
        "--job",
        str(tmp_path / "job"),
        "--no-render",
        "--llm",
        "ollama",
        "--set",
        "llm.ollama_url=http://127.0.0.1:9",
        "-q",
    ]
    assert main(args) == 2
    assert main([*args, "--allow-fallback"]) == 0
    assert "Planned by rules only" in (tmp_path / "job" / "review.html").read_text()


def test_a_bare_reply_cannot_open_a_cut(cfg: dict) -> None:
    ctx = _ctx(cfg, [15])  # u002 "Honestly, no, not yet." answers u001 "Is the March start date safe?"
    beats = [{"type": "sot", "role": "hook", "units": ["u002"]}, {"type": "sot", "role": "payoff", "units": ["u003"]}]
    cuts, _, _ = normalize({"angles": [_cut(15, beats)]}, ctx)
    assert any("only answers the reporter's question" in e for e in cuts[0]["_errors"])
