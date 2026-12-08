"""Checks on real, public-domain inputs: excerpts of NASA's own caption files (tests/fixtures/real/) and
text snapshots of NASA's published stories (examples/real/*/story.md). See SOURCES.md."""

from __future__ import annotations

import json
import re
from pathlib import Path

import pytest

from story_to_social import novelty
from story_to_social.config import load_config
from story_to_social.editorial import GESTURE, social_issues
from story_to_social.story import clean_title, extract_html, load_story
from story_to_social.subtitles import replay_from_log, trim_srt
from story_to_social.transcript import load_transcript, recase
from story_to_social.units import build_units, fix_words, mark_words
from story_to_social.util import S2SError

REAL = Path(__file__).parent / "fixtures" / "real"
EXAMPLES = Path(__file__).parent.parent / "examples" / "real"


def _cues(text: str) -> list[tuple[float, float, str]]:
    out = []
    for b in re.split(r"\n\s*\n", text.strip()):
        m = re.search(r"(\d+):(\d+):(\d+),(\d+) --> (\d+):(\d+):(\d+),(\d+)", b)
        g = [int(x) for x in m.groups()]
        out.append(
            (
                g[0] * 3600 + g[1] * 60 + g[2] + g[3] / 1000,
                g[4] * 3600 + g[5] * 60 + g[6] + g[7] / 1000,
                b.split("\n", 2)[2],
            )
        )
    return out


def _words(path: Path, story: dict | None = None, cfg: dict | None = None) -> list[dict]:
    ws = load_transcript(path)["words"]
    if story is not None:
        recase(ws, " ".join(s["text"] for s in story["sentences"]))
    return mark_words(fix_words(ws, cfg or load_config()))


# ---------------------------------------------------------------- trimming the IM-1 conference captions
def test_trim_shifts_clips_and_never_runs_past_the_clip() -> None:
    """The IM-1 clip is 340-640 s of the conference; a stream copy comes out at 300.17 s. A plain
    `-ss 340 -t 300` on the SRT left a cue running to 301.2 s, which the run's length check rejects."""
    text, n = trim_srt((REAL / "im1_full_excerpt.srt").read_text(), 340, 300.17)
    cues = _cues(text)
    assert n == len(cues) > 100
    assert cues[0][0] >= 0 and all(t1 <= 300.17 + 1e-6 for _, t1, _ in cues)
    assert all(t1 > t0 for t0, t1, _ in cues)
    # "IS, BUT HERE WE HAVE ONE OF THE" starts 0.5 s before the clip: dropped, so the clip opens on a whole cue
    assert cues[0][2].startswith("PUBLIC AFFAIRS CAMERAS")
    assert any("TIPPED LIKE THIS" in c for *_, c in cues)
    with pytest.raises(S2SError):
        trim_srt((REAL / "im1_full_excerpt.srt").read_text(), 5000, 10)


def test_trimmed_captions_load_as_live_broadcast_captions(tmp_path: Path) -> None:
    text, _ = trim_srt((REAL / "im1_full_excerpt.srt").read_text(), 340, 300.17)
    p = tmp_path / "im1.srt"
    p.write_text(text)
    tr = load_transcript(p)
    ws = tr["words"]
    assert tr["timing"] == "cue" and all(w.get("caps") for w in ws)
    assert max(w["end"] for w in ws) <= 300.17 + 1e-6
    # ">>" marks a new voice: the moderator thanking Steve comes after the CEO's remarks
    i = next(k for k, w in enumerate(ws) if w["text"].lower() == "steve.")
    assert ws[i - 3]["text"].lower() == "thanks" and ws[i - 3]["speaker"] != ws[i - 4]["speaker"]


def test_recase_spells_names_the_way_nasa_story_does(tmp_path: Path) -> None:
    story = load_story(str(EXAMPLES / "im1" / "story.md"), load_config())
    text, _ = trim_srt((REAL / "im1_full_excerpt.srt").read_text(), 340, 300.17)
    p = tmp_path / "im1.srt"
    p.write_text(text)
    said = " ".join(w["text"] for w in _words(p, story))
    assert "NASA Doppler" in said  # NASA DOPPLER LIDIR FROM LANGLEY RESEARCH CENTER
    assert "the Moon." in said and "Steve." in said
    assert "in the Z direction, this direction" in said  # a lone capital is a letter, not a stutter
    # names the release never mentions stay lower case: captions.fixes spells them
    assert "from langley research" in said
    cfg = load_config()
    cfg["captions"]["fixes"] = {"langley": "Langley", "joel kearns": "Joel Kearns"}
    said = " ".join(w["text"] for w in _words(p, story, cfg))
    assert "from Langley research" in said and "Joel Kearns." in said


# ---------------------------------------------------------------- caption fixes and mis-hearings
def test_phrase_fixes_reach_the_words_with_their_timing(tmp_path: Path) -> None:
    text, _ = trim_srt((REAL / "im1_full_excerpt.srt").read_text(), 340, 300.17)
    p = tmp_path / "im1.srt"
    p.write_text(text)
    cfg = load_config()
    cfg["captions"]["fixes"] = {"lanner": "lander", "power decent": "powered descent", "lidir": "Lidar"}
    cfg["captions"]["unclear"] = ["tank wanties", "the robbing"]
    raw = load_transcript(p)["words"]
    ws = mark_words(fix_words(raw, cfg))
    said = " ".join(w["text"] for w in ws)
    assert "lanner" not in said.lower() and "the lander is leaning on" in said
    assert "powered descent initiation" in said and "Doppler Lidar" in said.replace("doppler", "Doppler")
    k = next(i for i, w in enumerate(ws) if w["text"] == "powered")
    old = next(i for i, w in enumerate(raw) if w["text"] == "power")
    assert ws[k]["start"] == raw[old]["start"] and ws[k + 1]["end"] == raw[old + 1]["end"]
    assert ws[k]["end"] <= ws[k + 1]["start"]
    flagged = [w["text"] for w in ws if w.get("unclear")]
    # the two listed phrases, plus "is thousand miles" (a scale word whose number the captions dropped)
    assert flagged == ["is", "thousand", "miles", "tank", "wanties", "the", "robbing,"]
    units = build_units(ws, cfg)
    bad = [u for u in units if u["unclear"]]
    assert bad and all(any(k in u["text"] for k in ("wanties", "robbing", "thousand")) for u in bad)


def test_fix_can_shorten_a_phrase_and_keeps_sentence_case() -> None:
    cfg = load_config()
    cfg["captions"]["fixes"] = {"first 6 a kind": "first-of-a-kind", "boeing powered": "being powered"}
    ws = [
        {"text": t, "start": i * 0.5, "end": i * 0.5 + 0.4, "speaker": "S0"}
        for i, t in enumerate("Our first 6 a kind engine. Arrays are Boeing powered. First 6 a kind.".split())
    ]
    out = fix_words(ws, cfg)
    said = " ".join(w["text"] for w in out)
    assert said == "Our first-of-a-kind engine. Arrays are being powered. First-of-a-kind."


# ---------------------------------------------------------------- the story vs. the interview
def test_iceland_story_already_quotes_garcia_and_left_out_the_three_pillars() -> None:
    """NASA's Iceland feature quotes Angela Garcia's 'transformational science' line, which is also in the
    video. The 'three big pillars' line and the volcanic features 'created not long ago' are not in it."""
    cfg = load_config(sets=["llm.provider=none"])
    story = load_story(str(EXAMPLES / "iceland" / "story.md"), cfg)
    ws = _words(REAL / "iceland.srt", story, cfg)
    units = build_units(ws, cfg)
    nov = novelty.score(units, story, cfg, None)["units"]

    def label(fragment: str) -> str:
        u = next(u for u in units if fragment in u["clean"].lower())
        return nov[u["id"]]["label"]

    assert label("transformational science") in ("quoted", "covered")
    assert label("three big pillars") == "new"
    assert label("created not long ago") == "new"


def test_x59_story_left_out_the_pilots_own_lines() -> None:
    cfg = load_config(sets=["llm.provider=none"])
    story = load_story(str(EXAMPLES / "x59" / "story.md"), cfg)
    units = build_units(_words(REAL / "x59.srt", story, cfg), cfg)
    nov = novelty.score(units, story, cfg, None)["units"]
    team = next(u for u in units if "had my back" in u["clean"])
    assert nov[team["id"]]["label"] == "new"


# ---------------------------------------------------------------- story pages
def test_site_suffix_comes_off_the_headline() -> None:
    assert (
        clean_title("NASA Tech Contributes to Soft Moon Landing, Agency Science Underway - NASA", "NASA")
        == "NASA Tech Contributes to Soft Moon Landing, Agency Science Underway"
    )
    assert (
        clean_title(
            "NASA's Artemis II Crew Uses Iceland Terrain for Lunar Training - NASA Science", "", "science.nasa.gov"
        )
        == "NASA's Artemis II Crew Uses Iceland Terrain for Lunar Training"
    )
    # a dash that is part of the headline stays
    assert clean_title("Council votes 6-1 - and riders cheer", "City Paper") == "Council votes 6-1 - and riders cheer"


def test_story_page_drops_contacts_related_links_and_teasers() -> None:
    body = " ".join(["The lander touched down near the south pole and is sending data home to Houston."] * 4)
    raw = (
        "<html><head><meta property='og:title' content='Lander Touches Down - NASA'>"
        "<meta property='og:site_name' content='NASA'></head><body><article>"
        f"<p>{body}</p>"
        "<p>Pat Example / Sam Example Headquarters, Washington 202-555-0100 pat.example@agency.gov</p>"
        "<h3 class='related-article-title'>Another Mission Story From The Same Site Entirely</h3>"
        "<h2>Discover More Topics From NASA</h2>"
        "<p>Through Artemis, NASA will address high priority science questions, focusing on those that are best"
        " accomplished by on-site human explorers&hellip;</p>"
        "</article></body></html>"
    )
    title, text = extract_html(raw)
    assert title == "Lander Touches Down"
    assert "Another Mission" not in text and "Discover More" not in text
    from story_to_social import story as story_mod

    st = story_mod.load_story("text:" + text, load_config())
    joined = " ".join(s["text"] for s in st["sentences"])
    assert "202-555" not in joined and "@" not in joined and "on-site human explorers" not in joined


def test_story_snapshots_carry_no_contact_lines() -> None:
    for p in EXAMPLES.glob("*/story.md"):
        t = p.read_text()
        assert "@" not in t and not re.search(r"\d{3}-\d{3}-\d{4}", t), p
        st = load_story(str(p), load_config())
        assert not st["title"].endswith(("- NASA", "- NASA Science")), p
        assert not any(s["text"].startswith("<!--") for s in st["sentences"]), p


# ---------------------------------------------------------------- editorial checks seen on real runs
class _Ctx:
    def __init__(self, units, story, cfg):
        self.units, self.story, self.cfg = units, story, cfg


def test_post_copy_that_goes_past_the_speaker_is_flagged() -> None:
    """qwen3.5:9b wrote 'New telemetry reveals the true orientation' and #SpaceX for an IM-1 cut whose
    speaker said only that the tank readings told them the orientation."""
    cfg = load_config()
    unit = {
        "id": "u001",
        "clean": "We noticed in the Z direction it is where we are seeing the residual tank quantities, so that is "
        "what tells us the orientation of the lander.",
    }
    cut = {
        "beats": [{"type": "sot", "units": ["u001"], "text": unit["clean"]}],
        "social": {
            "caption": "New telemetry reveals the true orientation of Odysseus on the Moon.",
            "hashtags": ["#Odysseus", "#SpaceX", "#MoonLanding"],
        },
    }
    story = {"sentences": [{"text": "Odysseus landed on the Moon near Malapert A."}]}
    found = social_issues(cut, _Ctx([unit], story, cfg))
    probs = " ".join(p for _, _, p, _ in found)
    assert "'reveals'" in probs and "'true'" in probs
    assert "#SpaceX" in probs and "'#Odysseus'" not in probs and "#MoonLanding" not in probs


def test_hook_that_leans_on_a_gesture_is_noticed() -> None:
    # IM-1: "About two miles per hour this way. And a foot in the surface and the lander has tipped like this."
    assert GESTURE.search("About two miles per hour this way.")
    assert GESTURE.search("the lander has tipped like this.")
    assert not GESTURE.search("We came down at about six miles per hour.")


# ---------------------------------------------------------------- replays from real runs
def test_replay_from_log_keeps_order_per_task(tmp_path: Path) -> None:
    d = tmp_path / "llm_log"
    d.mkdir()
    for i, (task, reply) in enumerate(
        [("adjudicate", {"units": []}), ("plan", "{bad"), ("plan", {"angles": []}), ("review", {"cuts": []})], 1
    ):
        payload = reply if isinstance(reply, str) else json.dumps(reply)
        (d / f"{i:02d}_{task}.json").write_text(json.dumps({"task": task, "reply": payload}))
    data = replay_from_log(d, "recorded")
    assert data["_about"] == "recorded"
    assert data["plan"] == ["{bad", {"angles": []}] and data["adjudicate"] == [{"units": []}]


@pytest.mark.parametrize("name", ["x59", "iceland", "im1"])
def test_real_configs_load_and_credit_nasa(name: str) -> None:
    cfg = load_config([EXAMPLES / name / "config.yaml"])
    credit = cfg["brand"]["credit"]
    assert "NASA" in credit and "endorse" in credit.lower()
    assert cfg["brand"]["badge"]
    if (EXAMPLES / name / "replay.json").exists():
        rep = json.loads((EXAMPLES / name / "replay.json").read_text())
        assert "plan" in rep and "recorded" in rep["_about"].lower()


def test_card_naming_a_person_nobody_identified_is_caught() -> None:
    """Live X-59 run (qwen3.5:9b): the model wrote a subject card 'Pilot Nils Larson' over a hook, although
    NASA's captions don't say who speaks and the video has several team members."""
    from story_to_social.editorial import unverified_names

    cfg = load_config([EXAMPLES / "x59" / "config.yaml"])
    story = load_story(str(EXAMPLES / "x59" / "story.md"), cfg)
    cut = {"overlays": [{"type": "subject", "beat": 0, "text": "Pilot Nils Larson"}]}
    assert [n for _, n in unverified_names(cut, _Ctx([], story, cfg))] == ["Nils Larson"]
    cfg["brand"]["speakers"] = {"S0": {"name": "Nils Larson", "title": "NASA test pilot"}}
    assert unverified_names(cut, _Ctx([], story, cfg)) == []


def test_scale_word_without_its_number_is_never_played(tmp_path: Path) -> None:
    """NASA's IM-1 captions: "THAT IS THOUSAND MILES" (the audio says "about 600,000 miles"). Left alone, the
    9B model put a '1,000 miles' stat card on screen."""
    text, _ = trim_srt((REAL / "im1_full_excerpt.srt").read_text(), 340, 300.17)
    p = tmp_path / "im1.srt"
    p.write_text(text)
    ws = mark_words(fix_words(load_transcript(p)["words"], load_config()))
    flagged = " ".join(w["text"] for w in ws if w.get("unclear"))
    assert "is thousand miles" in flagged
    assert not any(
        w.get("unclear") and "000" in w["text"]
        for w in fix_words(load_transcript(p)["words"], load_config([EXAMPLES / "im1" / "config.yaml"]))
    )
    fixed = " ".join(
        w["text"] for w in fix_words(load_transcript(p)["words"], load_config([EXAMPLES / "im1" / "config.yaml"]))
    )
    assert "That's about 600,000 miles due to the trajectory" in fixed


def test_mph_on_a_card_is_the_speakers_miles_per_hour() -> None:
    from story_to_social.editorial import card_issues

    said = "We were traveling 5,000 miles per hour, and we came down, and touched down at about 6 miles per hour."
    found = card_issues({"type": "stat", "value": "~5,000 mph", "label": "to 6 mph"}, [said])
    assert not any("'mph'" in p or "per hour" in p for _, p, _ in found), found
