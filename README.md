# story-to-social

![CI](https://github.com/nireson/story-to-social/actions/workflows/ci.yml/badge.svg)
![Python 3.11+](https://img.shields.io/badge/python-3.11%2B-blue)
![License: MIT](https://img.shields.io/badge/license-MIT-green)

Give it a source video, its transcript and the story already published from it, and it makes vertical social
cuts that lead with what the story left out, checked the way a standards editor would check them.

Built by Nelson Ireson, a journalist who builds AI tools. Want this for your team? See
[below](#want-this-for-your-team) or [tidemillworks.com](https://tidemillworks.com).

<p align="center">
  <img src="docs/demo.gif" width="300" alt="A 9:16 cut of NASA's IM-1 news conference: Steve Altemus's name tag, a '5,000 mph / to about 6 mph' stat card, word-by-word captions, a 'Video: NASA' tag and an end card with NASA's credit">
</p>
<p align="center"><sub>A cut from NASA's IM-1 landing news conference (public domain; NASA does not endorse this
edit). The card text was written by qwen3.5:9b. The tool held this cut; this is it after one editor's fix,
<a href="docs/real/README.md#what-went-wrong-and-what-was-done">described here</a>.</sub></p>

**NASA's release led with:** "The lander is healthy, collecting solar power, and transmitting data back..."<br>
**The cut leads with:** "And caught a foot in the surface and the lander has tipped like this." (Steve Altemus,
CEO, Intuitive Machines). No form of "tip" is in the release. The tool held that cut, because its first word,
"And", leans on a sentence the cut leaves out.

![Five derived frames from real cuts: a name tag, a stat card, a subject tag over X-59 b-roll, the end card with NASA's credit, and a cut held for editorial review](docs/frames.png)

## Why I built this

When a newsroom publishes a story from an interview or briefing, the social video is usually cut afterward
from the same footage, and it usually leads with the quote the story led with. Readers who saw the story get
nothing new, and the material that didn't fit the article never gets used. This tool reads the published story
first, marks which parts of the tape it already covers, and builds the cuts from the rest. Because it would be
handed to a busy producer, every cut also goes through the checks a standards editor makes: no bite trimmed so
it changes meaning, no number on screen that isn't in a source, and a visible hold on anything that fails.

## What it does

- Labels every sentence on the tape as quoted in the story, covered, partly covered or new.
- Has a model (local through Ollama, or Claude) plan angles and soundbites that lead with new material; the
  plan is validated in code.
- Runs the editorial checks in [docs/editorial.md](docs/editorial.md) and holds any cut that fails, with a red
  band and watermark on the render.
- Renders with ffmpeg: word-boundary edits, word-by-word captions, name tags, stat and title cards, a credited
  end card, -14 LUFS, in 9:16, 4:5, 1:1 or 16:9.
- Hands off a review page that works on a phone, SRT captions, post copy and a JSON edit plan per cut.

![NASA's 16:9 frame beside the same instant in the 9:16 cut](docs/source-vs-cut.png)

## Results on real footage

Three NASA videos, each with NASA's own captions and NASA's own release or feature as the story (not news
coverage, which these runs didn't use). All live runs were on 2026-12-08 with qwen3.5:9b through Ollama on a
shared Mac. Sources and licences: [SOURCES.md](SOURCES.md).

| Source (kind) | Live runs | Outcome of the recorded run, current rules |
| --- | --- | --- |
| X-59 first flight, 79 s (team interviews over b-roll) | 92 s, 513 s | 1 cut, ready with notes |
| Artemis II crew in Iceland, 3 min 14 s (field documentary, hand-typed captions) | 153 s, 138 s | 1 ready with notes, 1 held |
| IM-1 landing news conference, 5 min (live briefing, ALL CAPS captions) | 157 s, 126 s, 115 s | 2 held; 1 ready with notes after an editor's fix |

What the tool got right on real tape: in the Iceland feature, NASA quotes Angela Garcia on "transformational
science"; the tool labels that line quoted and neither cut plays it, while the lines around it that the story
left out are used. What it got wrong: the 9B model cut a hook so "That is walking speed" seemed to describe
5,000 mph (now held by a rule); it put a speaker's unclear caption line into a subject tag (not caught); and
the centre crop cut one of NASA's burned-in name tags in half (not fixed).

Each source's review page, plan, cuts, captions, derived frames and the full list of errors are in
[docs/real/](docs/real/README.md). Dated runs and earlier versions: [docs/results.md](docs/results.md).

![The IM-1 review page: what the story used, what only the tape has, then each cut with its status and findings](docs/review.png)

## Quickstart

Needs Python 3.11+, [uv](https://docs.astral.sh/uv/) and ffmpeg.

```bash
git clone https://github.com/nireson/story-to-social.git && cd story-to-social
uv sync
scripts/fetch_real_inputs.sh im1      # NASA video + captions, checked; or x59 | iceland | all
uv run s2s run --video inputs/real/im1/im1.mp4 --transcript inputs/real/im1/im1.srt --story examples/real/im1/story.md --config examples/real/im1/config.yaml --replay examples/real/im1/replay.json --job jobs/im1
open jobs/im1/review.html           # macOS; elsewhere open it in a browser
uv run pytest
```

`--replay` plays back the model replies recorded on the live run, so this needs no model. To plan live, swap
it for `--llm ollama --model qwen3.5:9b`; a 9B model won't give the same plan twice. One-line commands for
all three sources: [examples/real/README.md](examples/real/README.md). Your own footage:
`--video`, `--transcript` (SRT, VTT, whisper JSON and others), `--story` (a URL or file).
`scripts/make_demo.sh` rebuilds every image in this README.

## How it works

Transcript to timed words and sentence units; units scored against the story; the model plans cuts from the
units, citing them by ID; code validates the plan and runs the editorial checks; ffmpeg renders. Details,
input formats, commands and stack: [docs/how-it-works.md](docs/how-it-works.md).

## Limitations

- The 9B model's plans are drafts. On real footage it opened hooks mid-thought ("To go prove a concept...",
  "And caught a foot..."), cut bites before a line that points back, wrote post copy that goes beyond the
  speaker ("CEO Steve Altemus admits..."), and dropped "about" from estimates. The checks hold or flag most of
  these; the X-59 fragment opener wasn't flagged, and post copy is flagged but not rewritten.
- Live captions mis-hear words. Fixes are per-job config, checked by hand against a second transcript.
- Framing is a centre crop with no face or graphics detection.
- Run-to-run variance of held and ready decisions isn't measured.
- Not run: the Claude path and the faster-whisper transcription path. Every timed run used qwen3.5:9b.
- English-only text rules.

## Want this for your team?

You send a recording, its transcript if you have one, the story or post already written from it, and your
brand basics. You get back vertical cuts that lead with what the story left out, captions and post copy for
each, and the review page showing why each cut was made and which ones need a second look. Adapting it
usually means pulling stories from your CMS, encoding your style guide's rules for on-screen text, your
graphics package, and wiring approval to where your editors already sign off;
[docs/adapt.md](docs/adapt.md) walks through the config on the IM-1 job. I do this kind of work through
Tidemill: [tidemillworks.com](https://tidemillworks.com), or hire me on [Upwork](https://www.upwork.com/freelancers/~013b6b47ed435118a5).

## License

Code: MIT, copyright 2026 Nelson Ireson. See [LICENSE](LICENSE). NASA video, captions and story text are
NASA's; see [SOURCES.md](SOURCES.md).
