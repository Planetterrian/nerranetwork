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
9. **Apply the two corrections** with `scripts/apply_corrections.py` once the PR is merged (they are filed, not applied).
10. **Held prompt seeds, reported as asked and not changed.** The «магазин»/magazine example is in 18 of 81 Privet plans, and the "Want to know a secret about…" opener is the other held seed. Both are verbatim seeds by the network's own rule.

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
