# story-to-social

![CI](https://github.com/nireson/story-to-social/actions/workflows/ci.yml/badge.svg)
![Python 3.11+](https://img.shields.io/badge/python-3.11%2B-blue)
![License: MIT](https://img.shields.io/badge/license-MIT-green)

Give it a source video, its transcript and the story already published from it, and it makes vertical social
cuts that lead with what the story left out, checked the way a standards editor would check them.

Built by Nelson Ireson, a journalist who builds AI tools. Want this for your team? See
[below](#want-this-for-your-team) or [tidemillworks.com](https://tidemillworks.com).

<p align="center">
  <img src="docs/demo.gif" width="300" alt="A 9:16 cut of NASA's IM-1 news conference with name tag, subject tag, captions and credit end card">
</p>
<p align="center"><sub>Cut a1 of NASA's IM-1 news conference (public domain; NASA does not endorse this edit). Planned,
titled and tagged by Claude (claude-sonnet-5-5, live run 2026-12-09); the tool rated it ready and nothing was
edited by hand.</sub></p>

**Live demo: [the review page](https://nireson.github.io/story-to-social/demo/)**. It replays the recorded run, no key needed.

**NASA's release led with:** "The lander is healthy, collecting solar power, and transmitting data back..."<br>
**The cut leads with:** "Yesterday, we thought ... we thought we were up right." (Steve Altemus, CEO, Intuitive
Machines), then how it tipped. The release never says the lander tipped.

![Five frames from real cuts: name tag, subject tag, subject tag, credit end card, held cut](docs/frames.jpg)

![The IM-1 review page at desktop and phone width](docs/review-views.webp)

## Why I built this

Social video usually leads with the quote the story led with, so readers get nothing new. This tool reads the
story first, marks what the tape adds, and builds cuts from that. Each cut gets a standards editor's checks: no
bite trimmed into a different meaning, no number on screen that isn't in a source, a visible hold on anything
that fails.

## What it does

- Labels every sentence on the tape as quoted, covered, partly covered or new against the story.
- Has a model (Ollama or Claude) plan angles that lead with new material; code validates the plan and runs the
  checks in [docs/editorial.md](docs/editorial.md), holding any cut that fails.
- Renders with ffmpeg: word-boundary edits, word-by-word captions, name tags, stat and title cards, a credited
  end card, in 9:16, 4:5, 1:1 or 16:9. Hands off a phone-friendly review page, SRT, post copy and a JSON edit plan.

![NASA's 16:9 frame beside the same instant in the 9:16 cut](docs/source-vs-cut.jpg)

## Results on real footage

Three NASA videos, with NASA's captions and NASA's own release or feature as the story. Headline run: Claude
(`claude-sonnet-5-5`, `--llm anthropic`), 2026-12-09, one live run per source. Sources: [SOURCES.md](SOURCES.md).

| Source | Cuts | Tokens in / out | Cost | Model time (job time) |
| --- | --- | --- | --- | --- |
| X-59 first flight, 79 s | 2 ready with notes | 18,033 / 6,953 | $0.106 | 50 s (69 s) |
| Artemis II in Iceland, 3 min 14 s | 2 ready with notes | 19,153 / 11,158 | $0.150 | 81 s (104 s) |
| IM-1 news conference, 5 min | 1 ready, 1 held | 22,588 / 13,737 | $0.183 | 97 s (119 s) |
| **Total** (15 calls) | 6 cuts | 59,774 / 31,848 | **$0.438** | |

Cost: the SDK's `usage` counts at $2 / $10 per million input / output tokens; no call used caching or fell back
to another model. IM-1 a2 stays held (its stat card says "distance traveled" over a number the speaker gave for
something else); I did not fix it by hand.

**Claude vs the free local run** (qwen3.5:9b through Ollama, 2026-12-08, one to three runs per source):

| | Claude Sonnet 5.5 | qwen3.5:9b (local) |
| --- | --- | --- |
| Cost per source | $0.11 to $0.18 | $0 |
| Time | 50 to 97 s of model calls | 115 to 513 s per run, shared machine |
| Cuts | 6 planned and kept; 1 held | X-59 1; Iceland 2 (1 held); IM-1 2 (both held) |
| Plan mistakes | Iceland a2 plays a line the story already quotes (noted, not held) | A card naming an unidentified pilot; a tag from an unclear caption; "5,000 mph" |
| What I'd flag | IM-1 a1's hook is a garbled caption ("we thought from just to clear up confusion"), rated ready | Hooks opening on "And"; a bite cut before a line that points back |

Claude's plans were cleaner and each took one repair round; the 9B model needed more and drifted between runs.
Both needed the code checks. One run per source says nothing about variance. The qwen path stays supported and free; its earlier results are in
[docs/results.md](docs/results.md).

Review pages, plans, cuts, captions, frames and every error: [docs/real/](docs/real/README.md).

## Quickstart

Needs Python 3.11+, [uv](https://docs.astral.sh/uv/) and ffmpeg.

```bash
git clone https://github.com/nireson/story-to-social.git && cd story-to-social
uv sync
scripts/fetch_real_inputs.sh im1      # NASA video + captions, checked; or x59 | iceland | all
uv run s2s run --video inputs/real/im1/im1.mp4 --transcript inputs/real/im1/im1.srt --story examples/real/im1/story.md --config examples/real/im1/config.yaml --replay examples/real/im1/replay.json --job jobs/replay-im1
open jobs/replay-im1/review.html           # macOS; elsewhere, a browser
uv run pytest
```

`--replay` plays back the replies recorded from the Claude run above, so this needs no model or key
(`replay.qwen3.5-9b.json` holds the local run's). To plan live, swap it for `--llm anthropic` (default model
`claude-sonnet-5-5`; credentials come from `ANTHROPIC_API_KEY` or an `ant auth login` session) or for the free
`--llm ollama --model qwen3.5:9b` (a 9B model won't give the same plan twice). All three sources:
[examples/real/README.md](examples/real/README.md). Your own footage: `--video`, `--transcript` (SRT, VTT,
whisper JSON and others), `--story` (a URL or file).
`scripts/make_demo.sh` rebuilds the images and docs/demo/; `scripts/make_terminal_shots.py` the terminal shots.

## How it works

Transcript to sentence units scored against the story; the model plans cuts citing units by ID; code validates
the plan and runs the checks; ffmpeg renders. See [docs/how-it-works.md](docs/how-it-works.md).

<p align="center"><img src="docs/cli-run.png" width="720" alt="Terminal: s2s run on the IM-1 job; one cut ready, one held, with the reason"></p>
<p align="center"><sub>A real run on the IM-1 job, as printed (Claude's replies replayed). A held cut says why.</sub></p>
<p align="center"><img src="docs/cli-crosscheck.png" width="720" alt="Terminal: the cross-check holds a2 over the number 5,000"></p>
<p align="center"><sub>The same job with NASA's captions unfixed, on the qwen replies: the second-transcript check holds a2 over "5,000".</sub></p>

## Limitations

- Model plans are drafts. The 9B model opens hooks mid-thought, drops "about" and over-reaches in post copy;
  Claude was cleaner but still passed a hook built on a garbled caption. The checks hold or flag most of this;
  post copy is flagged, not rewritten.
- Live captions mis-hear words. Fixes are per-job config; a second transcript flags wrong numbers and some wrong
  words, and it can be wrong too. NASA's live caption said "5,000 mph" where three whisper models hear 25,000.
- Framing is a centre crop; burned-in name tags are listed by hand. English-only text rules.
- One live Claude run per source (15 calls); the faster-whisper path wasn't run.

## Want this for your team?

You send a recording, its transcript, the story already written from it, and your brand basics. You get back
vertical cuts that lead with what the story left out, captions and post copy, and a review page showing why each
cut was made and which need a second look. Adapting it means pulling stories from your CMS, encoding your style
rules and graphics, and wiring approval to where your editors sign off ([docs/adapt.md](docs/adapt.md)). I do this kind of work through
Tidemill: [tidemillworks.com](https://tidemillworks.com), or hire me on [Upwork](https://www.upwork.com/freelancers/~013b6b47ed435118a5).

## License

Code: MIT, copyright 2026 Nelson Ireson. See [LICENSE](LICENSE). NASA video, captions and story text are
NASA's; see [SOURCES.md](SOURCES.md).
