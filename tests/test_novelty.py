from conftest import words_from
from story_to_social.llm import LLM, ReplayProvider
from story_to_social.novelty import _adjudicate, score
from story_to_social.units import build_units, mark_words

STORY = {
    "title": "Council approves bus plan",
    "words": 60,
    "sentences": [
        {
            "id": "s001",
            "text": "The council voted 6-1 to approve a $4.2 million plan to expand bus service.",
            "para": 0,
        },
        {"id": "s002", "text": "Service under the new schedule is set to begin in March.", "para": 0},
        {"id": "s003", "text": '"This is a good day for riders," the transit director said after the vote.', "para": 1},
    ],
}


def _units(cfg: dict) -> list[dict]:
    lines = [
        "This is a good day for riders.",
        "The council approved a plan to expand bus service for four point two million.",
        "We are still short eleven of the thirty-two drivers we need to run it.",
        "Yeah.",
    ]
    ws, t = [], 0.0
    for line in lines:
        ws += words_from(line, "DANA", t)
        t = ws[-1]["end"] + 1.0
    return build_units(mark_words(ws), cfg)


def test_labels_quoted_covered_new_minor(cfg: dict) -> None:
    units = _units(cfg)
    res = score(units, STORY, cfg)["units"]
    labels = [res[u["id"]]["label"] for u in units]
    assert labels == ["quoted", "covered", "new", "minor"]
    assert res[units[2]["id"]]["new_numbers"] == [11.0, 32.0]


def test_no_story_means_no_labels(cfg: dict) -> None:
    out = score(_units(cfg), None, cfg)
    assert not out["has_story"]
    assert {r["label"] for r in out["units"].values()} == {"n/a"}


def test_llm_adjudication_settles_borderline_units(cfg: dict) -> None:
    units = _units(cfg)
    th = cfg["analysis"]["thresholds"]
    res = {
        units[1]["id"]: {"label": "partial", "coverage": 0.4, "novelty": 0.6, "new_numbers": []},
        units[2]["id"]: {"label": "partial", "coverage": 0.4, "novelty": 0.6, "new_numbers": [11.0]},
    }
    reply = {
        "units": [
            {"id": units[1]["id"], "in_story": "yes", "story_ref": "s001"},
            {"id": units[2]["id"], "in_story": "yes", "story_ref": "s002"},
        ]
    }
    _adjudicate([units[1], units[2]], STORY, res, LLM(ReplayProvider({"adjudicate": reply})), th)
    assert res[units[1]["id"]]["label"] == "covered"
    assert res[units[1]["id"]]["llm_in_story"] == "yes"
    # the model can't clear numbers the story doesn't have
    assert res[units[2]["id"]]["label"] == "partial"
