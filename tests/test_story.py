import json
from pathlib import Path

import pytest

from story_to_social.config import DEFAULTS
from story_to_social.story import extract_html, load_story
from story_to_social.util import S2SError

BODY = (
    "The Riverton City Council voted 6-1 on Tuesday to approve a $4.2 million plan to expand bus service. "
    "The plan adds buses and extends evening hours on the route. Service is set to begin in March. "
    '"This is a good day for riders," the director said after the vote. ' * 2
)


def test_markdown_story_title_byline_and_sentences(tmp_path: Path) -> None:
    p = tmp_path / "story.md"
    p.write_text(f"# Council approves bus plan\n\nBy Staff Reporter\n\n{BODY}\n")
    st = load_story(str(p), DEFAULTS)
    assert st["title"] == "Council approves bus plan"
    assert st["sentences"][0] == {"id": "s000", "text": "Council approves bus plan", "para": -1, "headline": True}
    assert not any("Staff Reporter" in s["text"] for s in st["sentences"])
    assert st["quotes"] and st["quotes"][0]["text"].startswith("This is a good day")


def test_html_prefers_json_ld_article_body() -> None:
    ld = json.dumps({"@type": "NewsArticle", "headline": "Bus plan", "articleBody": BODY * 2})
    raw = f"<html><head><script type='application/ld+json'>{ld}</script></head><body><p>Subscribe!</p></body></html>"
    title, body = extract_html(raw)
    assert title == "Bus plan"
    assert body.startswith("The Riverton City Council")


def test_too_short_story_is_an_error(tmp_path: Path) -> None:
    p = tmp_path / "s.txt"
    p.write_text("Too short.")
    with pytest.raises(S2SError):
        load_story(str(p), DEFAULTS)
