"""The review page: one self-contained HTML file an editor opens in any browser (desktop or phone).

Top to bottom: what was compared and how the run went; one card per cut (the video, its status, every
editorial finding with its fix, what plays beat by beat, the graphics as rendered, the social copy, and
the approve command for held cuts); then the comparison the tool is built on, the published story beside
the interview, with every interview line tagged by what the story already had.
"""

from __future__ import annotations

import html
import math
import re
from pathlib import Path
from typing import Any

from .editorial import held
from .speakers import speaker_info
from .util import tc

E = html.escape

LABELS = {
    "new": ("NEW", "Not in the story"),
    "partial": ("PART", "Partly in the story"),
    "covered": ("COVERED", "The story covers this"),
    "quoted": ("QUOTED", "The story quotes this"),
    "question": ("Q", "Reporter's question"),
    "minor": ("SHORT", "Too short to compare"),
    "repeat": ("REPEAT", "Said again (the first take is used)"),
    "n/a": ("", ""),
}
GRAPHIC_NAMES = {
    "hook_text": "Title card",
    "lower_third": "Name tag",
    "stat": "Stat card",
    "subject": "Subject tag",
    "label": "Section label",
    "context": "Context card",
    "end_card": "End card",
    "badge": "Source tag",
}
STATUS_TEXT = {
    "ok": "Ready",
    "warn": "Ready, with notes",
    "blocked": "Held for review",
    "approved": "Approved",
}

CSS = """
:root{--accent:#E4572E;--ink:#1b1b1d;--muted:#55565c;--line:#e4e2dc;--bg:#f4f3ef;--card:#fff;
--ok:#1f7a3a;--warn:#946200;--block:#b42318;--appr:#1d4ed8}
*{box-sizing:border-box}
body{margin:0;background:var(--bg);color:var(--ink);font:15px/1.55 -apple-system,BlinkMacSystemFont,"Segoe UI",
Roboto,"Helvetica Neue",Arial,sans-serif;font-variant-numeric:tabular-nums}
a{color:inherit}
.wrap{max-width:1180px;margin:0 auto;padding:28px 24px 64px}
header.top{border-top:6px solid var(--accent);background:var(--card);padding:22px 26px 20px;border-radius:0 0 12px 12px;
box-shadow:0 1px 2px rgba(0,0,0,.05)}
.kicker{text-transform:uppercase;letter-spacing:.08em;font-size:12px;font-weight:700;color:var(--accent);margin:0 0 6px}
h1{font:700 30px/1.2 Georgia,"Iowan Old Style","Times New Roman",serif;margin:0 0 10px;letter-spacing:-.01em}
.meta{color:var(--muted);font-size:13.5px;margin:0}
.meta b{color:var(--ink);font-weight:600}
.summary{display:flex;flex-wrap:wrap;gap:8px;margin:16px 0 0}
.pill{display:inline-flex;align-items:center;gap:6px;border-radius:999px;padding:3px 11px;font-size:12px;
font-weight:700;letter-spacing:.04em;text-transform:uppercase;white-space:nowrap}
.pill.ok{background:#e3f3e7;color:var(--ok)}.pill.warn{background:#fbf0d5;color:var(--warn)}
.pill.blocked{background:#fde4e1;color:var(--block)}.pill.approved{background:#e0e9fd;color:var(--appr)}
.pill.neutral{background:#ecebe6;color:var(--muted)}
.banner{margin:18px 0 0;padding:12px 16px;border-radius:10px;background:#fde4e1;color:#7a1a12;font-size:14px;
border-left:5px solid var(--block)}
.gap{margin:18px 0 0;display:grid;grid-template-columns:1.6fr 1fr;gap:14px}
.gap>div{background:var(--bg);border-radius:10px;padding:12px 16px;font-size:14px}
.gap h3{margin:0 0 4px;font-size:12px;text-transform:uppercase;letter-spacing:.06em;color:var(--muted)}
.gap .big{font:700 40px/1.1 Georgia,serif;color:var(--accent);font-variant-numeric:lining-nums}
.gap .lead{font:600 17px/1.35 Georgia,serif}
.gap .small{color:var(--muted);font-size:13.5px}
h2.sec{font:700 13px/1 -apple-system,sans-serif;text-transform:uppercase;letter-spacing:.09em;color:var(--muted);
margin:36px 0 12px}
.cut{background:var(--card);border-radius:14px;box-shadow:0 1px 3px rgba(0,0,0,.06),0 8px 24px rgba(0,0,0,.04);
padding:22px;margin:0 0 20px;display:flex;gap:26px;align-items:flex-start}
.cut.blocked{box-shadow:inset 4px 0 0 var(--block),0 1px 3px rgba(0,0,0,.06)}
.player{flex:0 0 280px;max-width:280px}
.player video{width:100%;aspect-ratio:9/16;border-radius:12px;background:#111;display:block}
.chips{display:flex;flex-wrap:wrap;gap:5px;margin:10px 0 0}
.chip{font-size:11.5px;padding:2px 8px;border-radius:6px;background:#efeee9;color:#3d3d42;white-space:nowrap}
.chip.pass{background:#e3f3e7;color:var(--ok)}.chip.fail{background:#fde4e1;color:var(--block)}
.dl{margin:10px 0 0;font-size:13px}
.dl a{color:var(--muted)}
.body{flex:1;min-width:0}
.cut h3{font:700 21px/1.25 Georgia,serif;margin:2px 0 6px}
.cid{font:600 12px/1 ui-monospace,Menlo,monospace;color:var(--muted);margin-right:6px}
.why{color:var(--muted);margin:0 0 14px;font-size:14px}
.why a,.uref{font:600 12px ui-monospace,Menlo,monospace;color:var(--ink);background:#efeee9;border-radius:4px;
padding:0 4px;text-decoration:none}
.issue{border-radius:10px;padding:10px 14px;margin:0 0 10px;font-size:14px;background:#fbf0d5;
border-left:4px solid #d39b00}
.issue.block{background:#fdeceb;border-left-color:var(--block)}
.issue .hd{font-size:11.5px;font-weight:700;text-transform:uppercase;letter-spacing:.05em;color:var(--warn)}
.issue.block .hd{color:var(--block)}
.issue .fix{margin-top:4px}.issue .fix b{font-weight:600}
.issue .note{color:var(--muted);font-size:12.5px;margin-top:4px}
.approve{margin:0 0 14px;font-size:13px;color:var(--muted)}
.approve{position:relative}
.approve code.cmd{display:block;margin-top:4px;background:#1b1b1d;color:#f4f3ef;border-radius:8px;
padding:34px 12px 10px;font:12.5px/1.6 ui-monospace,Menlo,monospace;white-space:pre;overflow-x:auto}
.approve .cmdwrap{position:relative}
.approve .copy{top:10px;right:8px;background:#2c2c30;color:#f4f3ef;border-color:#444}
.pill.len.off{background:#fbf0d5;color:var(--warn)}
.pill.len{text-transform:none;letter-spacing:0}
.issue .hd a{color:inherit}
tr:target td{background:#fff6d6}
.bar{margin:16px 0 0}
.bar .row{display:flex;align-items:center;gap:10px;margin:3px 0}
.bar .lab{flex:0 0 92px;font-size:12px;color:var(--muted);text-align:right;white-space:nowrap;overflow:hidden;
text-overflow:ellipsis}
.bar .track{flex:1;display:flex;height:16px;border-radius:4px;overflow:hidden;background:#ecebe6;min-width:0}
.bar .seg{height:100%;border-right:1px solid #fff}
.bar .seg.new{background:#3f9b5a}.bar .seg.partial{background:#d9a520}
.bar .seg.covered,.bar .seg.quoted{background:#9a9aa2}
.bar .seg.question{background:#c9c6e0}.bar .seg.minor,.bar .seg.na{background:#dcdad3}
.bar .seg.use{background:var(--accent)}.bar .seg.gap0{background:transparent}
.bar .key{font-size:12px;color:var(--muted);margin:6px 0 0 102px;display:flex;flex-wrap:wrap;gap:4px 14px}
.bar .key i{display:inline-block;width:10px;height:10px;border-radius:2px;margin-right:4px;vertical-align:-1px}
.approved-note{background:#e0e9fd;color:#173a8a;border-radius:10px;padding:10px 14px;margin:0 0 12px;font-size:14px}
.tbl{overflow-x:auto}
table{border-collapse:collapse;width:100%;font-size:14px}
th{font-size:11.5px;text-transform:uppercase;letter-spacing:.05em;color:var(--muted);font-weight:700;text-align:left;
padding:6px 8px;border-bottom:2px solid var(--line)}
td{padding:8px;border-bottom:1px solid var(--line);vertical-align:top}
td.n{color:var(--muted);width:1%;white-space:nowrap}
.role{font-size:11px;text-transform:uppercase;letter-spacing:.05em;font-weight:700;color:var(--muted)}
.who{font-size:12.5px;color:var(--muted)}
q{quotes:"\\201C" "\\201D"}
.tag{display:inline-block;font:700 10.5px/1.6 -apple-system,sans-serif;letter-spacing:.04em;padding:0 6px;
border-radius:4px;white-space:nowrap}
.tag.new{background:#e3f3e7;color:var(--ok)}.tag.partial{background:#fbf0d5;color:var(--warn)}
.tag.covered,.tag.quoted{background:#ecebe6;color:#5f6068}.tag.question{background:#e8e7f3;color:#4a4870}
.tag.minor{background:#f2f1ed;color:#6b6b6b}
.gfx{margin:14px 0 0;font-size:13.5px}
.gfx li{margin:2px 0}.gfx .t{color:var(--muted);font-size:12.5px}
.gfx .miss{color:var(--muted)}
.gfx .miss .drop{font:700 10px/1.6 -apple-system,sans-serif;letter-spacing:.04em;text-transform:uppercase;
background:#ecebe6;color:#5f6068;border-radius:4px;padding:0 5px;margin-right:4px}
.heldwhy{background:#fdeceb;color:#7d1414;border-radius:10px;padding:10px 14px;margin:0 0 12px;font-size:14px}
details.more{margin:0 0 10px;font-size:13.5px}
details.more summary{cursor:pointer;color:var(--muted)}
details.more .issue{margin-top:8px}
.dl .row{display:flex;flex-wrap:wrap;gap:4px 10px;align-items:baseline;margin:2px 0}
.dl .row b{font-size:12px;min-width:34px}
.dl .row .q{font-size:11.5px;color:var(--muted)}
.social{margin:16px 0 0;background:var(--bg);border-radius:10px;padding:12px 14px;font-size:14px;position:relative}
.social h4{margin:0 0 4px;font-size:11.5px;text-transform:uppercase;letter-spacing:.05em;color:var(--muted)}
.social .held{color:var(--block);font-weight:700}
.copy{position:absolute;top:10px;right:10px;font:600 12px -apple-system,sans-serif;border:1px solid var(--line);
background:#fff;border-radius:6px;padding:3px 9px;cursor:pointer}
details.notes{margin:14px 0 0;font-size:13px;color:var(--muted)}
.compare{background:var(--card);border-radius:14px;box-shadow:0 1px 3px rgba(0,0,0,.06);padding:22px}
.compare .cols{display:grid;grid-template-columns:minmax(0,1fr) minmax(0,1.35fr);gap:26px}
.compare h3{margin:0 0 10px;font:700 18px/1.3 Georgia,serif}
.story p{margin:0 0 10px;font:15px/1.55 Georgia,serif}
.story .sid{font:600 11px ui-monospace,Menlo,monospace;color:var(--muted);margin-right:6px}
.story .hl{font-weight:700;font-size:17px}
.story .by{font-size:12px;color:var(--muted);font-family:-apple-system,sans-serif}
tr.q td{color:#6b6b72}tr.minor td{color:#6b6b72}
tr.used td:first-child{box-shadow:inset 3px 0 0 var(--accent)}
@media (min-width:761px){.story{position:sticky;top:16px;align-self:start}}
.legend{display:flex;flex-wrap:wrap;gap:6px 14px;font-size:12.5px;color:var(--muted);margin:0 0 12px}
footer{margin:40px 0 0;color:var(--muted);font-size:12.5px;text-align:center}
a:focus-visible,button:focus-visible,video:focus-visible,summary:focus-visible{outline:2px solid var(--accent);
outline-offset:2px;border-radius:3px}
th{white-space:nowrap}
.bar .ticks{position:relative;height:14px;margin:2px 0 0 102px;font-size:10.5px;color:var(--muted)}
.bar .ticks span{position:absolute;transform:translateX(-50%)}
.bar .seg.question{background:repeating-linear-gradient(135deg,#c9c6e0 0 3px,#f4f3ef 3px 6px)}
.pending{background:#fbf0d5;color:#7a5600;border-radius:10px;padding:10px 14px;margin:0 0 12px;font-size:14px}
.timing{background:#fff;border-left:3px solid var(--warn);padding:10px 14px;margin:14px 0 0;font-size:13.5px}
@media (max-width:760px){
.wrap{padding:0 0 40px}header.top{border-radius:0;padding:18px 16px}h1{font-size:24px}
.gap{grid-template-columns:1fr}
.cut{flex-direction:column;align-items:stretch;border-radius:0;padding:16px;gap:14px}
.body{width:100%}.bar .lab{flex-basis:60px}.bar .key{margin-left:70px}
.player{flex:none;max-width:320px;width:100%;margin:0 auto}
.compare{border-radius:0;padding:16px}.compare .cols{grid-template-columns:1fr}
h2.sec{margin-left:16px}
.bar .ticks{margin-left:70px}
table.lines tr{display:grid;grid-template-columns:auto auto 1fr;gap:2px 10px;padding:8px 0;
border-bottom:1px solid var(--line)}
table.lines tr:first-child{display:none}
table.lines td{border:0;padding:0}
table.lines td.said{grid-column:1/-1;order:5}
table.lines td.n{width:auto}
table.lines tr.used{box-shadow:inset 3px 0 0 var(--accent);padding-left:10px}
table.lines tr.used td:first-child{box-shadow:none}
}
"""

JS = """
document.querySelectorAll('button.copy').forEach(function(b){b.addEventListener('click',function(){
var t=document.getElementById(b.dataset.for).innerText.trim();navigator.clipboard.writeText(t).then(function(){
b.textContent='Copied';setTimeout(function(){b.textContent='Copy'},1500)})})});
"""


def _refs(text: str) -> str:
    """Escape, then turn unit/story ids into links to the comparison table."""
    return re.sub(r"\b([us]\d{3})\b", r"<a href='#\1'>\1</a>", E(text))


def _tag(label: str) -> str:
    short, title = LABELS.get(label, ("", ""))
    return f"<span class='tag {E(label)}' title='{E(title)}'>{E(short)}</span>" if short else ""


def _status(c: dict) -> str:
    ed = c.get("editorial") or {}
    return "approved" if ed.get("approved") else ed.get("status", "ok")


def _qc_chips(r: dict) -> str:
    q = r.get("qc") or {}
    ch = q.get("checks") or {}
    bits = [f"<span class='chip {'pass' if q.get('status') == 'pass' else 'fail'}'>QC {E(q.get('status', '?'))}</span>"]
    if ch.get("size"):
        bits.append(f"<span class=chip>{E(str(ch['size']))}</span>")
    if ch.get("duration_s") is not None:
        bits.append(f"<span class=chip>{tc(ch['duration_s'])}</span>")
    if ch.get("lufs") is not None:
        bits.append(f"<span class=chip>{ch['lufs']:.1f} LUFS</span>")
    if ch.get("true_peak_db") is not None:
        bits.append(f"<span class=chip>{ch['true_peak_db']:.1f} dBTP</span>")
    probs = "".join(f"<div class='chip fail'>{E(p)}</div>" for p in q.get("problems") or [])
    return f"<div class=chips>{''.join(bits)}</div>{probs}"


def _graphic_text(o: dict, brand: dict) -> str:
    if o["type"] == "stat":
        return f"{o.get('value', '')} {o.get('label', '')}".strip()
    if o["type"] == "lower_third":
        sp = speaker_info(o.get("speaker"), brand) or {}
        name = sp.get("name") or o.get("speaker") or ""
        return f"{name}, {sp['title']}" if sp.get("title") else name
    return str(o.get("text") or "")


def _graphics(c: dict, rendered: list[dict] | None, brand: dict) -> str:
    planned = c.get("overlays") or []
    if not planned and not rendered:
        return ""
    items = []
    if rendered is not None:
        shown = {(g["type"], g.get("beat"), _graphic_text(g, brand)) for g in rendered}
        for g in rendered:
            auto = " <span class=t>(added: every named speaker gets an ID)</span>" if g.get("auto") else ""
            if g.get("moved"):
                auto += " <span class=t>(moved to the speaker's next bite: no room after the title card)</span>"
            items.append(
                f"<li><b>{E(GRAPHIC_NAMES.get(g['type'], g['type']))}</b> "
                f"<span class=t>{tc(g['t0'])}&ndash;{tc(g['t1'])}</span> &middot; "
                f"{E(_graphic_text(g, brand))}{auto}</li>"
            )
        for o in planned:
            if (o["type"], o.get("beat"), _graphic_text(o, brand)) not in shown and not any(
                g["type"] == o["type"] and _graphic_text(g, brand) == _graphic_text(o, brand) for g in rendered
            ):
                items.append(
                    f"<li class=miss><span class=drop>dropped</span><b>{E(GRAPHIC_NAMES.get(o['type'], o['type']))}"
                    f"</b> &middot; {E(_graphic_text(o, brand))} <span class=t>(no free slot: one graphic on "
                    "screen at a time)</span></li>"
                )
    else:
        for o in planned:
            items.append(
                f"<li><b>{E(GRAPHIC_NAMES.get(o['type'], o['type']))}</b> "
                f"<span class=t>(planned, {beat_label(c, o.get('beat', 0))})</span> &middot; "
                f"{E(_graphic_text(o, brand))}</li>"
            )
    return "<div class=gfx><b>Graphics</b><ul>" + "".join(items) + "</ul></div>"


def beat_label(c: dict, b: Any) -> str:
    """Findings store 0-based beat indexes; editors see the 1-based row number and the beat's role."""
    try:
        k = int(b)
    except (TypeError, ValueError):
        return ""
    beats = c.get("beats") or []
    role = beats[k]["role"] if 0 <= k < len(beats) else ""
    return f"beat {k + 1}" + (f" ({role})" if role else "")


_SEV = {"block": 0, "warn": 1}


def _issues(c: dict) -> str:
    """Holds first, then checks; rule findings before model ones. Model warnings the vetting step marked
    as unclear go in a collapsed list under the rest, so they never push a real finding down."""
    issues = sorted(
        (c.get("editorial") or {}).get("issues") or [],
        key=lambda i: (_SEV.get(i.get("severity"), 2), i.get("by") == "model"),
    )
    main = [i for i in issues if not (i.get("by") == "model" and i.get("note") and i.get("severity") != "block")]
    soft = [i for i in issues if i not in main]
    html = _issue_list(c, main)
    if soft:
        html += (
            f"<details class=more><summary>{len(soft)} more model note{'s' if len(soft) != 1 else ''} "
            "(unclear or unquoted; read if you have time)</summary>" + _issue_list(c, soft) + "</details>"
        )
    return html


def _issue_list(c: dict, issues: list[dict]) -> str:
    out = []
    for i in issues:
        sev = i.get("severity", "warn")
        who = {"rules": "rule check", "model": "model review", "system": "after render"}.get(
            i.get("by", ""), i.get("by", "")
        )
        bl = beat_label(c, i.get("beat"))
        beat = f" &middot; <a href='#beat-{E(c['id'])}-{int(i['beat']) + 1}'>{E(bl)}</a>" if bl else ""
        hd = f"{'Hold' if sev == 'block' else 'Check'} &middot; {E(i.get('kind', ''))}{beat} &middot; {E(who)}"
        fix = f"<div class=fix><b>Fix:</b> {E(i['fix'])}</div>" if i.get("fix") else ""
        note = f"<div class=note>{E(i['note'])}</div>" if i.get("note") else ""
        text = i.get("full") or i["problem"]
        prob = text[:1].upper() + text[1:]
        out.append(f"<div class='issue {E(sev)}'><div class=hd>{hd}</div>{E(prob)}{fix}{note}</div>")
    return "".join(out)


def _length(c: dict, main: dict | None, tol: float = 0.25) -> str:
    """'23.7 s · target 20 s (15-25)', amber when outside the allowed range."""
    main = main or {}
    secs = float(main.get("speech_s") or c.get("estimate_s") or 0)
    tgt = float(c.get("target_s") or 0)
    lo, hi = tgt * (1 - tol), tgt * (1 + tol)
    off = bool(tgt) and not lo - 0.05 <= secs <= hi + 0.05
    tip = f" title='outside the allowed {lo:.0f}-{hi:.0f} s'" if off else ""
    end = ""
    card = next((g for g in main.get("graphics") or [] if g["type"] == "end_card"), None)
    if card:
        end = f" + {card['t1'] - card['t0']:.1f} s end card"
    return (
        f"<span class='pill neutral len{' off' if off else ''}'{tip}>{secs:.1f} s &middot; target {tgt:.0f} s "
        f"({lo:.0f}&ndash;{hi:.0f}){E(end)}</span>"
    )


def _beats(c: dict, nov_units: dict) -> str:
    rows = []
    for bi, b in enumerate(c["beats"]):
        if b["type"] == "sot":
            labs = {(nov_units.get(u) or {}).get("label") for u in b.get("units", [])}
            lab = next((x for x in ("new", "partial", "covered", "quoted", "question") if x in labs), "")
            ids = " ".join(f"<a class=uref href='#{E(u)}'>{E(u)}</a>" for u in b.get("units", []))
            what = (
                f"<q>{E(b['text'])}</q><div class=who>{E(b.get('speaker') or '')} &middot; source "
                f"{tc(b['src_start'])} &middot; {b.get('dur', 0):.1f}s &middot; {ids} {_tag(lab)}</div>"
            )
        else:
            srcs = " ".join(f"<a class=uref href='#{E(s)}'>{E(s)}</a>" for s in b.get("sources", []))
            what = f"<b>VO</b> <q>{E(b['text'])}</q><div class=who>reporter, to record &middot; cites {srcs}</div>"
        rows.append(
            f"<tr id='beat-{E(c['id'])}-{bi + 1}'><td class=n>{bi + 1}</td><td class=n>"
            f"<span class=role>{E(b['role'])}</span></td><td>{what}</td></tr>"
        )
    return (
        "<div class=tbl><table><tr><th>#</th><th>Beat</th><th>What plays</th></tr>" + "".join(rows) + "</table></div>"
    )


def written_by(c: dict, job: dict) -> str:
    """Who wrote a cut's title, cards and post copy, said plainly on the page: a reader must be able to tell
    model text from the speaker's own words."""
    if c.get("planned_by") == "rules" or job.get("planner") == "heuristic":
        return "rules (lifted from the speaker's words)"
    who = job.get("planner_model") or "a language model"
    if str(who).startswith("replay"):
        rec = str(who)[len("replay") :].strip()
        if rec.startswith("of "):
            return f"a language model ({rec[3:]}; replies recorded from a live run and replayed)"
        return "a language model (replayed replies)"
    return f"a language model ({who})"


def _social(c: dict, job: dict | None = None) -> str:
    s = c.get("social") or {}
    if not s.get("caption") and not s.get("hashtags"):
        return ""
    sid = f"copy-{E(c['id'])}"
    held_line = "<div class=held>Held: do not post until approved.</div>" if held(c) else ""
    text = E(s.get("caption", "")) + ("<br>" + E(" ".join(s["hashtags"])) if s.get("hashtags") else "")
    titles = (
        "<div class=who>Title options: " + " &middot; ".join(E(t) for t in s["title_options"]) + "</div>"
        if s.get("title_options")
        else ""
    )
    return (
        f"<div class=social><h4>Post copy &middot; written by {E(written_by(c, job or {}))}; check before posting"
        f"</h4>{held_line}<div id='{sid}'>{text}</div>{titles}"
        f"<button class=copy data-for='{sid}'>Copy</button></div>"
    )


def _cut_card(c: dict, renders: dict[str, dict], nov_units: dict, job: dict) -> str:
    st = _status(c)
    ed = c.get("editorial") or {}
    keys = sorted(k for k in renders if k.startswith(c["id"] + "_"))
    main = next((renders[k] for k in keys if "9x16" in k), renders[keys[0]] if keys else None)
    player = "<div class=player>"
    if main:
        player += (
            f"<video controls playsinline preload=metadata aria-label='Cut {E(c['id'])}, "
            f"{E(main['video'].rsplit('_', 1)[-1].split('.')[0].replace('x', ':'))} render' "
            f"src='render/{E(main['video'])}' "
            f"poster='render/{E(main['cover'])}'></video>{_qc_chips(main)}<div class=dl>"
        )
        order = {"9x16": 0, "4x5": 1, "1x1": 2, "16x9": 3}
        for k in sorted(keys, key=lambda k: order.get(k.rsplit("_", 1)[-1], 9)):
            r = renders[k]
            aspect = k.rsplit("_", 1)[-1]
            qc = r.get("qc") or {}
            lufs = (qc.get("checks") or {}).get("lufs")
            qtxt = f"QC {qc.get('status', '?')}"
            if isinstance(lufs, (int, float)):
                qtxt += f" {float(lufs):.1f} LUFS"
            player += (
                f"<div class=row><b>{E(aspect.replace('x', ':'))}</b>"
                f"<a href='render/{E(r['video'])}' download>MP4</a>"
                f"<a href='render/{E(r['srt'])}' download>SRT</a>"
                + (f"<a href='render/{E(r['cover'])}' download>Cover</a>" if r.get("cover") else "")
                + f"<a href='editplans/{E(k)}.json'>Edit plan</a>"
                + (f"<span class=q>{E(qtxt)}</span>" if qc and r is not main else "")
                + "</div>"
            )
        player += "</div>"
    else:
        player += "<div class=chip>Not rendered yet: <code>s2s render</code></div>"
    player += "</div>"
    body = [
        f"<h3><span class=cid>{E(c['id'])}</span>{E(c.get('title') or '')}</h3>",
        f"<div class=summary style='margin:0 0 10px'><span class='pill {E(st)}'>{E(STATUS_TEXT.get(st, st))}</span>"
        f"<span class='pill neutral'>{E(c.get('mode', '').replace('_', ' '))}</span>"
        + ("<span class='pill neutral'>planned by rules</span>" if c.get("planned_by") == "rules" else "")
        + f"{_length(c, main, float(job.get('tolerance') or 0.25))}</div>",
        f"<p class=why>{_refs(c.get('why') or '')}</p>",
        f"<p class=who>Title, on-screen cards and post copy written by {E(written_by(c, job))}. Soundbites and "
        "captions are the speaker's own words.</p>",
    ]
    if ed.get("approved"):
        note = f": {E(ed['approval_note'])}" if ed.get("approval_note") else ""
        body.append(
            f"<div class=approved-note>Approved by <b>{E(ed.get('approved_by') or '')}</b> "
            f"{E((ed.get('approved_at') or '').replace('T', ' '))}{note}</div>"
        )
        stale = [k.rsplit("_", 1)[-1] for k in keys if renders[k].get("held")]
        if stale:
            body.append(
                f"<div class=pending>Approved, re-render pending: the {E(', '.join(stale))} file still carries the "
                f"review band. Run <code>uv run s2s render {E(job.get('path') or job['name'])} --cuts "
                f"{E(c['id'])}</code></div>"
            )
    holds = [i for i in ed.get("issues") or [] if i.get("severity") == "block"]
    if held(c) and holds:
        first = re.split(r";\s+(?:check|confirm)\b", holds[0]["problem"])[0]
        # one line, not the finding again: the full text and its fix are the first finding below
        cut_at = re.search(r"(?<=.{40})(?::\s|;\s|\.\s+(?=[A-Z])|(?<=\w),\s+but\s+)", first)
        first = first[: cut_at.start()] if cut_at else first
        if len(first) > 150:
            first = first[:147].rsplit(" ", 1)[0].rstrip(",;:") + "..."
        more = f" (and {len(holds) - 1} more hold{'s' if len(holds) > 2 else ''})" if len(holds) > 1 else ""
        line = (first[:1].lower() + first[1:]).rstrip() + more
        line += ("" if line.endswith((".", "!", "?")) else ".") + " See the first finding below."
        body.append(f"<div class=heldwhy><b>Held because</b> {E(line)}</div>")
    body.append(_issues(c))
    if held(c):
        jp = job.get("path") or job["name"]
        q = f"'{jp}'" if re.search(r"[^\w./-]", jp) else jp
        body.append(
            "<div class=approve>After fixing the cut (edit <code style='display:inline;padding:1px 5px'>cuts/"
            f"{E(c['id'])}.json</code>, then <i>s2s recheck</i>) or deciding it is fine as is, from the folder "
            f"you ran the job in:<div class=cmdwrap><code class=cmd id='appr-{E(c['id'])}'>"
            f'uv run s2s approve {E(q)} {E(c["id"])} --by "Your name" --note "why it can run"\n'
            f"uv run s2s render {E(q)} --cuts {E(c['id'])}</code>"
            f"<button class=copy data-for='appr-{E(c['id'])}'>Copy</button></div></div>"
        )
    body.append(_beats(c, nov_units))
    rendered = main.get("graphics") if main else None
    body.append(_graphics(c, rendered, job.get("brand") or {}))
    body.append(_social(c, job))
    if c.get("plan_notes"):
        body.append(
            "<details class=notes><summary>Planner notes</summary><ul>"
            + "".join(f"<li>{_refs(n)}</li>" for n in c["plan_notes"])
            + "</ul></details>"
        )
    return f"<section class='cut {E(st)}' id='cut-{E(c['id'])}'>{player}<div class=body>{''.join(body)}</div></section>"


def _compare(units: list[dict], nov: dict, story: dict | None, used: dict[str, list[str]]) -> str:
    nu = nov.get("units") or {}
    refs: dict[str, list[str]] = {}
    for u in units:
        r = nu.get(u["id"]) or {}
        if r.get("label") in ("covered", "quoted", "partial") and r.get("story_ref"):
            refs.setdefault(r["story_ref"], []).append(u["id"])
    left = []
    for s in (story or {}).get("sentences", []):
        if s.get("headline"):
            left.append(f"<p class=hl id='{E(s['id'])}'>{E(s['text'])}</p>")
            continue
        cov = refs.get(s["id"])
        note = (
            (" <span class=by>&larr; " + ", ".join(f"<a href='#{x}'>{x}</a>" for x in cov) + "</span>") if cov else ""
        )
        left.append(f"<p id='{E(s['id'])}'><span class=sid>{E(s['id'])}</span>{E(s['text'])}{note}</p>")
    rows = []
    for u in units:
        r = nu.get(u["id"]) or {}
        lab = r.get("label", "n/a")
        cls = "q" if lab == "question" else ("minor" if lab == "minor" else "")
        if u["id"] in used:
            cls += " used"
        extra = ""
        if r.get("what_is_new"):
            extra = f"<div class=who>new: {E(r['what_is_new'])}</div>"
        elif r.get("story_ref") and lab in ("covered", "quoted", "partial"):
            extra = f"<div class=who>story: <a href='#{E(r['story_ref'])}'>{E(r['story_ref'])}</a></div>"
        cuts = " ".join(f"<a class=uref href='#cut-{E(x)}'>{E(x)}</a>" for x in used.get(u["id"], []))
        rows.append(
            f"<tr class='{cls.strip()}' id='{E(u['id'])}'><td class=n>{E(u['id'])}<div class=who>{tc(u['start'])}"
            f"</div></td><td class=n>{_tag(lab)}</td><td class=said>{E(u['clean'])}<div class=who>"
            f"{E(u.get('speaker') or '')}</div>{extra}</td><td class=n>{cuts}</td></tr>"
        )
    present = {(nu.get(u["id"]) or {}).get("label", "n/a") for u in units}
    legend = "".join(f"<span>{_tag(k)} {E(v[1])}</span>" for k, v in LABELS.items() if v[0] and k in present)
    return (
        "<h2 class=sec>The story vs. the interview</h2><section class=compare><div class=cols>"
        f"<div class=story><h3>What the story ran</h3>{''.join(left)}</div>"
        f"<div><h3>What the interview has</h3><div class=legend>{legend}</div><div class=tbl><table class=lines>"
        "<tr><th>Line</th><th>vs story</th><th>Said</th><th>Used in</th></tr>"
        + "".join(rows)
        + "</table></div></div></div></section>"
    )


def _tape_bar(units: list[dict], nu: dict, cuts: list[dict], accent: str) -> str:
    """The interview as one strip, coloured by what the story already had, with each cut's bites below."""
    if not units:
        return ""
    t0, t1 = units[0]["start"], max(u["end"] for u in units)
    span = max(0.1, t1 - t0)

    def track(pick) -> str:
        segs, at = [], t0
        for u in units:
            if u["start"] > at:
                segs.append(f"<span class='seg gap0' style='width:{(u['start'] - at) / span * 100:.2f}%'></span>")
            cls = pick(u)
            w = (u["end"] - u["start"]) / span * 100
            segs.append(f"<span class='seg {cls}' style='width:{w:.2f}%' title='{E(u['id'])}'></span>")
            at = u["end"]
        return "<span class=track>" + "".join(segs) + "</span>"

    rows = [
        "<div class=row><span class=lab>Interview</span>"
        + track(lambda u: {"n/a": "na"}.get(lab := (nu.get(u["id"]) or {}).get("label", "n/a"), lab))
        + "</div>"
    ]
    for c in cuts:
        ids = {x for b in c["beats"] if b["type"] == "sot" for x in b.get("units", [])}
        rows.append(
            f"<div class=row><span class=lab>{E(c['id'])}</span>"
            + track(lambda u, ids=ids: "use" if u["id"] in ids else "gap0")
            + "</div>"
        )
    present = {(nu.get(u["id"]) or {}).get("label") for u in units}
    entries = [
        ({"new"}, "background:#3f9b5a", "not in the story"),
        ({"partial"}, "background:#d9a520", "partly"),
        ({"covered", "quoted"}, "background:#9a9aa2", "quoted or covered"),
        ({"question"}, "background:repeating-linear-gradient(135deg,#c9c6e0 0 3px,#f4f3ef 3px 6px)", "reporter"),
    ]
    key = (
        "<div class=key>"
        + "".join(f"<span><i style='{st}'></i>{E(lab)}</span>" for labs, st, lab in entries if labs & present)
        + f"<span><i style='background:{E(accent)}'></i>used in a cut</span></div>"
    )
    step = 30 if span <= 240 else 60 if span <= 600 else 300
    first = math.ceil(t0 / step) * step
    ticks = "".join(
        f"<span style='left:{(t - t0) / span * 100:.2f}%'>{int(t // 60)}:{int(t % 60):02d}</span>"
        for t in range(int(first), int(t1) + 1, step)
    )
    return "<div class=bar>" + "".join(rows) + f"<div class=ticks>{ticks}</div>" + key + "</div>"


def render_page(
    job: dict[str, Any],
    cuts: list[dict],
    renders: dict[str, dict],
    units: list[dict],
    nov: dict | None,
    story: dict | None,
    out: Path,
) -> Path:
    brand = job.get("brand") or {}
    accent = brand.get("accent") or "#E4572E"
    if not re.fullmatch(r"#[0-9A-Fa-f]{6}", str(accent)):
        accent = "#E4572E"
    title = job.get("story_title") or job["name"]
    nov = nov or {}
    nu = nov.get("units") or {}
    used: dict[str, list[str]] = {}
    for c in cuts:
        for b in c["beats"]:
            for u in b.get("units", []) if b["type"] == "sot" else []:
                used.setdefault(u, []).append(c["id"])
    sts = [_status(c) for c in cuts]
    n_ready = sum(s in ("ok", "warn", "approved") for s in sts)
    n_held = sts.count("blocked")
    planner = job.get("planner_model") or job.get("planner") or ""
    if planner.startswith("replay"):
        rec = planner[len("replay") :].strip()
        planner = (
            f"recorded {rec[3:]} replies, replayed offline"
            if rec.startswith("of ")
            else "replayed model replies (offline demo)"
        )
    dur = job.get("duration")
    meta = [
        f"Source <b>{E(job.get('video_name') or '')}</b>" + (f" ({tc(dur)})" if dur else ""),
        f"Job format <b>{E(job.get('format') or '')}</b>",
        f"Planner <b>{E(planner)}</b>",
    ]
    if job.get("run_seconds"):
        meta.append(f"Pipeline time <b>{job['run_seconds']:.0f} s</b>")
    summary = [f"<span class='pill neutral'>{len(cuts)} cut{'s' if len(cuts) != 1 else ''}</span>"]
    if n_ready:
        summary.append(f"<span class='pill ok'>{n_ready} ready</span>")
    if n_held:
        summary.append(f"<span class='pill blocked'>{n_held} held for review</span>")
    head = [
        "<!doctype html><html lang=en><meta charset=utf-8>",
        "<meta name=viewport content='width=device-width,initial-scale=1'>",
        f"<title>Review: {E(title)}</title><style>{CSS.replace('#E4572E', accent, 1)}</style>",
        "<div class=wrap><header class=top>",
        f"<p class=kicker>Social cuts for review{(' &middot; ' + E(brand['name'])) if brand.get('name') else ''}</p>",
        f"<h1>{E(title)}</h1><p class=meta>{' &middot; '.join(meta)}</p>",
        f"<div class=summary>{''.join(summary)}</div>",
    ]
    if job.get("planner") == "heuristic":
        why = f" ({E(job['fallback_reason'][:300])})" if job.get("fallback_reason") else ""
        head.append(
            "<div class=banner><b>Planned by rules only, no model.</b> These cuts are a starting point for an "
            f"editor, not air-ready{why}.</div>"
        )
    if job.get("timing") == "cue":
        sn = job.get("snap") or {}
        miss = int(sn.get("boundaries", 0)) - int(sn.get("snapped", 0))
        head.append(
            "<div class=timing><b>Edit points come from caption timing.</b> The transcript has times per caption, "
            f"not per word, so sentence ends were moved onto pauses in the audio ({int(sn.get('snapped', 0))} of "
            f"{int(sn.get('boundaries', 0))} found)."
            + (
                f" {miss} had no clear pause; any bite that starts or ends there carries a note. Listen to those edits."
                if miss > 0
                else " Listen to the first and last word of each bite before posting."
            )
            + " A word-timed transcript (WhisperX, Deepgram, Rev JSON) avoids this.</div>"
        )
    if nov.get("has_story"):
        answers = [u for u in units if (nu.get(u["id"]) or {}).get("label") not in ("question", "minor", "n/a")]
        new = [u for u in answers if nu[u["id"]]["label"] == "new"]
        part = [u for u in answers if nu[u["id"]]["label"] == "partial"]
        cov = [u for u in answers if nu[u["id"]]["label"] in ("covered", "quoted")]
        secs = sum(u.get("dur_tight", u.get("dur", 0)) for u in new)
        n_sent = len([s for s in (story or {}).get("sentences", []) if not s.get("headline")])
        used_by_story = len(cov) + len(part)
        bits = [f"{n} {w}" for n, w in ((len(cov), "quoted or covered"), (len(part), "in part")) if n]
        story_detail = (
            (" &middot; ".join(bits) + f" &middot; the story runs {n_sent} sentences")
            if bits
            else (f"The story runs {n_sent} sentences")
        )
        head.append(
            "<div class=gap>"
            f"<div><h3>Only in the interview</h3><span class=big>{secs:.0f}</span> "
            "<span class=lead>seconds of tape the story didn't use</span>"
            f"<div class=small>{len(new)} of {len(answers)} answers. The cuts below lead with them.</div></div>"
            f"<div><h3>What the story used</h3><div class=lead>{used_by_story} of {len(answers)} answers</div>"
            f"<div class=small>{story_detail}</div></div></div>" + _tape_bar(units, nu, cuts, accent)
        )
    head.append("</header>")
    body = ["<h2 class=sec>Cuts</h2>"]
    body += [_cut_card(c, renders, nu, job) for c in cuts]
    if not cuts:
        body.append("<p>No cuts were planned.</p>")
    if nov.get("has_story"):
        body.append(_compare(units, nov, story, used))
    if job.get("warnings"):
        body.append(
            "<details class=notes><summary>Planner log (validation notes and repairs)</summary><ul>"
            + "".join(f"<li>{_refs(w)}</li>" for w in job["warnings"][:40])
            + "</ul></details>"
        )
    credit = str(brand.get("credit") or "").strip()
    body.append(
        "<footer>Made with story-to-social. Every number on screen is checked against a cited source; "
        "held cuts carry a review band until approved." + (f"<br>{E(credit)}" if credit else "") + "</footer></div>"
    )
    out.write_text("\n".join(head + body) + f"<script>{JS}</script></html>\n", encoding="utf-8")
    return out
