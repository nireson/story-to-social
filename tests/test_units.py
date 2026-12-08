from conftest import words_from
from story_to_social.units import build_units, hook_score, is_junk, mark_words


def test_fillers_repeats_and_junk_are_flagged() -> None:
    ws = mark_words(words_from("so the the math is um tight candi- okay"))
    flags = {w["text"]: (w["filler"], w.get("repeat", False)) for w in ws}
    assert flags["um"] == (True, False)
    assert ws[1]["repeat"] and not ws[2].get("repeat")
    assert is_junk("candi-") and not is_junk("-30") and not is_junk("I")


def test_split_numbers_are_joined() -> None:
    ws = mark_words(words_from("it costs $67 ,500 today"))
    assert [w["text"] for w in ws] == ["it", "costs", "$67,500", "today"]


def test_abandoned_first_attempt_is_cut_back_to_the_retake() -> None:
    text = "Riverton thinks it can upend the l-l-l. Riverton thinks it can upend the bus market."
    ws = mark_words(words_from(text))
    kept = [w["text"] for w in ws if not w.get("filler")]
    assert " ".join(kept) == "Riverton thinks it can upend the bus market."


def test_units_split_on_sentences_and_speakers(cfg: dict) -> None:
    ws = words_from("Is it safe? ", "REPORTER") + words_from("No, not yet. We are short eleven drivers.", "DANA", 2.0)
    units = build_units(mark_words(ws), cfg, {"reporter"})
    assert [u["clean"] for u in units] == ["Is it safe?", "No, not yet.", "We are short eleven drivers."]
    assert units[0]["reporter"] and units[0]["question"]
    assert units[2]["numbers"] == [11.0]


def test_hook_score_prefers_new_numbers_over_reporter_questions(cfg: dict) -> None:
    ws = words_from("Is it safe? ", "REPORTER") + words_from(
        "We are still short eleven of the thirty-two drivers.", "DANA", 2.0
    )
    q, a = build_units(mark_words(ws), cfg, {"reporter"})
    assert hook_score(a, 1.0, 0.7) > hook_score(q, 1.0, 0.7)
