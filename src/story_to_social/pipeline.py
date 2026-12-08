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
from .audiosnap import snap_cue_words
from .formats import detect as detect_format
from .graphics import frame_size
from .llm import LLM, LLMError, make_provider
from .planner import Ctx, make_plan
from .render import check_ffmpeg, render_cut
from .speakers import is_reporter
from .story import load_story
from .timeline import add_branding, build_edl, span_duration
from .transcript import load_transcript, recase
from .units import build_units, fix_words, mark_words
from .util import S2SError, log, probe, read_json, tc, write_json


def guess_reporters(words: list[dict]) -> list[str]:
    """With no speaker config: a speaker whose sentences are mostly questions, and who isn't the main voice,
    is almost certainly the interviewer. Their lines are then questions (Q), not NEW material."""
    sent: dict[str, list[int]] = {}
    talk: dict[str, int] = {}
    for w in words:
        sp = w.get("speaker")
        if not sp:
            continue
        talk[sp] = talk.get(sp, 0) + 1
        t = str(w.get("text", "")).rstrip()
        if t.endswith(("?", ".", "!")):
            q, n = sent.get(sp, [0, 0])
            sent[sp] = [q + t.endswith("?"), n + 1]
    if len(talk) < 2:
        return []
    main = max(talk, key=lambda k: talk[k])
    return sorted(sp for sp, (q, n) in sent.items() if sp != main and q >= 1 and q / n >= 0.5)


def check_transcript_fits(words: list[dict], video_dur: float, tname: str, vname: str) -> None:
    """A transcript from a different (longer) recording would plan fine and then fail at render. Stop now."""
    last = max((w["end"] for w in words if w.get("end") is not None), default=0.0)
    if video_dur and last > video_dur + 1.0:
        raise S2SError(
            f"{tname} runs to {tc(last)} but {vname} is only {tc(video_dur)} long; is this the right "
            "transcript for this video?"
        )


def now() -> str:
    return dt.datetime.now().isoformat(timespec="seconds")


class Job:
    def __init__(
        self, job_dir: str | Path, cfg: dict[str, Any], replay: str | None = None, shown_as: str | None = None
    ):
        self.dir = Path(job_dir).expanduser().resolve()
        # the job path as the user typed it, for commands printed on the review page (never absolute)
        self.shown_as = shown_as if shown_as and not Path(shown_as).is_absolute() else None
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
            self.meta["timing"] = tr["timing"]
            if tr["timing"] != "none":
                check_transcript_fits(words, float(info["duration"]), Path(transcript).name, vp.name)
            if tr["timing"] == "none":
                words = align_words(words, transcribe(vp, self.cfg, Path(transcript).name))
            elif tr["timing"] == "cue":
                words, st = snap_cue_words(words, vp, self.cfg)
                self.meta["snap"] = st
                if st.get("delay"):
                    log(f"  the captions run {-st['delay']:.2f}s behind the speech (live captions); shifted to match")
                log(
                    f"  cue timing: {st['snapped']} of {st['boundaries']} sentence/cue ends moved onto pauses "
                    "in the audio" + ("" if st["snapped"] >= st["boundaries"] else "; the rest are estimates")
                )
        else:
            words = transcribe(vp, self.cfg)
            self.meta["timing"] = "asr"
        st = load_story(story, self.cfg) if story else None
        if any(w.get("caps") for w in words):
            names = " ".join(
                f"x {v.get('name', '')} x {v.get('title', '')}."
                for v in (self.cfg["brand"].get("speakers") or {}).values()
                if isinstance(v, dict)
            )
            ref = " ".join(x["text"] for x in (st or {}).get("sentences", [])) + " " + names
            n = recase(words, ref)
            log(f"  captions were ALL CAPS: recased, with {n} names and acronyms spelled as the story spells them")
        words = mark_words(fix_words(words, self.cfg))
        write_json(self.p("analysis", "words.json"), words)
        write_json(self.p("analysis", "story.json"), st)
        if st:
            n_body = len([x for x in st["sentences"] if not x.get("headline")])
            log(f'  story: "{st["title"] or "(untitled)"}", {n_body} sentences after the headline')
        self.meta.update(story_title=(st or {}).get("title"), ingested=now())
        if self.shown_as:
            self.meta["shown_as"] = self.shown_as
        self.save_meta()

    def analyze(self) -> None:
        words = read_json(self.p("analysis", "words.json"))
        story = read_json(self.p("analysis", "story.json"))
        brand = self.cfg["brand"]
        reporters = {str(s).lower() for s in {w.get("speaker") for w in words} if s and is_reporter(s, brand)}
        if not reporters:
            guess = guess_reporters(words)
            if guess:
                reporters = {g.lower() for g in guess}
                log(
                    f"  {', '.join(guess)} mostly asks questions: treated as the reporter (set brand.speakers."
                    f"{guess[0]}.is_reporter in your config to make it explicit)"
                )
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
        summ = nov.get("summary") or {}
        order = ["new", "partial", "quoted", "covered", "question", "minor", "repeat"]
        names = {"question": "questions", "minor": "short", "repeat": "said twice"}
        vs = ", ".join(
            f"{summ[k]} {names.get(k, k)}" for k in sorted(summ, key=lambda k: order.index(k) if k in order else 9)
        )
        log(f"analyze: {len(units)} units; vs story: {vs or 'no story'}; format {fmt}")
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
        n = len(result["cuts"])
        log(f"plan: {n} cut{'s' if n != 1 else ''} via {result['source']}")
        if not result["cuts"]:
            avail = sum(
                u.get("dur_tight", u["dur"]) for u in ctx.units if not u.get("reporter") and u["n_content"] >= 3
            )
            shortest = min((int(t) for t in ctx.cfg["plan"]["targets"]), default=0)
            fit = int(max(5, (avail * 0.6) // 5 * 5))
            hint = (
                f"the interview has about {avail:.0f}s of usable speech, too little for a {shortest}s cut. "
                f"Try --set 'plan.targets=[{fit}]'"
                if avail and fit < shortest
                else "is there enough usable speech for the target lengths?"
            )
            raise S2SError(f"no cut could be planned: {hint}")
        self.save_meta()
        return result["cuts"]

    def cuts(self) -> list[dict]:
        return [read_json(p) for p in sorted(self.p("cuts").glob("*.json"))]

    def review(self) -> list[dict]:
        ctx = self.ctx()
        cuts = self.cuts()
        if self.cfg["editorial"].get("llm_review", True) and not self.llm.available:
            log("editorial: model review skipped (no model backend); rule checks only")
        editorial.review_cuts(cuts, ctx)
        for c in cuts:
            write_json(self.p("cuts", f"{c['id']}.json"), c)
        counts: dict[str, int] = {}
        for c in cuts:
            counts[c["editorial"]["status"]] = counts.get(c["editorial"]["status"], 0) + 1
        names = {"ok": "ready", "warn": "ready with notes", "blocked": "held"}
        log("editorial: " + ", ".join(f"{n} {names.get(k, k)}" for k, n in counts.items()))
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
                edl = add_branding(build_edl(c, words, self.cfg, video, dur), self.cfg, self.meta.get("story_title"))
                log(f"render: {c['id']} {aspect}, {edl['duration']:.1f} s cut")
                r = render_cut(edl, c, self.cfg, aspect, out_dir, editorial.held(c))
                key = f"{c['id']}_{aspect}"
                ed = c.get("editorial") or {}
                index[key] = {
                    **r,
                    "status": "scratch" if edl["scratch"] else "final",
                    "editorial": "approved" if ed.get("approved") else ed.get("status"),
                    "held": editorial.held(c),
                    "graphics": [
                        {
                            k: o.get(k)
                            for k in ("type", "text", "value", "label", "speaker", "t0", "t1", "auto", "moved")
                        }
                        for o in edl["overlays"]
                        if o["type"] != "bug"
                    ],
                    "speech_s": edl.get("speech_s"),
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
            self._note_missing_ids(c, index)
        self.meta["renders"] = index
        self.save_meta()
        return index

    def _note_missing_ids(self, c: dict, index: dict[str, dict]) -> None:
        """A named speaker whose name tag found no slot in a render: say so on the cut, don't ship it quietly."""
        planned = {o.get("speaker") for o in c.get("overlays", []) if o["type"] == "lower_third"}
        renders = [r for k, r in index.items() if k.startswith(c["id"] + "_")]
        missing = sorted(
            str(sp)
            for sp in planned
            if sp
            and any(
                not any(g["type"] == "lower_third" and g.get("speaker") == sp for g in r["graphics"]) for r in renders
            )
        )
        ed = c.setdefault("editorial", {"status": "ok", "issues": []})
        ed["issues"] = [i for i in ed.get("issues", []) if i.get("kind") != "name tag"]
        for sp in missing:
            ed["issues"].append(
                {
                    "severity": "warn",
                    "kind": "name tag",
                    "by": "system",
                    "problem": f"{sp} is never identified on screen: the name tag found no free slot in at "
                    "least one render (the title card and other graphics filled the bites)",
                    "fix": "lengthen the first bite, drop the stat card, or add a name tag on a later beat",
                }
            )
        if missing and ed.get("status") == "ok":
            ed["status"] = "warn"
        write_json(self.p("cuts", f"{c['id']}.json"), c)

    def export(self) -> Path:
        cuts = self.cuts()
        story = read_json(self.p("analysis", "story.json"))
        from .review_page import written_by

        job_like = {"planner": self.meta.get("planner"), "planner_model": self.meta.get("planner_model")}
        self.p("social_copy.md").write_text(
            export.social_copy(
                cuts,
                story,
                written_by(cuts[0] if cuts else {}, job_like) if cuts else "",
                str((self.cfg.get("brand") or {}).get("credit") or ""),
            ),
            encoding="utf-8",
        )
        script = export.vo_script(cuts)
        if script:
            self.p("vo_script.md").write_text(script, encoding="utf-8")
        job = {
            "name": self.meta.get("name", self.dir.name),
            "path": self.shown_as or self.meta.get("shown_as") or self.dir.name,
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
            "tolerance": self.cfg["plan"]["duration_tolerance"],
            "run_seconds": self.meta.get("run_seconds"),
            "timing": self.meta.get("timing"),
            "snap": self.meta.get("snap"),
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

    def save_config(self) -> None:
        """The job's own config, so approve/recheck/render later use the same brand, speakers and targets."""
        write_json(self.p("config.json"), self.cfg)

    def run(self, video: str, transcript: str | None, story: str | None, render: bool = True) -> Path:
        t0 = time.time()
        self.save_config()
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
