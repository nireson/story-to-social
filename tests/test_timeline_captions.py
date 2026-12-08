import itertools
from fractions import Fraction

from conftest import words_from
from story_to_social.captions import chunk, cues
from story_to_social.timeline import Quantizer, place_overlays, tighten_span
from story_to_social.units import mark_words


def test_tighten_removes_fillers_and_long_pauses(cfg: dict) -> None:
    ws = words_from("we are um short", step=0.4)
    ws[3]["start"] += 1.5  # a long pause before "short"
    ws[3]["end"] += 1.5
    ws = mark_words(ws)
    pieces = tighten_span(ws, 0, 3, cfg["edit"])
    kept = [ws[i]["text"] for p in pieces for i in p["words"]]
    assert kept == ["we", "are", "short"]
    assert len(pieces) == 2 and pieces[1]["jump"]
    assert sum(p["out"] - p["in"] for p in pieces) < ws[3]["end"] - ws[0]["start"] - 1.0


def test_quantizer_never_drifts() -> None:
    q = Quantizer(Fraction(30000, 1001))
    for _ in range(100):
        q.add(0.37)
    assert abs(q.frames / float(Fraction(30000, 1001)) - 37.0) < 1 / 29.97


def test_captions_keep_number_with_unit() -> None:
    ws = [
        {"text": t, "t0": i * 0.3, "t1": i * 0.3 + 0.25, "beat": 0}
        for i, t in enumerate("it comes every twelve minutes all day long now".split())
    ]
    for c in chunk(ws, max_words=4, max_chars=24):
        assert c[-1]["text"] != "twelve"


def test_cues_hold_until_next_and_apply_fixes(cfg: dict) -> None:
    cfg["captions"]["fixes"] = {"riverton transit": "Riverton Transit"}
    ws = [
        {"text": t, "t0": i * 0.3, "t1": i * 0.3 + 0.25, "beat": 0}
        for i, t in enumerate("I run riverton transit.".split())
    ]
    out = cues(ws, cfg, total=3.0)
    assert out[0]["text"] == "I run Riverton Transit."
    assert out[-1]["t1"] <= 3.0


def test_one_graphic_on_screen_at_a_time(cfg: dict) -> None:
    cut = {
        "overlays": [
            {"type": "hook_text", "text": "x"},
            {"type": "subject", "beat": 0, "text": "y"},
            {"type": "stat", "beat": 0, "value": "11", "label": "drivers"},
        ]
    }
    ovs = place_overlays(cut, [(0.0, 6.0), (6.0, 12.0)], [], cfg, 12.0)
    ovs.sort(key=lambda o: o["t0"])
    assert all(a["t1"] <= b["t0"] for a, b in itertools.pairwise(ovs))
