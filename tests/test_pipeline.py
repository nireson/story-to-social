"""End to end on synthetic footage: replayed model replies, real ffmpeg renders, measured QC."""

import json
from pathlib import Path

import pytest

from conftest import HAS_FFMPEG
from story_to_social.cli import main
from story_to_social.config import load_config
from story_to_social.pipeline import Job

REPLAY_DEMO = Path(__file__).resolve().parents[1] / "examples" / "replay_demo.json"

pytestmark = pytest.mark.skipif(not HAS_FFMPEG, reason="ffmpeg not installed")


def _cfg(brand: Path) -> dict:
    return load_config([brand], ["render.width=360", "render.preset=ultrafast", "plan.targets=[20]"])


def test_full_run_with_replayed_model(demo_inputs: dict[str, Path], tmp_path: Path) -> None:
    job = Job(tmp_path / "job", _cfg(demo_inputs["brand"]), replay=str(REPLAY_DEMO))
    review = job.run(str(demo_inputs["video"]), str(demo_inputs["transcript"]), str(demo_inputs["story"]))
    assert review.exists() and "The story vs. the interview" in review.read_text()
    assert job.meta["format"] == "reported" and job.meta["planner"] == "llm"
    renders = job.meta["renders"]
    assert set(renders) == {"a1-20_9x16", "a2-20_9x16"}
    for r in renders.values():
        assert r["qc"]["status"] == "pass", r["qc"]
        assert r["qc"]["checks"]["size"] == "360x640"
        assert abs(r["qc"]["checks"]["lufs"] - -14.0) <= 1.0
        assert (job.p("render") / r["srt"]).read_text().startswith("1\n")
    # the hook leads with what the story left out
    a1 = json.loads(job.p("cuts", "a1-20.json").read_text())
    nov = json.loads(job.p("analysis", "novelty.json").read_text())
    assert nov["units"][a1["beats"][0]["units"][0]]["label"] == "new"
    # a2's title card said "Most riders have no car" where the speaker said "about forty percent": the planner
    # puts the speaker's own amount on the card instead of shipping (or holding) the overstatement
    a2 = json.loads(job.p("cuts", "a2-20.json").read_text())
    titles = [o["text"] for o in a2["overlays"] if o["type"] == "hook_text"]
    assert titles == ["About 40% of riders have no car"]
    assert any("title replaced in code" in n for n in a2.get("plan_notes", []))
    # it is still held: the review names the condition the last bite depends on, which the cut leaves out
    assert renders["a2-20_9x16"]["editorial"] == "blocked"
    blocks = [i for i in a2["editorial"]["issues"] if i["severity"] == "block"]
    assert blocks and all(i["by"] == "model" and "u011" in i["problem"] for i in blocks)
    # "...getting to work on time and not." ends a sentence: no false "ends on not" hold
    assert not any("ends on" in i["problem"] for i in a2["editorial"]["issues"] if i["by"] == "rules")
    plan = json.loads(job.p("editplans", "a1-20_9x16.json").read_text())
    # the speaker is identified on screen, after the title card
    lt = [g for g in plan["graphics"] if g["type"] == "lower_third"]
    hook = [g for g in plan["graphics"] if g["type"] == "hook_text"]
    assert lt and hook and lt[0]["t0"] >= hook[0]["t1"] and lt[0]["t1"] - lt[0]["t0"] >= 2.0
    assert plan["schema"] == "edit-plan/1" and plan["clips"][0]["source"] == "interview.mp4"
    assert "/" not in json.dumps(plan["clips"][0]["source"])
    assert job.p("social_copy.md").read_text().count("HELD FOR EDITORIAL REVIEW") == 1


def test_cli_approve_then_rerender(demo_inputs: dict[str, Path], tmp_path: Path) -> None:
    job_dir = tmp_path / "job"
    common = [
        "--config",
        str(demo_inputs["brand"]),
        "--set",
        "render.width=360",
        "--set",
        "render.preset=ultrafast",
        "--set",
        "plan.targets=[20]",
        "-q",
    ]
    rc = main(
        [
            "run",
            "--video",
            str(demo_inputs["video"]),
            "--transcript",
            str(demo_inputs["transcript"]),
            "--story",
            str(demo_inputs["story"]),
            "--job",
            str(job_dir),
            "--no-render",
            "--replay",
            str(REPLAY_DEMO),
            *common,
        ]
    )
    assert rc == 0
    assert main(["approve", str(job_dir), "a2-20", "--by", "editor", *common]) == 0
    assert main(["render", str(job_dir), "--cuts", "a2-20", *common]) == 0
    meta = json.loads((job_dir / "job.json").read_text())
    assert meta["renders"]["a2-20_9x16"]["qc"]["status"] == "pass"
    cut = json.loads((job_dir / "cuts" / "a2-20.json").read_text())
    assert cut["editorial"]["approved"] and cut["editorial"]["approved_by"] == "editor"


def test_rules_only_run_without_a_model(demo_inputs: dict[str, Path], tmp_path: Path) -> None:
    cfg = _cfg(demo_inputs["brand"])
    cfg["llm"]["provider"] = "none"
    job = Job(tmp_path / "job", cfg)
    job.run(str(demo_inputs["video"]), str(demo_inputs["transcript"]), str(demo_inputs["story"]), render=False)
    assert job.meta["planner"] == "heuristic"
    assert job.cuts()


def test_publish_makes_a_static_folder_with_small_playable_cuts(demo_inputs: dict[str, Path], tmp_path: Path) -> None:
    job = Job(tmp_path / "job", _cfg(demo_inputs["brand"]), replay=str(REPLAY_DEMO))
    job.run(str(demo_inputs["video"]), str(demo_inputs["transcript"]), str(demo_inputs["story"]))
    out = tmp_path / "site"
    code = main(["publish", str(out), f"bus={job.dir}", "--width", "180", "--note", "Cuts were made by a model.", "-q"])
    assert code == 0
    index = (out / "index.html").read_text()
    assert "href='bus/review.html'" in index and "Cuts were made by a model." in index
    assert "<script" not in index and "http://" not in index and "https://" not in index
    page = (out / "bus" / "review.html").read_text()
    # every file the review page links is in the folder, so it opens from disk or from Pages
    import re

    links = {m for m in re.findall(r"(?:href|src|poster)='([^#'][^']*)'", page) if not m.startswith("http")}
    assert links and all((out / "bus" / link).exists() for link in links)
    for mp4 in (out / "bus" / "render").glob("*.mp4"):
        assert mp4.stat().st_size < (job.p("render") / mp4.name).stat().st_size
    assert str(tmp_path) not in index + page  # no local paths leak into the shareable folder


def test_publish_refuses_a_folder_that_is_not_a_finished_job(tmp_path: Path) -> None:
    assert main(["publish", str(tmp_path / "site"), str(tmp_path)]) == 2
