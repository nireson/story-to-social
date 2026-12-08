"""Caption-timed in-points that would clip a word, a line the speaker says twice, titles that add a deadline
or overstate an amount (fixed in the planner, not only held), ratio numerals, rules-only titles and hooks,
the sentence-initial "But" that is not a qualifier, and plain words for the prompt's tags."""

from conftest import words_from
from story_to_social.audiosnap import HOP, refine_word_edges
from story_to_social.captions import numerals_text
from story_to_social.editorial import _approx_phrase, added_time, card_issues, review_cuts
from story_to_social.planner import (
    Ctx,
    _rules_line,
    _rules_title,
    _speaker_amount,
    editor_text,
    fill_short_cuts,
    heuristic_plan,
    normalize,
)
from story_to_social.units import build_units, mark_words

LEAD = "But in about one in twenty of the homes we tested, lead was above the action level."


def _ctx(cfg: dict, lines: list[tuple[str, str]], targets=(15,), est: bool = False, nov=None, story=None) -> Ctx:
    ws, t = [], 0.0
    for spk, line in lines:
        ws += words_from(line, spk, t, step=0.38)
        t = ws[-1]["end"] + 0.9
    if est:  # caption-timed: every word time is an estimate, only sentence ends were anchored
        for w in ws:
            w["est"] = True
            if w["text"].endswith("."):
                w["snap_end"] = True
    cfg["plan"]["targets"] = list(targets)
    cfg["brand"]["speakers"] = {"GLORIA": {"name": "Gloria Reyes", "title": "Director"}}
    words = mark_words(ws)
    units = build_units(words, cfg, {"reporter"})
    for u in units:
        u["dur_tight"] = u["dur"]
    return Ctx(words, units, nov, story, cfg, fmt="reported")


def _plan(ctx: Ctx, beats: list[dict], overlays=None, target=15) -> dict:
    data = {"angles": [{"id": "a1", "cuts": [{"target_s": target, "mode": "soundbite", "beats": beats,
                                               "overlays": overlays or []}]}]}  # fmt: skip
    return normalize(data, ctx)[0][0]


def test_dip_in_the_audio_moves_an_estimated_word_start() -> None:
    words = [
        {"text": "But", "start": 1.0, "end": 1.15, "est": True, "speaker": "A"},
        {"text": "in", "start": 1.15, "end": 1.4, "est": True, "speaker": "A"},
        {"text": "about", "start": 1.4, "end": 1.8, "est": True, "speaker": "A"},
    ]
    env = [70.0] * 300
    for k in range(int(1.22 / HOP), int(1.25 / HOP)):
        env[k] = 30.0  # a clear gap between "But" and "in", a little later than the estimate
    assert refine_word_edges(words, env) >= 1
    assert abs(words[1]["start"] - 1.225) < 0.02 and words[1]["snap_start"] and words[0]["end"] <= words[1]["start"]
    # speech that runs straight through: no dip, so the start stays an estimate
    flat = [dict(w) for w in words]
    for w in flat:
        w.pop("snap_start", None)
        w.pop("snap_end", None)
    flat[1]["start"] = 1.15
    assert refine_word_edges(flat, [70.0] * 300) == 0 and not flat[1].get("snap_start")


def test_hook_keeps_its_but_when_there_is_no_clean_cut_after_it(cfg: dict) -> None:
    lines = [("GLORIA", "In most homes the water is fine."), ("GLORIA", LEAD)]
    ctx = _ctx(cfg, lines, est=True)
    cut = _plan(ctx, [{"type": "sot", "role": "hook", "units": ["u002"]}])
    assert cut["beats"][0]["text"].startswith("But in about")
    assert any("no gap to cut on" in n for n in cut["_soft"])
    # with a pause found before "in", the hook starts there
    k = ctx.by_id["u002"]["w0"] + 1
    ctx.words[k]["snap_start"] = True
    cut = _plan(ctx, [{"type": "sot", "role": "hook", "units": ["u002"]}])
    assert cut["beats"][0]["text"].startswith("in about")


def test_a_line_said_twice_plays_once_and_is_never_offered_as_fill(cfg: dict) -> None:
    lines = [
        ("GLORIA", LEAD),
        ("GLORIA", "We replaced four hundred service lines last year."),
        ("GLORIA", LEAD),
        ("GLORIA", "The rest are scheduled through twenty thirty."),
    ]
    ctx = _ctx(cfg, lines, targets=(20,))
    assert ctx.by_id["u003"]["repeat_of"] == "u001" and "repeat_of" not in ctx.by_id["u001"]
    cut = _plan(
        ctx,
        [
            {"type": "sot", "role": "hook", "units": ["u001"]},
            {"type": "sot", "role": "evidence", "units": ["u002"]},
            {"type": "sot", "role": "payoff", "units": ["u003"]},
        ],
        target=20,
    )
    assert [b["units"] for b in cut["beats"]] == [["u001"], ["u002"]]
    data = {"angles": [{"id": "a1", "cuts": [{"target_s": 20, "mode": "soundbite", "beats": [
        {"type": "sot", "role": "hook", "units": ["u001"]}]}]}]}  # fmt: skip
    fill_short_cuts(data, ctx)
    used = [u for b in data["angles"][0]["cuts"][0]["beats"] for u in b["units"]]
    assert "u003" not in used


def test_title_card_that_adds_a_deadline_is_held_and_caught_by_the_planner(cfg: dict) -> None:
    src = ["On the private side it's free this year only, because of the grant."]
    assert set(added_time("Grant expires today.", src)) == {"expires", "today"}
    assert added_time("Free this year only", src) == []
    sev = [s for s, _p, _f in card_issues({"type": "hook_text", "text": "Grant expires today."}, src)]
    assert "block" in sev
    sev = [s for s, _p, _f in card_issues({"type": "subject", "text": "Free filters expire soon"}, src)]
    assert sev == ["warn"]


def test_overstated_title_gets_the_speakers_amount_in_code(cfg: dict) -> None:
    src = ["About forty percent of the people on that route don't have a car."]
    assert _speaker_amount("Most riders have no car", src) == "About 40% of riders have no car"
    lines = [
        ("GLORIA", "Water is a big topic."),
        ("GLORIA", "About forty percent of the homes we tested had old pipes."),
    ]
    ctx = _ctx(cfg, lines)
    cut = _plan(
        ctx,
        [{"type": "sot", "role": "hook", "units": ["u002"]}],
        [{"type": "hook_text", "text": "Most homes had old pipes", "sources": ["u002"]}],
    )
    titles = [o["text"] for o in cut["overlays"] if o["type"] == "hook_text"]
    assert titles == ["About 40% of homes had old pipes"]
    assert any("title replaced in code" in n for n in cut["_soft"])


def test_ratios_read_as_one_figure() -> None:
    assert numerals_text("about one in twenty of the homes") == "about 1 in 20 of the homes"
    assert numerals_text("One of them said so") == "One of them said so"
    assert _approx_phrase([LEAD]) == "about one in twenty"


def test_rules_title_is_never_a_leading_fragment() -> None:
    u = {"clean": LEAD}
    assert _rules_title(u) is None  # "in about one in twenty" says nothing on its own
    assert _rules_line(u).startswith("In about 1 in 20 of the homes we tested")
    assert (
        _rules_title({"clean": "We're still short eleven of the thirty-two drivers we need."})
        == "Still short 11 of the 32 drivers"
    )


def test_rules_only_hooks_come_from_lines_the_story_left_out(cfg: dict) -> None:
    lines = [
        ("GLORIA", "Right now the Route 9 bus comes every thirty minutes, all day long."),
        ("GLORIA", "We're still short eleven of the thirty-two drivers we need to run it."),
        ("GLORIA", "It takes eight weeks to train a driver, so the math is tight."),
    ]
    nov = {"units": {"u001": {"label": "covered", "novelty": 0.1}, "u002": {"label": "new", "novelty": 0.9},
                     "u003": {"label": "new", "novelty": 0.8}}}  # fmt: skip
    ctx = _ctx(cfg, lines, nov=nov, story={"title": "Bus plan", "sentences": []})
    plan = heuristic_plan(ctx, {"u001": 2.0, "u002": 0.9, "u003": 0.8})  # the covered line scores highest
    hooks = [c["beats"][0]["units"][0] for a in plan["angles"] for c in a["cuts"]]
    assert hooks and "u001" not in hooks
    a = plan["angles"][0]
    assert a["title"][:1].isupper() and "an interview line" not in a["why"]


def test_sentence_initial_but_is_not_a_dropped_qualifier(cfg: dict) -> None:
    ctx = _ctx(cfg, [("GLORIA", "In most homes the water is fine."), ("GLORIA", LEAD)])
    ctx.words[ctx.by_id["u002"]["w0"] + 1]["snap_start"] = True
    cut = _plan(
        ctx,
        [{"type": "sot", "role": "hook", "units": ["u002"]}],
        [{"type": "hook_text", "text": "About 1 in 20 homes had high lead", "sources": ["u002"]}],
    )
    cut.pop("_errors", None)
    cut.pop("_soft", None)
    review_cuts([cut], ctx)
    assert not any("negation/qualifier" in i["problem"] for i in cut["editorial"]["issues"])


def test_prompt_tags_become_plain_words_for_editors() -> None:
    t = editor_text("Contrasts them with the COV claim of general safety. Focuses on NEW safety data (u010 NEW).")
    assert "COV" not in t and "NEW" not in t and "covered claim" in t and "new safety data" in t


def test_start_at_on_a_guessed_word_start_moves_back_to_a_clean_edit(cfg: dict) -> None:
    ctx = _ctx(cfg, [("GLORIA", "In most homes the water is fine."), ("GLORIA", LEAD)], est=True)
    cut = _plan(ctx, [{"type": "sot", "role": "hook", "units": ["u002"], "start_at": "about one in twenty"}])
    assert cut["beats"][0]["text"].startswith("But in about")
    assert any("would clip a word" in n for n in cut["_soft"])


def test_hook_that_leans_on_the_line_before_starts_one_sentence_earlier(cfg: dict) -> None:
    lines = [
        ("GLORIA", "We told the board we can hit twenty thirty-two."),
        ("GLORIA", "Unless the state loan comes through late."),
        ("GLORIA", "Then it slips a year."),
    ]
    ctx = _ctx(cfg, lines)
    cut = _plan(ctx, [{"type": "sot", "role": "hook", "units": ["u002"]}, {"type": "sot", "units": ["u003"]}])
    assert cut["beats"][0]["units"] == ["u001", "u002"]
    assert any("one sentence earlier" in n for n in cut["_soft"])


def test_a_bound_is_not_an_estimate_and_given_out_means_distributed() -> None:
    from story_to_social.editorial import dropped_approximation

    assert dropped_approximation("Free filters for kids under 6", ["If you have a kid under six, ask us."]) is None
    stat = {"type": "stat", "value": "About 1,200", "label": "distributed"}
    assert card_issues(stat, ["We have given out about twelve hundred so far."]) == []


def test_unpadded_unit_ids_from_a_small_model_are_read() -> None:
    from story_to_social.novelty import _uid, _validate_adj

    assert _uid("u21") == "u021" and _uid("U021") == "u021" and _uid("s003") == "s003"
    assert _validate_adj({"u021"})({"units": [{"id": "u21", "in_story": "no"}]}) == []


def test_broadcast_captions_are_recased_and_split_by_speaker(tmp_path) -> None:
    from story_to_social.transcript import load_transcript, recase

    cues = [
        "WE TRAVELED FIVE THOUSAND MILES PER HOUR AND TOUCHED DOWN GENTLY.",
        "THE LANDER HAS TIPPED OVER ON THE SURFACE NEAR MALAPERT.",
        "NASA INSTRUMENTS ARE STILL SENDING DATA BACK TO HOUSTON.",
        ">> THANKS SO MUCH, STEVE. NEXT UP IS JOEL.",
    ]
    srt = "\n".join(f"{i + 1}\n00:00:{2 * i:02d},000 --> 00:00:{2 * i + 2:02d},000\n{c}\n" for i, c in enumerate(cues))
    p = tmp_path / "live.srt"
    p.write_text(srt)
    ws = load_transcript(p)["words"]
    assert ws[0]["text"] == "We" and ws[1]["text"] == "traveled" and all(w.get("caps") for w in ws)
    assert ws[0]["speaker"] == "S0" and ws[-1]["speaker"] == "S1"
    n = recase(ws, "The lander landed near Malapert A. Data goes to NASA in Houston.")
    text = " ".join(w["text"] for w in ws)
    assert n >= 3 and "NASA instruments" in text and "Malapert." in text and "Houston." in text


def test_caption_delay_is_found_from_the_pauses() -> None:
    from story_to_social.audiosnap import caption_delay

    words = []
    for k in range(12):  # sentences end at 3k + 2.5 s in the captions; the speaker paused 2 s earlier
        words.append({"text": "word", "start": 3 * k, "end": 3 * k + 2.0, "est": True})
        words.append({"text": "end.", "start": 3 * k + 2.0, "end": 3 * k + 2.5, "est": True})
    silences = [(3 * k + 0.5, 3 * k + 0.9) for k in range(12)]
    assert abs(caption_delay(words, silences) + 2.0) <= 0.2
    assert caption_delay(words, [(3 * k + 2.5, 3 * k + 2.9) for k in range(12)]) == 0.0


def test_a_bite_that_drops_the_scope_of_its_sentence_starts_at_the_sentence(cfg: dict) -> None:
    from story_to_social.editorial import scope_words

    assert "about" in scope_words("in about one in twenty of the homes we tested,")
    ctx = _ctx(cfg, [("GLORIA", "In most homes the water is fine."), ("GLORIA", LEAD)])
    cut = _plan(ctx, [{"type": "sot", "role": "hook", "units": ["u002"], "start_at": "lead was above"}])
    assert "one in twenty" in cut["beats"][0]["text"]
    assert any("would drop" in n for n in cut["_soft"])
