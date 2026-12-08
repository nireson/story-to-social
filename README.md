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

- **Compares the interview with the story.** Every sentence the speaker says is scored against the published
  story: already quoted, covered, partly covered, or new. Figures count most: a line with a number the story
  doesn't have is new even if its words overlap. An optional model pass settles the borderline lines.
- **Plans cuts that lead with the new material.** Claude (or a local Ollama model) proposes distinct angles
  and target lengths, picking soundbites by id with exact trim points. Plans are validated in code, and
  errors go back to the model for a repair round. Without a model, a rules-only planner still works.
- **Checks every cut like a standards editor.** Rules block bites that stop before "unless" or "not", numbers
  that don't trace to a cited source, and title cards that change the facts ("early" for "before launch"); a
  model review reads each cut in context. Estimates can't become facts on screen: a card that drops the
  speaker's "about" gets it back in code ("40%" becomes "About 40%"), and a title that overstates it ("Most
  riders") holds the cut. The reporter's question can't be the hook, and neither can an answer whose question
  was dropped ("Yes, but only if...") or a clause that leans on the sentence before it ("Unless we hire
  them..."). Held cuts render with a red review band until an editor approves them.
- **Renders finished video with ffmpeg.** Word-boundary cuts with fillers, stutters and long pauses
  tightened, and a punch-in on every new bite so edits read as edits; 9:16 (1080x1920), 4:5, 1:1 or 16:9
  (1920x1080); burned-in captions that break where phrases break, pick out the word being spoken and show
  numbers the way the cards do ("11 of the 32"); a name tag for every named speaker (moved to their next bite if the title card
  leaves no room, and flagged if it still can't fit); one graphic on screen at a time; the outlet's mark and
  an end card pointing back to the full story; an optional fixed source tag ("Courtesy WXYZ"); two-pass loudness to -14 LUFS / -1 dBTP; measured QC; a cover
  frame.
- **Hands off cleanly.** A review page that works on a phone (a strip of the interview showing what the story
  used and what each cut takes, then each cut with its findings, fixes, graphics
  timing, post copy and the approve command; then the story and the interview side by side), SRT captions,
  social copy, a VO script when there is VO, and a JSON edit plan per cut for rebuilding the edit in an NLE.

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

The demo uses no real footage: drawn interview plates, a tone per spoken word, and a fictional transit story.
It renders two 1080x1920 cuts in about 20 to 40 seconds, depending on the machine and what else it is running. The `--replay` flag feeds the planner and reviewer canned
model replies so the demo runs without an API key. Those replies are hand-written in the shape Claude returns,
not recorded from a live call, and the first plan reply cites a unit that doesn't exist (`u099`) on purpose, so
you can watch validation send it back for a repair round. The editorial hold on the second cut comes from the
rule checks, not the replay: its title card says "Most riders have no car" where the speaker said "about
forty percent". The replayed plan's stat card also says "40%"; the planner restores "About 40%" itself and
lists that in the cut's planner notes. Drop
`--replay` to see the rules-only fallback planner: `uv run s2s demo --fresh`. Open the review page in any
browser.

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

**Tried on real footage: not yet.** Everything below is synthetic: the drawn demo, and a second fictional
interview voiced with macOS `say` and transcribed as an SRT. Running it on public-domain footage is the next
thing I want to add here.

| Run | Time end to end | What came out |
| --- | --- | --- |
| Offline demo (`--replay`, rules + replayed replies) | 20 to 40 s on an M-series Mac | 2 cuts at 1080x1920, -14.0 LUFS; 1 ready, 1 held by the overstatement rule |
| Same model, a new fictional clinic interview voiced with `say` (SRT), 30 s targets, three runs (this version, small fixes between runs) | 1 min 55 s, 1 min 38 s, 1 min 26 s | Run 1: 2 cuts, 1 held (hook opened on "Most of them" with no one named), 1 with notes. Runs 2 and 3: 1 cut each (the other angle was dropped: a bare-answer hook, then 80% shared tape); one with notes, one held for a title card that added "ahead". The card check flagged the title "The commute is impossible." and a post caption that dropped the speaker's "most" |
| Local model, `--llm ollama --model qwen3.5:9b`, demo inputs, 30 s targets, two runs (previous version) | 10 min 7 s, 4 min 1 s | 2 cuts each run. Run 1: 1 ready, 1 with notes. Run 2: both with notes (both under the allowed length). Nothing held |
| Same model, the `say`-voiced library interview from an SRT (previous version) | 2 min 32 s | 15 of 16 sentence ends snapped onto pauses; 2 cuts, 1 held for a title card that said "most", 1 with notes |
| Same model, demo inputs, three runs (two versions back) | 1 min 43 s, 1 min 8 s, 1 min 15 s | 2 cuts every run; 5 of the 6 held or with notes, mostly for "40%" where the speaker said "about forty percent" |
| Rules only (`--llm none`) | about 15 s | usable starting points, flagged as not air-ready |

The Mac was shared with other jobs for all of these, so the times swing: in the 10-minute run, one planning
call alone took over 8 minutes.

The clinic interview is the newest test, and the one an evaluator used to break the previous version: on it,
qwen wrote a stat card "3 / days saved" for "we could keep it open three days a week", a title "ER waits hit
four hours" for "averages four hours on a weekend night", and "No bus after 6pm" for "no bus that runs past
the clinic after six", and all three went out marked ready. Each is now caught: the stat label has to describe
what the number counts in the speaker's own sentence, and a card can't drop *averages*, *most* or a when and
where from the claim. Those checks drop the card and send it back for repair, and a second, narrow model pass
asks one yes/no question per card and post caption ("does this say more than the speaker did?"). On the
three runs above the 9B model got that question right on every title card and caption I checked, which is
more than its open-ended review manages. It raised one false alarm, on a subject tag ("Eastside Clinic"), so
subject tags are no longer sent to it. Its answers are warnings; the rules decide what is held.

What changed between the earlier sets of qwen runs is the useful part. The 9B model still drops "about" from
almost every estimate, but the planner now puts the qualifier back on the card in code and says so in the
cut's notes, instead of holding the cut, so the earlier runs' most common hold is gone. One run showed my
first version of that repair was wrong for long values ("40 percent" became a garbled label); it now writes
"About 40%" or "~40%". The model also opened a cut on "Unless we hire them by February..." without the line
before it; the new dependent-opener check sent that back, and the repair round fixed it. On the library
interview it wrote "Sunday closes hurt kids most" where the speaker said Sunday is the busiest day for kids
and a third of checkouts happen then; the rules held that cut. Every run led one cut with material the
story didn't have (the driver shortage; the Sunday checkouts). Its cuts often land under the target length
and sometimes play bites out of order, which the notes flag. A 9B model plans worse than Claude would, so treat
its cuts as drafts that the checks keep honest. I have not measured the Claude path because I ran these
without an API key.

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
- pytest (114 tests, including end-to-end renders and a re-render after approval), ruff, GitHub Actions.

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
- With a cue-timed transcript (SRT/VTT), edit points at sentence ends are snapped to pauses in the audio, but
  words inside a sentence are still estimated: a trim mid-sentence can be a little off, and stutters ("we, we
  asked") stay in. A noisy room with no clear pauses leaves some edges as estimates, which the cut's notes
  name. Word-timed JSON or the ASR extra avoids both.
- The model review is advisory on tone and framing. A small local model's hold only counts when it points at
  text the tool wrote (a card, VO, post copy) or at a line the cut leaves out; otherwise it is a warning.

## About me

I came to this from newsroom editing, and I now build AI tooling through Tidemill. This repo is how I think
these tools should work: the model drafts, the checks a standards editor would make run every time, and a
person signs off on anything held. More of my work is on my [GitHub profile](https://github.com/nireson).

## License

MIT, copyright 2026 Nelson Ireson. See [LICENSE](LICENSE).
