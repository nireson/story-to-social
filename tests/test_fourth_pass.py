"""Fourth-pass fixes: cards that say more than the speaker (a stat label that counts something else, a
title that drops "averages" or "on a weekend night"), hashtags inside the post text, pronoun-led hooks,
short cuts filled in code, overlap shown on the page, noisy model findings, a capped reframe, balanced
graphics lines, decimal figures in captions, and a stat that no longer loses its slot to the name tag."""

import re

from conftest import words_from
from story_to_social.captions import numerals
from story_to_social.config import _suggest
from story_to_social.editorial import card_issues, off_target, overlap_issues, review_cuts
from story_to_social.graphics import font, wrap
from story_to_social.planner import Ctx, clean_caption, dependent_opener, fill_short_cuts, normalize
from story_to_social.render import REFRAME_MAX, _video_filter
from story_to_social.timeline import place_overlays
from story_to_social.units import build_units, mark_words

CLINIC = (
    "If we had the money, we could keep it open three days a week. "
    "That saves the county about one point one million dollars a year."
)


def test_stat_label_must_describe_what_the_number_counts() -> None:
    found = card_issues({"type": "stat", "value": "3", "label": "days saved"}, [CLINIC])
    assert found and found[0][0] == "block" and "'saved'" in found[0][1]
    # the speaker's own words, or a plain name for the counted group, pass
    assert not card_issues({"type": "stat", "value": "3", "label": "days a week"}, [CLINIC])
    src = ["About forty percent of the people on that route don't have a car, so for them it matters."]
    assert not card_issues({"type": "stat", "value": "About 40%", "label": "of riders have no car"}, src)


def test_title_that_drops_the_scope_of_a_claim_is_held() -> None:
    src = ["The downtown emergency room already averages four hours on a weekend night."]
    found = card_issues({"type": "hook_text", "text": "ER waits hit four hours"}, src)
    assert [f[0] for f in found] == ["block", "block"]
    assert "'averages'" in found[0][1] and "on a weekend night" in found[1][1]
    src2 = ["Most of them come in on foot, because there's no bus that runs past the clinic after six."]
    found2 = card_issues({"type": "hook_text", "text": "No bus after 6pm"}, src2)
    assert found2 and "past the clinic" in found2[0][1]
    # the same card keeping its scope is fine
    assert not card_issues({"type": "hook_text", "text": "ER averages four hours on weekend nights"}, src)


def test_caption_hashtags_follow_the_brand_list() -> None:
    notes: list[str] = []
    brand = {"hashtags": ["#HarlowCounty"]}
    cap = "Patients left walking to the clinic? #HarlowCounty #HealthAccess"
    assert clean_caption(cap, ["#HarlowCounty"], brand, notes, "a1") == "Patients left walking to the clinic?"
    assert "#HealthAccess" in notes[0]
    assert clean_caption("Tag #A and #A again", [], {}, [], "x") == "Tag #A and again"


LINES = [
    ("REPORTER", "Who uses the clinic?"),
    ("MARCUS", "Roughly nine thousand visits last year, and about a third of those patients don't have insurance."),
    ("MARCUS", "Most of them come in on foot, because there's no bus that runs past the clinic after six."),
    ("MARCUS", "The county will move all walk-in care to the downtown hospital starting in June."),
    ("MARCUS", "We asked the state for a rural health grant in October and they said no."),
    ("MARCUS", "The nearest pharmacy after that will be eleven miles away for families on the east side."),
]


def _ctx(cfg: dict, targets: list[int]) -> Ctx:
    ws, t = [], 0.0
    for spk, line in LINES:
        ws += words_from(line, spk, t, step=0.38)
        t = ws[-1]["end"] + 0.9
    cfg["plan"]["targets"] = targets
    cfg["brand"]["speakers"] = {
        "MARCUS": {"name": "Marcus Hale", "title": "Health Director"},
        "REPORTER": {"name": "Reporter", "is_reporter": True},
    }
    units = build_units(mark_words(ws), cfg, {"reporter"})
    for u in units:
        u["dur_tight"] = u["dur"]
    return Ctx(mark_words(ws), units, None, None, cfg, fmt="reported")


def test_pronoun_led_hook_names_the_line_it_needs(cfg: dict) -> None:
    ctx = _ctx(cfg, [15])
    hook = [{"type": "sot", "units": ["u003"], "w0": ctx.by_id["u003"]["w0"]}]
    msg = dependent_opener(ctx, hook, 0)
    assert msg and "Most of them" in msg and "nine thousand" in msg
    # after the line that names them, it reads fine; and later beats are not judged on pronouns
    both = [{"type": "sot", "units": ["u002"]}, {"type": "sot", "units": ["u003"], "w0": ctx.by_id["u003"]["w0"]}]
    assert dependent_opener(ctx, both, 1) is None


def test_short_cut_is_filled_with_unused_new_lines_in_code(cfg: dict) -> None:
    ctx = _ctx(cfg, [15])
    cfg["plan"]["duration_tolerance"] = 0.25
    data = {"angles": [{"id": "a1", "cuts": [{"target_s": 15, "mode": "soundbite", "beats": [
        {"type": "sot", "role": "hook", "units": ["u005"]}]}]}]}  # fmt: skip
    before = normalize(data, ctx)[0][0]["estimate_s"]
    assert before < 15 * 0.75
    notes = fill_short_cuts(data, ctx)
    cut = normalize(data, ctx)[0][0]
    assert 15 * 0.75 <= cut["estimate_s"] <= 15 * 1.25
    assert notes["a1-15"] and "added unused" in notes["a1-15"][0]
    ids = [u for b in cut["beats"] for u in b["units"]]
    assert ids[0] == "u005" and len(ids) == len(set(ids))


def test_repeated_line_in_one_cut_is_dropped(cfg: dict) -> None:
    ctx = _ctx(cfg, [15])
    beats = [
        {"type": "sot", "role": "hook", "units": ["u005"]},
        {"type": "sot", "role": "evidence", "units": ["u006"]},
        {"type": "sot", "role": "payoff", "units": ["u005"]},
    ]
    cut = normalize({"angles": [{"id": "a1", "cuts": [{"target_s": 15, "mode": "soundbite", "beats": beats}]}]}, ctx)[
        0
    ][0]
    assert [b["units"] for b in cut["beats"]] == [["u005"], ["u006"]]
    assert any("repeat dropped" in n for n in cut["_soft"])


def test_shared_tape_is_a_visible_warning_on_the_later_cut(cfg: dict) -> None:
    ctx = _ctx(cfg, [15])
    a = {"id": "a1-15", "angle": "a1", "beats": [{"type": "sot", "units": ["u004", "u005"]}]}
    b = {"id": "a2-15", "angle": "a2", "beats": [{"type": "sot", "units": ["u005", "u006"]}]}
    found = overlap_issues([a, b], ctx)
    assert list(found) == ["a2-15"] and "a1-15" in found["a2-15"][0]["problem"]


def test_findings_sorted_holds_first(cfg: dict) -> None:
    ctx = _ctx(cfg, [15])
    cuts = normalize(
        {"angles": [{"id": "a1", "cuts": [{"target_s": 15, "mode": "soundbite", "beats": [
            {"type": "sot", "role": "hook", "units": ["u003"]}, {"type": "sot", "role": "payoff", "units": ["u005"]}
        ]}]}]},
        ctx,
    )[0]  # fmt: skip
    review_cuts(cuts, ctx)
    sev = [i["severity"] for i in cuts[0]["editorial"]["issues"]]
    assert sev == sorted(sev, key=lambda s: {"block": 0, "warn": 1}[s]) and sev[0] == "block"


def test_model_findings_about_a_missing_vo_or_style_are_dropped() -> None:
    cut = {"beats": [{"type": "sot", "text": "x"}]}
    assert off_target({"problem": "The VO misrepresents the speaker."}, cut)
    assert off_target({"problem": "'one point one million' is grammatically awkward."}, cut)
    assert not off_target({"problem": "The title overstates the speaker: 'most' for 'a third'."}, cut)


def test_reframe_slide_is_capped_to_a_share_of_the_frame() -> None:
    vf = _video_filter(1080, 1920, "30", "crop", 1.12, 0.5)
    expr = re.search(r"x='([^']+)'", vf).group(1)
    in_w = 3826  # a 16:9 source scaled to fill a punched-in 9:16 frame
    x = eval(expr.replace("in_w", str(in_w)))
    centre = (in_w - 1080) / 2
    assert 0 < x - centre <= REFRAME_MAX * 1080 * 0.5 + 0.5


def test_graphics_lines_are_balanced_and_keep_figures_whole() -> None:
    f = font(76)  # widths are measured, so the test holds for whichever fallback font is installed
    head = "Riverton council approves $4.2 million plan for more frequent buses"
    lines = wrap(head, f, f.getlength(head) * 0.6, 4)
    assert len(lines) == 2 and not any(line.endswith("$4.2") for line in lines)
    title = "Still short 11 of 32 drivers"
    assert wrap(title, f, f.getlength(title) * 0.7, 3) == ["Still short", "11 of 32 drivers"]


def _words(text: str) -> list[dict]:
    return [{"text": t, "t0": i, "t1": i + 0.5, "beat": 0} for i, t in enumerate(text.split())]


def test_caption_numerals_read_decimals_and_match_cards() -> None:
    out = [w["text"] for w in numerals(_words("about one point one million dollars a year"))]
    assert out == ["about", "$1.1 million", "a", "year"]
    assert next(w["text"] for w in numerals(_words("three days a week"), {3.0})) == "3"
    assert next(w["text"] for w in numerals(_words("three days a week"))) == "three"
    assert [w["text"] for w in numerals(_words("at one point, she said"))][:3] == ["at", "one", "point,"]


def test_stat_on_a_short_hook_goes_before_the_name_tag(cfg: dict) -> None:
    cut = {
        "beats": [{"type": "sot", "speaker": "DANA"}, {"type": "sot", "speaker": "DANA"}],
        "overlays": [
            {"type": "hook_text", "text": "x"},
            {"type": "lower_third", "beat": 0, "speaker": "DANA"},
            {"type": "stat", "beat": 0, "value": "40%", "label": "of riders"},
        ],
    }
    ovs = place_overlays(cut, [(0.0, 5.4), (5.4, 14.0)], [], cfg, 14.0)
    assert [o["type"] for o in ovs] == ["hook_text", "stat", "lower_third"]


def test_config_aliases_point_to_the_real_key() -> None:
    assert "brand.name" in _suggest(["brand", "outlet"])
    assert "brand.speakers" in _suggest(["speakers"])
