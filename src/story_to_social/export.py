"""Deliverables beside the videos: review page, social copy, VO script, and NLE edit plans."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from .editorial import held
from .util import write_json


def edit_plan(cut: dict, edl: dict, aspect: str, size: tuple[int, int], source_name: str, out: Path) -> Path:
    """A plain JSON edit decision list an NLE script can rebuild the cut from (record/source times,
    graphics, captions sidecar). Source paths are file names only, so plans can move between machines."""
    clips = []
    for it in edl["items"]:
        d = it["t1"] - it["t0"]
        clips.append(
            {
                "beat": it["beat"],
                "kind": it["type"],
                "record_in": it["t0"],
                "record_out": it["t1"],
                "source": source_name,
                "source_in": it["in"],
                "source_out": round(it["in"] + d, 3),
                "audio": "source" if it["audio"] else "vo_pending",
            }
        )
    data = {
        "schema": "edit-plan/1",
        "cut": cut["id"],
        "title": cut.get("title", ""),
        "aspect": aspect,
        "width": size[0],
        "height": size[1],
        "fps": edl["fps"],
        "duration": edl["duration"],
        "clips": clips,
        "graphics": [
            {k: o.get(k) for k in ("type", "text", "value", "label", "speaker", "t0", "t1")} for o in edl["overlays"]
        ],
        "captions": f"{cut['id']}_{aspect}.srt",
    }
    return write_json(out, data)


def social_copy(cuts: list[dict], story: dict | None, written_by: str = "", credit: str = "") -> str:
    lines = ["# Social copy", ""]
    if written_by:
        lines += [
            f"Titles and post copy below were written by {written_by}. Check them against the cut before posting.",
            "",
        ]
    if credit:
        lines += [f"Credit to carry with every post: {credit}", ""]
    for c in cuts:
        s = c.get("social") or {}
        lines += [f"## {c['id']}: {c.get('title') or ''}".rstrip(), ""]
        if held(c):
            lines += ["> HELD FOR EDITORIAL REVIEW: do not post until approved.", ""]
        if s.get("caption"):
            lines += [s["caption"], ""]
        if s.get("hashtags"):
            lines += [" ".join(s["hashtags"]), ""]
        if s.get("title_options"):
            lines += ["Title options:", *[f"- {t}" for t in s["title_options"]], ""]
    if story and story.get("title"):
        lines += [f"Source story: {story['title']}" + (f" ({story['url']})" if story.get("url") else ""), ""]
    return "\n".join(lines)


def vo_script(cuts: list[dict]) -> str | None:
    """Two-column-style VO script (as Markdown) for cuts with reporter VO; None when there is none."""
    vo_cuts = [c for c in cuts if any(b["type"] == "vo" for b in c["beats"])]
    if not vo_cuts:
        return None
    lines = ["# VO script", "", "Read each VO line; the soundbites between them play from the source video.", ""]
    for c in vo_cuts:
        lines += [f"## {c['id']}: {c.get('title') or ''}".rstrip(), ""]
        for bi, b in enumerate(c["beats"]):
            if b["type"] == "vo":
                lines.append(f"- **[{c['id']}.{b['id']}] VO:** {b['text']}  _(sources: {', '.join(b['sources'])})_")
            else:
                lines.append(f'- [{bi}] SOT {b.get("speaker") or ""}: "{b["text"]}"')
        lines.append("")
    return "\n".join(lines)


def review_html(
    job: dict[str, Any],
    cuts: list[dict],
    renders: dict[str, dict],
    units: list[dict],
    nov: dict | None,
    story: dict | None,
    out: Path,
    words: list[dict] | None = None,
) -> Path:
    """The review page (see review_page.py)."""
    from .review_page import render_page

    return render_page(job, cuts, renders, units, nov, story, out)
