"""Two guards from real NASA jobs:

* Iceland: NASA's burned-in name tags are wider than a 9:16 slice, so a centre crop cut Kelsey Young's tag in
  half. Declared burned-in spans now render in the fit layout, which keeps the whole picture.
* IM-1: NASA's live captions have "5,000 miles per hour" where the speaker said 25,000 (three whisper models
  agree). A second transcript of the same audio now holds a cut that plays a number it doesn't have.
"""

from __future__ import annotations

from fractions import Fraction
from pathlib import Path

import pytest

from conftest import words_from
from story_to_social import render
from story_to_social.config import load_config
from story_to_social.crosscheck import compare
from story_to_social.subtitles import trim_srt
from story_to_social.transcript import load_transcript
from story_to_social.units import fix_words, mark_words
from story_to_social.util import S2SError

REAL = Path(__file__).parent / "fixtures" / "real"
EXAMPLES = Path(__file__).parent.parent / "examples" / "real"
ICELAND_SPANS = [[25.5, 29.0], [77.75, 82.0], [127.5, 132.5], [164.0, 167.0]]


# ---------------------------------------------------------------- burned-in graphics
def test_overlap_of_a_stretch_with_declared_spans() -> None:
    assert render.burned_in_overlap(ICELAND_SPANS, 28.011, 34.511)  # a1 beat 3: Kelsey Young's tag, 25.5-29
    assert render.burned_in_overlap(ICELAND_SPANS, 20.0, 25.6)
    assert not render.burned_in_overlap(ICELAND_SPANS, 29.0, 40.0)  # starts where the span ends
    assert not render.burned_in_overlap(ICELAND_SPANS, 62.178, 67.811)
    assert not render.burned_in_overlap([], 0, 100) and not render.burned_in_overlap(None, 0, 100)


def test_iceland_config_declares_the_name_tags_and_bad_spans_are_refused() -> None:
    cfg = load_config([EXAMPLES / "iceland" / "config.yaml"])
    assert cfg["render"]["burned_in"] == ICELAND_SPANS
    with pytest.raises(S2SError):
        load_config(sets=["render.burned_in=[[5, 3]]"])
    with pytest.raises(S2SError):
        load_config(sets=["render.burned_in=[1, 2, 3]"])


def _filter_used(monkeypatch: pytest.MonkeyPatch, cfg: dict, src_in: float, zoom: float) -> str:
    seen: list[str] = []
    monkeypatch.setattr(render, "ffmpeg", lambda *a: seen.append(" ".join(map(str, a))))
    it = {"src": "x.mp4", "in": src_in, "frames": 60, "audio": True}
    render._render_item(it, 0, 1080, 1920, Fraction(30), cfg, Path("seg.mkv"), zoom)
    return seen[0]


def test_a_stretch_with_a_name_tag_is_not_centre_cropped(monkeypatch: pytest.MonkeyPatch) -> None:
    cfg = load_config([EXAMPLES / "iceland" / "config.yaml"])
    tagged = _filter_used(monkeypatch, cfg, 26.0, zoom=1.1)
    assert "boxblur" in tagged and "overlay" in tagged  # whole frame over a blurred fill
    assert "x='(in_w" not in tagged  # no sideways crop slice
    assert "scale=w='trunc(1080*1.0/2)*2'" in tagged  # and no punch-in on it
    clear = _filter_used(monkeypatch, cfg, 62.0, zoom=1.1)
    assert "boxblur" not in clear and "crop=1080:1920" in clear


def test_no_declared_spans_leaves_the_crop_alone(monkeypatch: pytest.MonkeyPatch) -> None:
    cfg = load_config()
    assert "boxblur" not in _filter_used(monkeypatch, cfg, 26.0, zoom=1.0)


# ---------------------------------------------------------------- caption cross-check
def _im1_words(tmp_path: Path) -> list[dict]:
    clip, _ = trim_srt((REAL / "im1_full_excerpt.srt").read_text(), 340, 300.17)
    p = tmp_path / "im1.srt"
    p.write_text(clip)
    return mark_words(load_transcript(p)["words"])


def _span(words: list[dict], first: str, last: str) -> tuple[int, int]:
    toks = [w["text"].lower().strip(",.") for w in words]
    w0 = toks.index(first)
    return w0, w0 + toks[w0:].index(last)


def test_a_number_the_second_transcript_lacks_is_flagged_on_real_captions(tmp_path: Path) -> None:
    words = _im1_words(tmp_path)
    second = tuple(load_transcript(REAL / "im1_second_excerpt.srt")["words"])
    w0, w1 = _span(words, "traveling", "down")
    found = compare(words, w0, w1, second)
    assert found["numbers"] == [5000.0]  # NASA's caption; the second transcript (and the speaker) say 25,000


def test_the_fixed_caption_agrees_with_the_second_transcript(tmp_path: Path) -> None:
    words = _im1_words(tmp_path)
    cfg = load_config([EXAMPLES / "im1" / "config.yaml"])
    fixed = mark_words(fix_words(words, cfg))
    second = tuple(load_transcript(REAL / "im1_second_excerpt.srt")["words"])
    w0, w1 = _span(fixed, "traveling", "down")
    assert compare(fixed, w0, w1, second) == {"numbers": [], "words": []}


def test_a_mis_heard_word_inside_a_bite_is_flagged() -> None:
    caption = words_from("so that is where the residuals in though tanks and the fill levels stay", "S0")
    heard = words_from("so that is where the residuals in the tank and the fill levels stay", "S0")
    found = compare(caption, 0, len(caption) - 1, tuple(heard))
    assert found["words"] == ["though"] and found["numbers"] == []


def test_spelling_variants_and_no_second_transcript_are_not_flagged() -> None:
    caption = words_from("down range traverse of about two miles per hour this way", "S0")
    heard = words_from("downrange traverse of about 2 miles an hour this way", "S0")
    assert compare(caption, 0, len(caption) - 1, tuple(heard)) == {"numbers": [], "words": []}
    assert compare(caption, 0, len(caption) - 1, ()) == {"numbers": [], "words": []}


def test_a_bite_with_a_disputed_number_is_held(cfg: dict, tmp_path: Path) -> None:
    from story_to_social.editorial import review_cuts
    from story_to_social.planner import Ctx
    from story_to_social.units import build_units

    p = tmp_path / "second.srt"
    p.write_text("1\n00:00:00,000 --> 00:00:04,000\nwe were traveling 25,000 miles an hour and we came down\n")
    cfg["captions"]["second_transcript"] = str(p)
    words = mark_words(words_from("We were traveling 5,000 miles per hour and we came down.", "S0", step=0.3))
    ctx = Ctx(words, build_units(words, cfg), None, None, cfg)
    beat = {
        "type": "sot",
        "role": "hook",
        "units": [ctx.units[0]["id"]],
        "w0": 0,
        "w1": len(words) - 1,
        "text": " ".join(w["text"] for w in words),
        "speaker": "S0",
        "src_start": 0.0,
    }
    cut = {"id": "a1-20", "mode": "soundbite", "estimate_s": 4, "beats": [beat], "overlays": []}
    review_cuts([cut], ctx)
    ed = cut["editorial"]
    assert ed["status"] == "blocked"
    assert any(i["kind"] == "captions" and "5,000" in i["problem"] and i["severity"] == "block" for i in ed["issues"])
