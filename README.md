# story-to-social

![CI](https://github.com/nireson/story-to-social/actions/workflows/ci.yml/badge.svg)
![Python 3.11+](https://img.shields.io/badge/python-3.11%2B-blue)
![License: MIT](https://img.shields.io/badge/license-MIT-green)

Give it a source video, its transcript and the story already published from it, and it makes vertical social
cuts that lead with what the story left out, checked the way a standards editor would check them.

Built by Nelson Ireson, a journalist who builds AI tools. Want this for your team? See
[below](#want-this-for-your-team) or [tidemillworks.com](https://tidemillworks.com).

<p align="center">
  <img src="docs/demo.gif" width="300" alt="A 9:16 cut of NASA's IM-1 news conference with name tag, stat card, captions and credit end card">
</p>
<p align="center"><sub>A cut from NASA's IM-1 news conference (public domain; NASA does not endorse this edit). The tool held
it; this is it after my fixes (a longer hook; the model's stat card put back with a corrected number),
<a href="docs/real/README.md#what-went-wrong-and-what-was-done">described here</a>.</sub></p>

Live demo: [docs/demo/](docs/demo/index.html) (will be published on GitHub Pages). It plays the real cuts.

**NASA's release led with:** "The lander is healthy, collecting solar power, and transmitting data back..."<br>
**The cut leads with:** "And caught a foot in the surface and the lander has tipped like this." (Steve Altemus,
CEO, Intuitive Machines). No form of "tip" is in the release. The tool held that cut, because its first word,
"And", leans on a sentence the cut leaves out.

![Five frames from real cuts: name tag, stat card, subject tag, credit end card, held cut](docs/frames.png)

![The IM-1 review page at desktop and phone width](docs/review-views.webp)

## Why I built this

A newsroom's social video is usually cut after the story and leads with the quote the story led with, so readers
who saw the story get nothing new. This tool reads the story first, marks what the tape adds, and builds the cuts
from that. Each cut goes through a standards editor's checks: no bite trimmed into a different meaning, no number
on screen that isn't in a source, a visible hold on anything that fails.

## What it does

- Labels every sentence on the tape as quoted, covered, partly covered or new against the story.
- Has a model (Ollama or Claude) plan angles that lead with new material; code validates the plan and runs the
  checks in [docs/editorial.md](docs/editorial.md), holding any cut that fails.
- Renders with ffmpeg: word-boundary edits, word-by-word captions, name tags, stat and title cards, a credited
  end card, -14 LUFS, in 9:16, 4:5, 1:1 or 16:9.
- Hands off a review page that works on a phone, SRT captions, post copy and a JSON edit plan per cut.

![NASA's 16:9 frame beside the same instant in the 9:16 cut](docs/source-vs-cut.png)

## Results on real footage

Three NASA videos, each with NASA's own captions and NASA's own release or feature as the story (not news
coverage). Live runs: 2026-12-08, qwen3.5:9b through Ollama. Sources and licences: [SOURCES.md](SOURCES.md).

| Source (kind) | Live runs | Outcome of the recorded run, current rules |
| --- | --- | --- |
| X-59 first flight, 79 s (team interviews over b-roll) | 92 s, 513 s | 1 cut, ready with notes |
| Artemis II crew in Iceland, 3 min 14 s (field documentary, hand-typed captions) | 153 s, 138 s | 1 ready with notes, 1 held |
| IM-1 landing news conference, 5 min (live briefing, ALL CAPS captions) | 157 s, 126 s, 115 s | 2 held; 1 ready with notes after an editor's fix |

Right on real tape: NASA's Iceland feature quotes Angela Garcia on "transformational science"; the tool labels
that line quoted and neither cut plays it. What went wrong, and what I did:

- NASA's live caption said "5,000 miles per hour"; three whisper models hear 25,000. My first version put the
  wrong number on its hero card. The tool now compares captions with a second transcript and holds a bite whose
  number the second lacks. The card and post copy I corrected by hand are
  [disclosed](docs/real/README.md#what-went-wrong-and-what-was-done).
- The centre crop cut NASA's burned-in name tag in half. Declared name-tag spans now render whole over a blurred
  fill (you list them; the tool can't find them).
- The 9B model cut a hook so "That is walking speed" seemed to describe the speed (now held by a rule), and put a
  speaker's unclear caption line into a subject tag (not caught).

Review pages, plans, cuts, captions, frames and every error: [docs/real/](docs/real/README.md). Dated runs:
[docs/results.md](docs/results.md).

## Quickstart

Needs Python 3.11+, [uv](https://docs.astral.sh/uv/) and ffmpeg.

```bash
git clone https://github.com/nireson/story-to-social.git && cd story-to-social
uv sync
scripts/fetch_real_inputs.sh im1      # NASA video + captions, checked; or x59 | iceland | all
uv run s2s run --video inputs/real/im1/im1.mp4 --transcript inputs/real/im1/im1.srt --story examples/real/im1/story.md --config examples/real/im1/config.yaml --replay examples/real/im1/replay.json --job jobs/im1
open jobs/im1/review.html           # macOS; elsewhere, a browser
uv run pytest
```

`--replay` plays back the model replies recorded on the live run, so this needs no model. To plan live, swap
it for `--llm ollama --model qwen3.5:9b` (a 9B model won't give the same plan twice). All three sources:
[examples/real/README.md](examples/real/README.md). Your own footage: `--video`, `--transcript` (SRT, VTT,
whisper JSON and others), `--story` (a URL or file).
`scripts/make_demo.sh` rebuilds the images and docs/demo/; `scripts/make_terminal_shots.py` the terminal shots.

## How it works

Transcript to sentence units, scored against the story; the model plans cuts from the units, citing them by ID;
code validates the plan and runs the editorial checks; ffmpeg renders. Details:
[docs/how-it-works.md](docs/how-it-works.md).

<p align="center"><img src="docs/cli-run.png" width="720" alt="Terminal: s2s run on the IM-1 job; both cuts held, with reasons"></p>
<p align="center"><sub>A real run on the IM-1 job, as printed (model replies replayed). Each held cut says why.</sub></p>
<p align="center"><img src="docs/cli-crosscheck.png" width="720" alt="Terminal: the cross-check holds a2 over the number 5,000"></p>
<p align="center"><sub>The same job with NASA's captions unfixed: the second-transcript check holds a2 over "5,000".</sub></p>

## Limitations

- The 9B model's plans are drafts: hooks that open mid-thought, bites cut before a line that points back, post
  copy that goes beyond the speaker, "about" dropped from estimates. The checks hold or flag most of these; the
  X-59 fragment opener wasn't flagged, and post copy is flagged but not rewritten.
- Live captions mis-hear words. Fixes are per-job config; a second transcript flags wrong numbers and some wrong
  words, not missing ones, and it can be wrong too.
- Framing is a centre crop with no face or graphics detection; burned-in name tags are listed by hand.
- Run-to-run variance of held and ready decisions isn't measured. English-only text rules.
- Not run: the Claude path and the faster-whisper path. Every timed run used qwen3.5:9b.

## Want this for your team?

You send a recording, its transcript if you have one, the story already written from it, and your brand basics.
You get back vertical cuts that lead with what the story left out, captions and post copy for each, and a review
page showing why each cut was made and which need a second look. Adapting it usually means pulling stories from
your CMS, encoding your style guide's rules for on-screen text, your graphics, and wiring approval to where your
editors already sign off; [docs/adapt.md](docs/adapt.md) walks through the config on the IM-1 job. I do this kind of work through
Tidemill: [tidemillworks.com](https://tidemillworks.com), or hire me on [Upwork](https://www.upwork.com/freelancers/~013b6b47ed435118a5).

## License

Code: MIT, copyright 2026 Nelson Ireson. See [LICENSE](LICENSE). NASA video, captions and story text are
NASA's; see [SOURCES.md](SOURCES.md).
