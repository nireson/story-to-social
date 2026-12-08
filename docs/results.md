# Run history

Every run I've timed, newest first, with what changed because of it. The README keeps only the summary.
Times are end to end on an M-series Mac that was shared with other jobs, so they swing.

## Current version

| Inputs | Model | Time | Result |
| --- | --- | --- | --- |
| NASA IM-1 news conference, 5 min segment, NASA's live captions (SRT); NASA's release as the story, two runs | qwen3.5:9b | 2 min 19 s, 2 min 19 s | Run 1: 2 cuts with notes, led with touchdown speed and engine burns. Run 2 (after the prompt change below): "The Lander Tipped", held for a card that said fuel "caused" the tilt; 1 with notes |
| Fictional water-utility interview voiced with `say` (SRT), three runs | qwen3.5:9b | 1 min 29 s, 1 min 24 s, 1 min 18 s | Run 1: 2 held (a doubled "under under 6" title, a hook opening on "Unless"). Run 2: 1 cut with notes (the other angle had too little unused tape). Run 3: 1 with notes, 1 held by the model review |
| The same interview looped to 7.5 min with matching SRT (repeated lines) | qwen3.5:9b | 1 min 40 s | 1 cut; each repeated line played once; 91 of 152 units marked as said twice |
| Offline demo (`--replay`) | replayed replies | 20 to 40 s | 2 cuts: 1 ready, 1 held by the review (a promise without its condition) |
| Demo inputs, rules only | none | about 15 s | 2 cuts, both opening on lines the story didn't use |

## Earlier versions

| Inputs | Model | Time | Result |
| --- | --- | --- | --- |
| Fictional clinic interview voiced with `say` (SRT), 30 s targets, three runs | qwen3.5:9b | 1 min 55 s, 1 min 38 s, 1 min 26 s | Run 1: 2 cuts, 1 held (hook opened on "Most of them" with no one named). Runs 2 and 3: 1 cut each; one held for a title card that added "ahead" |
| Demo inputs, 30 s targets, two runs | qwen3.5:9b | 10 min 7 s, 4 min 1 s | 2 cuts each run, nothing held; run 2's cuts both under the allowed length. One planning call took over 8 minutes on the shared machine |
| Library interview voiced with `say` (SRT) | qwen3.5:9b | 2 min 32 s | 15 of 16 sentence ends snapped onto pauses; 2 cuts, 1 held for a title card that said "most" |
| Demo inputs, three runs | qwen3.5:9b | 1 min 43 s, 1 min 8 s, 1 min 15 s | 2 cuts every run; 5 of 6 held or with notes, mostly for "40%" where the speaker said "about forty percent" |

## What each round of runs changed

- **Clinic interview.** qwen wrote a stat card "3 / days saved" for "we could keep it open three days a week",
  a title "ER waits hit four hours" for "averages four hours on a weekend night", and "No bus after 6pm" for
  "no bus that runs past the clinic after six". All three went out marked ready. Now a stat label has to
  describe what the number counts in the speaker's own sentence, and a card can't drop *averages*, *most* or a
  when and where. A second, narrow model pass asks one yes/no question per card ("does this say more than the
  speaker did?"); it got every title and caption I checked right, with one false alarm on a subject tag.
- **Demo inputs.** The 9B model drops "about" from almost every estimate. The planner now puts the
  qualifier back in code ("About 40%") instead of holding the cut. It also opened a cut on "Unless we hire
  them by February..."; the dependent-opener check caught that, and a hook like that now starts one
  sentence earlier.
- **Library interview.** "Sunday closes hurt kids most" where the speaker said Sunday is the busiest day
  for kids: held by the rules.
- **Water interview, looped.** The same sentence played four times in one cut, because repeats were checked
  by unit id only. Lines the speaker says again are now marked and never played twice or offered as fill.
  A title card said "Grant expires today." over "free this year only, because of the grant": a when or
  deadline the speaker didn't give now holds a title card. A hook's in-point landed inside "But in" because
  the caption timing was a guess there; edit points now snap to dips in the audio, and a bite keeps its
  "But" rather than cut into a word.
- **NASA news conference.** Live broadcast captions are ALL CAPS with `>>` for each new speaker and
  mis-hearings ("solar arrays are Boeing powered"). They are now recased, with names and acronyms spelled the
  way the story spells them, and `>>` starts a new speaker. A trim that dropped "5,000 miles per hour" from
  the start of a sentence was put back.

## Reproducing the NASA run

The video and captions are NASA's (public domain) and are not in this repo. To fetch the same 5-minute
segment (about 50 MB; ffmpeg reads only that range) and run it:

```bash
B="https://images-assets.nasa.gov/video/NHQ_2024_0223_NASA%20News%20Conference%20on%20Intuitive%20Machines'%20First%20Lunar%20Landing/NHQ_2024_0223_NASA%20News%20Conference%20on%20Intuitive%20Machines'%20First%20Lunar%20Landing"
ffmpeg -ss 340 -i "$B~medium.mp4" -t 300 -c copy im1.mp4
curl -sL "$B.srt" -o full.srt   # then shift the cues by -340 s and keep 0-300 s (any subtitle tool)
uv run s2s run --video im1.mp4 --transcript im1.srt \
  --story https://www.nasa.gov/news-release/nasa-tech-contributes-to-soft-moon-landing-agency-science-underway/ \
  --job jobs/im1 --llm ollama --model qwen3.5:9b --set plan.targets=[30]
```

The story URL is NASA's release from the day of the news conference. Its page includes contact lines and
image credits, which the story parser keeps as sentences; they don't match any interview line, so they only
make the story look longer.
