# Editorial checks and approvals

Every planned cut goes through two passes before it renders:

1. **Rules** (`editorial.py`) catch the mechanical failures every time.
2. **A standards-editor model pass** (optional; `prompts/review.md`) reads each cut as viewers will hear and
   read it, with the original context around every soundbite and the text of every cited source.

Any `block` holds the cut: it still renders, but with a red "Held · editorial review" band across the top
and bottom of the frame and a diagonal watermark across the picture, so a held render can't pass for a final even as a
cropped screenshot. `social_copy.md` and the review page mark it "do not post until approved".

## What blocks a cut

- A soundbite that ends right before a negation or qualifier from the same speaker without a full stop
  (`...the start date is safe` | `unless we miss the hiring target`), or is cut off on one (`...and not`).
  A sentence that ends on the word (`...on time and not.`) is complete and passes.
- A soundbite that starts right after a negation or condition (`[not] safe for the March start`), or mid-sentence
  after words that limit the claim (`[in about one in twenty of the homes we tested,] lead was above the action
  level`). The planner puts a trim like that back to the start of the sentence before it gets this far.
- A soundbite that cuts a number in half.
- Numbers on screen or in VO that don't appear in the sources the planner cited. Rounding within 1.5% is a
  warning, not a block.
- A title card whose wording drifts from its source: a fact-changing word the source doesn't use
  (*early, every, all, never, banned, cancelled, first, only...*). On other graphics this is a warning.
- An estimate shown as a fact: the speaker says "about forty percent", the card says "40%". The card has to
  keep the qualifier (*about, around, nearly, more than, up to...*) or attribute the figure. When a planned
  stat or title card simply drops the qualifier, the planner puts it back in code ("About 40%") and notes it,
  because small models do this on nearly every run. A title that overstates the estimate instead ("Most
  riders have no car") is a block, and the finding quotes what the speaker said. The planner catches that
  title too: it sends it back for repair, and if the model doesn't fix it, it puts the speaker's own amount on
  the card ("About 40% of riders have no car") or builds a title from the hook's own words.
- A time or deadline on a card that the speaker didn't give: "Grant expires today." over "free this year only,
  because of the grant" (*today, now, soon, expires, deadline, this week, by March...*). It holds a title card
  and is a warning on other cards.
- A stat card whose label says something the speaker didn't say about that number. The speaker said "we
  could keep it open three days a week"; the card "3 / days saved" traces its 3, but "saved" comes from a
  different sentence about a different figure. A label word that asserts something (*saved, cut, lost,
  more...*) and isn't in the number's own sentence holds the cut; a noun in other words ("riders" for "the
  people on that route") passes, and a word from elsewhere in the sentence is a warning.
- A card that drops the scope of the claim it cites. "ER waits hit four hours" from "the downtown emergency
  room already averages four hours on a weekend night" loses both *averages* and *on a weekend night*.
  Dropping a statistical qualifier (*averages, median, typically, usually, most, some, many...*) holds any
  card; dropping a when or where (*on a weekend night, a week, last year, past the clinic*) holds a title card
  and is a warning on the others.
- A hook that can't stand alone: it opens on *Yes/No/Unless/Because/Which/And...* and the line it answers or
  continues isn't right before it ("Yes, but only if the commissioners restore..." after a dropped "Is there
  any way the hours come back?"), or a pronoun in its first four words (*they, them, those, these, he, she*)
  refers to someone the cut never names ("Most of them come in on foot"). The finding quotes the line that
  names them. In the body of a cut the opener check is a warning.
- Anything the standards-editor model marks `block` (meaning, fact, attribution, fairness, legal), provided
  the finding quotes the words at issue and those words are in the cut. A block with no matching quote, or
  one that reads like the model thinking aloud ("Wait, let me re-read..."), is shown as a warning instead.
  Small local models produce both; this keeps a rambling reviewer from holding a clean cut. A quoted block also
  has to point at something the tool wrote (a card, VO, post copy) or name a line the cut leaves out; a
  speaker's own complete words quoted back are a warning, and so is a "block" whose text names no error (it
  describes the line instead of saying what is wrong with it).
- A caption number that a second transcript of the same audio doesn't have (`captions.second_transcript`).
  NASA's live captions said "5,000 miles per hour" where the speaker said 25,000; the cross-check holds a bite
  that plays it. Content words the second transcript doesn't have are a warning. It is a witness, not the truth.
- A reporter's question that plays after its own answer.

## Warnings (shown, not blocking)

Mid-sentence starts or ends, bites played out of the order they were said, the speaker's next sentence
starting with *but/however/unless*, the hook already being in the published story, reporter-voiced
soundbites, and the model review not running. Also:

- a bite that opens on *But/So/And/That/It* when the line it leans on isn't in the cut;
- an edit point that comes from caption (SRT/VTT) timing where no pause was found in the audio, so the cut may
  clip a word;
- a short answer right before a bite ("In kindergarten, yes.") that may set its scope and was left out;
- a line the story already quotes, used in the body of a cut;
- a cut whose length falls outside the allowed range for its target (after the last repair round the
  planner first tries to fix this itself, by adding unused NEW lines in source order that keep the cut in
  range);
- a cut that shares more than 30% of its soundbite time with another angle's cut;
- the card check: a second, narrow model pass that asks one question per card and per post caption, "does
  this say more than the speaker's sentence?". A yes is a warning that names the card (rules decide holds),
  and it is dropped when a rule already flagged the same card;
- a named speaker whose name tag found no slot on screen (added after render);
- post copy and title options with numbers that aren't in the cut or the story, or with *doubles/triples/
  halves*, which usually means arithmetic the source didn't do.

Hashtags in post copy are deduplicated and kept to `brand.hashtags` unless `brand.extra_hashtags` is set, so
a model can't add an editorial tag like *#TransitCrisis*. The same rule applies to tags written into the
caption text itself, and a tag the hashtag list already carries isn't posted twice.

Model-review findings about a VO the cut doesn't have, or about style (grammar, wording, phrasing), are
dropped: the prompt asks for neither. Findings the vetting step marked unclear are collapsed under the rule
findings on the review page, and holds always list first.

## Handling a hold

1. Open `review.html`. Each issue names the beat and a suggested fix.
2. Prefer fixing over approving: edit `cuts/<id>.json` (`w0`/`w1` are word indices into
   `analysis/words.json`), then `s2s recheck <job>` and `s2s render <job> --cuts <id>`.
3. If the flag is a false positive: `s2s approve <job> <cut> --by NAME --note "checked context"`, then
   re-render. The approval stores a fingerprint of every word on air and on screen; any later edit to the
   cut clears it.

## Planning rules the model is held to

The planner prompt (`prompts/plan.md`) asks for these, and plan validation enforces the checkable ones with
repair rounds (the errors go back to the model, which returns a corrected plan):

- soundbites reference transcript units by id, with optional exact `start_at`/`end_at` words;
- units in one bite are consecutive and from one speaker;
- every on-screen fact and VO line cites a story sentence or transcript unit, and its numbers appear there;
- the cut lands within the duration tolerance of its target, and the target is one the job asked for (a
  model that answers `target_s: 54` for a 20-second job is held to 20);
- the hook is a speaker's answer, never the reporter's question;
- angles are different stories: a cut that reuses more than 30% of another angle's soundbite time goes back
  for repair, and over 60% it is dropped if the repair doesn't fix it;
- every named on-camera speaker gets a name tag on their first bite (added if the plan left it out);
- no line plays twice in one cut (a repeat is dropped in code), including a line the speaker said again
  later in the interview: the second take is marked "said twice", never offered as fill and never played
  after the first;
- an opening bite never starts on a word whose start the audio doesn't confirm: with caption timing, a
  dropped "But" or a `start_at` lands on a pause or a clear dip in loudness, or the bite starts at the
  nearest edit point the audio does confirm;
- a hook that leans on the sentence before it ("Unless the state loan comes through late...") starts one
  sentence earlier when that sentence is the same speaker's and still makes a short hook;
- cards pass the stat-label and scope checks above (a card that fails is dropped and sent back for repair);
- no VO in formats that don't use it;
- the last bite finishes a sentence (it is extended up to 3 s, or trimmed back to a phrase end).

A graphic that fails is dropped rather than failing the cut. When the model's second angle fails validation, the
planner tries a rules-only angle from the lines no kept cut uses and labels it "planned by rules" on the review
page; the terminal says why the model's angle was dropped. If no model cut survives and the backend was
named with `--llm`, the run stops with an error (exit code 2) and renders nothing; `--allow-fallback` lets the
rules-only planner take over instead, and the review page carries a banner saying so.
