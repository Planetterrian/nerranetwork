# Translated shows review: Финансы Просто, Привет, Русский! and the RU/FR dubs

December 8, 2026. Covers Nov 24 to Dec 8: the scripts, the translations, the Whisper transcripts of what was actually voiced, the language feeds, and the YouTube dub titles. The fixes are in a draft PR on branch `claude/project-thread-lden4x`. Nothing was merged, deployed or republished.

## What was fixed in the PR

**RU/FR dubs (Tesla, SpaceX, Fascinating Frontiers)**
1. **Spoken-name overrides never fired.** Keys like "Space X", "T S L A" and "Ess Pee See Ex" are the spaced forms the English TTS script uses, but the override table only had the compact forms. So the Russian voice read Latin letters, and "Ess Pee See Ex" reached French listeners as written. The spaced keys are added. A one-word override is now skipped when it is part of a capitalised Latin name ("Drive Tesla Canada" stays as written), which also fixes a French case where "actions TSLA" was being missed.
2. **The identity line and the AI disclosure line are now fixed text, not model output.** The show name was rendered three or four ways across episodes ("Тесла Шорт Тайм", "Тесла Шортс Тайм", left in English), and the episode number was read as digits or in the wrong case. Now: «Это «Тесла Шортс Тайм», выпуск шестьсот восемьдесят девятый.» / «Ici Tesla Shorts Time, épisode six cent quatre-vingt-neuf.»
3. **The disclosure now says the episode was translated by AI** (`engine.brand.DUB_DISCLOSURE`). Before, a dub said only that it used a synthesis of Patrick's voice, which is not true of how a dub is made. ⚠️ AUDIO: listen to one RU and one FR episode before merging.
4. **Translation guidance per language** (`engine/translate.py`). RU: decimals said as «N целых M десятых», people's names in Cyrillic, designators read as words, and a list of calques seen in the last two weeks (frunk → «франк», stacking → «стыковка», fleet, floor). FR: imperial units converted to metric (about 24 were left as miles/pounds/feet), CELI/REER instead of T-F-S-A, "I A" instead of "A I", "la Model Y", and the calques (Black Friday, "baie" for bay, "legacy", "Ici Patrick").
5. **Line-count drift gets one retry.** FPD Ep178's French doubled its line count, which misaligns every later sentence with its timing. The translator now asks once more for exactly one line per line and keeps whichever attempt is closer.
6. **Translated titles**: the "Ep N:" prefix is localised (Эп. / Ép.), the body is asked to stay under 85 characters (9 of 50 RU titles were over YouTube's 100), and Short titles no longer end mid-phrase or carry half-transliterated words (Грог → Grok, Старлинг → Starlink).
7. **Language feeds**: every item and the channel description carry the translation disclosure; the channel link goes to the language's own page through `engine.funnel`; cached channel copy is redone when the English description changes (the Tesla, SpaceX and FF copies were stale and are rewritten by hand in this PR).

**Финансы Просто**
8. **Factual errors in Ep095** that a Canadian listener would act on: TFSA room was said to disappear (it carries forward), and US dividend withholding was said to apply in an RRSP (it does not, for direct US listings). A correction is filed in `digests/finansy_prosto/corrections.yaml`, and the system prompt now carries a short verified block on TFSA, RRSP and RRIF rules with the instruction to leave out what it is not sure of.
9. **Unnamed subjects in the news**: «Банк сообщил…» aired without saying which bank, because the name was only in the item header, which is never spoken. Both prompts now require the first sentence to name the subject, and the header may claim only what the article says (Ep095's header «Война в Эстонии» was not supported by the article).
10. **The feed footer and the date were in English** on a Russian-language show. The footer is now Russian and links to the Russian show page and its signup; the prompt's date is in Russian.

**Привет, Русский!**
11. **"Episode Plan" leaked into the feed** (the digest heading, 138 occurrences across the feed). Removed from the prompt.
12. **The false-friend line**: Ep081 called рубль/ruble a false friend (it is a cognate), and Ep079's written example «Этот яблоко очень вкусный» was grammatically wrong (correction filed: «Это яблоко очень вкусное»). The prompt now asks for a false friend only when a real one exists, and defines it. The plan's "gotcha" line is spoken only when the plan names one.

## Decisions for Patrick

1. **The new dub disclosure wording** (item 3). Mentions translation and the voice synthesis. Listen to one RU and one FR episode after merge, or rehearse first.
2. **Privet's on-air language.** The feed reads «Выпуск 81: <English hook>», the chapters are titled «Главы», and the AI disclosure is spoken in Russian to English learners. Pick one surface language for a show aimed at English speakers (English is my recommendation).
3. **Privet's learner respellings are read aloud by the Russian voice.** "TSEH-nah" comes out as «цехна». The prompt both asks for and forbids phonetic spellings. Either drop them from the script (keep them in the show notes) or move them to an English voice segment.
4. **The Russian shows' disclosure** says «подбор тем и анализ остаются за человеком». That is a claim about process; keep it only if it is true for those shows.
5. **French numbers may be misread by the TTS.** In 9 episodes "2027" is heard as "2017" in the transcript, and some episode numbers are off by ten. This may be Whisper rather than the voice. Listen to FF Ep276 and TST Ep688 before acting.
6. **Frozen feeds give no notice.** The ES/ZH feeds and the RU/FR feeds of the shows that stopped dubbing (MIT, FPD, M&A, Env Intel) just stop. A last item saying the feed has ended, pointing to the English feed, would be courteous.
7. **The site's French and Russian pages have English chrome** (navigation, buttons, footer). Not changed here because PR #1888 is rewriting the same templates.
8. **The Russian spoken-text gate is still in shadow.** SpaceX RU's opening match sits near the 0.5 threshold because Whisper writes Latin names in Cyrillic. Add transliteration pairs to the gate before moving RU to enforce.
9. **Apply the corrections** with `scripts/apply_corrections.py --apply` once the PR is merged: Финансы Ep090, 091, 092, 093, 095 and Привет Ep076, 077, 078, 079. They are filed, not applied; a dry run finds every replacement. Applying rewrites published show notes and feed items, so it is your call.
11. **Привет may need a stronger model, not more rules.** The final rehearsal followed the new gender rule and dropped the wrong respellings, but still recalled an inflected form («поезде»), taught «астронавт» with no «космонавт», wrote «Планета идёт по орбите» (natural: «движется по орбите»), and added an invented detail to a sound etymology. Prompt rules have not held on this show's plan stage. A one-show trial of grok-4.7 on Привет (the model every new show runs), by the model upgrade playbook, is the next step I would take. Финансы still says «Bank of Canada» in Latin in speech and stated a forecast hike as «планирует поднять»; both are smaller.
10. **Held prompt seeds, reported as asked and not changed.** The «магазин»/magazine example is in 18 of 81 Privet plans, and the "Want to know a secret about…" opener is the other held seed. Both are verbatim seeds by the network's own rule.

## Round two: rehearsals and the two weeks before (added later on Dec 8)

**Rehearsals.** Финансы Просто and Привет, Русский! were rehearsed on the branch through "Run show" with rehearse on, and Tesla Ep688 was dubbed into Russian and French through a new rehearsal mode on "Generate Multilingual Audio" (`scripts/rehearse_translation.py`, which translates and voices one committed episode and publishes nothing). Each was rehearsed before and after the second round of fixes. The text is in the PR under `docs/reviews/translated_shows_2026_12_08_rehearsals/`; the MP3s are 3-day artifacts on the runs linked in the PR.

What the rehearsals showed and what changed:
- Both dubs now use the fixed identity line and the new disclosure, close on a follow ask in their own language instead of a plug for an English-only show, convert square miles to kilometres in Russian (French already did), read the FSD version with «точка» / « point » instead of as a decimal, and say the stock close «на отметке».
- The first Финансы rehearsal again told listeners to read their TFSA room in the bank app. The second did not, after the system prompt gained where each figure lives (see below). It still says the basic RESP grant depends on income, which it does not; a line was added for that and is in the final rehearsal.
- The first Привет rehearsal taught «Я люблю путешествие на поезде» (unnatural), the Vauxhall-station story for вокзал (the dictionaries trace it to the Vauxhall pleasure gardens), and a wrong stress guide for путешествие. The second rehearsal's grammar note said Russian "does not use a separate word to" in a sentence that uses в, and its guide for поездка ignores voicing assimilation. Both now have a rule; the respellings are still read by the Russian voice (decision 3).

**The two weeks before (Nov 2 to 23).** 43 Russian and 87 French dub scripts, Финансы Ep090 to Ep093 and Привет Ep076 to Ep079, read against the English. The dubs are faithful: no dropped or invented sentence, every stock close correct, every French track passed the spoken-text gate. New problems, now fixed in the PR:
1. **Финансы Ep093 used the 2027 RRSP limit for contributions "before the end of the year"** (P0: a listener could over-contribute). The TFSA room advice pointed to the bank app (17 times in 8 episodes) or to CRA My Account as "what you can still add" (it is the January 1 figure). The prompt's own worked example put "30 to 50 dollars a month" on air in Ep090; the real figure on $500,000 over 25 years is about $70. Ep091 and Ep092 named the wrong account for a balance and for CPP/OAS. Four corrections are filed (Ep090 to Ep093), the seeded number is gone from both prompts, and the system prompt now says where TFSA and RRSP room, balances and CPP/OAS statements are read.
2. **Привет teaches pronunciations that ignore final devoicing** (44 of 62 such guides: "snyeg" for снег) and pronounces silent letters (солнце, чувствовать); some model sentences are unnatural, and the gender lessons leave out the neuter (the source of «Этот яблоко»). Three corrections are filed (Ep076 to Ep078) and the plan prompt has rules for all of it.
3. **Dub product names switched between Latin and Cyrillic by episode** (FSD five ways, Model Y three ways). Russian overrides now fix one spoken form for each common product; multi-word names are matched before single words; French keeps OpenAI and The Age of AI whole.
4. **Imperial units were never converted in Russian** (about 40), versions were read as fractions, «ты» crept into «вы» shows, «закрылась на N» sounds like the size of the move, and a set of calques («сидит», «покрытие»). French: two-digit decimals read digit by digit (66 in MIT), «commodités», «éventuellement», «le Ship», «milles» that sounds like «mille». All are in the translation guidance now.
5. **The dub closing plugged English-only shows** (about 30 of 33 Russian promo slots) or read an English URL path aloud. A dub now closes on the follow ask in its language.
6. **French caption tracks had wrong numbers**: Whisper heard 18 of 84 episode numbers and about 40 years ten off (2027 as 2017). The caption track for both dub languages is now respelled from the voiced script, with a French number repair; on TST Ep661 and Ep670 it fixes 661, 2027, 2029, 773 and 1,147 and the names (Teslarati, Cybercab, Waymo, Megapack).

Still open from this round (in the appendices): FR items already on the frozen MIT, FPD, M&A and Env Intel feeds keep their errors; Финансы still speaks domains aloud (106 times in 44 scripts; PR #1884's area); Финансы's script pads one-sentence briefs with invented detail (a prompt rule now forbids it; a code check would hold better); "Semi" read as «Семи» in Russian; two spans to listen to (FF Ep250 line 21, SpaceX Ep161 line 41) where the transcript is missing words; and the car-model gender in French, which the window splits 13 to 12 on.

## Other findings, not fixed

- Финансы Просто leaves numbers as digits ("7500 долларов", "6,4 процента"), and "E T F" is spelled out letter by letter through the English pronunciation map.
- Финансы Ep094 has clause fragments («Которые можно купить…») and repeats the 1% penalty three times. Ep093 cites a URL dated 2027.
- Privet's cultural note about saying the exact amount being paid is doubtful, and its grammar note that «Сколько стоит» "drops the verb to be" is wrong (стоит is the verb).
- FF Ep270's English script says "McDowell reports on x dot com" ten times; the dubs inherit it. This is an English-side fix.
- French "de un" instead of "d'un" (20 cases) and `[pause]` tags dropped in translation; NASA expanded into its English long name.
- English hashtags on the RU/FR YouTube dubs.
- FR Tesla Ep677 and Ep678 long-forms are missing on the channel.
- 1,976 Latin-script tokens remain in two weeks of RU dub text. Most are brand and product names, but some are ordinary words left untranslated (see Appendix A).

The full per-language notes from the readers are below.

---

## Appendix A: Russian dubs

**Corpus:** 50 `*.ru.txt` files (TST 675-688, SpaceX 172-185, FF 263-276, MIT 241-248; MIT has no dub after Dec 1). **Read in full against `_tts.txt`:** TST 679, 683, 686; SpaceX 172, 181, 183; FF 266, 270, 273; MIT 241, 244. The identity lines and sign-offs were read in all 50. Everything else was checked by script.

**Bottom line.** The translations are faithful. No sentence was dropped or invented. Line alignment holds in 49 of 50 files. Every digit in the Russian already appears as a digit in the English script (272 digit groups in the English, 133 left in the Russian, none new). The real problems are:
- **Inconsistency between days.** The same brand, show or host is Latin one day and Cyrillic the next, depending on how the model happens to run.
- **An overrides bug.** The post-process rewrites "Tesla" inside English outlet names.
- **Calqued boilerplate.**

## Spoken-text gate (`spoken_text_gate.ru.json`, shadow)
- 50 of 50 pass. Loops 0. Spoken/script word ratio is at least 0.90.
- `segments_dropped: 1` on FF 271, FF 272 and MIT 241.
- `longest_unmatched_run` maxes at 22 (MIT 245), 18 (SpaceX 177) and 17 (MIT 247). I diffed these: they are Whisper writing numbers as digits ("S&P 500 закрыл 5ницу…"), not extra speech.
- **No landmine #25-class event:** nothing in any transcript is missing from its script.
- `opening_match` median is 0.733, but **SpaceX sits at the threshold**: 178 = 0.50, 182 = 0.533, 184 = 0.567, 175 = 0.60. The cause is that Whisper writes back Latin forms for Cyrillic ones (script «Спейс-Экс Дейли», «Falcon 9 … Ю-Эс-Эс-Эф» → transcript "SpaceX Daily", "USS F-388"). If the RU gate moves to enforce, SpaceX will false-fail first. Fold the transliterations into the gate's normaliser before enforcing.

## Findings

**F1. P1. The overrides post-process breaks English outlet and product names: about 23 hits in 15 files.**
- `apply_overrides` replaces `\bTesla\b` even inside Latin multi-word names, giving mixed-script names the voice reads half Russian, half English:
  - «Drive Тесла Canada» (10)
  - «Not A Тесла App» (7)
  - «Это Тесла Shorts Time, выпуск…» (the identity line in TST 677 and 678)
  - «Тесла Machining Technologies Management SE» (679)
  - «Тесла Электрик» / «Тесла Charging» / «Тесла North» / «Тесла Assisted Driving»
- **Cause:** code (overrides post-process).

**F2. P1. Show, segment and brand names change from day to day. Every episode is affected.**
- **Show names:**
  - FF: «Захватывающие рубежи» 19×, "Fascinating Frontiers" 4× (273, 274).
  - MIT: «Современные инвестиционные техники» 13×, «Современные техники инвестирования» 2×, "Modern Investing Techniques" 3×.
  - TST: «Тесла Шортс Тайм» 12×, «Тесла шортс тайм» 1×, "Тесла Shorts Time" 2×.
- **Segment names:**
  - «Контрпункт» 14× against «Контрапункт» 4× and "Counterpoint" 2×.
  - «инженерный глубокий разбор» against «инженерное глубокое погружение».
  - «Первые принципы» against "First Principles" (4×).
- **Host:** «Я Патрик» 30×, «Я Patrick» 9× (FF 273, 274, 276; SpaceX 172, 174).
- **Site:** нерранетворк 37×, нерранетвёрк 20×, нэрранэтворк 7×, нэрранетворк 4×, "nerranetwork" 2× («…на nerranetwork точка ком thedppod», TST 680).
- **Network:** "Nerra Network" 25× in Latin against «Нерра Нетворк» 19×.
- **Brands, Latin/Cyrillic per show** (SpaceX 172 keeps everything in Latin; SpaceX 181 transliterates everything: «Блэкскай», «Старшилд», «Ави-Го», «Опен эй-ай»):

  | Brand | Latin | Cyrillic |
  |---|---|---|
  | Starlink | 33 | 25 |
  | Starship | 24 | 25 |
  | Falcon | 38 | Фалкон/Фалькон 22 |
  | Spotify | 14 | Спотифай 13 |
  | NASDAQ | 16 | НАСДАК 19 |

- **Sister shows:** "Offshore North" / «Офшор Норт», "Mag Seven Daily" / «Мэг Севен Дейли».
- **Cause:** the prompt has no rule beyond "keep proper nouns as-is" while the overrides force Cyrillic for four of them, so the model improvises a policy each day.

**F3. P1. The AI disclosure is worded nine ways.**
- Variants:
  - «…синтез моего голоса искусственным интеллектом…» 31×
  - «на искусственном интеллекте» 5×
  - «с помощью…» 3×
  - «средствами…» 2×
  - «ИИ-синтез» 2×
  - «нейросетью» 1×
  - «на ИИ» 1×
  - «синтез голоса на искусственном интеллекте с моего голоса» (MIT 242)
  - «…анализ мои.» (truncated feel: TST 675, 687; MIT 274)
- The same drift shows in the identity line: «выпуск шестьсот семьдесят пятый» (ordinal), «выпуск шестьсот семьдесят девять» (cardinal), «эпизод…» 7×.
- **Cause:** fixed English lines are re-translated freely every day.

**F4. P1. Calqued promo and boilerplate (8-11 of each across the window).**
- Examples:
  - «Offshore North вас прикроет» ("has you covered", 8)
  - «сестринское шоу … стоит места в вашей ленте» (8)
  - «короткий, острый брифинг» (9)
  - «Без давления — шоу и так остаётся бесплатным» ("No pressure", 11, SpaceX)
  - «визуалы каждого выпуска живут в нашей бесплатной галерее» (3)
  - «Это шоу приходит к вам от Nerra Network» (5)
- **Cause:** literal translation of English idioms.

**F5. P1. Meaning errors and unidiomatic calques in the news body (one of each, from the read sample).**
- **Meaning wrong:**
  - TST 683: «теперь включают мокрый и сухой франк». "Frunk" came out as **франк** (the currency). Should be «передний багажник».
  - MIT 244: «после распродажи искусственного интеллекта» ("after the AI selloff": selling AI itself). Should be «после распродажи в акциях ИИ».
- **Idiom calqued into nonsense:**
  - MIT 244: «этот импульсный вход идёт против той выверенной шерсти» ("against the grain").
  - MIT 241: «относительная лента … — та часть плёнки, которую я реально оставлю» ("tape" / "film").
- **Ambiguous:** TST 683: «должен начать поставки Тесла в 2027» ("supplying Tesla"). Should be «поставки для Теслы».
- **Ungrammatical:**
  - TST 686: «запланировала … на позднее в этом месяце».
  - MIT 244: «Необычную опционную активность … как раз и должен всплывать сканер».
- **Calques:**
  - TST 683: «более высокий пол цен» ("floor"). Should be «нижняя граница».
  - MIT: «технологические имена» ("names" = stocks; 5×, 2 files).
- **Undeclined:** TST 683 «всех когда-либо выпущенных Тесла» (should be «Тесл»); «новости Тесла» / «новостям Тесла» 3× against «Теслы» elsewhere.
- **Line count:** one line split into two, breaking the line-for-line rule (TST 679 line 58, the network-promo line).

**F6. P1. Decimal numbers are grammatically wrong or inconsistent: 14 wrong of 126.**
- Style is mixed: «N целых M десятых» 76×, «N и M десятых» 50×.
- **Wrong:**
  - «один и два десятых процента» (TST 678; MIT 246)
  - «один и две десятых» (TST 677)
  - «на один и пятьдесят одну сотую процента» (MIT 244)
  - «пять и девять десятых килограмма» (SpaceX 172)
  - 14 «один и …» forms in all.
- Broadcast norm: «одна целая две десятых процента».
- **Listen-check two:** the transcripts read «или 20,6%» for «два целых шесть десятых процента» (TST 683) and «3 целых 30%» (TST 686). That could be Whisper, or «десятых» swallowed by the TTS.

**F7. P1/P2. Latin tokens the voice will read in English or misread (1,976 Latin tokens in all).**
- **Most frequent:**
  - Model (44)
  - Falcon (38)
  - X (35)
  - Starlink (33)
  - Optimus (28)
  - Cybercab (27)
  - Teslarati (26)
  - Super Heavy (24)
  - Starship (23)
  - Cybertruck (17)
  - Starmind (17)
  - NASDAQ (16)
  - Apple Podcasts / Spotify (14 each)
  - Unusual Whales (12)
  - "Full Self-Driving" (8)
- **Latin person names:** Jim Himes, Dave Schiller, Jay Clayton (SpaceX 172), Jensen Huang, Anish Chopra (MIT 241), Tuhin Ghosh (FF 273), Pasquale Pillitteri (TST 686).
- **Inside Russian sentences:** "Super Heavy Booster 24", "Ship 43", "Mega Bay 2", "barge You'll Thank Me Later" (SpaceX 183).
- **Alphanumerics left as digits:** Falcon 9 (×15), Model 3, AI4 / AI4.5, F-150, STARLINK-35829, B1082.
- **Read different ways:** B1082 is "B1082" (178) and «Бэ одна тысяча восемьдесят два» (184); AI chips are «эй-ай пять», "AI5" and «Ай-четыре»; EV is «и-ви» or «ЭВ» (10×).
- **Domains spelled out letter by letter:** «на инглиш точка ньюс точка си-эн» (×5) and «планет четыре пять восемь девять точка орг джей-эс-эр» (×7), both FF 270.

**F8. P2. Russian titles (`summaries_*.json → translations.ru.title`).**
- The prefix is mixed: "Ep 683" (English) against «Эп. 688».
- 9 of 50 titles run past 100 characters, e.g. 135 chars on MIT 242 and 126 on FF 266, because the 100-char English title grows about 30% in Russian.
- `ru_dub` and `language_feeds` re-clip them with `clip_words`, so nothing over-long ships, but the stored title already ends in "…". A second clip cuts mid-sentence twice.

**English-source issues the dub inherits (not translation faults).**
- All the digits come from the English `_tts.txt`: "Ship 43", "AI4.5", "Falcon 9", "STARLINK-35829".
- **FF 270's English script is padded:** "McDowell reports on x dot com…" 10×, the english.news.cn attribution 6×, "planet4589 dot org…" 7× across lines 32-57. Worth a look on the English side.

## Fixes, ranked

1. **Fix the override regex (F1).** In `engine/translate.py: apply_overrides`, skip a match glued to a Latin word:
   ```python
   pattern = r"(?<![A-Za-z][ \-])\b" + re.escape(term) + r"\b(?![ \-]?[A-Z][A-Za-z])"
   ```
   Add a test: `"Not A Tesla App"`, `"Drive Tesla Canada"` and `"Tesla Shorts Time"` stay unchanged; «Tesla запустит» becomes «Тесла».

2. **Canonical boilerplate in code (F3, F4).** Because translation is line-for-line, add a `_FIXED_LINES_RU` map from the exact English line to fixed Russian, applied after translation:
   - `This episode used AI voice synthesis of my voice — editorial selection and analysis are my own.` → `В этом выпуске мой голос синтезирован искусственным интеллектом; отбор тем и анализ — мои собственные.`
   - Identity regex `^This is (.+), episode (.+)\.$` → `Это «<RU show>», выпуск <ordinal>.`, with `num2words(n, lang="ru", to="ordinal")`.

3. **Add entries to `shows/translation_overrides.yaml`, ru (F2, F7).** These also feed the prompt list. Longest first.
   - The source spells some names with spaces, so the current keys never match it ("SpaceX" never matches the source's "Space X"; "TSLA" never matches "T S L A").
   - Use the spellings already in the majority:
     - Tesla Shorts Time: «Тесла Шортс Тайм»
     - Space X Daily / SpaceX Daily: «Спейс-Экс Дейли»
     - Space X: Спейс-Экс
     - T S L A: Ти-Эс-Эл-Эй
     - Ess Pee See Ex: Эс-Пи-Си-Экс
     - Fascinating Frontiers: «Захватывающие рубежи»
     - Modern Investing Techniques: «Современные инвестиционные техники»
     - Counterpoint: «Контрпункт»
     - First Principles: «Первые принципы»
     - Nerra Network: Нерра Нетворк
     - Nerra Daily: Нерра Дейли
     - Nerra Personal: Нерра Персонал
     - nerranetwork dot com: нерранетворк точка ком
     - Patrick: Патрик
     - Mira: Мира
     - Starlink: Старлинк
     - Starship: Старшип
     - Super Heavy: Супер Хеви
     - Falcon 9: Фалкон-девять
     - Falcon Heavy: Фалкон Хеви
     - Falcon: Фалкон
     - Optimus: Оптимус
     - Cybercab: Киберкэб
     - Cybertruck: Кибертрак
     - Full Self-Driving: «Полный автопилот» (FSD)
     - NASDAQ: НАСДАК
     - Grok: Грок
     - Apple Podcasts: Эпл Подкастс
     - Spotify: Спотифай
   - Also add a post-process normaliser: `re.sub(r"н[еэ]рран[еэ]тв[её]рк", "нерранетворк", text)`.

4. **Lines to add to `_LANGUAGE_GUIDANCE["ru"]` (F2, F5, F6, F7):**
   - «Бренды, продукты, СМИ и люди — кириллицей, как произносят по-русски, и склоняются (у Старлинка, на Киберкэбе); латиницей можно оставить только название издания из нескольких английских слов. Один и тот же выбор во всём выпуске.»
   - «Дроби: всегда "N целых M десятых/сотых" с согласованием (одна целая две десятых процента) — никогда "один и две десятых".»
   - «Обозначения с цифрами читай словами: Ship 43 → корабль сорок три, Booster 24 → ускоритель двадцать четыре, B1082 → ускоритель Б-десять-восемьдесят-два, AI4 → эй-ай четыре.»
   - «Не калькируй идиомы: has you covered, earn a spot in your feed, no pressure, sharp briefing, names (=акции), floor (=нижняя граница), against the grain, the tape. frunk = передний багажник. EV = электромобиль (не "и-ви").»
   - «Ведущий — Патрик (кириллицей).»

5. **Gate (before enforcing RU).** Add transliteration pairs to the RU normaliser (Спейс-Экс→spacex, Старлинк→starlink, Ти-Эс-Эл-Эй→tsla, Эс-Пи-Си-Экс→spcx) and re-run the calibration. SpaceX's opening match sits at 0.50-0.60.

6. **Titles (F8).** Clip the Russian title with `engine.titles.clip_words(t, PODCAST_EPISODE_TITLE_MAX)` at `translate_metadata` time, and force the prefix `Эп. N:`.

## Appendix B: French dubs

Scope: every `*.fr.txt` in the window (TST 14, SpaceX 14, FF 14, MIT 8, FPD 8, M&A 8, EI 1), compared with `_tts.txt` and `.fr_transcript.txt`. All 67 were scanned by script. I read 8 closely side by side: TST 686 (full), FPD 178 (full), TST 681 (60 of 100 lines), MIT 242 (40 of 53), M&A 248, EI 079, FF 270 and SpaceX 183 (opening halves). That is **fewer than the 12 full reads asked for**. Read-only. No API calls.

**Overall:** the French is good. It is fluent and faithful, with a radio register, and the numbers are right. No meaning flips turned up. A per-line number comparison of all 67 files found every flagged line correct once checked by hand. No sentences were dropped: line-level word ratios run 0.77–1.9, with no omissions. Billion→milliard is right in every case (58/58; 4 "trillion" → "mille milliards" correct). The text has no `$`, no `%`, no `tu`, and English decimals are rendered as "virgule" (264×). The defects are localisation choices the prompt never asks for, plus a few audible artefacts.

## Gate (spoken_text_gate.fr.json)
- All 67 window episodes have a **pass** in enforce mode. There are 0 failures and 0 loops collapsed.
- Lowest opening_match was 0.60 (SpaceX 169, M&A 249). The longest unmatched run was 15 words (FF 270), against a threshold of 40.
- No transcript has an insertion of 6 or more words that is missing from the script. No instruction-reading or chain-of-thought was found.

## Findings

**F1. Imperial units are never converted (P1, ~24 instances in 20 files; 0 converted).** The miles are spelled two ways: "milles" 8 + 1 sq, and "miles" 1 + 2 sq. Also present are livres ×6, pieds carrés ×2 and pouces ×3.
- TST 686: «couvre désormais six cent quatre-vingt-dix miles carrés». TST 688 gives the same fact as «six cent quatre-vingt-dix milles carrés».
- TST 680: «a ajouté environ quarante milles pendant la nuit».
- SpaceX 176: «au-dessus de six cents kilomètres, le plan qui couvre les opérations au-dessus de trois cent soixante-dix milles». Two units sit in one sentence, and to French ears «milles» suggests nautical miles.
- FF 265: «le vaisseau de douze mille huit cents livres». FF 263/273: «un milliard huit cents millions de milles».
- Cause: the prompt/guidance (nothing tells the model to convert). Troy ounces for gold («l'once») are standard French, so they are fine.

**F2. The show names are translated inconsistently in the identity line (P1, 15 of 67).** MIT has five variants across 8 episodes: «Techniques d'investissement modernes» ×5, «Techniques modernes d'investissement» ×1, «Modern Investing Techniques» ×1, plus «Vous écoutez…». FF is «Frontières fascinantes» twice and «Fascinating Frontiers» 12 times. M&A is «Voici Modèles et Agents» once (248) and «Models and Agents» 7 times. The lead-in also changes between «Ici» / «C'est» / «Voici». The feeds and YouTube titles carry the English brand.
- FPD's signature tool is split 4/4 between «ratio First Principles» and «ratio des premiers principes». It is called «chiffre baguette magique» ×6, «chiffre de la baguette magique» ×2 and «baguette magique» ×2. CLAUDE.md says the tool's name is the "First Principles Ratio".
- Segment names are translated instead («Premiers principes» ×16, «Contrepoint» ×19), so TST says «avec Premiers principes et Contrepoint au menu» while FPD says «Ici First Principles Daily».
- Cause: the prompt (show names are not in KEEP AS-IS).

**F3. Canadian registered-account acronyms are left in English (P1, MIT: T-F-S-A ×18 vs C-E-L-I ×4, R-R-S-P ×3 vs REER ×1).** The French name is said and the English acronym is then attached:
- MIT 242: «compte d'épargne libre d'impôt, le T-F-S-A» and «régime enregistré d'épargne-retraite, le R-R-S-P».
- MIT 242: «l'indice des prix à la consommation, le C-P-I» (should be IPC).
- E-T-F ×10 vs FNB ×1, and A-U-M ×5.
- Env Intel gets Canadian French right («carboneutralité», «Normes canadiennes d'information sur la durabilité»), so the model can do it once it is asked.
- Cause: the prompt (no target locale is named, and no acronym rule is given).

**F4. Calques and faux amis that sound non-native (P1, a few per episode).** The patterns that recur:
- «Je suis Patrick, à Vancouver» ×49, a calque of "I'm Patrick". Natural radio is «Ici Patrick, à Vancouver» or «C'était Patrick, depuis Vancouver».
- «Cet épisode a utilisé une synthèse vocale … de ma voix» (all 67, in 10 wordings: I A / I-A / par I A / par intelligence artificielle).
- «mettre de l'argent réel au travail» ×7 (MIT disclaimer).
- «le vendredi noir» ×3 for Black Friday (M&A 248, MIT 246). In French «vendredi noir» means a disaster or crash day; France says «le Black Friday».
- «baies» for bays ×4: TST 686 «Les baies converties ne reviennent pas d'un claquement de doigts»; also «baies d'assemblage final», «baie de jonction».
- TST 686: «modèles hérités» (legacy), «flotte particulière», «l'économie dépend de savoir si», «un flux preneur baissier», «pack batterie».
- MIT 242: «tester en stress», «plier les coûts», «qui siège sous».
- M&A 248: «harnais d'agents», «vaporiser des micropaiements».
- FF 270: «nommé d'après feu le commandant».
- FPD 178: «Le refuge réglementaire», «porte un multiple de coût».
- TST 681: «Ça s'inscrit dans le point», «c'est le robinet sur combien de».
- Cause: the prompt. "for the ear" does not stop structure-preserving literalism, and the line-for-line rule pushes the model toward English syntax.

**F5. English letter order and elision for AI (P1).** «A I» appears 44× against «I A» 70×. The cases are «le A I cinq», «du A I cinq», «silicium A I cinq» (TST 681/686, where it should be «l'AI5» or «la puce AI5»), «Open A I» and «The Age of A I». «de un» appears 20× without elision («en baisse de un virgule cinq», 12×), where it should be «d'un». Cause: the English TTS script pre-spells «A I», and the overrides cover only xAI.

**F6. English phonetic spellings and raw tickers leak through (P1, low frequency).**
- SpaceX 183: «Ess Pee See Ex a clôturé vendredi». The English TTS script's phonetic spelling passed through, and the English voice will read it as English.
- SpaceX 177: «S P C X». TST 681: «quatre actions SPCX». Most episodes say «S-P-C-X» (11×).
- `SPCX` has an override for ru only.
- Cause: the English source plus a missing fr override.

**F7. Possible spoken-number errors (P0 if confirmed on a listen; recurring).** Whisper hears French compound numbers about ten off. The pattern is too regular to be random noise:
- Years: the script has «deux mille vingt-X» 170× and «deux mille dix-X» 12×. The transcripts contain about 33 years in 2015–2019 (2017 ×15, 2018 ×9). «deux mille vingt-sept» → "2017" in TST 676/681/682/687/688, SpaceX 172, FF 267/271 and M&A 250.
- Episode numbers in the identity line: FF 276 «deux cent soixante-seize» → "épisode 266". TST 688 «six cent quatre-vingt-huit» → "698". SpaceX 184 «cent quatre-vingt-quatre» → "194". FF 273/274/275 → 263/264/265.
- Prices: «soixante-cinq pour cent» → 75, «soixante et un» → 71.
- This could be Whisper. It could also be the English voice clone mangling vingt- and soixante-/quatre-vingt- compounds. Listen to FF 276 at 0:05 and TST 688 at 0:08 before acting. If it is the TTS, the gate cannot catch it (the run is under 40 words).

**F8. Brand names read badly (P2, recurring in the transcripts).** «Full Self-Driving» → "Fall Self Driving" ×4. «Teslarati» → "tesla ratie" ×16. «d'Anthropic» → "d'entropique" ×7. «Ship» → "chip" ×7. «Phys point org» → "fis". English designators are left in place: «Ship 43», «Flight 16», «Super Heavy Booster 24», «Landing Zone 40», «Space Launch Complex 40». «Falcon 9» ×49 against «Falcon neuf» ×4 (FF). Cause: the TTS, plus the prompt keeping proper nouns as-is.

**F9. English URL slug spoken in a French promo (P2, 5 files).** The promo says «postulez sur nerranetwork point com age of A I apply» (TST 678, FF 275, M&A 247, …). An English page path is read aloud to a French listener. It sends them to an English form, and the link does not go through `engine.funnel`. Cause: the English source.

**F10. The disclosure never says the dub is machine-translated (P1, trust; 67/67).** «la sélection éditoriale et l'analyse sont les miennes» is said in a voice clone of a host who did not write or check the French. No French episode mentions a translation («tradu…» appears 0×).

**F11. Formatting (P2).**
- FPD 178 split 23 lines into 45, one sentence per line. That breaks the line-for-line rule; `_warn_on_line_count_drift` only warns.
- `[pause]` is dropped in 11/11 cases (FF ×9, MIT 242), against the prompt's own rule.
- NASA is expanded as «l'Administration nationale de l'aéronautique et de l'espace, ou NASA» ×11 (FF). That follows the English source, but no French broadcaster says it.
- «de NASA» appears ×6 against «la NASA» ×20.
- Model gender is mixed in one sentence in TST 675: «la Model 3, le Model Y». Overall it is «la Model» ×6 vs «le Model» ×3.

## Ranked fixes

1. **Add to `_LANGUAGE_GUIDANCE["fr"]` in `engine/translate.py`** (fixes F1, F3, F4, F5, F11):
```
- Units: convert every imperial unit to metric and round naturally: miles→kilomètres (×1,61), square miles→kilomètres carrés, pounds→kilogrammes, feet/inches→mètres/centimètres, square feet→mètres carrés, °F→°C, mph→km/h. Say "environ" when you round. Never write "milles", "miles", "livres", "pieds" or "pouces" as units. Gold stays in onces.
- Canadian finance: TFSA = CELI, RRSP = REER, ETF = FNB, CPI = IPC, CEO = PDG, AUM = actifs sous gestion. Say the French term and never attach the English acronym.
- Acronyms spelled out with spaces stay letter-spelled in FRENCH order: "A I" → "I A"; AI5 → "la puce AI5". Elide before a vowel: "d'un virgule cinq", "l'I A".
- Never calque: Black Friday = "le Black Friday" (never "vendredi noir"); bay = poste or atelier (never "baie"); legacy = ancien; harness = environnement; stress test = test de résistance; "put money to work" = "investir". "I'm Patrick" = "Ici Patrick".
- Car models are feminine: "la Model Y", "la Model 3" ("la Tesla").
- Say "la NASA". Never expand it into its English long name.
```
2. **Keep the brand names out of translation.** Add to the prompt's KEEP AS-IS list: "Show and segment names stay exactly as in English: Tesla Shorts Time, SpaceX Daily, Fascinating Frontiers, Modern Investing Techniques, First Principles Daily (and its First Principles Ratio), Models and Agents, Environmental Intelligence, Counterpoint, The Age of AI." Better still, pass the names in from the show registry. Pin the lead-in too: "The identity line always reads «Ici <Show>, épisode <n>.»"
3. **Add to `shows/translation_overrides.yaml`:** `SPCX: {fr: "S-P-C-X"}`, `Ess Pee See Ex: {fr: "S-P-C-X"}`, `S P C X: {fr: "S-P-C-X"}`, `Full Self-Driving: {fr: "Full Self-Driving"}`. Test that last one on a listen first; the alternative is «conduite autonome intégrale (F S D)».
4. **Add a post-process regex after the overrides:**
   - `\b(milles?|miles?)( carrés)?\b`, `\b(pieds|pouces)\b` and `\blivres\b` when preceded by a number word: log a warning or count it as a metric. Do not rewrite these silently.
   - `\bde un\b` → `d'un`.
   - `\ble A I\b` → `l'A I`.
   - `\bA I\b` → `I A` only when it is not preceded by "Open" or "of" and not followed by "Magazine".
5. **Rewrite the French disclosure deliberately.** Use one fixed sentence, for example «Cet épisode est une traduction automatique, lue par une version synthétique de ma voix ; la sélection éditoriale et l'analyse de la version originale sont les miennes.» Have it inserted instead of translated. This is landmine #17 territory: get the operator's decision and do an A/B listen.
6. **Before changing anything for F7, listen to FF 276 and TST 688 (identity lines).** If the TTS is dropping «vingt»/«dix», try writing years and episode numbers as digits (e.g. «épisode 276»), which lets the server-side text_normalization read them. Rehearse it on one show first.
7. **Make line-count drift fail the translation** (retry once), not just warn. This would have caught FPD 178. Restate the `[pause]` rule in the fr block.
8. **Drop the URL slug from the AOAI promo for non-English tracks** («postulez sur nerranetwork point com»), and route the link through `engine.funnel`.

## Appendix C: Feeds and metadata

Read-only. I parsed all 44 `*.{fr,ru,es,zh}.rss` feeds plus `finansy_prosto_podcast.rss` and `privet_russian_podcast.rss`, along with the 8 `youtube_videos.{ru,fr}.json` files and `ru/`, `fr/` HTML. **I could not run the enclosure HEAD checks.** The agent proxy returns 403 for audio.nerranetwork.com and nerranetwork.com. Instead I checked enclosures against the records (see "Clean" at the end).

## Clean (no action)
- **Every language feed:** the XML parses, items are newest-first, there are no duplicate GUIDs or titles, and every item is `audio/mpeg` with an OP3 prefix.
- **GUIDs** are `<slug>-<lang>-epNNN-YYYYMMDD` (`engine/language_feeds.py:268`). They are deterministic and stable across rebuilds.
- **Enclosures:** for the Tesla RU feed, every enclosure length equals the track's recorded `bytes` (0 mismatches).
- **Records in the window:** every in-window FR/RU track has `bytes`, a `.<lang>.mp3` URL and `spoken_text_gate: pass`.
- **Episode coverage:** Tesla, SpaceX and FF each have 14 of 14 episodes in FR and RU. FPD, M&A and MIT end on Dec 1, and Env Intel's FR feed ends on Nov 30, as the Dec 1 turn-off intended. No frozen feed grew after its show was turned off.
- **Dub records:** no duplicate `video_id`, and no episode has two `hook_open` Shorts or two longs. The Dec 1 duplicates are gone.
- **Long-form gaps in the dubs come from the publishing policy, not missing records.** `api/youtube_policy.json` has `publish_long_form: False` for RU spacex and tesla and for FR FF. The one unexplained gap is FR Tesla Ep677 and Ep678, which have no long-form although the policy is now True (it may have been False on those days).

## P1: visible English or wrong content

**F1. The language feeds carry no AI disclosure.**
- Evidence: `podcast.ru.rss`, `spacex_podcast.ru.rss` and `fascinating_frontiers_podcast.fr.rss` have 0 disclosure lines across 30 items each. Each item description is one translated sentence and nothing else. The English feed, the RU/FR YouTube dubs (`ru_dub._AI_DISCLOSURE_RU`, `lang_dub` `disclosure=`) and the native RU feeds (`run_show.py:220`) all carry one.
- Code: `engine/language_feeds.py:283-285` only does `desc = track.get("description") or title`.
- Fix: add a per-language disclosure to every item and to the channel description. The disclosure should say that the translation and the voice are AI. The copy already exists: `_AI_DISCLOSURE_RU` and the FR `DUB_LANGUAGES["fr"].disclosure`. The same function should also add a `<link>` to the localized destination (see F4).

**F2. The English boilerplate on Финансы Просто, every episode.**
- Ep095 (guid `fp-ep095-20261207-092529557378`) and Ep094 both carry three English lines:
  - "📝 Full show notes, transcript & sources: read the episode page"
  - "📬 Get the sources and notes by email, free: join the newsletter"
  - "🌐 Part of the Nerra Network — explore every show at nerranetwork.com"
- Code: `engine/publisher.py:251`, `:269`, `:286`. The branch at `:267` already tests `channel != "en"`, but it still writes English. It also links `join.html`, which the comment at `:258` says is the English My Nerra page and not the RU email.
- Already localized in the same description: the Sources line (`engine/show_notes.py:44`), the Chapters label (`engine/audio_chapters.py:217`), the rating ask (`engine/episode_ask.py:79` `_DEFAULT_ASK_RU`) and the disclosure.
- Fix: add a `{en, ru, fr}` label table to `build_show_notes_footer`, in the same pattern as `show_notes.LABELS`. Point the RU email line at the FP signup and not `join.html`.

**F3. The FP date is in English.** Every FP description has `<b>Дата:</b> December 07, 2026`.
- Code: `run_show.py:564`, `today_str = today.strftime("%B %d, %Y")`, which feeds `shows/prompts/fp_digest.txt:8,82`. The same formatting appears in `engine/generator.py:2258`.
- Fix: for `_RUSSIAN_SHOWS`, pass `engine.language_front.date_label(today, "ru")` (gives "7 декабря 2026"). ⚠️ This is a prompt input, so it is an A/B listen per landmine #17.

**F4. The language feeds link the English show page.**
- Every `*.ru.rss` / `*.fr.rss` has `<link>https://nerranetwork.com/tesla.html` (or the show's English page). This is so even though `ru/tesla.html` and `ru/spacex.html` exist and are the funnel's RU destinations (`shows/tesla.yaml` `funnel.destinations.ru`).
- Code: `scripts/build_language_feeds.py:122`, `channel_link=config.publishing.rss_link`.
- Fix: `channel_link=funnel.destination_for(config, channel=lang)`. That resolves to `ru/tesla.html` / `ru/spacex.html` / `fr/index.html` (CLAUDE.md, Nov 3 rule).

**F5. The cached channel titles and descriptions are stale or garbled.** `channel_i18n.json` is dated 2026-06-17 for every show. It never refreshes when the English text changes.
- Code: `engine/language_feeds.py:131` returns the cache whenever there is a `title`.
- Evidence:
  - FF RU title «Увлекательные Frontiers» is half English.
  - Tesla RU «Время коротких выпусков Tesla» and FR «Le Temps des Shorts Tesla» are literal translations that lose the brand (the pun on short-selling). `ru/tesla.html` calls the show "Tesla Shorts Time".
  - FPD FR still describes the «Indice Idiot» (it is the "First Principles Ratio" since Nov 12, in English and in the CLAUDE.md rule).
  - Env Intel FR says «publié tous les deux jours ouvrables» with English «Compliance Brief». RU says «выходит по будням через день … новости contaminated sites и remediation». The show is weekly, on Mondays.
- Fix:
  - Store `source_sha` (a hash of the English title and description) next to the cache entry, and re-translate when it differs.
  - Keep the brand names untranslated, e.g. "Tesla Shorts Time — на русском".
  - Run a one-off refresh of the 11 files.

**F6. Item titles mix "Ep" and the localized prefix.**
- Tesla RU has 8 "Эп." and 6 "Ep". SpaceX RU has 8 "Эп.", 5 "Ep" and 1 "Эп" with no dot. FR is about 12 "Ép." to 2 "Ep" per feed. Example: `tesla-shorts-time-ru-ep687-20261206` «Ep 687: Tesla — NHTSA…».
- Cause: `engine/multilingual.py:339` sends the English `episode_title` "Ep N: …" to `translate_metadata`, and the model translates the prefix only sometimes.
- Fix: strip the prefix with `ru_dub._EP_PREFIX_RE` before translating, and rebuild it with the language's own prefix via `engine.titles.episode_title(prefix=…)`.

**F7. A mistranslation that changes the fact.**
- SpaceX RU Ep179 (`spacex-ru-ep179-20261201`) says «стыковку Starship … сократить время стыковки». The English means stacking (ship on booster); «стыковка» is docking. FR has it right («empilement»).
- Calques from a native read: «Двойные потоки Starship» (Ep182), «Флот Cybercab» (Ep684; «автопарк» is the word), FR «La Coast Guard autorise…» (Ep181; «la Garde côtière américaine»).
- Fix: add a glossary of the network's recurring terms to `translate_metadata` and `translate_script`. Examples: stacking=«установка корабля на ускоритель», fleet=«автопарк», Coast Guard=«Береговая охрана»/«Garde côtière».

**F8. Привет, Русский! is half Russian, half English, and ships planning text and a grammar error.** The audience is English speakers.
- Titles: «Выпуск 81: Today we step into a Russian shop to learn the everyday words that help you ask for…», and the same for Ep78-80. The prefix comes from `run_show.py:6378`.
- Labels: «Главы:» and «Дисклеймер об ИИ: …» (`run_show.py:220`, `:380`) sit around English chapters, an English ask and an English footer.
- Planning text: the description carries «Привет, Русский! — Episode Plan» (Ep078-080). The header is reproduced from `shows/prompts/privet_russian_digest.txt:7,30`, which is the format-template trap CLAUDE.md warns about.
- Grammar: Ep079 (2026-11-23) teaches «Этот яблоко очень вкусный». It should be «Это яблоко очень вкусное». The spoken script was correct («Этот хлеб очень вкусный»), so only the written notes and blog are wrong.
- `privet_russian_podcast.rss` is `<language>ru` while its channel description opens in English.
- Fix:
  - Decide the show's surface language once. For an English-learner show that means "Episode N", English labels and an English disclosure, keeping `rss_language: ru` only if Apple shelving needs it.
  - Delete the "Episode Plan" header from the prompt by shape.
  - Add an issued correction for Ep079 (`engine/corrections.py`).

**F9. The dub Short titles carry Whisper garbles and broken brand names.** The non-hook "filled" Short titles in the window come from the dub's own Whisper speech, via `ru_dub._window_short_headline` → `translate.headline_from_excerpt`.
- `headline_from_excerpt` returns at `engine/translate.py:445` without `restore_brand_names`.
- `_BRAND_RESTORES` (`translate.py:502`) knows only the Latin "Grog".
- Shipped examples:
  - SpaceX RU: «Coda теперь выходит как Грог Билд» (Ep179), «SpaceX купила Кюрсор … ГРОГ-БИЛД» (Ep183), «Норthrop Grumman: Сыгнуз-XL» (mixed alphabets, Ep176), «радиатора Старлинг» (Ep175), «бустер B-1882» (it is B1082).
  - FF RU: «Пары Аксида Титана», «Аппарат … 40-9 лет полёта».
  - FF FR: «La NASA note que curiositie photographie la bute stratifiée Tolwaka».
  - Tesla FR: «233 et 100 000 satellites sont exigés d'ici 2035» (an off-show fragment).
- Fix:
  - (a) Apply `restore_brand_names` in `headline_from_excerpt`, and add the Cyrillic forms: Грог→Grok, Старлинг→Starlink, Фалкон→Falcon, старшип→Starship, Кюрсор→Cursor.
  - (b) Better: align the Whisper window with the translated script we SENT (the text the spoken-text gate already compares) and write the headline from the script text. Then proper nouns come from our own text and not from a transcription.
  - (c) Refuse a title that has mixed-alphabet tokens.

**F10. A Short title clipped mid-phrase with no marker.**
- Tesla FR Ep681 long: «…3 400 milliards de dollars entièrement en…». Its Short (`Dvta9rucJ2k`): «…entièrement en #Shorts».
- Code: `engine/lang_dub.py:207-210` and `engine/ru_dub.py:534-537` strip the "…" and then take the `keep_whole_if_fits` path, which skips `_clause_trim`.
- Fix: when the long title ended in "…", always run `_clause_trim`.

## P1 on the site

**F11. The `fr/index.html` page chrome is entirely English.**
- Text on the page: "Skip to content", "Shows", "Find your show", "Hosted by Mira", "Browse by topic", "How to Listen", "Privacy Policy", "© 2026 Nerra Network. All shows independently produced.", plus the whole cookie banner ("Cookies on Nerra", the consent paragraph, "Accept all", "Reject all").
- The footer tagline is "Feed your curiosity, not your anxiety." (`NETWORK_TAGLINE_FR` exists, `generate_html.py:7663`).
- Code: `templates/base.html.j2:210` `_is_ru = page_lang == 'ru'`. It is a two-way ru/en dictionary (`:203-270`) with no FR branch.
- Fix: make the dictionary language-keyed `{en, ru, fr}`, with the FR strings hand-written as `_LANGUAGE_HUB_COPY` is.

**F12. English that is hard-coded on every RU page** (`ru/index.html`, `ru/finansy-prosto.html`, `ru/tesla.html`, …). None of these lines goes through the dictionary.
- `base.html.j2:703-705` and `:751-753`: "Or start Nerra Personal →", "Your account →", "Sign in →".
- `:763` and `:768`: "Get the Nerra app", "Free. Today's stories, your shows and the player on your home screen, in one tap.", "Add to Home Screen".
- `:777-778`: "Support the network", "Get the app".
- `:362`: aria-label "Search all episodes across the network".
- `:617`: "Tesla Shorts Time on Apple Podcasts".
- `:502`, `:516`: "Join" (`t.get('nav_join','Join')` has no RU key).

**F13. The Финансы Просто show page has English body text.**
- In `templates/show_page.html.j2`:
  - `:911` "About {{show_name}}" (renders "About Финансы Просто").
  - `:929` "Who makes this" and the English creator bio.
  - `:935` "About the network".
  - `:937` "How we use AI, in detail".
  - `:1123` "Read in-depth articles from recent episodes."
  - `:1137` "Read article →".
- In `generate_html.py:1368`, the `related_reason` is English, and it recommends the English-learner show to the Russian audience: "If you enjoy Финансы Просто, you might also like Привет, Русский! — learn Russian through fun, themed episodes."
- Fix: route these strings through the same `t` dictionary, and write a Russian `related_reason`, or drop the PR cross-promotion on FP.

## P2: polish

- **P2-1. Clipped item titles.** About 35% of the in-window language-feed titles end on "…", often on a dangling word ("…offrant aux…", "…de…", "…давая…"). Examples: FPD FR 8 of 8, MIT FR 8 of 8. The cut itself is correct (`clip_words` with `PODCAST_EPISODE_TITLE_MAX`, `language_feeds.py:281`); the problem is that the translations run long. Fix: ask `translate_metadata` for a title of 90 characters or less, or build the title from `fit_first_clause`. Do not clip it locally.
- **P2-2. Item descriptions don't match the title.** In Tesla RU/FR Ep686, Ep680 and Ep678, the description is about a different story from the title. Ep686 is titled Supercharger but its description is about Optimus at Battersea. Cause: `multilingual.english_hook()` (`engine/multilingual.py:82`) is the digest hook, while the title is `episode_title`. The English feed has the same split, so the cause is upstream.
- **P2-3. Frozen feeds say nothing to subscribers.** These feeds are frozen and have no notice and no `<itunes:complete>`:
  - every ES feed (June 17-19),
  - every ZH feed (Oct 8),
  - RU for env_intel, FPD, M&A, MAB, omni_view, planetterrian and UC (June 18),
  - FR for MAB, omni_view, planetterrian and UC (June 18),
  - FR for env_intel (Nov 30), and FR for FPD, M&A and MIT plus RU for MIT (Dec 1).

  Their channel descriptions still promise a daily show. Fix: when `multilingual.enabled: false`, add a one-line note to the channel description in the feed's language ("Ce flux n'est plus mis à jour — l'émission continue en anglais : <link>"). Optionally add `itunes:complete`, which is removable when a show is turned back on.
- **P2-4. English hashtags on the dub descriptions.** `ru_dub._hashtags` (`engine/ru_dub.py:239`), which `lang_dub.py:169` reuses, makes English hashtags from YAML `keywords`. FF's RU/FR descriptions therefore end with "#Space #Astronomy #Astronaut". Fix: use a per-language keyword list, or keep only brand tags.
- **P2-6. English Privet hooks on the RU hub.** `ru/index.html` leads several cards with English Privet hooks ("Let's unlock mouthwatering Russian food words…"). `engine/language_front.py:173` treats the show as native Russian. Consider excluding a show whose hooks are English from the RU hub ranking.
- **P2-7. A future-dated source on an FP episode** (outside the translation scope, but in a Russian feed). FP Ep093 (Nov 23) cites `bankofcanada.ca/2027/12/interest-rate-announcement-december-8-2027/`, and the text says «Сегодня Bank of Canada публикует…». This is worth a claims check.

## Appendix D: Russian dubs, Nov 10 to 23

Read-only. Source: `origin/main` (TST 661-674, SpaceX 157-171 incl. the two 3,000-word specials 158/163, FF 249-262).
That is **43 `.ru.txt` scripts** (not ~28), each with `_tts.txt` and `.ru_transcript.txt`. All 43 were scanned
by script. I read these in full against the English: TST 664, 670; SpaceX 165, 169, 171; FF 252, 255; and the
identity, promo and sign-off lines in all 43. Baseline for "already known / pending fix" is
`/mnt/project-files/translated-shows-2026-12-08/findings.md` plus the branch `origin/claude/project-thread-lden4x`
(`engine/translate.py`, `shows/translation_overrides.yaml`), which I read to see what the fix actually covers.

## Summary of counts

| Problem | Window count | Known before? | Pending fix covers? |
|---|---|---|---|
| Line alignment (non-blank line count = English) | 43/43 aligned | yes (F5) | n/a |
| Dropped or added sentences (line-level length ratio 0.69-2.0, every outlier checked) | 0 | yes | n/a |
| Identity line not in canonical form | 31/43 (5 shapes; show name 6 ways) | F3 | **yes** (`localize_fixed_lines`) |
| AI disclosure wording | 43/43 drift, ~12 wordings, 4 truncated «…анализ мои.» | F3 | **yes** (`DUB_DISCLOSURE`) |
| Override bug, «Not A Тесла App», «Drive Тесла Canada», «Тесла Energy/Motors/Charging/North/Bot/Shop/Model/Optimus/Assisted Driving» | 13 hits in 5 files | F1 | **yes** (`_inside_latin_name`) |
| **NEW: Latin vs Cyrillic chosen per EPISODE, bimodally** | 29 files have **0** Latin tokens, 12 have 50-107 | partly (F2) | **partly** (rule yes, brand overrides no) |
| **NEW: imperial units never converted** | ~40 in 21 files, 0 converted | FR only | **no** (FR rule only) |
| **NEW: cross-promo sends RU listeners to English-only shows** | ~30 of 33 promo slots | no | **no** |
| **NEW: spoken URL paths transliterated** («…точка ком джойн / галери / эйдж оф эй-ай эплай / старт хир») | ~30 in ~25 files | no | **no** |
| **NEW: "sits / carried / covers / coverage" calques** | ~16 «сидит/сидят», ~8 «покрытие» (coverage), 6 «который вынес/привёл/передал» | no | **no** |
| **NEW: stock close preposition** «закрылась на сто…» (reads as "by") / «по триста…» | 10 «на/по + число» vs 4 «на отметке» | no | **no** |
| **NEW: car-model letters** (Model Y = Игрек 17 / Уай 12 / Latin 12) | 41 mentions, 3 forms | no | **no** |
| **NEW: Semi → «Семи»** (homograph of «семи», "of seven") | 11 | no | **no** |
| **NEW: software versions** (FSD 14.3 → «четырнадцать и три десятых»; build year «двадцать двадцать шесть» vs «две тысячи двадцать шесть») | 1 + 2/5 | no | **no** (the decimal rule may make it worse) |
| **NEW: generic "you" → «ты»** in an otherwise «вы» show | 5 (SpaceX 158, 164, 168, 169) | no | **no** |
| **NEW: listen-check, possible TTS-skipped spans** | 2 (FF 250, SpaceX 161) | no | n/a |
| Decimals wrong agreement / mixed style | 8 wrong; style «целых» 64 vs «N и M десятых» ~33 | F6 | **yes** (rule added) |
| Known boilerplate calques | «вас прикроет» 12, «место в вашей ленте» 15, «Без/Никакого давления» 11, «острый брифинг» 10, «приходит к вам от» 11, «любопытными без шума» 14 | F4 | **partly** (prompt names them; promo lines are not fixed text) |
| «Я Patrick» / Latin host name | 1 (SpaceX 169) + «Это был Fascinating Frontiers» (FF 252) | F2 | **yes** (override `Patrick`) |
| Site name variants | нерранетворк 37+, нерранетвёрк 12, Latin "nerranetwork" 2 | F2 | **partly** (prompt line, no normaliser) |
| `[pause]` dropped (FF English carries one) | 7/7 FF files | FR only | no |

Bottom line: the translations are faithful. No sentence was dropped or invented, numbers in the ticker lines are
all correct, and meaning reversals are rare. The new problems are mostly **policy gaps**: things the prompt never
decides for Russian (units, brand script, promo content, URLs, model letters), so the model decides differently
each day.

---

## New problem types

### N1. Brand script flips per episode, and the pending fix does not pin it (P1)
- Latin tokens per file are bimodal: **29 files contain zero Latin characters** and **12 contain 50-107**
  (TST 663: 107, TST 667: 77, FF 252: 71, SpaceX 165: 69, FF 256: 67, SpaceX 167: 65, TST 664: 65, SpaceX 169: 63,
  TST 668: 61, SpaceX 160: 55, FF 259: 50). So the model picks a mode for the whole episode, not per word.
- Window totals: Starship 20 Latin / Старшип 61; Starlink 7 / Старлинк 50; Cybercab 15 / Киберкаб 38;
  Falcon 11 / Фалкон 13 / Фалькон 10; Dragon 6 / Драгон 11; Optimus 12 / Оптимус 11; Spotify 9 / Спотифай 23;
  Apple Podcasts 9 / Эпл (Эппл) Подкастс 9; FSD: ФСД 18, Эф-Эс-Ди 13, эф эс ди 6, «Полный автопилот/автовождение/
  автопилотирование» 6, Full Self-Driving 3.
- Latin person names break declension: SpaceX 169:49 «В засекреченном обращении к Clayton Himes заявил…» (the
  listener cannot hear that Clayton is the addressee and Himes the subject); «Конгрессмен Jim Himes», «Garrett
  Reisman», «Katie Spicer», «Michael Gernhardt», «Pasquale Pillitteri».
- X handle TSLAming is said 5 ways in 9 episodes: TSLAming (TST 664, 667, 668), «Тисламинг» (661, 665, 674),
  «ТСЛАминг» (666, 669), «Ти-Эс-Эл-Эйминг» (671).
- **Pending fix:** the RU guidance now says people's names go in Cyrillic (good) and "company and product brands
  follow the overrides above; one spelling per name for the whole script". But the branch's YAML adds only show
  names, Space X, TSLA/SPCX spaced forms and Patrick. The brand list that findings.md recommended (Starlink,
  Starship, Super Heavy, Falcon, Optimus, Cybercab, Cybertruck, FSD, Grok, Apple Podcasts, Spotify, NASDAQ) **was not
  added**, so "one spelling for the whole script" is still compatible with a different spelling each day.
  Note also that `restore_brand_names` forces titles back to Latin (Грог → Grok, Старлинг → Starlink), the
  opposite direction from the scripts. Pick one direction per surface.

### N2. Imperial units are never converted in Russian (P1)
- About 40 imperial units in 21 of 43 files; **0 of 38** English lines with miles/pounds/feet/acres/mph were converted.
- Examples: TST 664:57 «BMW … выставляет третью серию на пятьсот шестьдесят шесть миль»; TST 670:141
  «пересекла разделительную полосу на семидесяти четырёх милях в час»; SpaceX 166:9 «больше шести тысяч трёхсот
  фунтов груза»; FF 259:73 «одиннадцать тысяч фунтов научных материалов»; SpaceX 165:31 «больше девяноста шести
  акров»; TST 661:49 «свыше шестисот миль».
- To a Russian ear «фунт» is a currency first, and «миль в час» means nothing intuitively. The episodes already use
  metric where the English did (28 «километр»), so the same show mixes systems (SpaceX 169: miles-free engineering
  segment, «тысячи фунтов» in the hook).
- **Pending fix:** adds a conversion rule for **French only**. RU needs the same line.

### N3. Network promo points Russian listeners at English-only shows (P1, product)
- 33 promo slots in the window name a sister show; about 30 of them have no Russian version: Omni View Top World
  News 4, AI Chips and Data Centres Daily 3, Planetterrian Daily 3, Environmental Intelligence 3, Peptides Weekly 2,
  Longevity Weekly 2, Prediction Markets 2, Collingwood Weekly 2, The DP Pod 2, Offshore North 2, and others. Only
  Tesla Shorts Time and Fascinating Frontiers (3 slots) exist in Russian.
- The rendering is also unstable: «Пептайдс Уикли», «Коллингвуд Уикли — неделя вокруг южного Джорджиан-Бей»
  (FF 255), "Longevity Weekly вас прикроет" (FF 252, Latin), «Чипы искусственного интеллекта и дата-центры
  ежедневно» (SpaceX 171, the show name translated word for word), "The Do Positive Pod" (SpaceX 169, Latin).
- Cause: the promo line is English content translated line for line. It is not a translation fault, and no prompt
  rule can fix it. **Fix in code**: in `localize_fixed_lines`, swap the English promo line for a fixed RU line that
  names a Russian-available show (the other two dubs, Финансы Просто, Привет, Русский!) or the RU hub, the same way
  the disclosure is swapped.

### N4. Spoken URL paths are transliterated English (P2)
- «нерранетворк точка ком джойн» (6), «…галери — без роялти по лицензии Криейтив Коммонс» (6, garbled by Whisper as
  «галорий безрой алтипа»), «…эйдж оф эй-ай эплай» (3), «…старт хир / старт хиэ» (2; SpaceX 163 does better: «раздел
  «начните здесь»»), «…зе-ди-пи-под» (3) and «зедппипод» (1), «…топикс», «…дата», «…мира», «…нерра дейли».
- With no «слэш» (the English says none either), a Russian listener cannot type these, and they lead to English pages.
- Fix: the same fixed-line swap as N3. The promo or URL line in a dub names only the domain, or the RU hub. Also
  add a post-process normaliser for «н[еэ]рран[еэ]тв[её]рк» → «нерранетворк» (findings recommended it; it is not on the branch).

### N5. "Attribution and copula" calques: sits, carried, covers, coverage (P2)
- «сидит/сидят» for English "sits" as a copula: about 16 in 14 files. SpaceX 162:83 «На ленте Эс-Пи-Си-Экс сидел чуть
  ниже» ("the tape" and "sat" in one); SpaceX 167:59 «…с наземной турбины сидит примерно на нуле целых двух…»;
  SpaceX 166:57 «инженерная правда сидит в плитках»; TST 664:163 «Ожидания водителей сидят по одну сторону».
- «покрытие» for news "coverage": TST 664:37 «Этот рассказ взят из покрытия Motor1» (покрытие = coating).
- "carried / drawn from" → «в блоге, который вынес The Globe and Mail» (TST 664:67), «в комментариях, которые передал
  Футунн» (TST 670:89).
- "That covers everything" → «Это покрывает всё…» (SpaceX 158:153).
- "stacks/sits against" → «Рыночная капитализация Теслы … стоит напротив операционного масштаба BYD» (TST 664:49).
- "grounding of the fleets" → «затяжная посадка на землю флотов Falcon или Starship» (SpaceX 165:73). In Russian
  that sounds like the rockets physically landing; it should be «приостановка полётов».
- "Following the long arcs?" → «Следите за длинными дугами?» (3 files). "New to the network?" → «Впервые в сети?»
  (reads as "new to the internet?").
- "glass-roof redesign" → «переработка стеклянной крыши» (TST 661:5, переработка = recycling).
- "pad turnaround" → «оборот стартовой площадки» (SpaceX 171:1); "host galaxy" → «хозяйку квазара» (FF 255:35);
  "Cosmic Deep Dive" → «Космическое глубокое погружение» (FF 255). «глубокий разбор/погружение» is 16 in 14 files.
- "FSD v15 claims…" → «Эф эс ди версии пятнадцать заявляет…» (TST 673:1; software as the speaker).
- «в режиме круглосуточно» (TST 670:97, ungrammatical; «в круглосуточном режиме»).
- Many of these mirror stilted English ("sits against", "carried by", "The piece locates BYD's strain in…"). Part of the fix is
  English-side. The RU guidance should still list them by shape.

### N6. Stock close: the preposition changes the meaning (P2, ⚠️ every TST/SpaceX episode)
- «Эс-Пи-Си-Экс закрылась на сто сорок три доллара пятьдесят центов» (SpaceX 167:63) and «закрылась в пятницу на сто
  двадцать семь долларов…» (SpaceX 170:75): «на + accusative» reads as "fell or rose BY $143". 10 sign-offs use
  «на/по + number»; only 4 use the unambiguous «на отметке …». «закрылась по триста…» is colloquial.
- The ticker's gender also flips: Эс-Пи-Си-Экс masculine 9, feminine 4. Спейс-Экс is feminine 24 and masculine 4
  (SpaceX 165, 171).
- Fix: the ticker line is formulaic. Either pin «закрылась на отметке N» in the guidance, or treat the close
  sentence as a fixed line with the number rendered in code.

### N7. Model letters and the Semi (P2)
- Model Y: «Модель Игрек» 17, «Модель Уай» 12, "Model Y" 12. Model 3: «Модель Три» 9, "Model 3" 5. TST 670 is all
  «Уай» and TST 673 all «Игрек», so a regular listener hears both.
- "Semi" → «Семи» 11 times (TST 662:23 «первый Тесла Семи»; TST 670:119 «растущий парк Семи»). By ear that is the
  genitive of «семь»: "the fleet of seven". Use «тягач Тесла Семи» on first mention, or «Тесла Семи (седельный тягач)».
- Fix: add override entries Model Y/3/S/X and Semi, with one chosen reading each. Since findings.md's own
  `_inside_latin_name` keeps "Tesla Model Y" in Latin, the entry has to be the full "Model Y" key.

### N8. Software versions read as decimals (P2)
- TST 673:103 «эф эс ди версии четырнадцать и три десятых» (English "fourteen point three"). Elsewhere it is
  «четырнадцать точка три» (TST 672:7). The pending rule "decimals always «N целых M десятых»" would push more
  version numbers into that form unless the rule excludes them.
- The build year is read both ways: «двадцать двадцать шесть точка сорок четыре точка один» (TST 664:7, TST 670:111) and
  «две тысячи двадцать шесть точка…» (TST 662, 669, 672).
- Add to guidance: a version, build or standard number (14.3, 2026.44.1, IEEE 2030.5) is read with «точка» between
  parts and never as a fraction. The first part of a build is «две тысячи двадцать шесть».

### N9. «ты» for the generic English "you" (P3)
- SpaceX 158:65 «конструкция, которую ты возишь»; SpaceX 164:69 «Потеряй одну камеру … и у тебя всё ещё…»;
  SpaceX 168:57; SpaceX 169:69 «Взмахни волшебной палочкой — и ты платишь…». The same scripts address the listener as
  «вы». Generic "you" should be impersonal («если потерять одну камеру…») or «вы».

### N10. Listen-checks: two spans missing from the transcript (no insertions found)
- No transcript contains words that are absent from its script, so there is no landmine-#25-class insertion.
- **FF 250, lines 21-23**: the transcript runs «…самой древней паре компактных квазаров… Система, которая | как две
  активно питающиеся черные дыры набрали…». About 16 words are absent («сформировалась всего через девятьсот миллионов
  лет после Большого взрыва. Ни одна нынешняя теоретическая модель не объясняет»), right after the unpronounceable
  «Наповаваэнакаулуа». Either the TTS skipped them (the key fact is lost) or Whisper dropped a segment. Listen at about
  the 2:30 mark.
- **SpaceX 161, line 41**: «как «Шип сорок два» поднимают и перевозят на стартовый стол: верхняя ступень» (11 words) is
  absent. Same two possibilities.
- Everything else in the diff is Whisper writing digits or Latin back (NROL, NGC, FSD, 2026.39.100).
- Suggestion: the RU gate (shadow) measures `longest_unmatched_run` on insertions only. A "longest script run
  missing from the transcript" metric would surface these two.

### N11. Small, one-off
- "dot" said as «точка» about 20 times and «дот» 5 times («Физ-дот-орг», «Спейс-дот-ком»). Outlets with a number
  get it translated: «Ло триста шестьдесят» (Law360, TST 669:53).
- Two barge renderings: «Конечно, я всё ещё люблю тебя» (SpaceX 157, 170) and Latin "Of Course I Still Love You"
  (SpaceX 169).
- B-numbers: «Бэ одна тысяча девяносто семь» (SpaceX 171) vs «Би тысяча сто» (SpaceX 169). The pending designator
  rule names ship and booster numbers but not B-serials; add the shape.
- `x A I` (spaced, 4 in the English) and `SpaceXAI` (2) have no override. The model coped this time («Экс-Эй-Ай»,
  «Спейс-Экс-Эй-Ай»), but it is the same spaced-key gap the fix closed for Space X/TSLA.

---

## Recurring problems: counts for this window

1. **Identity line** (F3): only 12 of 43 match «Это «X», выпуск <ordinal>». Variants are выпуск+cardinal 19,
   эпизод 10, number-before-выпуск 7, and unquoted or Latin names 8 («Fascinating Frontiers» ×3,
   «Фасцинейтинг Фронтиерс» ×1, «Тесла шортс тайм» ×1). Covered by the fix.
2. **Disclosure** (F3): about 12 wordings. «искусственным интеллектом» is most common; others are «нейросетью» ×5,
   «на искусственном интеллекте» ×4, «с помощью (ИИ|…)» ×4, «ИИ-синтез», «синтез ИИ», «Этот выпуск использовал синтез
   искусственного интеллекта моего голоса» (TST 673), and «отбор и анализ редакционные, они мои» (SpaceX 158). Four end
   «…мои.» (FF 262, SpaceX 157, TST 663). Covered.
3. **Override bug** (F1): 13 hits in TST 663, 664, 668, SpaceX 169. Covered. Note that NASA has the same shape:
   «НАСА Spaceflight» (SpaceX 165:59), now protected by `_inside_latin_name`.
4. **Boilerplate calques** (F4): counts are in the table. They are named in the new guidance, but promo lines are
   still free translation every day. N3's fixed-line swap would remove the whole class.
5. **Decimals** (F6): wrong agreement 8: «два целых …» ×3 (TST 663:73, 668:155, 671:101), «один и восемь десятых»
   ×2 (TST 665, 667), «один и четыре десятых миллиарда» (TST 674:33), «три и одна десятая миллиарда» (TST 674:29),
   «одной и одной десятой» (TST 673:23). Covered by the new rule. Watch N8.
6. **Host and site** (F2): «Я Patrick» ×1, «С вами Патрик» ×3 vs «Я Патрик» ×36. Covered. нерранетвёрк ×12: not
   covered (no normaliser on the branch).
7. **Segment names** (F2): «Контрпункт» 8 / «Контрапункт» 5; «Первые принципы» 10 / "First Principles" 1. Not in
   the branch's overrides (findings recommended Counterpoint and First Principles). Not covered.
8. **`[pause]` dropped**: 7 of 7 FF English scripts carry one; 0 survive in RU. Harmless if the dub TTS
   ignores tags. Confirm that is intended.

---

## Suggested fixes (by shape; no edits made)

**engine/translate.py `_LANGUAGE_GUIDANCE["ru"]`, add:**
1. Units: convert imperial units to metric and round naturally (miles → километры, mph → км/ч, pounds → килограммы
   or тонны, feet and inches → метры, acres → гектары, °F → °C), using «около» when rounding. Never leave «миль»,
   «фунтов», «футов», «акров». (This mirrors the FR rule already on the branch.)
2. Versions: a software build, version or standard number is read part by part with «точка» and is never a fraction.
   A leading year is «две тысячи двадцать шесть». Make this an explicit exception to the new decimals line.
3. Register: the English generic "you" becomes an impersonal construction or «вы», never «ты».
4. Calques by shape: English "sits/sat" used as "is/was" (say the verb that fits: «находится», «составляет»,
   «торговалась»); "coverage" = «материал/репортаж», never «покрытие»; "carried by / drawn from" (an outlet) =
   «опубликовал / по данным»; "that covers" = «вот и всё»; "grounding" = «приостановка полётов»; "host galaxy" =
   «родительская галактика»; "turnaround" = «время подготовки между пусками»; "deep dive" = «подробный разбор»;
   "long arcs" = «долгие сюжеты»; "new to the network" = «впервые у нас»; a product never "claims"; the company does.
5. Stock close: «закрылась на отметке N долларов M центов»; never «закрылась на N» (that reads as a change).
6. One script mode per network, not per episode: state it outright (for example, "brands and products in
   Cyrillic as listed in the overrides; an outlet whose name is several English words is said in Cyrillic
   transliteration, the same way every time").

**shows/translation_overrides.yaml (ru), add** (longest keys first; the keys must match the English TTS spelling):
- The brand list findings.md already proposed but the branch did not carry: Starlink, Starship, Starshield, Super
  Heavy, Falcon 9 / Falcon Heavy / Falcon (choose «Фалкон» or «Фалькон»: both appear 10+ times), Dragon (Драгон),
  Optimus, Cybercab, Cybertruck, F S D, Grok, Apple Podcasts, Spotify, Teslarati, Not A Tesla App, Drive Tesla
  Canada, Counterpoint, First Principles, Nerra Network.
- New: Model Y / Model 3 / Model S / Model X (one reading, e.g. «Модель Игрек» or «Модель Уай»; decide once), Semi
  («тягач Семи»), TSLAming («Тисламинг» is the majority), x A I and SpaceXAI («Экс-Эй-Ай», «Спейс-Экс-Эй-Ай»),
  Of Course I Still Love You (pick one), NASA Spaceflight / NASASpaceflight («НАСАСпейсфлайт»).

**engine/translate.py code (same mechanism as `localize_fixed_lines`):**
- Treat the network promo line and the URL line as fixed lines in dubs: replace the translated promo with a RU line
  that names only Russian-available shows or the RU hub, with the domain only (N3, N4).
- Add the `н[еэ]рран[еэ]тв[её]рк` → `нерранетворк` normaliser after overrides.

**Gate (shadow):** add a "longest script run absent from the transcript" figure next to `longest_unmatched_run`,
and listen to FF 250 (line 21) and SpaceX 161 (line 41) to calibrate it (N10).

**English-side, inherited by the dub:** "sits against", "carried by", "The piece locates…", "Following the long
arcs?" and spoken URL paths with no "slash" are English script habits. The dub makes them worse, but they start
upstream.

## Not checked
- The RU YouTube and feed titles (`summaries_*.json → translations.ru`) for this window. Scope was scripts.
- Audio itself. N10 and the ФСД/«Семи» readings need a listen. Whisper wrote ФСД back 22 times and FSD 19 times,
  so I cannot tell from the transcript how the voice said it.

## Appendix E: French dubs, Nov 10 to 23

Read-only. No API calls. Source: `origin/main` @ da8ef36a. Pending fix compared against:
`origin/claude/project-thread-lden4x` (`engine/translate.py` FR guidance, `localize_fixed_lines`,
`DUB_DISCLOSURE`, line-count retry, `shows/translation_overrides.yaml`).

## 1. Summary counts

- **Corpus:** 87 FR scripts, each with `.fr_transcript.txt` and the English `_tts.txt`.
  - TST 661–674 (14), SpaceX 157–171 (15), FF 249–262 (14), MIT 227–240 (14), FPD 157–170 (14), M&A 230–243 (14), EI 077–078 (2).
- **Read closely against the English:**
  - In full: TST 670 (80 lines), MIT 233 (46), FPD 165 (40), EI 078 (19).
  - In part: SpaceX 163 (lines 1–69), M&A 238 (1–69), FF 257 (1–59), FPD 167 (drift case).
  - All 87 files were scanned by script: identity and disclosure lines, units, acronyms, decimals, elision, calques, line alignment, and script-vs-transcript numbers.
- **Overall:** the French is fluent and faithful.
  - No sentence was dropped or invented. On aligned files the line-level word ratio is 0.67–2.4, and every extreme is a short identity line.
  - Billion→milliard is right throughout.
  - The FR spoken-text gate passes 87/87 in enforce mode (opening_match min 0.50 on M&A 230; longest unmatched run 20 on TST 668).
- **Line drift:** 1/87 (FPD 167, 34→33). The cause is the English script, not the translator (N8).
- **New problem types:** 10 (section 2).
- **Recurring types from the Nov 24–Dec 8 review:** 14, counted for this window in section 3.

## 2. New problem types (not in the Dec 8 findings)

**N1. Spoken numbers: the published French captions are wrong even where the audio may be right (P1).**
- The French YouTube long-form gets its CC track from the Whisper transcript (`engine/lang_dub.py:587-606`, `transcript_to_srt(tr_json…)`). That transcript is faster-whisper **"base"** (`engine/config.py:290`).
- What the window's transcripts show:
  - **Identity line:** the episode number is wrong in 18 of 84 readable cases.
    - All nine of TST 661–669: «six cent soixante-et-un» → "épisode 671", and so on.
    - FPD 162/163/164 → 172/173/174.
    - SpaceX 167 → 177; SpaceX 171 «cent soixante et onze» → 161.
    - MIT 229 «deux cent vingt-neuf» → 299. EI 077 → 67. FF 256 → 250.
  - **Years** are heard ten low: 2026→2016 ×14, 2027→2017 ×16, 2029→2019 ×6, 2028→2018/2021 ×4. That is about 40 of roughly 200 year mentions.
  - **Prices:** TST 670 l.157 «trois cent quatre-vingt-trois dollars et soixante-douze cents, en hausse de trois dollars et soixante et un cents» → "393$ et 72$, en hausse de 3$ et 71$". Also «soixante-quatorze miles» → "64".
- **Whisper or voice?** The evidence leans to Whisper.
  - The errors run ±10, in both directions, on vingt / soixante / quatre-vingt compounds.
  - The same audio gets other compounds right: TST 667 «vingt-sept miles» → 27, «deux mille vingt-sept» → 2027.
  - Whisper "base" is weak on French numerals.
  - It cannot be settled without the MP3s. Listen to TST 661 at about 0:06 and the TST 670 closing price.
- **The gate cannot see this.** An error of under 40 words passes.
- **Either way, the CC track and the dub Short titles (`headline_from_excerpt`) inherit it.**
- **Not covered by the pending fix.**

**N2. «milles» is a homophone of «mille» (P1; this raises the severity of the known units finding).**
- TST 666 l.9: «un zéro à soixante milles à l'heure». The transcript reads "0 à 60 000 à l'heure". A French ear hears *sixty thousand*.
- The same applies to «trois cent vingt et un milles» and similar.
- The English "zero to sixty" idiom also means nothing in French. It should be «de 0 à 100 km/h».
- The pending units rule covers miles, pounds, feet and inches. It does not cover **acres** (5: SpaceX 160 and 165, TST 661 and 665), **gallons** (FPD 167) or the 0–60 idiom.

**N3. Two-digit decimals read digit by digit (P1 for MIT; 66 cases in 19 files, plus 19 cases with three or more digits).**
- Examples:
  - MIT 227 l.13 «huit virgule six huit pour cent» (8,68 %).
  - MIT 227 l.21 «cinq virgule cinq un pour cent».
  - M&A 238 l.57 «quatre-vingt-trois virgule un neuf pour cent».
  - FF 257 l.51 «zéro virgule cinq neuf fois».
- MIT has 28 such percentages across 7 of its 14 episodes.
- The same shows also use the French form 90 times. MIT 233 l.13 has «huit virgule dix-huit», «douze virgule trente-quatre». So the habit is inconsistent, not a choice.
- French radio says «huit virgule soixante-huit». The English source's "point six eight" is copied.
- **Not covered.**

**N4. «le Ship» as a common noun, and booster/propulseur mixed (P2, SpaceX/FF/TST).**
- «le Ship» ×59, «du Ship» ×29, «un Ship» ×18, «au Ship» ×2, out of 149 "Ship" tokens.
- Examples: SpaceX 163 l.1 «Starship vol quinze a capturé le Ship quarante-deux», and «Super Heavy Booster vingt-deux» (l.15).
- «booster» ×65 against «propulseur» ×69, sometimes within one episode.
- «pieds d'atterrissage» (SpaceX 163 l.57, l.61) should be «jambes d'atterrissage».
- The Dec 8 review noted designators and "Ship"→"chip" in Whisper, but not the noun.
- **Not covered.** The RU block got a designator rule; FR did not.

**N5. Promo boilerplate calques (P2, about 1 in 4 episodes).**
- "has you covered":
  - «Omni View Top World News vous couvre» (TST 670 l.159; 2 in total)
  - «est là pour vous» (9)
  - «s'occupe de vous» (10; EI 078 l.33)
- "earned its place in your feed": «mérite / a mérité sa place dans votre fil/flux» (42).
- "sharp briefing": «briefing … tranchant / percutant / affûté» (44).
- The pending RU list names these idioms; **the FR list does not.**

**N6. Faux amis outside the Dec 8 list (P1 where meaning shifts).**
- **«commodités»** for commodities. In French it means amenities or toilets. FPD 165 ×6:
  - l.15 «les moteurs et les batteries de commodité»
  - l.19 «pièces de commodité»
  - l.39 «plancher de commodités»
  - l.57 «commodités de vélo électrique»
- **«éventuellement»** for "eventually". In French it means "possibly", so the meaning shifts.
  - SpaceX 163 l.131: «une cible en décembre…, éventuellement le premier lancement».
  - MIT 233 l.65: «pourrait éventuellement réduire».
- **«les noms»** for stocks: MIT 235 l.89 «les noms sur lesquels je resserrerais», plus MIT 229 ×2. RU had the same calque.
- **«délivrait … kilonewtons»** for "delivered" thrust (SpaceX 171). The French is «développait».

**N7. MIT finance calques a Canadian French investor would stumble on (P1/P2; MIT 233 read in full).**
- l.29 «Vous le courez, ou vous restez à l'écart ?» ("chase it"): ungrammatical. It should be «Vous courez après ?».
- l.35 «sans coup fiscal immédiat» should be «sans incidence fiscale immédiate».
- l.75 «récolte de pertes fiscales» (×4 in 2 files) should be «vente à perte à des fins fiscales».
- l.83 «Ouvrez le courtage» (×2) should be «ouvrez votre plateforme de courtage».
- l.53 «le palier gratuit» should be «la version gratuite».
- l.85 «toute lecture des réunions Carney» should be «tout compte rendu».
- l.49/61 «quand le fil devient bruyant», «arrivent sur le fil» ("the tape", ×4) should be «le marché».
- l.17 «la Federal Reserve» should be «la Réserve fédérale» (21 other cases are right).
- l.65 «C B D C» should be «MNBC».
- l.75 «rendement pondéré par les montants» should be «rendement pondéré en dollars».
- MIT 232 l.9 «deux virgule vingt-six billions de dollars» is right by the French long scale. Most listeners will still hear a US billion. It should be «deux mille deux cent soixante milliards».
- MIT's own segment is named five ways in the window:
  - «Placement d'entraînement» (4)
  - «Placement pratique» (4)
  - «investissement d'entraînement» (3)
  - «placement d'exercice» (1)

**N8. Line drift caused by the English script (P2, FPD 167).**
- English `_tts.txt` l.5 ends "…Engineers at the U.S." and l.7 continues "Bureau of Mines…". The English sentence splitter broke after the abbreviation.
- The French correctly joined the sentence, so every later line is off by one, and the disclosure lands on line 65 instead of 67.
- The pending line-count retry would fire and ask the model to split a French sentence mid-phrase to match.
- **Fix on the English side.** The splitter must not break after "U.S.", "U.K." or "St.".

**N9. Grammar and agreement slips (P2, about 1 per 2–3 episodes in the read sample).**
- SpaceX 163 l.13 «Un Ship capturé qui revoler» should be «revole».
- FF 257 l.51 «Ils bouclent un tour» (the subject is two stars) should be «Elles». English "they" is gender-blind.
- TST 670 l.67 «dépend alors de si un seul grand projet…», and l.71 «dépend de ce que l'installation atteigne».
- FPD 161 l.53 «décortication» is not a word (elsewhere «décorticage» ×3, «décryptage» ×2).
- SpaceX 163 l.1 «Starship vol quinze» should be «le vol quinze de Starship».

**N10. The Age of AI apply slug is worse than the Dec 8 review thought (P1, 6 files).**
- The transcripts show it as noise:
  - TST 668: «postulé sur neranetwork com et i j o v e i e a e». This is the window's longest unmatched run, at 20.
  - FPD 164: «…com et j v i i a apply».
  - MIT 230: «j o v i appelaît».
  - Also FF 254, M&A 239 and SpaceX 166.
- It is English-side, but every French listener hears it.

## 3. Recurring types: counts for Nov 10–23, and whether the pending fix covers them

| Dec 8 item | This window | Pending fix |
|---|---|---|
| Identity line varies | Lead-in: Ici 76, C'est 9, Voici 2. MIT named «Techniques d'investissement modernes» ×3; FF «Frontières fascinantes» ×2; «SpaceX Daily» ×2 vs «Space X Daily» ×13 | **Covered** (`localize_fixed_lines`) |
| Disclosure varies, never says it was translated | 87/87 present, **22 wordings** (I A / I-A / IA / I.A. / par intelligence artificielle…), 0 mention translation | **Covered** (`DUB_DISCLOSURE["fr"]`). ⚠️ AUDIO listen |
| «Je suis Patrick» | 57/87; «Ici Patrick» 0 | Covered (guidance) |
| Imperial units | **50 in 25 files**: miles 21, milles 10, livres 9, acres 5, pouces 2, pieds carrés 1, gallons 1, mile 1 | Mostly covered; **acres, gallons and 0–60 missing** (N2) |
| TFSA/RRSP/ETF in English | MIT: T F S A 27 (6 of 14 eps) vs CELI 21 (4 eps); R R S P 4 vs REER 4; E T F 14 vs FNB 12; C P I 1 | Covered |
| «mettre de l'argent réel au travail» | 11 of 14 MIT eps | Covered ("investir") |
| «A I» English order | «Open A I» 13, «The Age of A I» 6, «MLQ / Unite point A I» 3, «A I Chips…» 2; «I A»/«IA» 120 | **Partly, with a risk** (section 4) |
| «de un» | 15 true errors, mostly MIT «en hausse de un virgule…». «proche/au-dessus de un» ×10 is acceptable before the numeral | Covered |
| NASA long form | 11 files (FF), from the English source | Covered |
| Model gender | le/du/un Model ×13, la/une Model ×12 | Covered, but see section 4 |
| [pause] dropped | 10/10 English tags gone | **Not covered** (the FR block does not restate it) |
| Ess Pee See Ex / SPCX | 16 in English, 0 leaked; «S-P-C-X» ×11 | Covered (overrides) |
| Segment and tool names | «Contrepoint» 13 / «Premiers principes» 26. FPD ratio: «ratio First Principles» 10 / «ratio des premiers principes» 7 / «First Principles Ratio» 3. Magic wand: «chiffre de la baguette magique» 9 / «chiffre baguette magique» 8 / «plancher baguette magique» 4. «Plongée cosmique» 5 / «plongeon cosmique» 2 / «Cosmic Deep Dive» 1. «Choses à essayer» 9 / «À essayer» 3 | **Not covered** (only show names are pinned) |
| Numbers misheard (Dec 8 F7) | See N1: 18/84 identity numbers and about 40 years. Shipped in the CC track | Not covered |

**Frozen feeds (MIT, FPD, M&A, Env Intel).** The pending fix only changes future translations. Everything above stays in the published FR items of these four shows:
- 27 «T F S A»
- 11 «argent réel au travail»
- the digit-by-digit percentages
- 57 «Je suis Patrick» across all shows

Re-translating and re-synthesising those is the only repair. The cheaper honest option is the end-of-feed notice the Dec 8 review proposed.

## 4. Risks in the pending fix

1. **"'A I' is « I A »"** will also rewrite brand names:
   - «Open A I» (13 here) becomes «Open I A».
   - «The Age of A I», «Spring A I», «MLQ point A I» and «A I Chips and Data Centres Daily» are also hit.
   - **Fix:** add "never inside a company, product, show or domain name; OpenAI is said «OpenAI»".
2. **"Car models are feminine (« la Model Y »)".**
   - French and Québec auto press mostly write «le Model Y» (le modèle) and «la Tesla» (la voiture). The window is split 13/12.
   - Consistency matters more than the choice. Saying "« le Model Y », « la Tesla »" matches what the listener reads elsewhere.
   - Operator's call. Flagged only so the guard is not mistaken for a correctness rule.
3. **The identity line is written in words** (`french_cardinal`). This does not change what Whisper/CC prints (N1).
4. **The line-count retry fires on English-side splits** (N8). That is one wasted call, and the retry is pushed to break a French sentence.

## 5. Suggested fixes, as rules by shape

**Add to `_LANGUAGE_GUIDANCE["fr"]` (`engine/translate.py`):**
```
- A decimal with one or two digits after the point is read as a French number:
  8.68 → « huit virgule soixante-huit », 0.05 → « zéro virgule zéro cinq ».
  Only three or more decimals may be read digit by digit.
- "Trillion" is « mille milliards » (or « N milliards »), never « billion ».
- « milles » sounds exactly like « mille » (thousand): convert miles and mph to
  kilomètres and km/h every time. Also acres → hectares, gallons → litres;
  "zero to sixty" → « de 0 à 100 km/h ».
- Starship hardware: a Ship is « le vaisseau » (« le vaisseau quarante-deux »),
  a Booster is « le propulseur », landing legs are « jambes d'atterrissage »,
  Flight N is « le vol N de Starship ». One word per object for the whole
  script.
- English "they" takes the gender of the French antecedent (des étoiles → elles).
- Never calque: has you covered (« vous couvre », « est là pour vous »),
  earned its place in your feed, sharp briefing, commodities (= matières
  premières or composants standard, never « commodités »), eventually
  (= finalement or à terme, never « éventuellement »), names meaning stocks
  (= titres), chase a stock (= courir après), tax-loss harvesting (= vente à
  perte à des fins fiscales), tax hit (= incidence fiscale), free tier
  (= version gratuite), readout (= compte rendu), the tape (= le marché),
  deliver thrust (= développer).
- Leave a company, product, show or web-address name whole: OpenAI, The Age
  of AI, MLQ.ai stay as they are; only a standalone "A I" becomes « I A ».
- Keep [pause] tags exactly where they are.
```

**Add to `shows/translation_overrides.yaml` (`fr:`).** These feed the prompt list. Multi-word keys are safe in the post-process.
- `Practice Investment: «le Placement d'entraînement»`
- `Market Pulse: «le Pouls des marchés»`
- `Counterpoint: «Contrepoint»`
- `First Principles Ratio: «First Principles Ratio»` (the brand, per CLAUDE.md)
- `magic wand number: «le chiffre de la baguette magique»`
- `Cosmic Deep Dive: «Plongée cosmique»`
- `Things to Try: «À essayer»`
- `Federal Reserve: «la Réserve fédérale»`
- `Open A I: «OpenAI»`

Single-word keys are gender-safe as post-process swaps (masculine to masculine) and are worth a one-show rehearsal:
- `Ship: «vaisseau»`
- `booster: «propulseur»`

**Lint, warn only (after `apply_overrides`).** Count each of these as a metric:
- `virgule (un…neuf) (zéro…neuf)\b` followed by «pour cent / fois / dollars»
- a number word followed by `\b(milles|miles|livres|pouces|acres|gallons)\b`
- `\bde un virgule\b`
- `\b(commodités?|éventuellement)\b`
- `\ble Ship\b`

**English side (not translation):**
- `_tts.txt` sentence splitting must not break after `U.S.`, `U.K.` or `St.` (N8).
- Drop the "age of A I apply" slug from non-English tracks (N10).

**Captions and Short titles (N1):**
- Build the FR CC track and dub Short titles from the script we sent, timed by the Whisper words. The spoken-text gate already aligns the two.
- Or transcribe dub tracks with Whisper "small" or larger.
- Before anything else, listen to TST 661 (0:06) and TST 670 (closing price) to rule out the voice.

## Appendix F: Финансы Просто and Привет, Русский!, Nov 2 to 23

Read-only. Nothing in the repo was edited and no paid API was called.

**Episodes read in full (digest `.md`, spoken script `_tts.txt`, Whisper `_transcript.txt`, claims ledger):**
- FP Ep090 (11-02), Ep091 (11-09), Ep092 (11-16), Ep093 (11-23)
- PR Ep076 (11-02), Ep077 (11-09), Ep078 (11-16), Ep079 (11-23)

**Corpus-wide counts by script:** all FP Ep001–095 and PR Ep001–081 on origin/main (tools in /tmp/tr-review2/tools).

**Baseline:** /mnt/project-files/translated-shows-2026-12-08/findings.md and branch `claude/project-thread-lden4x` (the "pending fix").

## How this relates to the Dec 8 review

Already found there, with counts for this window:
- **FP digits left in the spoken script.** Ep092 carries «26 миллионов», «150 миллионов» and «18 ноября» as digits (corpus: 18 money/percent digit groups in 9 scripts).
- **"E T F" spelled out letter by letter.** All 4 FP episodes.
- **Ep093's 2027 URL, and «Сегодня Bank of Canada публикует…».** Also in the feed description.
- **PR's English title with a Russian prefix, and the "Episode Plan" header.** 4/4.
- **PR's bogus false friend.** 3/4 episodes: Ep077 «школа», Ep078 «зима … means earth», Ep079 «чай … yet means the same drink». The pending prompt change covers this.
- **PR respellings read by the Russian voice.** 4/4. Whisper hears Ep078's «Solntse» as "sun-то" and «Snyeg» as "snow".

**Everything below is new.**

---

## Финансы Просто

### FP-1 (P0, money at risk). Ep093 uses the 2027 RRSP limit for contributions in 2026
- **Ep093 `.md` line 11** says the RRSP room is «на 2027 год … в 2027 году это 35 390 долларов».
- **Line 18:** «Зайдите в CRA My Account … посмотрите доступный room … Особенно полезно женщинам, которые хотят максимизировать налоговый вычет **перед концом года**».
- **Assignment, line 34, spoken in `_tts.txt` 113–115:** «запишите цифру на 2027 год. Если есть неиспользованный лимит, посчитайте, сколько можно откладывать ежемесячно **до конца года**».

**What the rule actually is:**
- The $35,390 ceiling is the 2027 dollar limit (18% of 2026 earned income, up to that cap). Its room exists only from Jan 1, 2027, and appears in My Account and on the Notice of Assessment after the 2026 return is assessed.
- In November 2026 the room you can use is the **2026 RRSP deduction limit**, shown on the 2025 Notice of Assessment. Its ceiling is $33,810, the figure the ledger's own source quotes.
- The deadline to deduct for 2026 is **March 1, 2027**, not Dec 31. Ep089 said this correctly.

**The harm:** a listener who saves monthly "до конца года" against an estimated 2027 figure can exceed her 2026 room. Anything more than $2,000 over the room is taxed at 1% a month.

**Ledger:** the claims ledger verified only the number (`verified_from_fetched`), not how it was applied.

**Pending fix:** not covered. Its RRSP block covers only age 71.

**Correction text, Ep093, replacing «Проверка лимита RRSP на 2027 год» and the assignment:**
> «Лимит RRSP на 2027 год — 35 390 долларов, но этим лимитом можно пользоваться только с января 2027 года. Сейчас действует лимит на 2026 год: его точная сумма указана в Notice of Assessment за 2025 год и в CRA My Account. Взносы, сделанные до 1 марта 2027 года, можно учесть в декларации за 2026 год. Не вносите больше указанного лимита: превышение больше 2 000 долларов облагается налогом 1 % в месяц.»

### FP-2 (P1, money at risk; recurring). The show sends listeners to the wrong place for their TFSA room
- **Ep090** (`.md` 20–21, `_tts.txt` 67–73): «Посмотрите лимит TFSA в приложении банка … проверьте доступный лимит».
  - A bank sees only its own TFSA. It cannot know the room used at other institutions, or what was withdrawn and re-contributed.
  - **Corpus:** this advice appears 17 times in 8 episodes (Ep068, 079, 080, 090, and others).
- **Ep092** (`.md` 11, `_tts.txt` 39; assignment line 34): «Начните с проверки своего лимита в CRA My Account — … покажет, сколько ещё можно внести».
  - My Account shows room **as of January 1**. It does not subtract this year's contributions, and the institutions report late.
  - So someone who contributed in 2026 and then contributes the My Account figure again in November over-contributes. This is the classic CRA over-contribution letter.
  - **Corpus:** the same "My Account shows what's left" shape appears 9 times in 5 episodes (Ep086, 092, 093, …).

**Pending fix:** its TFSA block says re-contribution happens in "the next year" and gives the 1% penalty. It does not say where the room is read or what that figure means.

**Correction text, Ep092:**
> «CRA My Account показывает ваш лимит TFSA на 1 января этого года. Взносы, которые вы уже сделали в этом году, из этой цифры не вычтены. Поэтому сложите свои взносы за год во всех банках и вычтите их сами.»

### FP-3 (P1). A number from the prompt aired as a fact (a seeded specimen)
- **Ep090** (`.md` 8, `_tts.txt` 13): «Если у вас ипотека на 500 000 долларов с переменной ставкой, увеличение может составить примерно **тридцать-пятьдесят** долларов в месяц.»
- **The source:** this figure is in no article. It is the literal example in **`fp_digest.txt:32`** («ставка выросла на 0.25% → … примерно на 30-50 долларов в месяц») and in the "ideal coverage" example in **`fp_podcast.txt:32`**.
- **It is also wrong by about half:**
  - On $500,000 over 25 years, a 0.25-point rise adds about **$70/month** to an amortizing payment (+$69 at 4.00%, +$71 at 4.50%, +$73 at 5.00%).
  - With a fixed-payment variable mortgage, the payment does not move. Instead about **$104/month** of principal repayment becomes interest.
- **Pending fix:** not covered. Both specimens are still on the fix branch. This is the network's own "de-seed by shape" rule.
- **Correction text, Ep090:**
  > «Насколько вырастет платёж, зависит от остатка долга и срока ипотеки. Для ориентира: на 500 000 долларов на 25 лет плюс четверть процентного пункта — это примерно 70 долларов в месяц. У многих ипотек с переменной ставкой платёж фиксирован: он не меняется, но большая его часть уходит на проценты. Попросите банк сделать расчёт.»

### FP-4 (P1). The spoken script invents facts the published digest does not have
`combined_generation` is false. The script prompt says «Используй ТОЛЬКО информацию из обзора». Even so, **Ep093** pads its three one-sentence briefs to 7–9 sentences each with specifics that appear nowhere in the digest or the ledger:
- «местные благотворительные организации фиксируют увеличение обращений **на двадцать процентов**» (`_tts.txt` 101)
- «компании тестируют строительных роботов **для укладки кирпича**» and «уже применяются в нескольких **пилотных проектах в Онтарио и Британской Колумбии**» (83, 87)
- «сроки строительства могут **сократиться на несколько месяцев**» (89)
- «Семьи объясняют сокращение пожертвований **ростом счетов за отопление**» (103)

A sentence-overlap scan of Ep080–095 shows the same padding in:
- **Ep089:** «kalkine.ca отмечает, что это правило остаётся неизменным уже много лет»; «theglobeandmail dot com подчёркивает…»
- **Ep082–084:** for example «Участники обсуждений отмечают случаи…»

**Cause:** `min_podcast_words: 1000` set against a thin digest, plus the "2-3 предложения каждая" brief spec. The model fills the gap with plausible detail.

**Pending fix:** its new «никогда не добавляй конкретные цифры…» rule is in the system prompt. Ep093 already broke the identical rule in the podcast prompt, so prompt text alone will not hold.

### FP-5 (P1). Wrong account or tool named for an action
- **Ep091:** «зайдите … на сайт CRA My Account и проверьте **текущий баланс RRSP**» (`_tts.txt` 27, 91). The assignment adds «Запишите сумму и **дату следующего возможного взноса**» (93, 101: «напомнит, когда можно добавить средства до конца года»).
  - My Account shows deduction **room**, never a balance.
  - An RRSP has no "next possible contribution date".
  - The same "balance" error is in Ep095.
- **Ep092** (`_tts.txt` 73): «Откройте CRA My Account и найдите раздел с информацией о пенсионных программах» (CPP/OAS).
  - CPP and OAS statements are in **My Service Canada Account**, not CRA.
  - Same shape in Ep059.
- **Ep093** (`.md` 15, `_tts.txt` 47–53):
  - «high interest savings ETF (например, CASH или CBIL)». CBIL is a T-bill ETF, not a HISA ETF.
  - «Откройте брокерский счёт и **переведите 10 процентов** от текущего портфеля». This is a direct sell instruction with no mention of capital gains outside registered accounts. It is the "buy/sell" advice the system prompt forbids.

### FP-6 (P2). Unsupported or mis-sourced items
- **Ep092:** «**Европейский центробанк** и Bank of Canada организуют конференцию». The cited page is **bancaditalia.it** (Banca d'Italia's agenda), and no ledger entry covers the item.
- **Ep092:** «включая Юкон и Нунавут» and «без лишних комиссий». Neither is in the ledger; check them against the Globe article.
- **Ep090:** «оно связано с рисками инфляции из-за роста цен на нефть» and «Источник прямо указывает, что губернатор Tiff Macklem не исключил…». Only the 2.50% figure is ledgered.
- **Ep090:** «Экономика Канады замедлилась … в третьем квартале … 1,3 %», as news on Nov 2. Statistics Canada publishes Q3 GDP at the end of November, and the cited BIV piece is about August monthly GDP. This is probably the Bank's own Q3 estimate stated as data.
- **Ep092:** the kalkine item («CPP, OAS и RRSP имеют обновления…») has no content, and the Motley Fool TFSA tip has no Source line.

### FP-7 (P2). Language the voice gets wrong
- **«лун» for "loonie"** (Ep093 header and `_tts.txt` 69): «давление на лун». In Russian «лун» is the genitive plural of «луна», so it sounds like "pressure on moons". It aired. Use «канадский доллар» (or «луни» with an explanation the first time). 1 episode in the corpus.
- **A typo that aired:** Ep090 `_tts.txt` 55 «Услуза бесплатна». Whisper heard «Услоза бесплатно». Should be «Услуга бесплатна».
- **A grammar slip:** Ep091 `_tts.txt` 55 «которые можно сделать уже этой неделе» → «уже на этой неделе». Whisper heard «…уже этой недели».
- **A decimal error:** Ep090 `_tts.txt` 79 «один и три десятых процента» → «одна целая три десятых процента». This is the dub-side F6 error on a native show; 1 hit in the FP corpus.
- **Domains spoken aloud, though the prompt bans them:**
  - Ep093: «По данным moneysense.ca», «theglobeandmail dot com» (English "dot com" in a Russian voice), «bnnbloomberg.ca».
  - **Corpus:** 106 spoken domains in 44 of 95 scripts. Ep089 alone has 6 («kalkine.ca напоминает», «fool.ca подчёркивает»).
  - Pending fix: not covered. This belongs in code (`engine/listener_noise.py`), not in another prompt line.
- **Bank name:** «Bank of Canada» in Latin script, 14 times in the window's scripts, against «Банк Канады» 3 times, often in the same episode (Ep093 has both). Pick «Банк Канады» for speech.
- **A digest calque:** «налог-free счёт для сбережений» (Ep090 `.md` 11; the script fixed it to «безналоговый сберегательный счёт»).
- **«детский бюджетный биндер»** (Ep091 `.md` 26) → «папка/тетрадь для детского бюджета».
- **English terms left in mid-sentence** for the Russian voice: overnight rate target, earned income, pension adjustment, workplace pension, room, carry-forward, screener, high interest savings ETF (Ep091–093). The prompt asks for every term to be explained in Russian, and these are not.
- **A dropped section:** Ep092's script has no "Задание на неделю", although the digest has one.

---

## Привет, Русский!

### PR-1 (P1, teaching error; recurring). Transliterations ignore final devoicing
Russian devoices a voiced consonant at the end of a word: снег is [snʲek], хлеб is [xlʲep], лёд is [lʲot], дождь is [doʂtʲ]/[doʃʲ].

In this window:
- Ep078: «снег (snyeg)» twice, «лёд lyod», «дождь dozhd'», plus a memory hook «sounds like *dosed*».
- Ep079: «хлеб khleb».

Corpus: of 62 transliterations of words ending in б/в/г/д/ж/з, **44 (in 32 episodes) are written voiced** and only ~18 are devoiced (Ep011 «DROOK», Ep015 «SNYEK»). The same word changes between episodes: снег is "sneg" in Ep025/038/052 and "SNYEK" in Ep015/059.

A learner who copies "snyeg" mispronounces it. Pending fix: not covered.

### PR-2 (P1, teaching error). Silent letters taught as pronounced
- Ep076: «чувствовать — CHUV-stvo-vat'». The first «в» is silent: [ˈt͡ɕustvəvətʲ], so "CHOO-stvuh-vat'".
- Ep078: «солнце — solntse». The «л» is silent: [ˈsont͡sə], "SON-tse". Ep031 and Ep038 make the same error.
- Ep057: «счастливый — schastlivy». The «т» is silent and «сч» is [ɕː], so "shchas-LEE-vy". (Outside the window.)

Pending fix: not covered.

### PR-3 (P1, unnatural examples that are taught as models)
- **Ep078 practice:** «Сегодня холодно и снег.» This joins a predicative adverb and a bare noun. Natural: «Сегодня холодно и идёт снег.»
- **Ep077:** «Она читает урок.» (She reads the lesson.) A lesson is not read. Use «Она читает текст.» or «Она учит урок.»
- **Ep077 practice:** «Погода хорошая в школе.» ("the weather is good at school"). Use «Сегодня хорошая погода.»
- **Ep077:** «Я ученик» is offered to adults, and to a mostly female audience. It gives no feminine «ученица», and «ученик» means a schoolchild. Use «Я учу русский язык.»
- **Ep079:** «Remember поезде from a few lessons ago». This recalls an inflected form (prepositional, from «в поезде») as if it were the word. Recall the dictionary form «поезд».
- **Ep079's grammar spotlight teaches masculine and feminine only, while its own example noun is neuter.** That is how «Этот яблоко очень вкусный» was produced (already corrected). Ep078's spotlight has the same gap. The neuter (-ое: вкусное яблоко, холодное утро) should always be included.

### PR-4 (P2). Etymology overstated
- **Ep076, сердце:** «both come from the same very old root that meant the centre of the body». The PIE root *ḱerd- meant "heart". The "centre" sense is a Slavic secondary development (cf. середина). The cognate claim itself is right.
- **Ep077, школа:** «through Latin "schola" into Old Russian». Russian took it in the 16th–17th centuries **through Polish szkoła** (Vasmer).
- **Ep079, чай:** the 1638 entry (Altan Khan's gift to Tsar Mikhail) is right in spirit. Ep079 then calls it a false friend while the memory hook says "the same drink loved worldwide". The pending fix covers the false-friend part.

### PR-5 (P2). Cultural note stated as a norm
Ep078: «Какой холод!» is called "a friendly way to start a conversation **on the street**". Small talk with strangers on the street is not a Russian norm. Saying it to someone you are with is fine.

### PR-6 (P2). Structure
- **Ep078:** the word of the day (снег) is listed again as vocabulary item 1. Ep078 also lists only 8 items, so one slot is wasted.
- **Recap padding** with invented generalisations, in the same shape as FP-4: Ep079 «Hosts refill cups without asking. … Families gather around the table for these moments daily.» This is low harm, but it is cultural fact the plan never gave.

---

## Corrections worth filing (exact text)

| Ep | Where | Replace | With |
|---|---|---|---|
| FP 093 | Практические советы #2 + Задание | the "2027 room … до конца года" lines | FP-1 text above |
| FP 092 | Объясни как подруге, last sentence + Задание | «…покажет, сколько ещё можно внести» | FP-2 text above |
| FP 090 | Главная тема | «увеличение может составить примерно 30–50 долларов в месяц…» | FP-3 text above |
| FP 091 | Главная тема + Задание | «проверьте текущий баланс RRSP» / «дату следующего возможного взноса» | «проверьте баланс RRSP в приложении банка или брокера, а в CRA My Account — ваш лимит взносов (RRSP deduction limit). Взносы за 2026 год можно делать до 1 марта 2027 года.» |
| FP 092 | Практические советы #4 (script) | «Откройте CRA My Account … о пенсионных программах» | «Выписку CPP и данные об OAS можно посмотреть в My Service Canada Account.» |
| FP 093 | Коротко, header + script | «давит на лун» | «давит на канадский доллар» |
| PR 078 | Practice Challenge | «Сегодня холодно и снег.» | «Сегодня холодно и идёт снег.» |
| PR 078 | transliterations | snyeg / lyod / dozhd' / solntse | snyek / lyot / dosht' / SON-tse |
| PR 077 | examples | «Она читает урок.» / «Погода хорошая в школе.» | «Она читает текст.» / «Сегодня хорошая погода.» |
| PR 076 | transliteration | CHUV-stvo-vat' | CHOO-stvuh-vat' (first в silent) |

The two Ep090 errors that aired («Услуза», «один и три десятых») are audio only. Under landmine #25's rule they need a re-synthesis, not a text correction, and they are probably not worth one.

---

## Prompt changes, by shape (no specimens)

**fp_digest.txt / fp_podcast.txt**
1. **Delete the two worked examples that state a dollar effect for a rate change** (`fp_digest.txt:32`, `fp_podcast.txt:28-35`). Describe the shape instead: a household figure is either stated by the article, or computed in the script with its inputs said aloud.
2. **Add facts on *where* each figure lives, next to the pending TFSA/RRSP block:**
   - TFSA room in My Account is the January 1 figure; this year's contributions must be subtracted.
   - A bank app knows only its own account.
   - RRSP room for a tax year comes from the previous year's assessment, and its deadline is 60 days after year end.
   - A dollar limit announced for next year is not usable before January 1.
   - My Account shows room, not balances. CPP and OAS live in My Service Canada Account.
3. **The brief items in the script may only restate the digest's sentences.** If a brief has one sentence, the script says one sentence.
   - Pair this with a code check: the FP-4 overlap scan (a script sentence whose content words are mostly absent from the digest) as a lint on the one-shot regeneration.
   - Or lower `min_podcast_words` (1000) toward the real digest length. The 450/500 skip floors already protect the episode.
4. **One spoken form for each institution** (Банк Канады) and a Russian gloss for every English term on first use. "room", "earned income" and "screener" are not glossed today.
5. **No instruction to buy, sell or move a share of a portfolio,** even framed as a tip.

**Code, not prompt**
6. **Strip spoken source attributions in `engine/listener_noise.py`:**
   - a domain token,
   - «по данным <domain>»,
   - «<domain> отмечает/подчёркивает/напоминает».

   The prompt ban has failed 106 times. Sweep the committed scripts before widening the pattern, per CLAUDE.md.
7. **Add a Russian spell-check pass on `_tts.txt`** for non-words. «Услуза» would have been caught by a hunspell-ru lookup restricted to Cyrillic tokens.

**privet_russian_digest.txt**
8. **Transliteration describes the SOUND, and that is the rule, not the spelling:**
   - final voiced consonants are written devoiced;
   - silent letters are not written;
   - unstressed о is written as "a/uh".

   Optionally, add a deterministic check that flags a transliteration ending in b/d/g/v/z/zh for a word ending in б/д/г/в/з/ж.
9. **The grammar spotlight on adjective agreement always shows all three genders.** Every example noun's gender must match the adjective form used with it.
10. **Practice sentences must be complete, idiomatic sentences** a native speaker would say. Recalled words are given in dictionary form. Identity phrases offer the feminine form beside the masculine.
11. **Etymology routes name the language a word was borrowed through.** The root's meaning is the attested one; a later sense must not be presented as the original.
