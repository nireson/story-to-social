"""Save a published story as the text the tool reads (headline + paragraphs, contact lines and page furniture
removed), so a job keeps working when the page changes. Used for examples/real/*/story.md.

    uv run python scripts/snapshot_story.py URL_OR_HTML OUT.md --retrieved 2026-12-08
"""

from __future__ import annotations

import argparse
from pathlib import Path

from story_to_social.config import load_config
from story_to_social.story import load_story


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("src", help="story URL or saved .html")
    ap.add_argument("out", help="Markdown file to write")
    ap.add_argument("--url", help="the page's URL, recorded in the file (default: src if it is a URL)")
    ap.add_argument("--retrieved", required=True, help="date the page was retrieved, YYYY-MM-DD")
    a = ap.parse_args()
    st = load_story(a.src, load_config())
    paras: dict[int, list[str]] = {}
    for s in st["sentences"]:
        if not s.get("headline"):
            paras.setdefault(s["para"], []).append(s["text"])
    url = a.url or st.get("url") or a.src
    body = "\n\n".join(" ".join(v) for _, v in sorted(paras.items()))
    Path(a.out).write_text(
        f"# {st['title']}\n\n<!-- source: {url} ; retrieved {a.retrieved} ; text as extracted by story-to-social "
        "(page furniture and press-contact lines removed) -->\n\n" + body + "\n",
        encoding="utf-8",
    )
    print(f"{a.out}: {len(st['sentences']) - 1} sentences")


if __name__ == "__main__":
    main()
