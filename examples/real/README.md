# Real jobs on NASA sources

Three public-domain NASA videos, each with NASA's own captions and NASA's published story about the same
event. Sources, licences and retrieval dates are in [SOURCES.md](../../SOURCES.md). NASA does not endorse
these edits.

| Folder | Video | Kind | Story |
| --- | --- | --- | --- |
| `x59/` | X-59 Team Reflects on Completing First Flight (79 s) | team interviews over b-roll | NASA release on the first flight |
| `iceland/` | Artemis II Crew Geology Training in Iceland (3 min 14 s) | field documentary, messy hand-typed captions | NASA Science feature on the same trip |
| `im1/` | IM-1 landing news conference, 340-640 s (5 min) | live briefing, ALL CAPS broadcast captions | NASA release from the same day |

Each folder holds `config.yaml` (credit, caption fixes, speakers), `story.md` (a text snapshot of the story)
`replay.json` (the replies recorded from a live `claude-sonnet-5-5` run on 2026-12-09, with per-call token counts) and `replay.qwen3.5-9b.json` (the earlier local run, 2026-12-08).

## Fetch the inputs (about 175 MB, checked by SHA-256)

```bash
scripts/fetch_real_inputs.sh            # or: x59 | iceland | im1
```

## Re-run offline from the recorded replies (no model needed)

```bash
uv run s2s run --video inputs/real/x59/x59.mp4 --transcript inputs/real/x59/x59.srt --story examples/real/x59/story.md --config examples/real/x59/config.yaml --replay examples/real/x59/replay.json --job jobs/x59
uv run s2s run --video inputs/real/iceland/iceland.mp4 --transcript inputs/real/iceland/iceland.srt --story examples/real/iceland/story.md --config examples/real/iceland/config.yaml --replay examples/real/iceland/replay.json --job jobs/iceland
uv run s2s run --video inputs/real/im1/im1.mp4 --transcript inputs/real/im1/im1.srt --story examples/real/im1/story.md --config examples/real/im1/config.yaml --replay examples/real/im1/replay.json --job jobs/im1
```

## Run live

Claude: swap `--replay examples/real/<name>/replay.json` for `--llm anthropic` (default model `claude-sonnet-5-5`; credentials from `ANTHROPIC_API_KEY` or an `ant auth login` session). Local and free: `--llm ollama --model qwen3.5:9b`. For the qwen replies use `--replay examples/real/<name>/replay.qwen3.5-9b.json`. A small local model
doesn't give the same plan twice, so a live run can pick different bites, and hold different cuts, than the
recorded one. To keep a live run as a new replay: `uv run s2s save-replay jobs/x59 my_replay.json`.

## What these jobs produced

The committed output of each job (review page screenshot, plan, cuts, captions, derived frames) is in
[docs/real/](../../docs/real/), with the story-vs-cut pairs and the errors the tool made.
`scripts/make_demo.sh` re-runs all three from the replies, applies the one hand edit described there, and
redraws the README media.
