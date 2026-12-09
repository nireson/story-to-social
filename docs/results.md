# Run history

Every run I've timed, newest first, with what changed because of it. The README keeps only the summary.
Times are end to end on an M-series Mac that was shared with other jobs (four other repos were running model
calls at the same time on 2026-12-08), so they swing a lot.

## Claude on the real sources (2026-12-09)

`--llm anthropic`, default model `claude-sonnet-5-5`, one live run per source, same inputs and configs as the
qwen3.5:9b runs below. Credentials came from an `ant auth login` session (no API key). Tokens are the SDK's
`response.usage` per call, in `examples/real/*/replay.json` under `_recorded.usage`. Cost at $2 per million input
and $10 per million output tokens; no call reported cache reads or writes, and none fell back to another model.
(A one-line connectivity check before the runs added a few dozen tokens, under $0.0001, not counted below.)

| Source | Calls | Input / output tokens | Cost | Model time | Job time (with render) | What came out |
| --- | --- | --- | --- | --- | --- | --- |
| X-59 first flight | 5 | 18,033 / 6,953 | $0.1056 | 50 s | 69 s | 2 cuts, both ready with notes; a1 "People doubted it could be done", a2 "Game day: no worries, and a teenage dream". Plan took one repair round |
| Artemis II Iceland | 5 | 19,153 / 11,158 | $0.1499 | 81 s | 104 s | 2 cuts, both ready with notes; a1 37.3 s, a2 plays the line the story quotes (noted). Name tag kept whole. One repair round |
| IM-1 news conference | 5 | 22,588 / 13,737 | $0.1825 | 97 s | 119 s | a1 ready; a2 held (stat card "distance traveled" over 600,000 miles), left held. One repair round |
| **Total** | 15 | 59,774 / 31,848 | **$0.4380** | | | 6 cuts, 1 held. Nothing edited by hand |

The recorded replies replay offline in 10 to 25 s per job. Against qwen3.5:9b: Claude's plans validated after one
repair round each and none was dropped; the 9B model's X-59 second angle and Iceland first angle were dropped for
bad citations or unclear caption lines. Claude's weak spots are in
[docs/real/README.md](real/README.md#notes-on-claudes-run-2026-12-09).

## Real sources (NASA, public domain): qwen3.5:9b runs

Inputs: NASA's video and NASA's own caption file, with NASA's published release or feature as the story. Video
and caption URLs, story URLs and licences are in [SOURCES.md](../SOURCES.md). The job output (review page,
plan, cuts, edit plans, captions, frames) is committed in [docs/real/](real/), together with the story-vs-cut
pairs and the errors. The live runs in this table used qwen3.5:9b through Ollama, with 30 s targets (`plan.targets` in each
`examples/real/<source>/config.yaml`).

| Date | Source (kind) | Runs, time each | What came out | What the tool got wrong, and what was done |
| --- | --- | --- | --- | --- |
| 2026-12-08 | X-59 first flight, 79 s (team interviews over b-roll) | 2 live: 92 s, 513 s (machine busy) | Run 1: 2 cuts with notes. Run 2 (recorded): 1 cut with notes, "Proving a Doubted Concept", which opens on a line the story doesn't have | Run 1's subject card said "Pilot Nils Larson" over a speaker no config identifies: a card naming an unidentified story person is now held. In run 2 the model's second angle cited units that don't exist and copied a story sentence as a trim point; it was dropped |
| 2026-12-08 | Artemis II Iceland training, 3 min 14 s (field documentary, hand-typed captions) | 2 live: 153 s, 138 s | Both runs: the first angle kept using an unclear caption line and was dropped. Run 2 (recorded): 1 cut with notes, 1 held (a bite drops "the bottom of that ten meters"). Garcia's quoted line was labelled QUOT and never played | a1's subject tag "Artemis II South Pole Prep" comes from the unclear line and wasn't flagged (open). The crop cut NASA's burned-in name tag in half (fixed 2026-12-09, below). a1's opener is only partly new |
| 2026-12-08 | IM-1 news conference, 340-640 s (live briefing, ALL CAPS captions) | 3 live: 157 s, 126 s, 115 s | Run 3 (recorded): a1 "The Tipped Lander Explained" held (hook opens on "And"). a2 "The Speed Drop" was marked ready with notes at the time | a2 cut the hook at "and we came down," so "That is walking speed" seemed to describe 5,000 mph. This is now held by a rule, and I fixed it by hand in `docs/real/im1/edited/`. Before the caption fixes, the model made a "1,000 miles" stat card from the mis-captioned "THAT IS THOUSAND MILES" (the audio says about 600,000) |
| 2026-12-09 | IM-1 again, offline from the recorded replies, with the caption cross-check and the Iceland crop fix | 22 s, 3 s (no render) | Same plan. a1 held (hook opens on "And"). a2 held (hook stops at "and we came down,"). The editor's-fix cut a2 is ready with notes, with its stat card put back by hand | Found by comparing the captions with a second transcript: NASA's live caption said "5,000 miles per hour"; three whisper models (turbo, medium, small) all heard 25,000, which is also about Earth escape speed. The earlier hand check of caption fixes only looked at the phrases I changed, so the committed GIF had shown "5,000 mph" on a stat card. The tool now holds a bite that plays a number the second transcript lacks (run `config.before-crosscheck.yaml` to see it), and the three fixes went into the config: 25,000, "in the tank", "stale telemetry". The model's stat card and post copy still said 5,000: the tool dropped the card, and I wrote the corrected card and post-copy number into `docs/real/im1/edited/` by hand. Iceland: the four burned-in name tags are listed in `render.burned_in` and those stretches render whole over a blurred fill instead of centre-cropped (the tool doesn't detect them) |
| 2026-12-08 | All three, offline from the recorded replies (`--replay`) | 10 s, 19 s, 23 s | Same plans as the live runs. With the current rules: X-59 1 ready with notes; Iceland 1 ready with notes, 1 held; IM-1 2 held | Replays pin one run each. A live run of the 9B model doesn't give the same plan twice: an independent rerun of IM-1 on the earlier code (the 2 min 19 s rows below) held nothing, where the documented run had held one cut |

To reproduce, run `scripts/fetch_real_inputs.sh` and then the single-line command per source in
[examples/real/README.md](../examples/real/README.md). `scripts/make_demo.sh` does both, applies the one hand
edit, and redraws the README media and docs/real/.

## Synthetic inputs (fictional interviews, current version)

| Inputs | Model | Time | Result |
| --- | --- | --- | --- |
| Fictional water-utility interview voiced with `say` (SRT), three runs | qwen3.5:9b | 1 min 29 s, 1 min 24 s, 1 min 18 s | Run 1: 2 held (a doubled "under under 6" title, a hook opening on "Unless"). Run 2: 1 cut with notes (the other angle had too little unused tape). Run 3: 1 with notes, 1 held by the model review |
| The same interview looped to 7.5 min with matching SRT (repeated lines) | qwen3.5:9b | 1 min 40 s | 1 cut; each repeated line played once; 91 of 152 units marked as said twice |
| Offline demo (`--replay`) | replayed replies | 20 to 40 s | 2 cuts: 1 ready, 1 held by the review (a promise without its condition) |
| Demo inputs, rules only | none | about 15 s | 2 cuts, both opening on lines the story didn't use |

## Earlier versions

| Inputs | Model | Time | Result |
| --- | --- | --- | --- |
| NASA IM-1 news conference, 5 min segment, NASA's live captions; NASA's release as the story, two runs (before the caption fixes and the fetch script) | qwen3.5:9b | 2 min 19 s, 2 min 19 s | Run 1: 2 cuts with notes, led with touchdown speed and engine burns. Run 2: "The Lander Tipped", held for a card that said fuel "caused" the tilt; 1 with notes. Captions still carried mis-hearings ("tank wanties") |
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
  way the story spells them, and `>>` starts a new speaker. A trim that dropped "5,000 miles per hour" (as captioned; the speaker said 25,000) from
  the start of a sentence was put back.
- **NASA sources, 2026-12-09.** A second-transcript cross-check on caption words (`captions.second_transcript`):
  a number the second transcript lacks holds the cut, content words it lacks are a warning. Declared
  burned-in name tags (`render.burned_in`) are no longer centre-cropped. `s2s publish` builds the static demo
  in docs/demo/.
- **NASA sources, 2026-12-08.** Caption fixes now work on whole phrases and are checked against a second,
  independent transcript (whisper-large-v3-turbo on the same audio). A scale word with no number ("is thousand
  miles") is flagged as unclear and kept off cards. A bite cut short before a bite that points back ("That is
  walking speed") is held. A restored "about" goes on the number that was the estimate.
