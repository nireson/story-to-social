# What the tool made from three real NASA sources

Each folder holds the output of one job, so the "lead with what the story left out" claim can be checked against
the story without running anything. Sources, licences and retrieval dates are in [SOURCES.md](../../SOURCES.md).
The videos and captions are NASA's (public domain); NASA did not make, review or endorse these edits.

In all three, the "story" is NASA's own release or feature, not news coverage. That is the published text that
exists for each video. Newsroom coverage works the same way, but these runs didn't use any.

**Who wrote what.** Soundbites and captions are the speakers' own words, from NASA's caption files (with the
caption fixes in `examples/real/*/config.yaml`; the IM-1 fixes were checked against a second machine
transcript, `examples/real/im1/second.srt`). Titles, subject tags, stat cards, post copy and the model-review
findings were written by Claude (`claude-sonnet-5-5`, `--llm anthropic`, live runs on 2026-12-09, 15 calls,
59,774 input and 31,848 output tokens, $0.438). These files come from replaying those recorded replies
(`examples/real/*/replay.json`, token counts per call in its `_recorded.usage`) with the current code. Nothing is
edited by hand. The earlier qwen3.5:9b replies (2026-12-08) are kept as `replay.qwen3.5-9b.json`. Frames are
derived from the rendered cuts.

## Files in each folder

| File | What it is |
| --- | --- |
| `review.jpg` | The whole review page the editor sees (posters in place of the video players) |
| `frames.jpg` | Four derived frames from the cuts, labelled |
| `novelty.md` | Every transcript sentence, labelled NEW, PART (partly in the story), COV (covered), QUOT (quoted) or `-` (too short to judge) |
| `plan.json`, `cuts/*.json` | The model's angles and cuts, with the editorial findings and held or ready status |
| `editplans/*.json` | Edit decisions: source in and out times, and each graphic's timing |
| `render/*.srt` | The burned-in captions of each cut |
| `social_copy.md` | Model-written post copy, with the credit line to post with it |

Everything here is the tool's output from the recorded Claude replies; no cut was changed by hand. (The earlier
qwen run had one hand-edited cut, `im1/edited/`; it belonged to that run's plan and was removed.)

## Story vs. cut

| Source | The story leads with | The cut opens on | Not in the story? |
| --- | --- | --- | --- |
| IM-1 news conference | "The lander is healthy, collecting solar power, and transmitting data back..." | a1: "Yesterday, we thought from just to clear up confusion, we thought we were up right." (Steve Altemus, CEO, Intuitive Machines) | Labelled NEW (u042). The story never says the lander tipped; the next bite does ("...caught a foot in the surface and the lander has tipped like this.") |
| IM-1, same job | (same) | a2: "We traveled two and a half times the distance to the lunar surface." | NEW. The story gives a seven-day trip, not the 600,000 miles. Held (below) |
| X-59 first flight | "...took to the skies for the first time Oct. 28, marking a historic moment..." | a1: "To go prove a concept that at one point people doubted could be done." | Labelled NEW. "doubted" is not in the story |
| Artemis II in Iceland | Scene-setting, then quotes from Cindy Evans, Trevor Graff, Angela Garcia and Kelsey Young | a2: "The moon is an amazing place. and there are three big pillars of why we are going back to..." | Its opener is NEW. a1 opens on "We'll make observations from orbit..." with NASA's burned-in name tag (Kelsey Young) kept whole |

**A line the story already used.** The Iceland feature quotes Angela Garcia: "There's really transformational
science that we can learn by getting boots back on the Moon...". The novelty pass labels it QUOT (u023 in
`iceland/novelty.md`). The qwen run's cuts skipped it; Claude's a2 plays it as its last bite and the tool notes
it ("the published story already quotes this line"), but does not hold the cut.

## Held cuts, with the speaker's words

| Cut | Why it is held (rule check) | What the speaker said |
| --- | --- | --- |
| IM-1 a2 "600,000 miles to land" | The stat card "~600,000 mi / distance traveled" says "distance" and "traveled", which the speaker did not say about that number | "That's about 600,000 miles due to the trajectory and the number of orbits that we have gone through" |

Left held. It may be stricter than it needs to be: the speaker's previous bite does say the lander traveled two
and a half times the distance to the surface. An editor would reword the card and approve.

## Notes on Claude's run (2026-12-09)

- **Each plan took one repair round.** The code sent back reasons ("no gap in the audio before 'caught', so the bite
  starts at 'And' instead", "start_at would drop 'about'", "lower third names 'S0'") and Claude's second plan
  validated. No call fell back to another model.
- **IM-1 a1's hook is a garbled caption line:** "Yesterday, we thought from just to clear up confusion, we thought we
  were up right." It is NASA's caption as written, rated ready with no flag. Not fixed.
- **X-59 a1's post copy says "quiet supersonic flight"**, which no bite in the cut says (the speaker says "a
  concept"). The model review did not flag it. Post copy is noted, not rewritten.
- **Iceland a1 runs 37.3 s** against a 30 s target (the allowed range is 22 to 38 s).
- **Subject tags were plain** ("X-59 first flight", "Artemis II Iceland training"); none named a person nobody
  had identified, and none drew on the unclear caption line the qwen run used.

## What went wrong on the qwen3.5:9b runs (2026-12-08 and 09), and what was done

These are from the earlier local-model runs; the fixes are in the code and the configs, which the Claude runs use too.
In the Claude run, none of the IM-1 caption problems reached a card.

- **IM-1 captions had the wrong speed (found 2026-12-09, after the first version of this repo).** NASA's live
  caption says "WE WERE TRAVELING 5,000MILES PER HOUR". Three whisper models (large-v3-turbo, medium, small) all
  hear "25,000 miles an hour", and 25,000 mph is about Earth escape speed, which fits "traveling ... and we came
  down". The first version of this repo had shown "5,000 mph" on its hero stat card, because my caption checks
  only looked at the phrases I was fixing. Now `captions.second_transcript` compares every spoken bite with a
  second transcript, and a number it lacks holds the cut: `uv run s2s run ... --config
  examples/real/im1/config.before-crosscheck.yaml --no-render` shows the hold (screenshot: `docs/cli-crosscheck.png`).
  I have not listened to the tape myself; the fix in `examples/real/im1/config.yaml` rests on the three models agreeing and on
  the physics, and says so. Two more NASA mis-hearings in the held a1 cut were fixed the same way: "residuals in
  though tanks" is "in the tank" and "that was still a telemetry" is "stale telemetry". The tool warned on
  "though" and did not catch "a telemetry"; it also warns on "that" in "so that solar arrays", where the two
  transcripts disagree and NASA's "arrays" is probably the right one (not changed).
- **What I wrote by hand after that.** The model had written a stat card and post copy with "5,000 mph". With the
  corrected captions the tool dropped the card (its number was no longer in the cited line) and flagged the post
  copy. In `im1/edited/` (since removed with that run's plan) I put the card back as "25,000 mph / to about 6 mph" and changed the post copy's
  "5,000" to "25,000". Those two edits are mine, not the model's. The unedited job in `im1/` has no stat card
  on a2 and still carries the model's "5,000 mph" post copy (`im1/social_copy.md`), flagged by the tool.
- **IM-1 a2 said the speed was walking speed.** The model cut the hook after "and we came down," and followed it
  with "That is walking speed". At first the rules only noted that the bite ended mid-sentence, and the cut was
  marked ready. Now a bite that stops mid-sentence, followed by a bite that opens by pointing back ("That",
  "This", "It"), is held (test: `test_bite_cut_short_before_a_pointing_back_next_bite_is_held`). Then I made an
  editor's fix by hand in `im1/edited/`: I extended the hook to the end of the speaker's sentence and rechecked.
  The README GIF is that fixed cut. `scripts/make_demo.sh` applies the same fix, so it can be reproduced.
- **IM-1 stat card put "about" on the wrong number.** The speaker said "5,000 miles per hour" (as captioned at
  the time) and "about 6 miles per hour". The code that restores a dropped qualifier turned the card into
  "~5,000 mph / to 6 mph". It now puts the qualifier on the number that was the estimate: "to about 6 mph".
- **IM-1 post copy goes beyond the speaker.** "NASA says lander is healthy. CEO Steve Altemus admits it actually
  tipped over..." The model review flags it ("states 'NASA says'... not mentioned by the speaker"). It stays in
  `social_copy.md` as written, under a "written by a language model" header, for an editor to fix.
- **Iceland a1's subject tag "Artemis II South Pole Prep"** draws on a line marked unclear in NASA's hand-typed
  captions ("analog on Artemis will visit the lunar south pole"). The story never mentions the south pole. The
  card check did not catch this; it is a known gap.
- **Iceland crop (fixed 2026-12-09).** The first version's centre crop cut NASA's burned-in "Kelsey Young, Lunar
  Science Lead for Artemis II" name tag in half. Each of NASA's four name tags is wider than a 9:16 slice, so no
  crop position keeps one whole. `render.burned_in` now lists the spans where they show (found by eye, frame by
  frame; the tool doesn't detect them), and those stretches render the whole picture over a blurred fill with no
  punch-in (see `iceland/frames.jpg`, second frame; test `tests/test_burned_in_and_crosscheck.py`). The cost: a
  whole item is rendered that way if any of it overlaps a span, so Kelsey Young's 6.5 s bite is letterboxed
  although her tag is up for the first 0.75 s of it.
- **X-59 hook is a fragment.** "To go prove a concept..." starts mid-thought. The
  dependent-opener check looks for "And/But/So"-style openers, not an infinitive, so it didn't flag it. The
  identity check now holds the subject card "Pilot Nils Larson" that an earlier live run wrote; no config names
  this speaker.
