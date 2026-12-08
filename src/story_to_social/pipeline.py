"""Job orchestration and the job folder layout.

job/
  job.json            inputs, detected format, planner used, render index
  analysis/           words.json, units.json, story.json, novelty.json, novelty.md
  llm_log/            every model exchange (for prompt tuning)
  plan.json           angles, raw model output, planner notes
  cuts/<id>.json      one file per cut (edit by hand, then `s2s recheck` and `s2s render`)
  render/             <cut>_<aspect>.mp4, .srt, _cover.jpg
  editplans/          <cut>_<aspect>.json (edit-plan/1)
  vo_script.md        only when a cut has reporter VO
  social_copy.md, review.html
"""

from __future__ import annotations

import datetime as dt
import time
from pathlib import Path
from typing import Any

from . import editorial, export, novelty
from .asr import align_words, transcribe
from .formats import detect as detect_format
from .graphics import frame_size
from .llm import LLM, LLMError, make_provider
from .planner import Ctx, make_plan
from .render import check_ffmpeg, render_cut
from .speakers import is_reporter
from .story import load_story
from .timeline import build_edl, span_duration
from .transcript import load_transcript
from .units import build_units, fix_words, mark_words
from .util import S2SError, log, probe, read_json, write_json


def now() -> str:
    return dt.datetime.now().isoformat(timespec="seconds")


class Job:
    def __init__(self, job_dir: str | Path, cfg: dict[str, Any], replay: str | None = None):
        self.dir = Path(job_dir).expanduser().resolve()
        self.dir.mkdir(parents=True, exist_ok=True)
        self.cfg = cfg
        self.meta: dict[str, Any] = read_json(self.dir / "job.json", {"created": now(), "name": self.dir.name})
        self.replay = replay
        self._llm: LLM | None = None

    @property
    def llm(self) -> LLM:
        """Built on first use, so commands that never call a model (approve, render) don't touch one."""
        if self._llm is None:
            self._llm = LLM(make_provider(self.cfg, self.replay), int(self.cfg["llm"]["retries"]), self.dir / "llm_log")
        return self._llm

    def preflight(self) -> None:
        """Check the model backend before any work: stop (require) or fall back to rules, loudly."""
        prov = self.llm.provider
        check = getattr(prov, "preflight", None)
        if check is None:
            return
        try:
            check()
        except LLMError as e:
            if self.cfg["llm"].get("require"):
                raise S2SError(f"{e} (add --allow-fallback to run rules-only instead)") from e
            log(f"WARNING: {e}; continuing rules-only")
            self.meta["fallback_reason"] = str(e)
            self.llm.provider = None

    def p(self, *parts: str) -> Path:
        return self.dir.joinpath(*parts)

    def save_meta(self) -> None:
        write_json(self.p("job.json"), self.meta)

    # ------------------------------------------------------------ stages
    def ingest(self, video: str, transcript: str | None, story: str | None) -> None:
        check_ffmpeg()
        vp = Path(video).expanduser().resolve()
        if not vp.exists():
            raise S2SError(f"video not found: {vp}")
        info = probe(vp)
        if not info.get("has_video") or not info.get("has_audio"):
            raise S2SError(f"{vp.name} needs both a video and an audio stream")
        self.meta.update(video=str(vp), video_name=vp.name, duration=info["duration"])
        log(f"ingest: {vp.name} ({info['duration']:.0f}s)")
        if transcript:
            tr = load_transcript(transcript)
            words = tr["words"]
            log(f"  transcript: {tr['format']}, {len(words)} words, timing={tr['timing']}")
            if tr["timing"] == "none":
                words = align_words(words, transcribe(vp, self.cfg))
        else:
            words = transcribe(vp, self.cfg)
        words = mark_words(fix_words(words, self.cfg))
        write_json(self.p("analysis", "words.json"), words)
        st = load_story(story, self.cfg) if story else None
        write_json(self.p("analysis", "story.json"), st)
        if st:
            log(f'  story: "{st["title"] or "(untitled)"}", {len(st["sentences"])} sentences')
        self.meta.update(story_title=(st or {}).get("title"), ingested=now())
        self.save_meta()

    def analyze(self) -> None:
        words = read_json(self.p("analysis", "words.json"))
        story = read_json(self.p("analysis", "story.json"))
        brand = self.cfg["brand"]
        reporters = {str(s).lower() for s in {w.get("speaker") for w in words} if s and is_reporter(s, brand)}
        units = build_units(words, self.cfg, reporters)
        for u in units:
            u["dur_tight"] = round(span_duration(words, u["w0"], u["w1"], self.cfg["edit"]), 2)
        nov = novelty.score(units, story, self.cfg, self.llm)
        write_json(self.p("analysis", "units.json"), units)
        write_json(self.p("analysis", "novelty.json"), nov)
        self.p("analysis", "novelty.md").write_text(novelty.packed(units, nov) + "\n", encoding="utf-8")
        fmt = self.cfg["plan"]["format"]
        reasons = ["set in config"]
        if fmt == "auto":
            fmt, reasons = detect_format(units, float(self.meta["duration"]), bool(story), bool(reporters))
        self.meta.update(format=fmt, format_reasons=reasons)
        log(f"analyze: {len(units)} units; vs story {nov.get('summary') or 'n/a'}; format {fmt}")
        self.save_meta()

    def ctx(self) -> Ctx:
        return Ctx(
            read_json(self.p("analysis", "words.json")),
            read_json(self.p("analysis", "units.json")),
            read_json(self.p("analysis", "novelty.json")),
            read_json(self.p("analysis", "story.json")),
            self.cfg,
            self.llm,
            self.meta.get("format", "reported"),
        )

    def plan(self) -> list[dict]:
        ctx = self.ctx()
        result = make_plan(ctx)
        write_json(self.p("plan.json"), result)
        cut_dir = self.p("cuts")
        cut_dir.mkdir(exist_ok=True)
        for old in cut_dir.glob("*.json"):
            old.unlink()
        for c in result["cuts"]:
            write_json(cut_dir / f"{c['id']}.json", c)
        self.meta.update(
            planner=result["source"],
            planner_model=self.llm.label if result["source"] == "llm" else "rules only",
            warnings=result.get("warnings", [])[:40],
        )
        if result.get("fallback_reason"):
            self.meta["fallback_reason"] = result["fallback_reason"]
        elif result["source"] == "llm":
            self.meta.pop("fallback_reason", None)
        log(f"plan: {len(result['cuts'])} cuts via {result['source']}")
        if not result["cuts"]:
            raise S2SError(
                "no cut could be planned: is there enough speech for the target lengths? Try --set plan.targets=[20]"
            )
        self.save_meta()
        return result["cuts"]

    def cuts(self) -> list[dict]:
        return [read_json(p) for p in sorted(self.p("cuts").glob("*.json"))]

    def review(self) -> list[dict]:
        ctx = self.ctx()
        cuts = self.cuts()
        editorial.review_cuts(cuts, ctx)
        for c in cuts:
            write_json(self.p("cuts", f"{c['id']}.json"), c)
        counts: dict[str, int] = {}
        for c in cuts:
            counts[c["editorial"]["status"]] = counts.get(c["editorial"]["status"], 0) + 1
        log(f"editorial: {counts}")
        return cuts

    def render(self, only: list[str] | None = None, aspects: list[str] | None = None) -> dict[str, dict]:
        check_ffmpeg()
        words = read_json(self.p("analysis", "words.json"))
        video, dur = self.meta["video"], float(self.meta["duration"])
        index: dict[str, dict] = dict(self.meta.get("renders") or {})
        out_dir = self.p("render")
        out_dir.mkdir(exist_ok=True)
        for c in self.cuts():
            if only and c["id"] not in only:
                continue
            for aspect in aspects or self.cfg["plan"]["aspects"]:
                edl = build_edl(c, words, self.cfg, video, dur)
                log(f"render: {c['id']} {aspect} ({edl['duration']:.1f}s)")
                r = render_cut(edl, c, self.cfg, aspect, out_dir, editorial.held(c))
                key = f"{c['id']}_{aspect}"
                ed = c.get("editorial") or {}
                index[key] = {
                    **r,
                    "status": "scratch" if edl["scratch"] else "final",
                    "editorial": "approved" if ed.get("approved") else ed.get("status"),
                    "held": editorial.held(c),
                    "graphics": [
                        {k: o.get(k) for k in ("type", "text", "value", "label", "speaker", "t0", "t1", "auto")}
                        for o in edl["overlays"]
                    ],
                    "rendered": now(),
                }
                export.edit_plan(
                    c,
                    edl,
                    aspect,
                    frame_size(aspect, int(self.cfg["render"]["width"])),
                    self.meta["video_name"],
                    self.p("editplans", f"{key}.json"),
                )
                if r["qc"]["status"] != "pass":
                    log(f"  QC: {'; '.join(r['qc']['problems'])}")
        self.meta["renders"] = index
        self.save_meta()
        return index

    def export(self) -> Path:
        cuts = self.cuts()
        story = read_json(self.p("analysis", "story.json"))
        self.p("social_copy.md").write_text(export.social_copy(cuts, story), encoding="utf-8")
        script = export.vo_script(cuts)
        if script:
            self.p("vo_script.md").write_text(script, encoding="utf-8")
        job = {
            "name": self.meta.get("name", self.dir.name),
            "format": self.meta.get("format", ""),
            "format_reasons": self.meta.get("format_reasons", []),
            "planner": self.meta.get("planner", ""),
            "planner_model": self.meta.get("planner_model", ""),
            "fallback_reason": self.meta.get("fallback_reason", ""),
            "story_title": self.meta.get("story_title"),
            "warnings": self.meta.get("warnings", []),
            "video_name": self.meta.get("video_name", ""),
            "duration": self.meta.get("duration"),
            "brand": self.cfg.get("brand") or {},
            "run_seconds": self.meta.get("run_seconds"),
        }
        return export.review_html(
            job,
            cuts,
            self.meta.get("renders") or {},
            read_json(self.p("analysis", "units.json")),
            read_json(self.p("analysis", "novelty.json")),
            story,
            self.p("review.html"),
            words=read_json(self.p("analysis", "words.json")),
        )

    def run(self, video: str, transcript: str | None, story: str | None, render: bool = True) -> Path:
        t0 = time.time()
        self.meta.pop("fallback_reason", None)
        self.preflight()
        self.ingest(video, transcript, story)
        self.analyze()
        self.plan()
        self.review()
        if render:
            self.render()
        self.meta["run_seconds"] = round(time.time() - t0, 1)
        self.save_meta()
        return self.export()

    def approve(self, cut_id: str, by: str, note: str = "") -> dict:
        path = self.p("cuts", f"{cut_id}.json")
        cut = read_json(path)
        if cut is None:
            raise S2SError(f"no cut {cut_id!r} in {self.dir.name}/cuts")
        editorial.approve(cut, by, note)
        write_json(path, cut)
        for key, r in (self.meta.get("renders") or {}).items():
            if key.startswith(cut_id + "_"):
                r["editorial"] = "approved"
        self.save_meta()
        return cut
