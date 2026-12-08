"""Job config kept for re-renders, mechanical model slips repaired in
code, stat cards tied to the bite that says the number, cut-order and post-copy checks, name tags that
must not vanish, the end card, the held watermark and the review page's commands."""

import json
from pathlib import Path

import pytest
from PIL import Image

from conftest import HAS_FFMPEG, words_from
from story_to_social.cli import main
from story_to_social.config import load_config
from story_to_social.editorial import order_issues, social_issues, vet_finding
from story_to_social.graphics import overlay_png, tag_png
from story_to_social.pipeline import guess_reporters
from story_to_social.planner import Ctx, clean_hashtags, editor_text, normalize
from story_to_social.review_page import beat_label
from story_to_social.timeline import add_branding, build_edl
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


def _ctx(cfg: dict, targets: list[int] | None = None) -> Ctx:
    ws, t = [], 0.0
    for spk, line in LINES:
        ws += words_from(line, spk, t, step=0.38)
        t = ws[-1]["end"] + 0.9
    cfg["plan"]["targets"] = targets or [15]
    cfg["brand"]["speakers"] = {
        "DANA": {"name": "Dana Reyes", "title": "Director"},
        "REPORTER": {"name": "Reporter", "is_reporter": True},
    }
    cfg["brand"]["hashtags"] = ["#Riverton", "#Transit"]
    words = mark_words(ws)
    units = build_units(words, cfg, {"reporter"})
    for u in units:
        u["dur_tight"] = u["dur"]
    return Ctx(words, units, None, None, cfg, fmt="reported")


def _plan(beats, overlays=None, target=15, social=None):
    cut = {"target_s": target, "mode": "soundbite", "beats": beats, "overlays": overlays or []}
    if social:
        cut["social"] = social
    return {"angles": [{"id": "a1", "title": "t", "why": "w", "cuts": [cut]}]}


def test_job_config_is_the_base_for_later_commands() -> None:
    base = load_config(sets=["brand.name=Riverton Ledger", "plan.targets=[20]"])
    again = load_config(sets=["render.preset=fast"], base=json.loads(json.dumps(base)))
    assert again["brand"]["name"] == "Riverton Ledger" and again["plan"]["targets"] == [20]
    with pytest.raises(S2SError, match="unknown aspect 2x3"):
        load_config(sets=['plan.aspects=["2x3"]'])


def test_non_consecutive_units_are_split_not_rejected(cfg: dict) -> None:
    ctx = _ctx(cfg, [20])
    plan = _plan(
        [
            {"type": "sot", "role": "hook", "units": ["u003", "u006"]},
            {"type": "sot", "role": "payoff", "units": ["u004"]},
        ],
        [{"type": "stat", "beat": 1, "value": "11", "label": "drivers short", "sources": ["u003"]}],
        target=20,
    )
    cuts, errs, _ = normalize(plan, ctx)
    assert cuts and not cuts[0]["_errors"], cuts[0]["_errors"]
    assert [b["units"] for b in cuts[0]["beats"]] == [["u003"], ["u006"], ["u004"]]
    assert any("split into 2 beats" in e for e in errs)
    # the stat followed the beat that says "eleven" (now beat 0), not the shifted index
    assert next(o for o in cuts[0]["overlays"] if o["type"] == "stat")["beat"] == 0


def test_trim_phrase_from_another_unit_keeps_the_beat(cfg: dict) -> None:
    ctx = _ctx(cfg)
    plan = _plan(
        [
            {"type": "sot", "role": "hook", "units": ["u003"], "start_at": "Honestly"},
            {"type": "sot", "role": "payoff", "units": ["u004"]},
        ]
    )
    cuts, errs, _ = normalize(plan, ctx)
    assert not cuts[0]["_errors"]
    assert cuts[0]["beats"][0]["text"].startswith("We are still short")
    assert any("start_at 'Honestly' is not in" in e for e in errs)


def test_stat_cards_must_be_short_and_sit_on_their_bite(cfg: dict) -> None:
    ctx = _ctx(cfg)
    beats = [{"type": "sot", "role": "hook", "units": ["u003"]}, {"type": "sot", "role": "payoff", "units": ["u004"]}]
    long_stat = {"type": "stat", "beat": 0, "value": "Short by 11 drivers", "label": "x", "sources": ["u003"]}
    cuts, errs, _ = normalize(_plan(beats, [long_stat]), ctx)
    assert not any(o["type"] == "stat" for o in cuts[0]["overlays"])
    assert any("too long for a stat card" in e for e in errs)
    elsewhere = {"type": "stat", "beat": 0, "value": "8 weeks", "label": "to train", "sources": ["u006"]}
    cuts, errs, _ = normalize(_plan(beats, [elsewhere]), ctx)
    assert any("no soundbite in this cut plays it" in e for e in errs)
    repeat = [
        {"type": "hook_text", "text": "Short 11 drivers", "sources": ["u003"]},
        {"type": "stat", "beat": 0, "value": "11", "label": "drivers short", "sources": ["u003"]},
    ]
    cuts, errs, _ = normalize(_plan(beats, repeat), ctx)
    assert not any(o["type"] == "stat" for o in cuts[0]["overlays"])


def test_hashtags_are_deduplicated_and_kept_to_the_brand_list(cfg: dict) -> None:
    notes: list[str] = []
    out = clean_hashtags(
        ["#Riverton", "riverton", "#TransitCrisis", "#Transit"],
        cfg["brand"] | {"hashtags": ["#Riverton", "#Transit"]},
        notes,
        "cut a1",
    )
    assert out == ["#Riverton", "#Transit"]
    assert "#TransitCrisis" in notes[0]


def test_angle_summaries_lose_their_unit_ids() -> None:
    assert editor_text("using ONLY NEW units (u002 - u005) about cost") == "using ONLY new units about cost"
    assert "u0" not in editor_text("context from s003 and u008 - u011")


def test_question_after_its_answer_is_held_and_leaning_openers_warned(cfg: dict) -> None:
    ctx = _ctx(cfg, [20])
    cuts, _, _ = normalize(
        _plan(
            [
                {"type": "sot", "role": "hook", "units": ["u003"]},
                {"type": "sot", "role": "evidence", "units": ["u001"]},
                {"type": "sot", "role": "payoff", "units": ["u006"]},
            ],
            target=20,
        ),
        ctx,
    )
    found = order_issues(cuts[0], ctx)
    assert any(sev == "block" and "after its own answer" in p for sev, _, _, p, _ in found)
    assert any(sev == "warn" and "opens on 'But'" in p for sev, _, _, p, _ in found)


def test_post_copy_numbers_and_multipliers_are_checked(cfg: dict) -> None:
    ctx = _ctx(cfg)
    cuts, _, _ = normalize(
        _plan(
            [{"type": "sot", "role": "hook", "units": ["u003"]}, {"type": "sot", "role": "payoff", "units": ["u004"]}],
            social={"caption": "Driver shortage doubles: 40 drivers short", "hashtags": ["#Riverton"]},
        ),
        ctx,
    )
    found = " ".join(p for *_, p, _ in social_issues(cuts[0], ctx))
    assert "[40]" in found or "40" in found
    assert "doubles" in found


def test_model_hold_on_the_speakers_own_words_is_a_warning() -> None:
    cut = 'SOUNDBITE: "About forty percent of the people on that route don\'t have a car"'
    f = {"severity": "block", "problem": "False causal link.", "quote": "About forty percent of the people"}
    assert vet_finding(dict(f), cut, written="40% of riders have no car", used={"u005"})["severity"] == "warn"
    g = {"severity": "block", "problem": "The card drops 'about'.", "quote": "40% of riders"}
    assert (
        vet_finding(dict(g), cut + " 40% of riders", written="40% of riders have no car", used={"u005"})["severity"]
        == "block"
    )


def test_name_tag_moves_to_the_speakers_next_bite_instead_of_vanishing(cfg: dict) -> None:
    w = words_from("Short answer here now.", "DANA", 0.0, step=0.5)
    w += words_from("Is that right?", "REPORTER", 2.5, step=0.4)
    w += words_from("Yes and we still need eleven more drivers before the spring.", "DANA", 4.0, step=0.4)
    words = mark_words(w)
    for i, x in enumerate(words):
        x["i"] = i
    cut = {
        "id": "x",
        "beats": [
            {"type": "sot", "w0": 0, "w1": 3, "speaker": "DANA"},
            {"type": "sot", "w0": 4, "w1": 6, "speaker": "REPORTER"},
            {"type": "sot", "w0": 7, "w1": len(words) - 1, "speaker": "DANA"},
        ],
        "overlays": [
            {"type": "hook_text", "text": "Drivers", "sources": []},
            {"type": "lower_third", "beat": 0, "speaker": "DANA"},
        ],
    }
    edl = build_edl(cut, words, cfg, "v.mp4", 10.0)
    lt = [o for o in edl["overlays"] if o["type"] == "lower_third"]
    assert lt and lt[0].get("moved") and lt[0]["t1"] - lt[0]["t0"] >= 1.2


def test_end_card_and_outlet_mark(cfg: dict, tmp_path: Path) -> None:
    cfg["brand"].update(name="Riverton Ledger", site="rivertonledger.example")
    words = mark_words(words_from("We are still short eleven drivers today. That is the problem.", "DANA", 0.0))
    cut = {"id": "x", "beats": [{"type": "sot", "w0": 0, "w1": 10, "speaker": "DANA"}], "overlays": []}
    edl = add_branding(build_edl(cut, words, cfg, "v.mp4", 10.0), cfg, "Council approves bus plan")
    end = next(o for o in edl["overlays"] if o["type"] == "end_card")
    assert edl["duration"] == pytest.approx(edl["speech_s"] + 2.5, abs=0.05)
    assert end["t0"] == pytest.approx(edl["speech_s"], abs=0.01)
    assert any(o["type"] == "bug" for o in edl["overlays"])
    png = overlay_png(end, 540, 960, tmp_path / "end.png", "#E4572E")
    assert Image.open(png).getpixel((270, 480))[3] > 200  # full-frame slate


def test_end_card_carries_the_source_credit_and_an_editors_headline(cfg: dict, tmp_path: Path) -> None:
    credit = "Video and captions: NASA. Cut by story-to-social; NASA does not endorse this edit."
    cfg["brand"].update(credit=credit, headline="The lander tipped over")
    words = mark_words(words_from("We are still short eleven drivers today. That is the problem.", "DANA", 0.0))
    cut = {"id": "x", "beats": [{"type": "sot", "w0": 0, "w1": 10, "speaker": "DANA"}], "overlays": []}
    edl = add_branding(build_edl(cut, words, cfg, "v.mp4", 10.0), cfg, "Page title")
    end = next(o for o in edl["overlays"] if o["type"] == "end_card")
    assert end["credit"] == credit and end["headline"] == "The lander tipped over"
    with_credit = Image.open(overlay_png(end, 540, 960, tmp_path / "a.png", "#E4572E"))
    without = Image.open(overlay_png(dict(end, credit=""), 540, 960, tmp_path / "b.png", "#E4572E"))
    band = (0, int(960 * 0.62), 540, int(960 * 0.80))
    assert with_credit.crop(band).tobytes() != without.crop(band).tobytes()  # the credit is drawn low on the card


def test_stat_value_fits_the_frame(tmp_path: Path) -> None:
    ov = {"type": "stat", "value": "Every 12 minutes", "label": "bus frequency on Route 9 under the plan"}
    im = Image.open(overlay_png(ov, 540, 960, tmp_path / "s.png", "#E4572E"))
    right = [im.getpixel((x, y))[3] for x in range(530, 540) for y in range(0, 300)]
    assert max(right) < 40  # only the soft shadow reaches the edge


def test_held_watermark_is_visible(tmp_path: Path) -> None:
    im = Image.open(tag_png("Held · editorial review", 540, 960, tmp_path / "t.png"))
    alphas = [im.getpixel((x, y))[3] for x in range(0, 540, 4) for y in range(200, 760, 4)]
    assert max(alphas) >= 50


def test_reporter_is_guessed_from_questions() -> None:
    w = words_from("What changes for riders?", "A") + words_from("Buses come every twelve minutes now.", "B", 2)
    w += words_from("Is March safe?", "A", 5) + words_from("Honestly not yet. We need drivers.", "B", 7)
    assert guess_reporters(w) == ["A"]


def test_beat_labels_are_one_based_with_role() -> None:
    cut = {"beats": [{"role": "hook"}, {"role": "payoff"}]}
    assert beat_label(cut, 1) == "beat 2 (payoff)"
    assert beat_label(cut, None) == ""


@pytest.mark.skipif(not HAS_FFMPEG, reason="ffmpeg not installed")
def test_rerender_after_approval_keeps_brand_and_name_tags(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.chdir(tmp_path)
    replay = Path(__file__).parent.parent / "examples" / "replay_demo.json"
    assert main(["demo", "--replay", str(replay), "--out", "out", "-q", "--set", "render.width=360"]) == 0
    assert main(["approve", "out/job", "a2-20", "--by", "Ed", "-q"]) == 0
    assert main(["render", "out/job", "--cuts", "a2-20", "-q"]) == 0
    meta = json.loads((tmp_path / "out/job/job.json").read_text())
    r = meta["renders"]["a2-20_9x16"]
    assert not r["held"]
    assert any(g["type"] == "lower_third" for g in r["graphics"])
    assert any(g["type"] == "end_card" for g in r["graphics"])
    page = (tmp_path / "out/job/review.html").read_text()
    assert "Riverton Ledger" in page and "Dana Reyes" in page
    assert "uv run s2s approve out/job" in page or "Approved by" in page


def test_replayed_real_run_names_the_model_that_wrote_the_text() -> None:
    # examples/real/*/replay.json records which model wrote the replies; the page says so instead of "replayed"
    from story_to_social.llm import LLM, ReplayProvider
    from story_to_social.review_page import written_by

    rec = ReplayProvider({"_recorded": {"planner_model": "ollama qwen3.5:9b"}})
    label = LLM(rec).label
    assert label == "replay of ollama qwen3.5:9b"
    assert "qwen3.5:9b" in written_by({}, {"planner_model": label, "planner": "llm"})
    assert written_by({}, {"planner_model": LLM(ReplayProvider({})).label}) == "a language model (replayed replies)"
