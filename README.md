# story-to-social

![CI](https://github.com/nireson/story-to-social/actions/workflows/ci.yml/badge.svg)
![Python 3.11+](https://img.shields.io/badge/python-3.11%2B-blue)
![License: MIT](https://img.shields.io/badge/license-MIT-green)

Turns a source video, its transcript and the story the newsroom already published into finished vertical
social cuts that lead with what the story left out.

<p align="center">
  <img src="docs/demo.gif" width="300" alt="A rendered 9:16 cut: title card, speaker name tag, word-by-word captions, then the end card pointing back to the story">
</p>
<p align="center"><sub>A 20 s cut the tool planned, checked and rendered from the synthetic demo. The story it
started from never mentions the driver shortage.</sub></p>

**The story led with:** "The biggest change is frequency."<br>
**The cut leads with:** "We're still short eleven of the thirty-two drivers we need to run it." (not in the story)

![The review page: what the story used and what only the interview has, then each cut with its status, findings and beats](docs/review.png)

![Five frames from the demo cuts: the title card, the speaker's name tag, a stat card, the end card, and a cut held for editorial review with a red band and watermark](docs/frames.png)

All demo footage is drawn by the tool itself (a silhouette on a soft-focus set) and every frame carries a
"Synthetic demo footage" tag. The people, outlet and story are fictional. Regenerate the GIF and images with
`scripts/make_demo.sh`.

## Why I built this

When a newsroom publishes a story from an interview, the social video usually gets cut afterward from the
same footage, and it usually leads with the same quote the story led with. Readers who saw the story get
nothing new, and the best material from the interview, the part that didn't fit the article, never gets
used. I wanted a tool that reads the published story first, works out which parts of the interview it
already covers, and builds the social cuts around the rest. It also had to be safe to hand to a busy
producer, so every cut goes through the same checks a standards editor would make: no soundbite trimmed so
it changes meaning, no number on screen that isn't in a source, and a visible hold on anything that fails.

## What it does

- **Compares the interview with the story.** Every sentence the speaker says is marked as already quoted,
  covered, partly covered or new to readers. A figure the story doesn't have makes a line new.
- **Plans cuts that lead with the new material.** Claude or a local Ollama model proposes angles and soundbites;
  the plan is validated in code, and mistakes go back for a repair round or are fixed in code and noted.
- **Checks every cut like a standards editor.** A trim can't drop an "unless" or a "not", a card can't say
  "most" for "about forty percent" or add a deadline nobody gave, and a hook can't lean on a line the cut left
  out. Anything that fails is held. The full rule list is in [docs/editorial.md](docs/editorial.md).
- **Renders finished video with ffmpeg.** Word-boundary cuts, captions that show numbers the way the cards do,
  name tags, stat and title cards, an end card, -14 LUFS loudness and measured QC, in 9:16, 4:5, 1:1 or 16:9.
- **Hands off cleanly.** A review page that works on a phone, SRT captions, post copy, and a JSON edit plan
  per cut for rebuilding the edit in an NLE.

![A held cut on the review page: why it is held, each finding with its fix, and the commands to approve and re-render it](docs/held.png)

### Why lead with what the story left out

The story and the video reach overlapping audiences. Someone who read the article has already seen its best
quotes, so a video that opens on them reads as a repeat and gets scrolled past. The interview almost always
holds more than the article had room for: the caveat, the number the reporter cut for length, the reason
behind the decision. In the bundled demo, the story reports a $4.2 million bus plan starting in March and
quotes the transit director twice on the new frequency. The interview adds that the agency is still 11
drivers short and that "unless we hire them by February, the start date slips." The tool marks the two quoted
lines as already used, skips them, and builds the cuts from the seven answers the story didn't touch (the
review page puts it as "51 seconds of tape the story didn't use"). That is the
more useful video, and it's the one a reader of the story hasn't seen.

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

The demo uses no real footage: drawn interview plates, a fictional transit story, and a tone for each spoken
word instead of a voice, so every edit point is exact. It renders two 1080x1920 cuts in about 20 to 40 seconds.
The `--replay` flag feeds the planner and reviewer canned model replies so it runs without an API key. Those
replies are hand-written, not recorded from a live call, and contain two mistakes on purpose: a unit that
doesn't exist (`u099`), which sends the plan back for a repair round, and a title card that says "Most riders
have no car" where the speaker said "about forty percent", which the planner rewrites in code as "About 40% of
riders have no car". The second cut is then held by the review because it ends on "If it works..." without the
condition it depends on. Drop `--replay` to see the rules-only planner: `uv run s2s demo --fresh`.

With Claude:

```bash
cp .env.example .env             # add ANTHROPIC_API_KEY, then: set -a; . ./.env; set +a
uv run s2s run --video interview.mp4 --transcript interview.srt \
  --story https://example.com/the-story --job jobs/bus-plan --config examples/config.example.yaml
# then open jobs/bus-plan/review.html in a browser
```

With a local model instead: `--llm ollama --model qwen3.5:9b` (Ollama running locally; `s2s doctor --llm ollama`
checks the server and that the model is pulled). Naming a backend with `--llm` makes it required: if it's down
or its plans never validate, the run stops with exit code 2 instead of quietly shipping rules-only cuts. Add
`--allow-fallback` to accept the fallback. If the model is slow on your machine,
`--set analysis.llm_adjudicate=false` skips the comparison pass (the word-overlap scores still apply).

A job folder keeps its own config (`config.json`), so the commands below reuse the brand, speakers and
targets the job was run with; `--config` and `--set` on them only add overrides. Other commands:

```bash
uv run s2s approve jobs/bus-plan a1-30 --by "Editor" --note "checked context"   # then re-render
uv run s2s render jobs/bus-plan --cuts a1-30 --aspects 9x16,1x1
uv run s2s recheck jobs/bus-plan      # after hand-editing cuts/*.json
uv run s2s doctor
```

Transcripts: whisper / WhisperX / faster-whisper JSON, Deepgram, AssemblyAI, Rev, SRT, VTT, timestamped or
plain TXT, DOCX. Caption files only time each cue, not each word, so for SRT/VTT the tool finds the pauses in
the audio and moves every sentence end onto one before cutting there; the review page says how many it found. A plain-text transcript, or none at all, needs the optional speech-recognition extra
(`uv sync --extra asr`), which supplies word timings. Stories: URL, HTML, Markdown, TXT, DOCX.

## Results so far

| Inputs | Model | Time | What came out |
| --- | --- | --- | --- |
| NASA IM-1 lunar landing news conference (public domain), 5 min segment, NASA's live captions; NASA's release as the story | qwen3.5:9b | 2 min 19 s | 2 cuts: 1 led with the lander tipping over and was held; 1 with notes |
| Fictional water-utility interview voiced with `say` (SRT), two angles | qwen3.5:9b | 1 min 18 s to 1 min 29 s | 1 to 2 cuts per run, every one held or with notes |
| The same interview looped to 7.5 min (lines repeated) | qwen3.5:9b | 1 min 40 s | 1 cut; no line played twice |
| Offline demo | replayed replies | 20 to 40 s | 2 cuts: 1 ready, 1 held |
| Demo inputs | rules only | about 15 s | 2 cuts, both opening on lines the story didn't use |

Every run and what it changed is in [docs/results.md](docs/results.md). The Mac was shared with other jobs, so
times swing. I haven't measured the Claude path, because I ran all of these without an API key.

**On real footage.** NASA's release on the landing says the lander "is healthy, collecting solar power". In the
news conference the CEO explains it caught a foot and tipped over. On the first run the 9B model led with the
touchdown speed instead; after I told the planner prompt that a line which complicates the story is the lead,
the next run's first angle was "The Lander Tipped". That cut was held: its subject card said residual fuel
"caused" the tilt, which the speaker never said. NASA's captions were live broadcast captions: all caps, `>>`
for each new speaker, and mis-hearings like "solar arrays are Boeing powered". The tool now recases them,
spelling names and acronyms the way the story does. The video and captions aren't in this repo; the commands to
fetch the same segment are in [docs/results.md](docs/results.md).

Cards the 9B model wrote, and what the tool does with them now:

| The model wrote | The speaker said | Now |
| --- | --- | --- |
| stat card "3 / days saved" | "we could keep it open three days a week" | caught: the label counts something else |
| title "ER waits hit four hours" | "averages four hours on a weekend night" | caught: drops *averages* and the when |
| title "Grant expires today." | "free this year only, because of the grant" | caught: a deadline the speaker didn't give |
| title "Most riders have no car" | "about forty percent of the people on that route" | rewritten in code: "About 40% of riders have no car" |
| subject card "Residual fuel caused tilt" | the tank readings showed which way the lander lay | held by the model review |

A caught card goes back to the model for repair. If it still fails, the planner rewrites it from the speaker's
words or drops it, and the editorial check holds any cut that still carries one.

What the 9B model still gets wrong: it drops "about" from nearly every estimate (fixed in code), its cuts often
run short of the target (filled in code from unused lines that are new to readers), and it sometimes plays
bites out of order or picks color over news. Treat its cuts as drafts that the checks keep honest.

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
- pytest (131 tests, including end-to-end renders and a re-render after approval), ruff, GitHub Actions.

```
src/story_to_social/
  transcript.py story.py      inputs in the formats newsrooms have
  units.py novelty.py         what was said, and what the story already has
  formats.py planner.py       angles and beats, validated
  editorial.py prompts/       standards checks and the model prompts
  timeline.py captions.py     edit list, captions
  graphics.py render.py       PNG graphics, ffmpeg render, QC
  export.py review_page.py   handoff files and the review page
  pipeline.py cli.py demo.py
```

## Beyond newsrooms

The pattern isn't specific to news: compare a recording against what was already published from it, then cut
the remainder. A webinar plus the blog post written from it gives clips that cover what the post didn't. A
customer interview plus the case study gives the quotes the case study left on the floor. The story input
takes any text, and the house rules (name tags, caption spellings, brand colour, which claims need a source)
live in one YAML file.

## Want this for your team?

I adapt this to a team's own footage, style guide and publishing setup.

- **What you send:** one recording (an interview, a webinar, a talk) with its transcript if you have one, the
  article or post that was already written from it, and your brand basics (name, colours, hashtags, who is
  speaking).
- **What you get back:** vertical clips that lead with what the post left out, with captions, name tags and
  an end card; an SRT and post copy for each; and the review page, so you can see why each clip was cut the
  way it was and which ones need a second look before they go out.

With a local model there is no API cost: a 5-minute segment took about 2 minutes 20 seconds end to end on an
M-series Mac, plus however long an editor spends on the review page. A typical non-news job: a 40-minute webinar
and the recap post written from it in; three 30-second clips with captions and post copy out, each leading with
something the post didn't cover.

In a newsroom a custom setup usually means pulling the story text straight from the CMS, encoding the style
guide's rules for on-screen text and attribution, the house graphics package (fonts, colours, a logo in place
of the text mark), and handing the JSON edit plans to whatever editors cut in. The approval step is a command
and a fingerprint today; wiring it to a Slack button or a CMS field is a small job. The way to reach me is
through my [GitHub profile](https://github.com/nireson).

## Limitations

- Framing is a centre crop (or the whole frame over a blurred fill with `--set render.layout=fit`). It does not
  track faces or subjects, so off-centre speakers can be cropped awkwardly in 9:16. The punch-in on each new
  bite slides sideways by at most 5% of the frame width, so it can't push a centred speaker out of frame.
- VO is scripted, not voiced: reported-format cuts with VO render as `_SCRATCH` files with silence where the
  VO goes, plus a `vo_script.md` to record from. Dropping a recording back in is not automated.
- No B-roll selection or vision model: cutaways come from the source video only.
- Novelty scoring is lexical plus optional model adjudication. Heavy paraphrase without the model can be
  labelled "new" when the story covers it.
- The rules-only planner is a fallback for smoke tests and outages; its cuts are a starting point, not
  air-ready.
- English-centric text rules (stopwords, number words, qualifiers).
- With a cue-timed transcript (SRT/VTT), sentence ends snap to pauses in the audio and other edit points to
  dips in loudness. Where the speech runs straight through, the edit point stays a guess: the planner won't
  cut there (a bite keeps its leading "But" instead), and stutters stay in. Word-timed JSON or the ASR extra
  avoids both.
- Live broadcast captions are recased and split at each `>>`, but they don't say who is speaking, and their
  mis-hearings stay in the captions unless you add fixes in the config.
- The model review is advisory on tone and framing. A small local model's hold only counts when it points at
  text the tool wrote (a card, VO, post copy) or at a line the cut leaves out; otherwise it is a warning.

## About me

I came to this from newsroom editing, and I now build AI tooling through Tidemill. This repo is how I think
these tools should work: the model drafts, the checks a standards editor would make run every time, and a
person signs off on anything held. More of my work is on my [GitHub profile](https://github.com/nireson).

## License

MIT, copyright 2026 Nelson Ireson. See [LICENSE](LICENSE).
