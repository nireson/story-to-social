# Adapting it to your newsroom

Most of a newsroom's house rules go in one YAML file, passed with `--config`. This page covers the keys that
matter for a first setup, worked through on a real job: NASA's IM-1 landing news conference
(`examples/real/im1/config.yaml`). The full list of keys and their defaults is in
`src/story_to_social/config.py`.

## 1. Brand, credit and end card

```yaml
brand:
  name: "Your Outlet"            # small mark, top right of every frame
  accent: "#E4572E"              # caption highlight, card rule, end-card button
  site: "yoursite.com"           # end card: where the full story is
  badge: "Video: NASA"           # fixed source tag, top left of every frame
  credit: "Video and captions: NASA (news conference, Feb. 23, 2024). Cut by story-to-social; NASA does not endorse this edit."
  # headline: "Your own end-card line"   # instead of the story page's title
  hashtags: ["#YourTag"]         # the only hashtags allowed unless extra_hashtags: true
```

`credit` is drawn at the foot of the end card and repeated on the review page and in `social_copy.md`. For
agency or pool video, this is where the usage terms go. On IM-1, `name` is left empty because no outlet made
the cut, and `site` is `nasa.gov`, since the story is NASA's release.

## 2. Name tags

Speaker labels in the transcript map to lower-third names. Only name people you can identify from the tape
or the story; the editorial check holds any card that names a story person no config entry identifies.

```yaml
brand:
  speakers:
    S0: {name: "Steve Altemus", title: "CEO, Intuitive Machines"}
  reporter: {name: "Reporter Name", title: "Science reporter"}   # for reported-format cuts
```

On IM-1, `S0` is the voice before the first `>>` in the clip: the moderator thanks "Steve" when he finishes,
and the release names him. The next speaker (the moderator, then NASA's Joel Kearns, with no `>>` between
them) stays unnamed, because the captions can't tell them apart. In the Iceland video NASA's own name tags are
burned into the picture, so that config names nobody and adds no tags of its own.

## 3. Caption spellings and mis-hearings

```yaml
captions:
  fixes:                                   # caption text -> what was said; whole phrases, longest first
    "boeing powered": "being powered"
    "tapping residual tank wanties": "tank, residual tank quantities"
    "orientation of the robbing": "orientation of the vehicle"
    "that is thousand miles": "That's about 600,000 miles"
    langley: Langley
  unclear:                                 # phrases nobody can settle from the tape
    - "a was useful and as it was part"
```

Fixes apply before anything else reads the transcript, so the corrected words reach novelty scoring, the
planner, the cards and the burned-in captions, with timings spread across the replaced words. On IM-1 each
fix was checked against a second machine transcript of the same audio; the one phrase the two transcripts
disagreed on went under `unclear`. A line holding an unclear phrase is tagged "do not use" in the model's
prompt, rejected if the model picks it anyway, never used as fill, and any cut that still plays one is held. A newsroom would keep a standing list (names on its beat, places,
agency acronyms) and add per-job fixes on top.

That check was by hand and only looked at the phrases I changed. It missed that NASA's caption had "5,000 miles per
hour" where the speaker said 25,000. So the tool now does the second-transcript comparison itself:

```yaml
captions:
  second_transcript: second.srt   # any format the tool reads, e.g. a local whisper run; path is relative to this file
```

Each spoken bite is compared with it. A number the second transcript doesn't have holds the cut; content words
it doesn't have are a warning. It is a witness, not the truth: when the two disagree, someone listens, then
adds a `captions.fixes` entry. The comparison is by words and by time within a few seconds, so it catches a
wrong number or word, not a missing one ("a telemetry" for "stale telemetry" slipped past it).

Before the fixes, the 9B model built a "1,000 miles" stat card from "THAT IS THOUSAND MILES". The tool now
also flags a scale word with no number before it as unclear by itself.

## 4. Layout

```yaml
graphics:
  card_band: lower      # upper (default) | lower, for tight head-and-shoulders shots
render:
  layout: crop          # crop (centre crop) | fit (whole frame over a blurred fill)
  burned_in: [[25.5, 29.0]]   # source seconds where the footage has its own name tag; those stretches use fit
plan:
  targets: [30]         # seconds per cut
  angles: 2
  aspects: ["9x16"]     # also 4x5, 1x1, 16x9
```

IM-1 uses `card_band: lower` because the upper band covered the CEO's face. The Iceland video has NASA's own
name tags burned in, each wider than a 9:16 slice, so a centre crop cut one in half. The tool doesn't detect
burned-in graphics: you list the spans in `render.burned_in` and those stretches render whole, over a blurred
fill, with no punch-in (the Iceland config lists four).

## 5. Editorial rules

The checks in [editorial.md](editorial.md) run on every cut. Switches in config:

```yaml
editorial:
  llm_review: true                   # the standards-editor model pass
  block_on_untraced_numbers: true    # a number on screen must be in the transcript or story
  block_on_dropped_negation: true    # a trim can't drop "not", "unless", "never"
```

House style beyond these (attribution wording, words the desk never puts on a card, how titles are cased)
is a change to `editorial.py` and `prompts/review.md`. That is the main code work in an adaptation, along
with pulling the story straight from the CMS instead of a URL, a logo in place of the text mark, and wiring
approval to wherever editors already sign off.

## Trying it on the IM-1 job

```bash
scripts/fetch_real_inputs.sh im1
uv run s2s run --video inputs/real/im1/im1.mp4 --transcript inputs/real/im1/im1.srt --story examples/real/im1/story.md --config examples/real/im1/config.yaml --replay examples/real/im1/replay.json --job jobs/im1
```

Then change the look in `examples/real/im1/config.yaml` (an `accent` colour, a `headline`, a different
`credit`) and run the same line into a new job folder. With `--replay` the model's replies are fixed, so the
differences come from your config. Changes to fixes or speakers alter what the model is shown, so test those
live: swap `--replay ...` for `--llm anthropic` (SDK credentials: `ANTHROPIC_API_KEY` or `ant auth login`) or `--llm ollama --model qwen3.5:9b`.
