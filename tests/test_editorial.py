from conftest import words_from
from story_to_social.editorial import approve, cut_fingerprint, held, qualifier_drift, review_cuts, untraced_numbers
from story_to_social.planner import Ctx
from story_to_social.units import build_units, mark_words


def test_untraced_numbers() -> None:
    assert untraced_numbers("tows 7,000 pounds", ["seven thousand five hundred pounds"])["untraced"] == ["7,000"]
    assert not untraced_numbers("costs $42,995", ["forty-two thousand nine hundred ninety-five"])["untraced"]
    assert not untraced_numbers("75% of owners", ["three quarters of owners"])["untraced"]
    assert untraced_numbers("about 4.3 million", ["4.25 million"])["rounded"] == ["4,300,000"]


def test_qualifier_drift() -> None:
    assert qualifier_drift("Service starts early", ["service starts before March"]) == ["early"]
    assert qualifier_drift("Most riders have no car", ["most of the riders"]) == []


def _ctx(cfg: dict, text: str) -> Ctx:
    words = mark_words(words_from(text, "DANA"))
    return Ctx(words, build_units(words, cfg), None, None, cfg)


def _sot(ctx: Ctx, w0: int, w1: int) -> dict:
    return {
        "type": "sot",
        "role": "hook",
        "units": [ctx.units[0]["id"]],
        "w0": w0,
        "w1": w1,
        "text": " ".join(w["text"] for w in ctx.words[w0 : w1 + 1]),
        "speaker": "DANA",
        "src_start": ctx.words[w0]["start"],
    }


def test_bite_cut_before_a_qualifier_is_blocked(cfg: dict) -> None:
    ctx = _ctx(cfg, "The start date is safe unless we miss the hiring target.")
    cut = {"id": "a1-20", "mode": "soundbite", "estimate_s": 2, "beats": [_sot(ctx, 0, 4)], "overlays": []}
    review_cuts([cut], ctx)
    assert cut["editorial"]["status"] == "blocked"
    assert any("unless" in i["problem"] for i in cut["editorial"]["issues"])
    assert held(cut)


def test_whole_sentence_is_ok_and_approval_tracks_content(cfg: dict) -> None:
    ctx = _ctx(cfg, "We are still short eleven drivers.")
    cut = {
        "id": "a1-20",
        "mode": "soundbite",
        "estimate_s": 2,
        "beats": [_sot(ctx, 0, 5)],
        "overlays": [{"type": "stat", "beat": 0, "value": "11", "label": "drivers short", "sources": ["u001"]}],
    }
    review_cuts([cut], ctx)
    assert cut["editorial"]["status"] == "ok"
    approve(cut, "editor")
    assert cut["editorial"]["approved_fp"] == cut_fingerprint(cut)
    cut["overlays"][0]["value"] = "12"  # someone edits the card after approval
    review_cuts([cut], ctx)
    assert not cut["editorial"]["approved"]
    assert cut["editorial"]["status"] == "blocked"  # 12 is not in the source


def test_bite_with_misheard_caption_words_is_held(cfg: dict) -> None:
    # NASA's IM-1 live captions: "...the tapping residual tank wanties so that is what tells us..."
    cfg["captions"]["unclear"] = ["tank wanties"]
    from story_to_social.units import fix_words

    words = mark_words(fix_words(words_from("We are seeing the tapping residual tank wanties right now.", "S0"), cfg))
    ctx = Ctx(words, build_units(words, cfg), None, None, cfg)
    assert ctx.units[0]["unclear"] == "tank wanties"
    cut = {"id": "a1-20", "mode": "soundbite", "estimate_s": 4, "beats": [_sot(ctx, 0, 9)], "overlays": []}
    review_cuts([cut], ctx)
    ed = cut["editorial"]
    assert ed["status"] == "blocked" and any(i["kind"] == "captions" for i in ed["issues"])


def test_hook_that_leans_on_a_gesture_gets_a_note(cfg: dict) -> None:
    ctx = _ctx(cfg, "About two miles per hour this way.")
    cut = {"id": "a1-20", "mode": "soundbite", "estimate_s": 3, "beats": [_sot(ctx, 0, 6)], "overlays": []}
    review_cuts([cut], ctx)
    assert any("shows rather than says" in i["problem"] for i in cut["editorial"]["issues"])


def test_bite_cut_short_before_a_pointing_back_next_bite_is_held(cfg: dict) -> None:
    # real IM-1 case (qwen3.5:9b plan): the hook stopped at "and we came down," and the next bite opened "That
    # is walking speed", so the cut said 5,000 mph was walking speed. The rules only warned; now they hold
    text = (
        "We were traveling 5,000 miles per hour, and we came down, and touched down at about 6 miles per hour. "
        "That is walking speed, so that is kind of, just an interesting metric for you."
    )
    ctx = _ctx(cfg, text)
    ws = [w["text"] for w in ctx.words]
    down, that = ws.index("down,"), ws.index("That")
    nxt = _sot(ctx, that, len(ws) - 1) | {"role": "evidence"}
    cut = {"id": "a2-30", "mode": "soundbite", "estimate_s": 9, "beats": [_sot(ctx, 0, down), nxt], "overlays": []}
    review_cuts([cut], ctx)
    ed = cut["editorial"]
    assert ed["status"] == "blocked"
    assert any("points back" in i["problem"] and i["severity"] == "block" for i in ed["issues"])
    # the editor's fix: the hook runs to the end of the speaker's sentence
    cut["beats"][0] = _sot(ctx, 0, that - 1)
    review_cuts([cut], ctx)
    assert not any("points back" in i["problem"] for i in cut["editorial"]["issues"])
