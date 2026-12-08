# story-to-social

Turns a source video, its transcript and the story the newsroom already published into finished vertical
social cuts that lead with what the story left out.

<!-- TODO(demo): record docs/demo.gif. Run `uv run s2s demo --fresh --replay examples/replay_demo.json`,
     open demo-output/job/review.html, and screen-record (Kap or QuickTime, ~15 s) scrolling the review page
     and playing one cut. Convert with: ffmpeg -i rec.mov -vf "fps=12,scale=800:-1" docs/demo.gif (keep < 1 MB). -->
![Review page and a rendered cut](docs/demo.gif)

## Why I built this

When a newsroom publishes a story from an interview, the social video usually gets cut afterward from the
same footage, and it usually leads with the same quote the story led with. Readers who saw the story get
nothing new, and the best material from the interview, the part that didn't fit the article, never gets
used. I wanted a tool that reads the published story first, works out which parts of the interview it
already covers, and builds the social cuts around the rest. It also had to be safe to hand to a busy
producer, so every cut goes through the same checks a standards editor would make: no soundbite trimmed so
it changes meaning, no number on screen that isn't in a source, and a visible hold on anything that fails.

## What it does

- **Compares the interview with the story.** Every sentence the speaker says is scored against the published
  story: already quoted, covered, partly covered, or new. Figures count most: a line with a number the story
  doesn't have is new even if its words overlap. An optional model pass settles the borderline lines.
- **Plans cuts that lead with the new material.** Claude (or a local Ollama model) proposes distinct angles
  and target lengths, picking soundbites by id with exact trim points. Plans are validated in code, and
  errors go back to the model for a repair round. Without a model, a rules-only planner still works.
- **Checks every cut like a standards editor.** Rules block bites that stop before "unless" or "not", numbers
  that don't trace to a cited source, and title cards that change the facts ("early" for "before launch"); a
  model review reads each cut in context. Held cuts render with an "Editorial review" tag until approved.
- **Renders finished video with ffmpeg.** Word-boundary cuts with fillers, stutters and long pauses
  tightened; 9:16, 4:5, 1:1 or 16:9; burned-in captions that break where phrases break; one graphic on screen
  at a time; two-pass loudness to -14 LUFS / -1 dBTP; measured QC; a cover frame.
- **Hands off cleanly.** An HTML review page, SRT captions, social copy, a VO script when there is VO, and a
  JSON edit plan per cut for rebuilding the edit in an NLE.

### Why lead with what the story left out

The story and the video reach overlapping audiences. Someone who read the article has already seen its best
quotes, so a video that opens on them reads as a repeat and gets scrolled past. The interview almost always
holds more than the article had room for: the caveat, the number the reporter cut for length, the reason
behind the decision. In the bundled demo, the story reports a $4.2 million bus plan starting in March. The
interview adds that the agency is still 11 drivers short and that "unless we hire them by February, the start
date slips." That is the more useful video, and it's the one a reader of the story hasn't seen.

The same comparison keeps the cut honest. Because every unit is tied to its place in the transcript and
every on-screen claim to a source sentence, the checks can show an editor exactly what the speaker said
around each bite, and catch a trim that drops the "unless".

## Quickstart

Needs Python 3.11+, [uv](https://docs.astral.sh/uv/) and ffmpeg (any build; captions are drawn with Pillow,
so libass and drawtext aren't required).

```bash
git clone https://github.com/nireson/story-to-social.git && cd story-to-social
uv sync
uv run s2s demo --fresh --replay examples/replay_demo.json   # -> demo-output/job/review.html
uv run pytest                    # unit tests + end-to-end renders on synthetic footage
```

The demo uses no real footage: ffmpeg's test pattern, a tone per spoken word, and a fictional transit story.
The `--replay` flag feeds the planner a recorded Claude plan, so the demo shows the model's editorial choices
(lead with the driver shortage, keep the "unless" caveat, hold a cut for editorial review) without an API key.
Drop it to see the rules-only fallback planner: `uv run s2s demo --fresh`. Open the review page in any browser.

With Claude:

```bash
cp .env.example .env             # add ANTHROPIC_API_KEY, then: set -a; . ./.env; set +a
uv run s2s run --video interview.mp4 --transcript interview.srt \
  --story https://example.com/the-story --job jobs/bus-plan --config examples/config.example.yaml
# then open jobs/bus-plan/review.html in a browser
```

With a local model instead: `--llm ollama --model qwen3:14b` (Ollama running locally). Other commands:

```bash
uv run s2s approve jobs/bus-plan a1-30 --by "Editor" --note "checked context"
uv run s2s render jobs/bus-plan --cuts a1-30 --aspects 9x16,1x1
uv run s2s recheck jobs/bus-plan      # after hand-editing cuts/*.json
uv run s2s doctor
```

Transcripts: whisper / WhisperX / faster-whisper JSON, Deepgram, AssemblyAI, Rev, SRT, VTT, timestamped or
plain TXT, DOCX. A plain-text transcript, or none at all, needs the optional speech-recognition extra
(`uv sync --extra asr`), which supplies word timings. Stories: URL, HTML, Markdown, TXT, DOCX.

## How it works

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

1. **Ingest**: the transcript becomes timed words with speaker labels; the story becomes numbered
   sentences (`s001`...), with JSON-LD article bodies preferred for URLs.
2. **Units**: words are grouped into sentences and clauses (`u001`...). Fillers, stutters, broken-off words
   and abandoned first attempts are flagged so the edit can drop them.
3. **Novelty**: each unit is scored against the story with weighted word overlap, verbatim-quote detection
   and number matching, then optionally adjudicated by the model.
4. **Format and plan**: the job is matched to a format (presenter, montage, reported) and the model plans
   angles x targets as JSON: beats that reference units, overlays that cite sources, social copy.
5. **Editorial**: rule checks plus a model review; any `block` holds the cut.
6. **Render**: an exact frame-quantized edit list, each piece cut on word boundaries with short audio fades,
   reframed for the target aspect; PNG graphics and captions overlaid; two-pass loudnorm; QC by measurement.

More detail on the checks: [docs/editorial.md](docs/editorial.md). Drive/n8n intake:
[integrations/README.md](integrations/README.md).

## Stack

- Python 3.11+, packaged with uv/hatchling; one runtime dependency each for the model (`anthropic`),
  graphics (`pillow`) and config (`pyyaml`).
- Claude via the official Anthropic SDK (default `claude-sonnet-5-5`, server-side refusal fallback on), or a
  local model via Ollama's `/api/chat` with JSON-constrained output. Providers share one small interface, and a
  replay provider makes model runs reproducible offline.
- ffmpeg/ffprobe for every cut, reframe, overlay, loudness pass and measurement.
- Optional: faster-whisper for transcription and alignment.
- pytest (60 tests, including end-to-end renders), ruff, GitHub Actions.

```
src/story_to_social/
  transcript.py story.py      inputs in the formats newsrooms have
  units.py novelty.py         what was said, and what the story already has
  formats.py planner.py       angles and beats, validated
  editorial.py prompts/       standards checks and the model prompts
  timeline.py captions.py     edit list, captions
  graphics.py render.py       PNG graphics, ffmpeg render, QC
  export.py pipeline.py cli.py
```

## Limitations

- Framing is a centre crop (or the whole frame over a blurred fill with `--set render.layout=fit`). It does not
  track faces or subjects, so off-centre speakers can be cropped awkwardly in 9:16.
- VO is scripted, not voiced: reported-format cuts with VO render as `_SCRATCH` files with silence where the
  VO goes, plus a `vo_script.md` to record from. Dropping a recording back in is not automated.
- No B-roll selection or vision model: cutaways come from the source video only.
- Novelty scoring is lexical plus optional model adjudication. Heavy paraphrase without the model can be
  labelled "new" when the story covers it.
- The rules-only planner is a fallback for smoke tests and outages; its cuts are a starting point, not
  air-ready.
- English-centric text rules (stopwords, number words, qualifiers).

## License

MIT, copyright 2026 Nelson Ireson. See [LICENSE](LICENSE).
