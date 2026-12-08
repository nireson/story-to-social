"""Deliverables beside the videos: review page, social copy, VO script, and NLE edit plans."""

from __future__ import annotations

import html
from pathlib import Path
from typing import Any

from .editorial import held
from .util import tc, write_json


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


def social_copy(cuts: list[dict], story: dict | None) -> str:
    lines = ["# Social copy", ""]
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
        lines += [f"Source story: {story['title']}", ""]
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


_CSS = """
body{font:15px/1.5 system-ui,sans-serif;max-width:1100px;margin:2rem auto;padding:0 1rem;color:#1d1d1f}
h1{font-size:1.6rem}h2{font-size:1.2rem;margin-top:2.2rem;border-top:1px solid #ddd;padding-top:1rem}
.cut{display:flex;gap:1.5rem;align-items:flex-start}.cut video{width:270px;border-radius:8px;background:#000}
.badge{display:inline-block;padding:.1rem .5rem;border-radius:4px;font-size:.8rem;font-weight:600;color:#fff}
.ok{background:#2e7d32}.warn{background:#b8860b}.blocked{background:#c62828}.approved{background:#1565c0}
table{border-collapse:collapse;width:100%;font-size:.9rem}td,th{border-bottom:1px solid #eee;padding:.3rem;
text-align:left;vertical-align:top}.NEW{color:#2e7d32;font-weight:700}.PART{color:#b8860b}.COV,.QUOT{color:#888}
.issue-block{color:#c62828}.issue-warn{color:#8a6d00}.small{color:#666;font-size:.85rem}
"""


def review_html(
    job: dict[str, Any], cuts: list[dict], renders: dict[str, dict], units: list[dict], nov: dict | None, out: Path
) -> Path:
    e = html.escape
    parts = [
        f"<!doctype html><meta charset=utf-8><title>Review: {e(job['name'])}</title><style>{_CSS}</style>",
        f"<h1>story-to-social review: {e(job['name'])}</h1>",
        f"<p class=small>Format: <b>{e(job['format'])}</b> ({e('; '.join(job.get('format_reasons', [])))}). "
        f"Planner: <b>{e(job['planner'])}</b>. Story: {e(job.get('story_title') or 'none')}.</p>",
    ]
    if job.get("warnings"):
        parts.append(
            "<details><summary>Planner notes</summary><ul>"
            + "".join(f"<li>{e(w)}</li>" for w in job["warnings"][:40])
            + "</ul></details>"
        )
    for c in cuts:
        ed = c.get("editorial") or {}
        st = "approved" if ed.get("approved") else ed.get("status", "ok")
        parts.append(f"<h2>{e(c['id'])}: {e(c.get('title') or '')} <span class='badge {st}'>{e(st)}</span></h2>")
        parts.append(f"<p class=small>{e(c.get('why') or '')}</p><div class=cut>")
        for key, r in sorted(renders.items()):
            if key.startswith(c["id"] + "_"):
                parts.append(
                    f"<div><video controls preload=metadata src='render/{e(r['video'])}' "
                    f"poster='render/{e(r['cover'])}'></video><div class=small>{e(key)}: QC "
                    f"{e(r['qc']['status'])} {e(str(r['qc']['checks']))}</div></div>"
                )
        parts.append("<div style='flex:1'><table><tr><th>#</th><th>Beat</th><th>What plays</th></tr>")
        for bi, b in enumerate(c["beats"]):
            what = (
                f"{e(b.get('speaker') or '')} at {tc(b['src_start'])}: &ldquo;{e(b['text'])}&rdquo;"
                if b["type"] == "sot"
                else f"VO: &ldquo;{e(b['text'])}&rdquo; <span class=small>({e(', '.join(b.get('sources', [])))})</span>"
            )
            parts.append(f"<tr><td>{bi}</td><td>{e(b['role'])}</td><td>{what}</td></tr>")
        parts.append("</table>")
        for o in c.get("overlays", []):
            txt = (
                f"{o.get('value', '')} {o.get('label', '')}"
                if o["type"] == "stat"
                else o.get("text") or o.get("speaker", "")
            )
            parts.append(f"<div class=small>Graphic ({e(o['type'])}, beat {o.get('beat', 0)}): {e(str(txt))}</div>")
        issues = ed.get("issues") or []
        if issues:
            parts.append(
                "<ul>"
                + "".join(
                    f"<li class='issue-{e(i['severity'])}'><b>{e(i['severity'])}</b> {e(i.get('kind', ''))}"
                    f" (beat {e(str(i.get('beat')))}, {e(i.get('by', ''))}): {e(i['problem'])}"
                    + (f" <i>Fix: {e(i['fix'])}</i>" if i.get("fix") else "")
                    + "</li>"
                    for i in issues
                )
                + "</ul>"
            )
        if ed.get("approved"):
            parts.append(
                f"<p class=small>Approved by {e(ed.get('approved_by') or '')} at {e(ed.get('approved_at') or '')}</p>"
            )
        parts.append("</div></div>")
    if nov and nov.get("has_story"):
        parts.append(
            "<h2>What the video has that the story doesn't</h2><table><tr><th>Unit</th><th>Time</th>"
            "<th>vs story</th><th>Text</th></tr>"
        )
        tags = {"new": "NEW", "partial": "PART", "covered": "COV", "quoted": "QUOT"}
        for u in units:
            lab = nov["units"].get(u["id"], {}).get("label", "")
            if lab in tags:
                parts.append(
                    f"<tr><td>{u['id']}</td><td>{tc(u['start'])}</td><td class={tags[lab]}>{tags[lab]}</td>"
                    f"<td>{e(u['clean'])}</td></tr>"
                )
        parts.append("</table>")
    out.write_text("\n".join(parts), encoding="utf-8")
    return out
