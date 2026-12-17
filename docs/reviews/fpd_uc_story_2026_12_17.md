# First Principles Daily + Unintended Consequences: a story, not a reading (Dec 17 2026)

Requested by Patrick: review the last 30 days of both narrative shows for
content, interest and entertainment, episode by episode. The episodes he heard
"sound flat and repetitive and generally uninteresting when the actual topics
are quite interesting". Register `fpd-uc-story-2026-12-17`.

## Method

Read every script that aired from Nov 17 to Dec 16: First Principles Daily
Ep164–193 and Unintended Consequences Ep176–205 (`digests/<slug>/*_tts.txt`),
beside each episode's brief (`*.md`), research sources, hook and the daily
audit's score (`api/editorial_score_history.json`). Measured per episode: word
count, the share of the script's 8-word phrases that appear word for word in
the brief, sentences that talk about the sources instead of the story (the
patterns `engine/narrative_meta.py` now removes), the number of questions put
to the listener, and the audit's score and flags. Then read the prompts, the
research focus and the topic queues for what produced each pattern.

## What makes them flat

1. **They read like reference articles, not stories.** Almost every sentence
   carries one fact; there is rarely a person in a room, a decision with
   something at stake, a doubter, a turn or a surprise. Each episode puts
   about one question to the listener (FPD mean 1.07, UC 0.97), usually the
   closing one, and quotes almost nobody. The register is a policy evaluation
   ("the evaluation found", report numbers, "per JRC boundaries").
   *Cause:* the prompts had grown a set of "never" rules (every body sentence
   must carry a new fact; no scene the sources do not show; reflection only in
   the lesson; name the source in prose) that together removed every
   storytelling tool, and nothing in either prompt asked for an episode a
   listener would enjoy.
2. **The script reads the brief back.** The median script copies 27% (FPD)
   and 43% (UC) of its 8-word phrases verbatim from the brief, up to 67% (FPD
   Ep192) and 76% (UC Ep201). The brief is written as notes, so the audio
   sounds like notes.
3. **The hooks are statistic recitals.** Both shows included the news shows'
   `_shared/hook_shape.txt` (subject and quantity in the first ten words), so
   the first sentence a listener hears is usually a number with a unit:
   "Vacuum stills at fifty to one hundred millimeters of mercury...", "Three
   point seven six million hectares lost legal logging...", "Phylloxera cut
   Cognac vineyards from two hundred eighty-two thousand six hundred
   sixty-seven hectares...". Some UC hooks carry no consequence at all (Ep190
   says the beetles worked).
4. **First Principles talks about its sources on air.** 20 of 30 episodes
   (38 sentences) told the listener what the sources did or did not contain,
   that a figure "cannot be computed from the sources supplied", that "I will
   not invent one", or referred to "Source 5". Ep164–166 recited the system
   prompt's definition of the ratio. *Cause:* the episode prompt told the
   brief to state a missing number "explicitly", and the research focus asked
   for price tables and reference works, so the brief held numbers and
   absences rather than people.
5. **The ratio is forced onto topics without prices** (Fulton Ep190, Mitchell
   Ep192, ambulance Ep166), and about ten of fifteen opportunity episodes end
   on the same answer: the gap is regulation, billing or permits (wheelchair,
   ambulance, MRI, EpiPen, dialysis, Cessna, Arizona fab, Jones Act ships,
   fibre, offshore wind, electrolysers, clinical trials). Same ending, every
   other day.
6. **Shorter and thinner since Dec 9.** FPD fell from about 1,330 words (first
   ten) to about 1,010 (last ten); UC from about 1,110 to about 800. Thin
   briefs make thin scripts (the Dec 9 floors let them ship; that stays,
   Patrick's choice).
7. **Unintended Consequences' topics drifted to the obscure.** About 14 of 30
   were land, forest, water or farm-subsidy cases told from evaluation
   reports; the queue also held premises that do not survive a check (a
   saccharin-to-cyclamate rebound after cyclamate was banned in 1969) and
   topics wrong in tone for this show.

The audit agrees: Repetitive on 22 of 30 FPD and 20 of 30 UC episodes, mean
scores 6.4 and 6.7 out of 10.

## Per episode

Copied from brief = share of the script's 8-word phrases found word for word
in the brief. Source talk = sentences `engine/narrative_meta.py` would now
remove. Audit flags: FE factual error, FD factual doubt, REP repetitive, INC
incoherent, TONE tone break.

#### First Principles Daily

| Ep | Date | Words | Copied from brief | Source talk | Questions | Audit | Flags | Hook as aired |
|---|---|---|---|---|---|---|---|---|
|164|11-17|1441|21%|0|1|7|FE,REP,FD|Lab diamonds now cost eleven dollars a carat to grow, against ninety-three dollars for mined rough.|
|165|11-18|1664|13%|0|1|5|FE,REP|Two motors and a battery worth three hundred dollars power a fifteen-thousand-dollar wheelchair.|
|166|11-19|1526|39%|2|1|6|REP|A two-thousand-dollar ambulance bill mostly pays for crew readiness instead of the actual transport.|
|167|11-20|1392|55%|3|1|6|REP|Vacuum stills at fifty to one hundred millimeters of mercury made lubricant cuts without cracking the oil.|
|168|11-21|1265|24%|2|1|6|REP|Designing a gene edit once took months of protein engineering; now a short R N A does it in days.|
|169|11-22|1484|30%|1|1|5|FE,REP|U S homeowners pay three times more per watt for rooftop solar than Australians.|
|170|11-23|1476|24%|2|2|6|FE,REP|Hospitals bill four thousand dollars for an MRI whose installed scanner costs two million.|
|171|11-24|1149|59%|7|1|6|REP|Tunnel kilns cut coal to six hundred fifty pounds per thousand fire-bricks, ending a full kiln reheat after ev|
|172|11-25|978|19%|2|1|7|REP,FD|A two-pack of EpiPens costs over six hundred dollars for an old, inexpensive drug.|
|173|11-26|945|12%|1|1|7|REP|Manufacturing cost for a Starlink terminal fell from three thousand dollars to below six hundred.|
|174|11-27|1295|67%|2|0|6|REP|Haemodialysis passes blood across a hollow-fibre filter three times weekly yet clinic overheads dominate its p|
|175|11-28|1125|36%|2|1|6|REP|Cortez began heap-leaching two million tons of run-of-mine gold ore in nineteen seventy-one without milling it|
|176|11-29|1112|24%|3|1|7|INC,REP|Building the same semiconductor fab costs four times more in Arizona than in Taiwan.|
|177|11-30|878|5%|1|1|8||Tesla's single aluminum gigacasting for the Model Y rear underbody replaces seventy stamped parts and cuts ass|
|178|12-01|825|45%|1|0|7|REP|U S merchant ships cost four times as much as identical vessels built in South Korea or China.|
|179|12-02|972|21%|0|1|8||VOEST's Linz converter poured steel in under forty minutes in nineteen fifty-two, against open-hearth heats of|
|180|12-03|1004|63%|0|1|6|FE,INC,REP|Floating offshore wind projects reach seven thousand dollars per kilowatt installed when their steel content a|
|181|12-04|928|37%|1|3|7|REP,FD|Bob Twiggs and Jordi Puig-Suari dropped early CubeSat launch prices to thirty thousand dollars each.|
|182|12-05|1424|18%|0|3|7|FE,REP|Installed electrolyser projects cost eight times the stack alone per JRC boundaries.|
|183|12-06|1379|12%|0|1|8||A dozen work shirts, sewn entirely by hand, once required three thousand five hundred forty minutes of skilled|
|184|12-07|1482|16%|1|1|6|FE,REP|Interstate highway construction costs more than tripled in real terms from the nineteen sixties to the ninetee|
|185|12-08|1157|36%|0|2|8||Eben Upton priced the Raspberry Pi at thirty-five dollars by using only a mobile processor and bare board.|
|186|12-09|816|58%|0|1|7||New Cessna 172s sell for four hundred thirty-eight thousand dollars, modest house money for a small piston air|
|187|12-10|830|35%|1|1|7||An urban fibre pass costs about one thousand seventy-six dollars, almost all of it civil works.|
|188|12-11|798|42%|1|1|5|FE,TONE,FD|Johannes Juul's nineteen fifty-seven two-hundred-kilowatt Gedser turbine ran reliably eleven years and became |
|189|12-12|787|21%|0|0|6|FE|Titanium sponge sells for twelve dollars per kilogram against an ore floor near one dollar.|
|190|12-13|816|60%|3|1|6|INC,REP|Robert Fulton's Clermont covered one hundred fifty Hudson miles in thirty-two hours of steam in eighteen hundr|
|191|12-14|907|5%|0|1|6|FE,REP,FD|Carbon fibre costs twenty dollars a kilogram while its main precursor sits near two dollars.|
|192|12-15|891|67%|1|1|5|FE,REP,TONE|George Mitchell spent seventeen years and two hundred fifty million dollars proving the Barnett Shale could pr|
|193|12-16|1617|11%|1|0|6|REP|Britain's RECOVERY trial asked one clinical question for roughly five hundred dollars per patient while conven|

#### Unintended Consequences

| Ep | Date | Words | Copied from brief | Source talk | Questions | Audit | Flags | Hook as aired |
|---|---|---|---|---|---|---|---|---|
|176|11-17|1043|23%|0|1|7|REP|In twenty eighteen, FOSTA-SESTA moved sex ads offshore without cutting trafficking arrests.|
|177|11-18|1098|35%|0|2|7|FE,REP|Swiss avalanche shelters built after nineteen fifty-one put new housing on slopes once judged too hazardous.|
|178|11-19|1164|43%|0|1|7|REP|Over seventy-five thousand ferrets released to control rabbits instead reduced native ground-nesting birds.|
|179|11-20|947|63%|0|1|6|FE,INC,REP|Three point seven six million hectares lost legal logging in nineteen ninety-two, scattering cuts into flood-p|
|180|11-21|983|53%|0|1|7|INC,REP,FD|One hundred sixty-two billion kilowatt-hours of lignite, the most since reunification, came from Germany in tw|
|181|11-22|1229|35%|0|1|7|REP,FD|Two million hectares of protected peat burned after adjacent drainage lowered water tables.|
|182|11-23|1332|35%|0|1|8||India removed eighty-six percent of cash overnight, yet banks took nearly all of it back.|
|183|11-24|1052|43%|0|1|7|INC,REP,FD|Up to one thousand two hundred tonnes of carbon now leave a single Connemara forest each year.|
|184|11-25|1100|48%|0|1|6|FE,INC,REP|Forty-three thousand workers left Kenya's reserves for coffee estates, and food plots stayed empty when prices|
|185|11-26|1124|47%|0|1|7|FE|Subsidies covering five hundred fifty thousand hectares increased Morocco's groundwater use instead of conserv|
|186|11-27|955|59%|0|1|7|FE|Thirteen thousand storks nested yearly on Turkish platforms that then raised rural storm outages.|
|187|11-28|1043|32%|0|2|7|REP|Fires in five-year-old fynbos produced near-zero recruitment among reseeding proteas.|
|188|11-29|1033|64%|0|1|7|REP,FD|Four hundred sixteen hospitals recorded more heart-failure deaths after Medicare began penalizing readmissions|
|189|11-30|899|27%|0|1|8||Handed-over villages recorded a seventy-seven percent rise in high forest while native understory plants decli|
|190|12-01|764|22%|0|1|7|FE,REP|Vedalia beetles controlled cottony cushion scale in two years yet stayed strictly host-specific.|
|191|12-02|859|33%|0|1|7||Roggenrentenbank's nineteen twenty-two rye loans pushed farmers to expand rye and drain soil nutrients faster |
|192|12-03|1190|21%|0|0|7|REP|Philippine education officials invented students to claim extra textbooks under an enrollment-based funding sy|
|193|12-04|1047|64%|0|1|6|REP,FD|Phylloxera cut Cognac vineyards from two hundred eighty-two thousand six hundred sixty-seven hectares in eight|
|194|12-05|967|49%|0|1|6|FE,REP|Sea lampreys destroy up to forty pounds of native fish each after Welland Canal upgrades opened the upper Grea|
|195|12-06|877|45%|0|1|6|FE,REP,FD|John Newell Hurty counted more than four hundred child deaths tied to formaldehyde in milk.|
|196|12-07|1034|57%|0|1|7||Nicholas Pike released sixteen house sparrows in Brooklyn, and the species later crossed the continent.|
|197|12-08|998|71%|0|1|7||Mexican ejido grants distributed nearly one million square kilometers of land, yet common pastures suffered ov|
|198|12-09|756|32%|0|1|7|REP,FD|Loire estuary sites needed one hundred fifty to two hundred cubic meters each second, once-through cooling bes|
|199|12-10|712|14%|0|1|6|FE,FD|Oudtshoorn farmers held seven hundred seventy-five thousand ostriches in nineteen thirteen, and feral flocks l|
|200|12-11|786|36%|0|1|7|FE|Kenya Tea Development Agency, KTDA, factories stripped cover from neighbouring forests and catchments.|
|201|12-12|875|76%|0|0|7|REP|The nineteen fifty-six Soil Bank retired twenty-eight point seven million acres while farmers intensified prod|
|202|12-13|682|73%|0|0|6|INC,REP,FD|Planters advanced two rupees per beegah to Bengal indigo ryots, yet the contracts locked peasants into debt wh|
|203|12-14|809|44%|0|1|6|FE|Japanese farmers feeding red-crowned cranes from nineteen fifty-two concentrated over ninety percent of the ea|
|204|12-15|676|24%|0|1|6|FE,REP,FD|Dutch florists' February sixteen thirty-seven rules on tulip contracts led buyers to default rather than accep|
|205|12-16|720|29%|0|1|6|REP,TONE,FD|Enterprise zones held sixty-three thousand three hundred jobs by nineteen eighty-seven, yet only thirteen thou|

The strongest episodes say what works: FPD Ep179 (VOEST's converter), Ep183
(the hand-sewn shirts) and Ep185 (Eben Upton's Raspberry Pi) scored 8 with no
flags; each had a named person or a vivid before-and-after, and a copy share
under 40%. UC Ep182 (India's demonetisation) and Ep189 scored 8; the first is a
case a listener has heard of, with an irony stated in its hook.

## What changed

- **A story hook** (`shows/prompts/_shared/hook_shape_narrative.txt`): one
  sentence a stranger would want the rest of, naming who or what and the
  surprise; a number only when it is the surprise, in round words; never a
  unit, an acronym, a report finding or a date first. Both episode prompts
  include it instead of the news shape.
- **The brief gathers story material** (both `*_episode.txt`): the moment, the
  stakes and the odds, the people's own words copied exactly, the clue, the
  surprise, the aftershock. Every item still comes only from the sources.
  Sources are never referred to by their position or report number.
- **The script tells it** (both `*_podcast.txt`, both `*_system.txt`): a craft
  block before the structural rules: tell it as a story, put the listener in
  the room, two or three questions the listener would ask (answered next),
  the stakes said aloud, one everyday comparison that adds no figure, retell
  the brief in spoken words and never recite it, no source talk on air. The
  facts rules stand; the new lines are allowed as at most three non-fact
  sentences in the body on UC.
- **FPD uses its tools only when the sources carry prices**; otherwise the
  brief leaves the magic wand number and the ratio out with no sentence about
  their absence. An opportunity episode names regulation, billing or permits
  as the gap only when the sources show they carry the biggest share.
- **Research looks for the people**: `narrative_research_focus` on both shows
  asks for at least two sources that tell the story through the people
  (biography, feature, oral history, obituary, company or museum history,
  interview); FPD still asks for one with prices.
- **Source talk is removed in code** (`engine/narrative_meta.py`,
  `strip_source_bookkeeping`, narrative shows only, metric
  `script_source_bookkeeping_removed`): sentences about what the sources lack
  are dropped and "Source N" becomes "one account". Replayed over the 60
  scripts it touches the 38 FPD sentences above and nothing in UC.
- **Queues hold stories**: FPD lost 24 pending entries that were product
  teardowns or encyclopedia entries for a machine and gained nine with a
  protagonist and a bet (Maudslay's block mills, IKEA's flat pack, Shingo's
  quick die change, Kaiser's Liberty ships, the McDonald brothers' Speedee
  system, Sakichi Toyoda's loom, the Tata Nano, cultivated meat's cost,
  molten-oxide steel). UC lost 16 obscure or doubtful entries and gained 11
  well-told cases (the daycare late fine, Wells Fargo cross-selling,
  Washington DC's lead water, California's electricity crisis, the kingpin
  strategy, Asian carp, the NHS four-hour target, Australia's feral camels,
  Japanese knotweed, the backyard furnaces, Bangladesh's tube wells). Both
  restock prompts now require a story. Produced entries are untouched.

Guards: `tests/test_narrative_story_2026_12_17.py`. ⚠️ AUDIO on both shows.

## Not changed

The thin-day retry and the Dec 9 floors (Patrick prefers publishing every
day). UC stays off X. The ledger, the claims gate and the one-telling rules
are unchanged.

## Rehearsals (Dec 17, on this branch)

- First Principles, run 49984444304 (next topic: Maudslay's block mills), 896
  words, no length retry. Hook: "Henry Maudslay built machines letting ten men
  match a hundred and ten craftsmen on Navy pulley blocks." A story with a
  workshop, a bet, doubters stated fairly, two listener questions answered
  next, one comparison, a cost and a limit. No source talk; ratio left out
  (no prices in the sources). Brief copy 28%. PASS.
- Unintended Consequences, run 49984475902 (the Haifa daycare fine), hook "A
  fine meant to make Haifa parents pick up their children on time made them
  later instead." The first draft (619 words) told the story; the thin-day
  retry (left as is, Patrick's choice) took it to 1,177 words and wrote the
  restatement in the second half. No source talk. PASS, with the retry's
  padding noted for the readout.
