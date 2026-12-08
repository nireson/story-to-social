"""Cue-timed edit points snapped to real pauses, transcripts longer than the video,
dependent openers ("Yes, but...", "Unless..."), the speaker's qualifier kept in code, best-of-rounds
tie-breaking, model holds that name no error, short factual lines, caption numerals, and frame sizes."""

import itertools
from pathlib import Path

import pytest

from conftest import HAS_FFMPEG, words_from
from story_to_social.audiosnap import snap_to_pauses
from story_to_social.captions import numerals
from story_to_social.editorial import order_issues, vet_finding
from story_to_social.graphics import frame_size
from story_to_social.pipeline import check_transcript_fits
from story_to_social.planner import _plan_score, dependent_opener, editor_text, keep_qualifiers, normalize
from story_to_social.transcript import load_transcript
from story_to_social.units import build_units, mark_words
from story_to_social.util import S2SError
from test_guards import _ctx, _cut

SRT = """1
00:00:01,000 --> 00:00:06,000
MARIA: The short answer is money. The levy failed in May and we lost a fifth of our budget.

2
00:00:07,000 --> 00:00:09,000
MARIA: We are not laying anyone off.
"""


def test_cue_words_are_marked_and_the_cue_end_is_kept(tmp_path: Path) -> None:
    p = tmp_path / "t.srt"
    p.write_text(SRT)
    ws = load_transcript(p)["words"]
    assert all(w.get("est") for w in ws)
    ends = [w for w in ws if w.get("cue_end")]
    assert [w["end"] for w in ends] == [6.0, 9.0]  # the captioner's time, not 92% of it


def test_sentence_end_inside_a_cue_moves_onto_the_pause(tmp_path: Path) -> None:
    p = tmp_path / "t.srt"
    p.write_text(SRT)
    ws = load_transcript(p)["words"]
    money = next(i for i, w in enumerate(ws) if w["text"] == "money.")
    est = ws[money]["end"]
    # the real pause after "money." is 0.3 s later than the length-based estimate
    sil = [(0.0, 1.0), (est + 0.3, est + 0.55), (6.0, 7.0)]
    out, st = snap_to_pauses(ws, sil)
    assert out[money]["end"] == pytest.approx(est + 0.3, abs=0.002) and out[money]["snap_end"]
    assert out[money + 1]["start"] == pytest.approx(est + 0.55, abs=0.002) and out[money + 1]["snap_start"]
    assert st["snapped"] >= 1
    # words inside the corrected span stay in order
    assert all(a["end"] <= b["start"] + 1e-6 for a, b in itertools.pairwise(out))


def test_unsnapped_sentence_end_flags_the_unit(tmp_path: Path, cfg: dict) -> None:
    p = tmp_path / "t.srt"
    p.write_text(SRT)
    out, _ = snap_to_pauses(load_transcript(p)["words"], [])  # no pauses found anywhere
    units = build_units(mark_words(out), cfg)
    assert units[0]["edge_estimated"]  # "The short answer is money." ends at a guess
    assert not units[-1]["edge_estimated"]  # a whole cue: both edges are the captioner's times


def test_transcript_longer_than_the_video_stops_at_ingest() -> None:
    ws = words_from("one two three", start=50.0)
    with pytest.raises(S2SError, match="right transcript"):
        check_transcript_fits(ws, 20.0, "t.srt", "v.mp4")
    check_transcript_fits(ws, 51.5, "t.srt", "v.mp4")


def test_hook_that_answers_a_dropped_question_or_continues_a_sentence(cfg: dict) -> None:
    ctx = _ctx(cfg, [15])
    # u004 "Unless we hire them by February..." depends on u003
    beats = [{"type": "sot", "units": ["u004"], "w0": ctx.by_id["u004"]["w0"]}]
    assert "Unless" in (dependent_opener(ctx, beats, 0) or "")
    # played right after the line it depends on, it's fine
    two = [{"type": "sot", "units": ["u003"]}, *beats]
    assert dependent_opener(ctx, two, 1) is None
    cut = {"beats": [{"type": "sot", "units": ["u003"], "w0": 0, "text": "We"}, {**beats[0], "text": "Unless we"}]}
    cut["beats"].insert(1, {"type": "sot", "units": ["u006"], "w0": ctx.by_id["u006"]["w0"], "text": "But"})
    assert any("Unless" in x[3] for x in order_issues(cut, ctx))


def test_unknown_role_is_mapped_without_a_repair_note(cfg: dict) -> None:
    ctx = _ctx(cfg, [15])
    beats = [
        {"type": "sot", "role": "hook", "units": ["u003"]},
        {"type": "sot", "role": "alternative", "units": ["u004"]},
    ]
    cuts, errs, _ = normalize({"angles": [_cut(15, beats)]}, ctx)
    assert cuts[0]["beats"][1]["role"] == "tension"
    assert not any("role" in e for e in errs)


def test_length_miss_costs_more_than_cosmetic_notes() -> None:
    short = [{"_errors": [], "_soft": ["cut a1-30: estimated 21.7s but target is 30s (allowed 22-38s); x"]}]
    cosmetic = [{"_errors": [], "_soft": ["cut a1-30: hashtags ['#X'] are not in brand.hashtags (dropped)"]}]
    assert _plan_score((cosmetic, [], [])) > _plan_score((short, [], []))


def test_qualifier_is_put_back_on_the_card(cfg: dict) -> None:
    ctx = _ctx(cfg, [15])
    ovs = [{"type": "stat", "value": "60", "label": "applications", "sources": ["u005"]}]
    notes = keep_qualifiers(ovs, ctx, "cut a1-15")
    assert ovs[0]["value"] == "About 60" and "kept the speaker's qualifier" in notes[0]
    # too long for the card with the word: the short form, never a garbled label
    ovs = [{"type": "stat", "value": "60 applications", "label": "since January", "sources": ["u005"]}]
    keep_qualifiers(ovs, ctx, "cut a1-15")
    assert ovs[0]["value"] == "~60 applications" and ovs[0]["label"] == "since January"


def test_model_hold_that_names_no_error_is_a_warning() -> None:
    f = {"severity": "block", "problem": "Speaker Maria states the commissioners cut $200,000", "quote": "$200k"}
    assert vet_finding(f, "$200k needed", written="$200k needed")["severity"] == "warn"
    g = {"severity": "block", "problem": "The card overstates the line", "quote": "Third of kids"}
    assert vet_finding(g, "Third of kids", written="Third of kids")["severity"] == "block"


def test_short_factual_lines_are_compared_not_skipped(cfg: dict) -> None:
    ws = mark_words(words_from("We asked for it in October and they said no.") + words_from("Yeah, right.", start=9.0))
    units = build_units(ws, cfg)
    assert units[0]["n_content"] >= 3 and units[1]["n_content"] < 3


def test_id_lists_leave_no_broken_prose() -> None:
    assert editor_text("Leads with Sundays. Uses s001, s003 for context.") == "Leads with Sundays."
    assert editor_text("Starts in March (u009, u010 NEW).") == "Starts in March."


def test_caption_numerals_match_the_cards() -> None:
    def w(s: str) -> list[dict]:
        return [{"text": t, "t0": i, "t1": i + 0.5, "beat": 0} for i, t in enumerate(s.split())]

    def show(s: str) -> str:
        return " ".join(x["text"] for x in numerals(w(s)))

    assert show("short eleven of the thirty-two drivers.") == "short 11 of the 32 drivers."
    assert show("pay to twenty-four dollars an hour") == "pay to $24 an hour"
    assert show("about forty percent of riders") == "about 40% of riders"
    assert show("eight weeks to train") == "eight weeks to train"
    assert show("since the nineteen nineties.") == "since the 1990s."


def test_render_width_is_the_short_edge() -> None:
    assert frame_size("9x16", 1080) == (1080, 1920)
    assert frame_size("16x9", 1080) == (1920, 1080)
    assert frame_size("1x1", 1080) == (1080, 1080)


@pytest.mark.skipif(not HAS_FFMPEG, reason="ffmpeg not installed")
def test_render_rejects_an_unknown_cut(tmp_path: Path) -> None:
    from story_to_social.cli import main

    job = tmp_path / "job"
    (job / "cuts").mkdir(parents=True)
    (job / "job.json").write_text('{"name": "job"}')
    (job / "cuts" / "a1-20.json").write_text("{}")
    assert main(["render", str(job), "--cuts", "nope"]) == 2


def test_qualifier_goes_on_the_number_that_was_an_estimate(cfg: dict) -> None:
    # real IM-1 stat card: "5,000 mph / to 6 mph" over "traveling 5,000 miles per hour ... touched down at about
    # 6 miles per hour". The estimate is the 6, so "about" belongs in the label, not as "~5,000 mph"
    from story_to_social.planner import Ctx
    from story_to_social.units import build_units, mark_words

    words = mark_words(
        words_from("We were traveling 5,000 miles per hour, and touched down at about 6 miles per hour.", "S0")
    )
    ctx = Ctx(words, build_units(words, cfg), None, None, cfg)
    ovs = [{"type": "stat", "value": "5,000 mph", "label": "to 6 mph", "sources": [ctx.units[0]["id"]]}]
    keep_qualifiers(ovs, ctx, "cut a2-30")
    assert ovs[0]["value"] == "5,000 mph" and ovs[0]["label"] == "to about 6 mph"
