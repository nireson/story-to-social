"""`s2s publish`: turn finished jobs into one static folder that opens from disk and works on any static host
(GitHub Pages included): a landing page, and per job its review page, web-sized videos, covers, captions and
edit plans. No server, no CDN, no script on the landing page.

The review page already links its files relative to itself (render/..., editplans/...), so each job folder keeps
that layout and only the videos shrink: full-size deliverables stay in the job's own render/ folder.
"""

from __future__ import annotations

import html
import json
import re
import shutil
from pathlib import Path
from typing import Any

from .editorial import held
from .util import S2SError, ffmpeg, log, read_json

E = html.escape
STATUS = {"ok": "ready", "warn": "ready, with notes", "blocked": "held for review", "approved": "approved"}


def _slug(s: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", s.lower()).strip("-") or "job"


def _web_video(src: Path, dst: Path, width: int, crf: int) -> None:
    ffmpeg(
        "-i",
        str(src),
        "-vf",
        f"scale={width}:-2",
        "-c:v",
        "libx264",
        "-preset",
        "slow",
        "-crf",
        str(crf),
        "-pix_fmt",
        "yuv420p",
        "-c:a",
        "aac",
        "-b:a",
        "64k",
        "-ac",
        "1",
        "-movflags",
        "+faststart",
        str(dst),
    )


def _web_cover(src: Path, dst: Path, width: int) -> None:
    from PIL import Image

    with Image.open(src) as im:
        im = im.convert("RGB")
        im.thumbnail((width, width * 4))
        im.save(dst, "JPEG", quality=78, optimize=True)


def publish_job(job: Path, out: Path, width: int = 540, crf: int = 30) -> dict[str, Any]:
    """Copy one job's review page and deliverables into `out`, with web-sized videos. Returns what the landing
    page needs: title, source, cuts and the bytes shipped."""
    meta = read_json(job / "job.json")
    if not meta or not (job / "review.html").exists():
        raise S2SError(f"{job} is not a finished job (no job.json or review.html); run `s2s run` first")
    renders = meta.get("renders") or {}
    if not renders:
        raise S2SError(f"{job} has no rendered cuts to publish; run `s2s render {job}`")
    if out.exists():
        shutil.rmtree(out)
    (out / "render").mkdir(parents=True)
    shutil.copy2(job / "review.html", out / "review.html")
    if (job / "editplans").is_dir():
        shutil.copytree(job / "editplans", out / "editplans")
    for r in renders.values():
        src = job / "render" / r["video"]
        if not src.exists():
            raise S2SError(f"{src} is missing; re-render the job before publishing")
        _web_video(src, out / "render" / r["video"], width, crf)
        if r.get("cover") and (job / "render" / r["cover"]).exists():
            _web_cover(job / "render" / r["cover"], out / "render" / r["cover"], width)
        if r.get("srt") and (job / "render" / r["srt"]).exists():
            shutil.copy2(job / "render" / r["srt"], out / "render" / r["srt"])
    cuts = []
    for p in sorted((job / "cuts").glob("*.json")):
        c = json.loads(p.read_text(encoding="utf-8"))
        ed = c.get("editorial") or {}
        st = "approved" if ed.get("approved") else ed.get("status", "")
        cuts.append(
            {"id": c["id"], "title": c.get("title", ""), "why": c.get("why", ""), "status": st, "held": held(c)}
        )
    return {
        "title": meta.get("story_title") or meta.get("name", ""),
        "video": meta.get("video_name", ""),
        "duration": meta.get("duration"),
        "cuts": cuts,
        "bytes": sum(f.stat().st_size for f in out.rglob("*") if f.is_file()),
    }


CSS = """
:root{--accent:#E4572E;--ink:#1b1b1d;--muted:#55565c;--line:#dedbd3;--bg:#f4f3ef;--card:#fff;--ok:#1f7a3a;
--warn:#946200;--block:#b42318}
*{box-sizing:border-box}
body{margin:0;background:var(--bg);color:var(--ink);font:16px/1.6 Georgia,"Iowan Old Style","Times New Roman",serif}
.wrap{max-width:760px;margin:0 auto;padding:48px 22px 72px}
.kicker{font:700 12px/1 -apple-system,BlinkMacSystemFont,"Segoe UI",Roboto,sans-serif;text-transform:uppercase;
letter-spacing:.09em;color:var(--accent);margin:0 0 14px}
h1{font:700 34px/1.15 Georgia,serif;letter-spacing:-.01em;margin:0 0 16px}
.lede{font-size:18px;margin:0 0 30px}
.note{border-left:4px solid var(--accent);background:var(--card);padding:12px 16px;margin:0 0 34px;font-size:14.5px;
color:#33343a}
.note p{margin:0 0 8px}.note p:last-child{margin:0}
.job{border-top:1px solid var(--line);padding:22px 0 8px}
.job h2{font:700 22px/1.3 Georgia,serif;margin:0 0 4px}
.src{font:13.5px/1.5 -apple-system,"Segoe UI",Roboto,sans-serif;color:var(--muted);margin:0 0 12px}
.cuts{list-style:none;margin:0 0 14px;padding:0;font:15px/1.5 -apple-system,"Segoe UI",Roboto,sans-serif}
.cuts li{padding:7px 0;border-bottom:1px dotted var(--line)}
.cuts li:last-child{border-bottom:0}
.cid{font:600 12px ui-monospace,Menlo,monospace;color:var(--muted);margin-right:6px}
.st{font-size:11.5px;font-weight:700;text-transform:uppercase;letter-spacing:.05em;margin-left:6px}
.st.ok,.st.warn,.st.approved{color:var(--ok)}.st.blocked{color:var(--block)}
.why{display:block;color:var(--muted);font-size:13.5px}
a.open{display:inline-block;font:600 14px -apple-system,BlinkMacSystemFont,"Segoe UI",Roboto,sans-serif;
color:#fff;background:var(--ink);padding:8px 16px;border-radius:8px;text-decoration:none}
a.open:hover,a.open:focus{background:var(--accent)}
.size{font:12.5px -apple-system,sans-serif;color:var(--muted);margin-left:10px}
footer{border-top:1px solid var(--line);margin-top:30px;padding-top:16px;font:13px/1.55 -apple-system,sans-serif;
color:var(--muted)}
@media(max-width:520px){h1{font-size:28px}.wrap{padding:32px 18px 56px}}
"""


def _mins(sec: float | None) -> str:
    if not sec:
        return ""
    s = round(sec)
    return f"{s // 60} min {s % 60} s" if s >= 60 else f"{s} s"


def landing_page(jobs: list[dict[str, Any]], title: str, intro: str, notes: list[str], credit: str) -> str:
    parts = [
        "<!doctype html><html lang=en><head><meta charset=utf-8>",
        "<meta name=viewport content='width=device-width,initial-scale=1'>",
        f"<title>{E(title)}</title><style>{CSS}</style></head><body><div class=wrap>",
        f"<p class=kicker>story-to-social &middot; demo</p><h1>{E(title)}</h1>",
        f"<p class=lede>{E(intro)}</p>",
    ]
    if notes:
        parts.append("<div class=note>" + "".join(f"<p>{E(n)}</p>" for n in notes) + "</div>")
    for j in jobs:
        dur = _mins(j.get("duration"))
        parts.append(f"<section class=job><h2>{E(j['title'])}</h2>")
        parts.append(
            f"<p class=src>Source video: {E(j['video'])}" + (f", {E(dur)}" if dur else "") + "</p><ul class=cuts>"
        )
        for c in j["cuts"]:
            st = STATUS.get(c["status"], c["status"])
            parts.append(
                f"<li><span class=cid>{E(c['id'])}</span><b>{E(c['title'])}</b>"
                f"<span class='st {E(c['status'])}'>{E(st)}</span>"
                + (f"<span class=why>{E(c['why'])}</span>" if c["why"] else "")
                + "</li>"
            )
        mb = j["bytes"] / 1e6
        parts.append(
            f"</ul><a class=open href='{E(j['dir'])}/review.html'>Open the review page</a>"
            f"<span class=size>{mb:.1f} MB with playable cuts</span></section>"
        )
    if credit:
        parts.append(f"<footer>{E(credit)}</footer>")
    parts.append("</div></body></html>")
    return "".join(parts)


def publish(
    jobs: list[tuple[str, Path]],
    out: Path,
    *,
    width: int = 540,
    crf: int = 30,
    title: str = "Cuts that lead with what the story left out",
    intro: str = "",
    notes: list[str] | None = None,
    credit: str = "",
) -> Path:
    """jobs: (folder name, job path). Writes out/index.html and out/<name>/..."""
    if not jobs:
        raise S2SError("nothing to publish: give at least one job folder")
    names = [n for n, _ in jobs]
    if len(set(names)) != len(names):
        raise S2SError(f"job folder names must differ, got {names}")
    out.mkdir(parents=True, exist_ok=True)
    done = []
    for name, job in jobs:
        d = _slug(name)
        log(f"publish: {job} -> {out / d}")
        info = publish_job(Path(job), out / d, width, crf)
        info["dir"] = d
        done.append(info)
    (out / "index.html").write_text(landing_page(done, title, intro, notes or [], credit), encoding="utf-8")
    return out / "index.html"
