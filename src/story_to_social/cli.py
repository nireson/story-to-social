"""Command line: `s2s run | demo | render | recheck | approve | publish | trim-captions | save-replay | doctor`."""

from __future__ import annotations

import argparse
import os
import shutil
import sys
from pathlib import Path

from .config import load_config
from .pipeline import Job
from .util import S2SError, log, set_quiet


def _common(p: argparse.ArgumentParser) -> None:
    p.add_argument("--config", action="append", default=[], help="YAML config file (repeatable)")
    p.add_argument(
        "--set",
        action="append",
        default=[],
        metavar="KEY=VALUE",
        help="override a config value, e.g. --set plan.targets=[30,60]",
    )
    p.add_argument(
        "--llm",
        choices=["anthropic", "ollama", "none"],
        help="text model backend (default: anthropic if ANTHROPIC_API_KEY is set; 'ant auth login' also works "
        "when you name it). Naming one makes it required: "
        "if it fails the run stops instead of quietly using rules",
    )
    p.add_argument("--model", help="model id/tag for the chosen backend, e.g. qwen3.5:9b for ollama")
    p.add_argument(
        "--allow-fallback",
        action="store_true",
        help="with --llm, fall back to the rules-only planner if the model fails (cuts are marked not air-ready)",
    )
    p.add_argument("--replay", help="JSON file of canned model replies (offline runs, tests, prompt tuning)")
    p.add_argument("-q", "--quiet", action="store_true", help="only print the summary")


def _job_cfg(a: argparse.Namespace) -> dict:
    """A job's own saved config (brand, speakers, targets, render settings), with this command's
    --config/--set on top. Without it a re-render would lose name tags and the outlet name."""
    from .util import read_json

    base = read_json(Path(a.job).expanduser() / "config.json", None)
    if base is None and not (Path(a.job).expanduser() / "job.json").exists():
        raise S2SError(f"{a.job} is not a job folder (no job.json); run `s2s run ... --job {a.job}` first")
    return _cfg(a, base=base)


def _cfg(a: argparse.Namespace, extra_sets: list[str] | None = None, base: dict | None = None) -> dict:
    sets = list(extra_sets or []) + list(a.set)
    if a.llm:
        sets.append(f"llm.provider={a.llm}")
        if a.llm != "none" and not a.allow_fallback:
            sets.append("llm.require=true")
    if a.model:
        sets.append(("llm.ollama_model=" if a.llm == "ollama" else "llm.model=") + a.model)
    return load_config(a.config, sets, base=base)


def cmd_run(a: argparse.Namespace) -> int:
    cfg = _cfg(a)
    job = Job(a.job, cfg, replay=a.replay, shown_as=a.job)
    review = job.run(a.video, a.transcript, a.story, render=not a.no_render)
    _summary(job, review)
    return 0


def cmd_demo(a: argparse.Namespace) -> int:
    from .demo import make_inputs

    out = Path(a.out).resolve()
    if a.fresh:
        shutil.rmtree(out, ignore_errors=True)
    log(f"demo: writing synthetic inputs to {out / 'inputs'}")
    inp = make_inputs(out / "inputs")
    a.config = [str(inp["brand"]), *a.config]
    if not a.llm and not a.replay:
        a.llm = "anthropic" if os.environ.get("ANTHROPIC_API_KEY") else "none"
    # full 1080x1920 deliverables; veryfast keeps the demo quick
    cfg = _cfg(a, ["render.preset=veryfast", "plan.angles=2", "plan.targets=[20]"])
    job = Job(out / "job", cfg, replay=a.replay, shown_as=str(Path(a.out) / "job"))
    review = job.run(str(inp["video"]), str(inp["transcript"]), str(inp["story"]))
    _summary(job, review)
    return 0


def cmd_render(a: argparse.Namespace) -> int:
    from .config import check_aspects

    aspects = check_aspects(a.aspects.split(","), "--aspects") if a.aspects else None
    job = Job(a.job, _job_cfg(a), replay=a.replay, shown_as=a.job)
    only = [c.strip() for c in a.cuts.split(",") if c.strip()] if a.cuts else None
    if only:
        known = sorted(p.stem for p in job.p("cuts").glob("*.json"))
        bad = [c for c in only if c not in known]
        if bad:
            raise S2SError(f"no cut named {', '.join(bad)} in {a.job}; cuts are: {', '.join(known) or '(none)'}")
    job.render(only=only, aspects=aspects)
    _summary(job, job.export())
    return 0


def cmd_recheck(a: argparse.Namespace) -> int:
    job = Job(a.job, _job_cfg(a), replay=a.replay, shown_as=a.job)
    for c in job.review():
        print(f"{c['id']}: {c['editorial']['status']}" + (" (approved)" if c["editorial"].get("approved") else ""))
        for line in _holds(c):
            print(line)
    job.export()
    return 0


def cmd_approve(a: argparse.Namespace) -> int:
    job = Job(a.job, _job_cfg(a), shown_as=a.job)
    cut = job.approve(a.cut, a.by, a.note or "")
    job.export()
    print(f"{cut['id']} approved by {a.by}. Re-render it to remove the review band: s2s render {a.job} --cuts {a.cut}")
    return 0


def cmd_publish(a: argparse.Namespace) -> int:
    from .publish import publish

    jobs = []
    for spec in a.jobs:
        name, _, path = spec.partition("=")
        jobs.append((name, Path(path or name).expanduser()) if path else (Path(spec).name, Path(spec).expanduser()))
    kw = {}
    if a.title:
        kw["title"] = a.title
    index = publish(
        jobs,
        Path(a.out).expanduser(),
        width=a.width,
        crf=a.crf,
        intro=a.intro or "",
        notes=a.note,
        credit=a.credit or "",
        **kw,
    )
    print(f"{index}: {len(jobs)} job(s); open it in a browser, or put the folder on any static host")
    return 0


def cmd_doctor(a: argparse.Namespace) -> int:
    cfg = _cfg(a)
    ok = True
    for b in ("ffmpeg", "ffprobe"):
        found = shutil.which(b)
        ok &= bool(found)
        print(f"{'ok' if found else 'MISSING':<8}{b}")
    prov = cfg["llm"]["provider"]
    if prov == "anthropic":
        from .llm import AnthropicProvider, LLMError

        model = cfg["llm"]["model"]
        try:
            status, _ = AnthropicProvider(
                model, api_key_env=str(cfg["llm"].get("api_key_env") or "")
            ).check_credentials()
        except LLMError:
            status = "none"
        say = {
            "ok": "",
            "none": " (no credentials: set ANTHROPIC_API_KEY or run 'ant auth login'; rules-only planning)",
            "expired": " (sign-in expired: run 'ant auth login' again; rules-only planning)",
            "rejected": " (credentials rejected: check ANTHROPIC_API_KEY or run 'ant auth login'; rules-only planning)",
            "network": " (could not reach the Claude API to check credentials)",
            "error": " (could not check credentials)",
        }[status]
        print(f"{'ok' if status == 'ok' else 'note':<8}anthropic: {model}{say}")
    elif prov != "ollama":
        print(f"{'info':<8}llm: none (rules-only planning)")
    if prov == "ollama" or shutil.which("ollama"):
        from .llm import ollama_status

        model, url = cfg["llm"]["ollama_model"], cfg["llm"]["ollama_url"]
        st, detail = ollama_status(url, model)
        need = prov == "ollama"
        if st == "ok":
            print(f"{'ok':<8}ollama: {model} at {url} ({detail})")
        elif st == "missing":
            print(f"{'MISSING' if need else 'info':<8}ollama model {model}: run `ollama pull {model}` ({detail})")
        else:
            print(f"{'MISSING' if need else 'info':<8}ollama not reachable at {url} (start it with `ollama serve`)")
        ok &= st == "ok" or not need
    try:
        import faster_whisper  # type: ignore[import-not-found]  # noqa: F401

        print(f"{'ok':<8}faster-whisper (jobs can run without a transcript)")
    except ImportError:
        print(f"{'info':<8}faster-whisper not installed (a word- or cue-timed transcript is required)")
    return 0 if ok else 1


def cmd_trim_captions(a: argparse.Namespace) -> int:
    from .subtitles import trim_file
    from .util import probe

    dur = a.duration
    if a.video:
        dur = float(probe(Path(a.video).expanduser())["duration"])
    n = trim_file(a.src, a.dst, a.start, dur)
    end = f"{dur:.2f}s" if dur is not None else "the end"
    print(f"{a.dst}: {n} cues, {a.start:g}s shifted to 0, kept to {end}")
    return 0


def cmd_save_replay(a: argparse.Namespace) -> int:
    import json

    from .subtitles import replay_from_log

    about = a.about or (
        f"Model replies recorded from a live run of job {Path(a.job).name} (llm_log/). Replaying them with the "
        "same inputs and config gives the same plan and review without a model."
    )
    data = replay_from_log(Path(a.job).expanduser() / "llm_log", about)
    meta_p = Path(a.job).expanduser() / "job.json"
    if meta_p.exists():
        meta = json.loads(meta_p.read_text(encoding="utf-8"))
        data["_recorded"] = {k: meta.get(k) for k in ("planner_model", "ingested", "run_seconds")}
    # token counts per call, if the run recorded them (Claude runs do), so the cost of a recorded run stays checkable
    usage = []
    for f in sorted((Path(a.job).expanduser() / "llm_log").glob("*.json")):
        u = json.loads(f.read_text(encoding="utf-8")).get("usage")
        if u:
            usage.append({"task": f.stem.split("_", 1)[-1], **u})
    if usage:
        data.setdefault("_recorded", {})["usage"] = usage
    Path(a.out).expanduser().write_text(json.dumps(data, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    n = sum(len(v) for k, v in data.items() if not k.startswith("_"))
    print(f"{a.out}: {n} recorded replies")
    return 0


def _holds(cut: dict) -> list[str]:
    """One line per reason an editor must look at a held cut."""
    ed = cut.get("editorial") or {}
    if ed.get("approved") or ed.get("status") != "blocked":
        return []
    out = []
    for i in ed.get("issues", []):
        if i.get("severity") == "block":
            text = " ".join(str(i.get("problem", "")).split())
            out.append(f"  held: {text if len(text) <= 150 else text[:149].rstrip() + chr(8230)}")
    return out


def _summary(job: Job, review: Path) -> None:
    cuts = {c["id"]: c for c in job.cuts()}
    for key, r in sorted((job.meta.get("renders") or {}).items()):
        ed = (cuts.get(key.rsplit("_", 1)[0]) or {}).get("editorial") or {}
        status = "approved" if ed.get("approved") else ed.get("status", r.get("editorial"))
        note = " (review band still burned in: re-render)" if ed.get("approved") and r.get("held") else ""
        print(f"{key}: {r['status']}, editorial {status}{note}, QC {r['qc']['status']} -> render/{r['video']}")
        for line in _holds(cuts.get(key.rsplit("_", 1)[0]) or {}):
            print(line)
    if not job.meta.get("renders"):  # a plan-and-check run: say where each cut stands
        for cid, c in cuts.items():
            print(f"{cid}: editorial {(c.get('editorial') or {}).get('status')}, not rendered")
            for line in _holds(c):
                print(line)
    if job.meta.get("planner") == "heuristic":
        print("note: planned by rules only (no model); these cuts are a starting point, not air-ready")
    try:
        shown = Path(review).resolve().relative_to(Path.cwd().resolve())
    except ValueError:
        shown = Path(review)
    print(f"review page: {shown}")


EPILOG = """examples:
  s2s demo --fresh --replay examples/replay_demo.json      offline demo -> demo-output/job/review.html
  s2s run --video interview.mp4 --transcript interview.srt --story https://example.com/story --job jobs/bus
  s2s run ... --llm ollama --model qwen3.5:9b               plan and review with a local model
  s2s approve jobs/bus a2-20 --by "Night editor" --note "checked the estimate"
  s2s render jobs/bus --cuts a2-20 --aspects 9x16,1x1
  s2s trim-captions full.srt clip.srt --start 340 --video clip.mp4
  s2s save-replay jobs/bus examples/real/bus_replay.json  record a live run's model replies for offline re-runs
"""


def build_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(
        prog="s2s",
        description="Source video + transcript + published story -> "
        "vertical social cuts that lead with what the story left out.",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=EPILOG,
    )
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("run", help="analyse, plan, check and render a job")
    p.add_argument("--video", required=True, help="source video (any format ffmpeg reads)")
    p.add_argument("--transcript", help="JSON (whisper/WhisperX/Deepgram/AssemblyAI/Rev), SRT, VTT, TXT or DOCX")
    p.add_argument("--story", help="the published story: URL, .html, .md, .txt or .docx")
    p.add_argument("--job", required=True, help="job folder (created if missing)")
    p.add_argument("--no-render", action="store_true", help="plan and check only")
    _common(p)
    p.set_defaults(fn=cmd_run)
    p = sub.add_parser("demo", help="generate synthetic inputs and run the whole pipeline on them")
    p.add_argument("--out", default="demo-output", help="output folder (default: demo-output)")
    p.add_argument("--fresh", action="store_true", help="delete the output folder first")
    _common(p)
    p.set_defaults(fn=cmd_demo)
    p = sub.add_parser("render", help="re-render cuts (after editing cuts/*.json or approving)")
    p.add_argument("job", help="job folder")
    p.add_argument("--cuts", help="comma-separated cut ids (default: all)")
    p.add_argument("--aspects", help="comma-separated aspects: 9x16,4x5,1x1,16x9")
    _common(p)
    p.set_defaults(fn=cmd_render)
    p = sub.add_parser("recheck", help="re-run the editorial checks on cuts/*.json")
    p.add_argument("job", help="job folder")
    _common(p)
    p.set_defaults(fn=cmd_recheck)
    p = sub.add_parser("approve", help="clear an editorial hold on one cut")
    p.add_argument("job", help="job folder")
    p.add_argument("cut", help="cut id, e.g. a2-20")
    p.add_argument("--by", required=True, help="who is approving (recorded with the approval)")
    p.add_argument("--note", help="why it is OK to publish")
    _common(p)
    p.set_defaults(fn=cmd_approve)
    p = sub.add_parser("trim-captions", help="cut an SRT down to a clip of its video (shift, drop, clip cues)")
    p.add_argument("src", help="the full SRT")
    p.add_argument("dst", help="where to write the clip's SRT")
    p.add_argument("--start", type=float, required=True, help="where the clip starts in the full video (seconds)")
    g = p.add_mutually_exclusive_group()
    g.add_argument("--duration", type=float, help="clip length in seconds")
    g.add_argument("--video", help="the trimmed clip: its real length is used (safer than --duration)")
    p.add_argument("-q", "--quiet", action="store_true", help=argparse.SUPPRESS)
    p.set_defaults(fn=cmd_trim_captions)
    p = sub.add_parser("save-replay", help="save a job's recorded model replies as a --replay file")
    p.add_argument("job", help="job folder that was run with --llm")
    p.add_argument("out", help="replay JSON to write")
    p.add_argument("--about", help="description stored in the file")
    p.add_argument("-q", "--quiet", action="store_true", help=argparse.SUPPRESS)
    p.set_defaults(fn=cmd_save_replay)
    p = sub.add_parser("publish", help="make a static, shareable folder (landing page, review pages, web-sized cuts)")
    p.add_argument("out", help="folder to write (index.html goes here; it is replaced per job)")
    p.add_argument("jobs", nargs="+", help="job folders, or NAME=JOBFOLDER to name the sub-folder")
    p.add_argument("--width", type=int, default=540, help="width of the web copies in pixels (default: 540)")
    p.add_argument("--crf", type=int, default=30, help="x264 quality of the web copies; higher = smaller (default: 30)")
    p.add_argument("--title", help="landing page title")
    p.add_argument("--intro", help="one paragraph under the title")
    p.add_argument("--note", action="append", default=[], help="a disclosure line for the landing page (repeatable)")
    p.add_argument("--credit", help="credit and licence line in the landing page footer")
    p.add_argument("-q", "--quiet", action="store_true", help=argparse.SUPPRESS)
    p.set_defaults(fn=cmd_publish)
    p = sub.add_parser("doctor", help="check ffmpeg, model backend and optional extras")
    _common(p)
    p.set_defaults(fn=cmd_doctor)
    return ap


def main(argv: list[str] | None = None) -> int:
    a = build_parser().parse_args(argv)
    set_quiet(a.quiet)
    try:
        return int(a.fn(a))
    except S2SError as e:
        print(f"error: {e}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
