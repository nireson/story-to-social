# How it works

```mermaid
flowchart LR
    V[Video] --> I[Ingest<br/>transcript to timed words]
    T[Transcript] --> I
    S[Published story] --> N
    I --> U[Units<br/>sentences, fillers, restarts]
    U --> N[Novelty vs story<br/>quoted / covered / new]
    N --> P[Plan<br/>Claude or Ollama, validated<br/>rules-only fallback]
    P --> E[Editorial checks<br/>rules + model review]
    E --> R[Render<br/>ffmpeg, captions, graphics,<br/>-14 LUFS, QC]
    R --> O[review.html, MP4, SRT,<br/>social copy, edit plans]
```

1. **Ingest.** The transcript becomes timed words with speaker labels. The story becomes numbered sentences
   (`s001`...); for URLs the JSON-LD article body is preferred, the site suffix is stripped from the title,
   and press-contact lines, related-article titles and teasers are dropped.
2. **Units.** Words are grouped into sentences and clauses (`u001`...). Fillers, stutters, broken-off words,
   abandoned first attempts and repeated lines are flagged so the edit can drop them. Caption fixes from the
   config are applied here, so they reach novelty, the planner, the cards and the captions.
3. **Novelty.** Each unit is scored against the story with weighted word overlap, verbatim-quote detection
   and number matching, then optionally adjudicated by the model. Labels: quoted, covered, partly covered,
   new. A figure the story doesn't have makes a line new.
4. **Format and plan.** The job is matched to a format (presenter, montage, reported) and the model plans
   angles x targets as JSON: beats that reference units, overlays that cite sources, social copy. The plan
   is validated in code; mistakes go back for one repair round or are fixed in code and noted.
5. **Editorial.** Rule checks plus a model review; any `block` holds the cut. The rules are in
   [editorial.md](editorial.md).
6. **Render.** A frame-quantized edit list, each piece cut on word boundaries with short audio fades,
   reframed for the target aspect (centre crop, or the whole frame over a blurred fill); PNG graphics and
   word-by-word captions overlaid; two-pass loudnorm to -14 LUFS; QC by measurement.

## Inputs it reads

- **Transcripts:** whisper / WhisperX / faster-whisper JSON, Deepgram, AssemblyAI, Rev, SRT, VTT,
  timestamped or plain TXT, DOCX. Caption files time each cue, not each word, so for SRT/VTT the tool finds
  pauses in the audio and moves sentence ends onto them before cutting there. Live broadcast captions (ALL
  CAPS, `>>` for each new speaker) are recased using the story's spellings and split at each `>>`.
- **Plain text or no transcript** needs the optional speech-recognition extra (`uv sync --extra asr`,
  faster-whisper). I haven't run that path in any of the results in [results.md](results.md).
- **Stories:** URL, HTML, Markdown, TXT, DOCX.

## Commands

```bash
uv run s2s run --video clip.mp4 --transcript clip.srt --story https://example.com/story \
  --job jobs/my-job --config my.yaml --llm ollama --model qwen3.5:9b
uv run s2s approve jobs/my-job a1-30 --by "Editor" --note "checked context"   # then re-render
uv run s2s render jobs/my-job --cuts a1-30 --aspects 9x16,1x1
uv run s2s recheck jobs/my-job        # after hand-editing cuts/*.json
uv run s2s publish site jobs/my-job   # static folder: landing page, review page, web-sized playable cuts
uv run s2s trim-captions full.srt clip.srt --start 340 --video clip.mp4       # SRT for a clip of a video
uv run s2s save-replay jobs/my-job replay.json                               # keep a live run's replies
uv run s2s doctor --llm ollama
```

A job folder keeps its own config, so later commands reuse the brand, speakers and targets; `--config` and
`--set` on them only add overrides. Naming a backend with `--llm` makes it required: if it's down or its
plans never validate, the run stops with exit code 2 instead of quietly shipping rules-only cuts
(`--allow-fallback` accepts the fallback). On a slow machine, `--set analysis.llm_adjudicate=false` skips the
model's novelty pass.

The Claude path (`--llm anthropic`, default model `claude-sonnet-5-5`) builds the SDK client with no key, so
the SDK's own credential chain decides: `ANTHROPIC_API_KEY`, or an `ant auth login` session. If it finds
neither, you get "set ANTHROPIC_API_KEY or run 'ant auth login'" (with `--llm` named the run stops; without it
the job plans with rules only). `llm.api_key_env` can name a different env var. Each call's token usage is
written to `llm_log/` and kept in saved replays. It ran on the three real NASA jobs on 2026-12-09
([results](results.md)); the unit tests mock the client.

## The offline synthetic demo

`uv run s2s demo --fresh --replay examples/replay_demo.json` needs no footage or model. It draws its own
interview plates, writes a fictional transit story, and uses a tone for each spoken word so every edit point
is exact; frames carry a "Synthetic demo footage" tag. The replies in `examples/replay_demo.json` are
hand-written, not recorded, and contain two mistakes on purpose: a unit that doesn't exist (`u099`), which
sends the plan back for repair, and a card that says "Most riders have no car" where the speaker said "about
forty percent", which the planner rewrites in code. CI runs it rules-only. The real NASA jobs in
[real/README.md](real/README.md) are the better demo.

## Stack

- Python 3.11+, uv/hatchling; runtime dependencies `anthropic`, `pillow`, `pyyaml`.
- Local models through Ollama's `/api/chat` with JSON-constrained output; a replay provider re-runs recorded
  replies offline.
- ffmpeg/ffprobe for every cut, reframe, overlay, loudness pass and measurement. Captions and cards are drawn
  with Pillow, so libass and drawtext aren't needed.
- pytest (including real NASA caption fixtures and end-to-end renders), ruff, GitHub Actions. CI also fetches
  the X-59 video and runs that job from its recorded replies.

```
src/story_to_social/
  transcript.py story.py subtitles.py   inputs, caption trimming
  units.py novelty.py                   what was said, and what the story already has
  formats.py planner.py                 angles and beats, validated
  editorial.py prompts/                 standards checks and the model prompts
  timeline.py captions.py               edit list, captions
  graphics.py render.py                 PNG graphics, ffmpeg render, QC
  export.py review_page.py              handoff files and the review page
  pipeline.py cli.py demo.py llm.py
```

Drive/n8n intake: [integrations/README.md](../integrations/README.md).
