# @NerraRU: who watches, where it leaks, and the capture path (Dec 8 2026)

Owner of the code: `engine/ru_audience.py`. Guards:
`tests/test_ru_audience_2026_12_08.py`. Register:
`ru-audience-capture-2026-12-08`.

## 1. What was measured

All from `api/youtube_stats.json` (fetched Dec 7 2026, the day series runs
Nov 7 to Dec 4, so it is **28 days**, not 30).

| Channel | Views, 28 d | Share | From the Shorts feed | Subscribers gained | Per 1,000 views |
|---|---:|---:|---:|---:|---:|
| @NerraRU | 63,662 | 64% | 53,287 (84%) | 60 | 0.94 |
| @NerraNetwork (EN) | 27,347 | 28% | 3,837 (14%) | 55 | 2.0 |
| @NerraFR | 8,017 | 8% | 4,370 (55%) | 15 | 1.9 |
| **All** | **99,026** | | | | |

The figure quoted elsewhere ("about 61,000 of roughly 90,000 views per 30
days") is close but not what the file says: it is 63,662 of 99,026 over 28
days. @NerraRU has 322 subscribers in all.

**Who.** Two thirds of the views come from outside Russia: Russia 33%,
Ukraine 17%, Kazakhstan 11%, Uzbekistan 9%, Belarus 6%, Kyrgyzstan 5%,
Germany 5%, the US 3% (share of the countries YouTube lists). 89% male;
36.5% aged 55 or older, 2.4% under 25.

**What.** Per-video views on the RU channel (the per-video window in the same
file): Fascinating Frontiers Shorts 92,807 (65%), SpaceX Shorts 27,916 (20%),
Tesla Shorts 15,742 (11%), every long-form together 3%, the two native
Russian shows (Финансы Просто, Привет, Русский!) under 1%. Almost every RU
Short lands near 1,000 views whatever its subject, which reads as the Shorts
feed's test audience, not a following. This audience comes for space.

**Search.** The few views that come from search ask for Starship
("старшип 15", "15 полет старшип"), Tesla updates and named sky objects.

## 2. Where it leaks

1. **The ask is at the end, and half the viewers have left.** The only ask
   inside a RU Short is the end card (ПОДПИШИСЬ). The subscribe rate is
   half the English channel's.
2. **A Short's description link cannot be tapped.** The only tappable link
   a Shorts viewer sees is the channel's comment (`engine.ru_dub`), and
   YouTube's API cannot pin it, so it sits wherever YouTube ranks it.
3. **The biggest show had no page.** SpaceX and Tesla RU Shorts link their
   own Russian landers (`ru/spacex.html`, `ru/tesla.html`). Fascinating
   Frontiers, 65% of the channel, linked the Russian hub, which leads with
   Canadian money and learning Russian. Fixed here: `ru/fascinating-frontiers.html`.
4. **Nothing outside YouTube.** The landers ask for the YouTube subscribe and
   the Russian RSS. No list, no channel the network owns.
5. **Clicks are not measured.** GA4 Consent Mode never sees a first visit
   that did not press Accept; the funnel's 9 and 13 sessions on the SpaceX
   and Tesla landers are a floor, not a rate. The first-party counter from
   PR 1877 counts these landings once Patrick deploys the gallery Worker.

## 3. What was already tried, and why this is not an email list

The RU SpaceX pilot (July 30 to Nov 3 2026, register
`ru-spacex-pilot-2026-07-30`, MISS) offered a Russian Sunday letter for three
months. 5,966 views, 6 click sessions, **no subscriber ever**. Since Nov 3 the
rule is that the RU landers ask for the subscribe and the RSS, never an email
(`tests/test_site_languages_2026_10_18.py`). A new Russian email list would
rerun that experiment on the same audience. It is not built here. If Patrick
wants to try it again anyway, that is his call and it reverses a written rule.

## 4. The capture path built here

1. **Fascinating Frontiers' Russian page** (live on merge). The FF YAML gains
   `funnel.destinations.ru`; every FF RU Short's comment and description now
   link `ru/fascinating-frontiers.html` (the same lander shape as SpaceX and
   Tesla: subscribe, RSS, Apple's Russian show, recent Russian episodes, the
   next launch). English is unchanged. The RU hub links the page.
2. **A Telegram switch, off.** `engine.ru_audience.TELEGRAM_RU_CHANNEL`.
   Empty, nothing changes anywhere (the comment is byte-identical). Set, the
   RU Short comment gains one line, every Russian lander gains a "Читать в
   Telegram" button and a sentence, and the channel profile text gains a
   link. One invite link per placement (`TELEGRAM_RU_INVITES`) gives Telegram's
   own per-link join counts, the only attribution a t.me link can carry.
3. **The daily post, dry run.** `scripts/post_ru_telegram.py` composes one
   post a day from what is already committed: each RU show's Russian
   description, its Russian audio and the day's first RU Short. No model call.
   It prints by default; it sends only with `--send`, the switch on, and
   `TELEGRAM_BOT_TOKEN` + `TELEGRAM_RU_CHAT` set, once per date. There is no
   workflow yet.

**Why Telegram.** It is where this audience already reads channels: Ukraine,
Kazakhstan, Uzbekistan, Belarus and Kyrgyzstan, about half the views, use it
freely. **Caveat:** Russia has been blocking Telegram during 2026 and readers
there reach it through a VPN ([Wikipedia](https://en.wikipedia.org/wiki/Blocking_of_Telegram_in_Russia),
[Meduza, June 2026](https://meduza.io/en/feature/2026/06/11/russia-has-been-blocking-telegram-for-months-meduza-asked-five-popular-channel-admins-if-it-s-working)).
YouTube is throttled there too and the audience still watches. Not measured:
how many of the RU viewers would follow a Telegram channel.

## 5. The Russian calls to action

NATIVE READ PENDING on every new line. The full list is
`engine.ru_audience.NATIVE_READ` plus the `fascinating_frontiers` entry of
`generate_html._RU_LANDING_COPY`.

**The channel's comment under every RU Short** (automatic):

```
▶ Полный выпуск и все эпизоды по-русски: <the show's Russian page>
✈️ Космос, SpaceX и Tesla коротко — в нашем Telegram: <invite link>   (only when on)
🔔 Подпишитесь — новые выпуски каждый день
```

The first and last lines have been live since July 2026.

**Pinned comment** (Patrick, in Studio, on the channel's best Shorts of the
week; the API cannot pin): the same comment the pipeline posted, pinned.

**Channel profile** (Patrick, in Studio, `engine.ru_audience.channel_profile`):

> Nerra по-русски: новости космоса, SpaceX и Tesla каждый день. Короткие
> ролики о том, что нового нашли телескопы, что запустили и что построили, с
> названными источниками. Озвучка создаётся ИИ-синтезом голоса, тексты
> готовит Патрик.

Links: "Telegram: короткие новости каждый день" (when the channel exists) and
"Все подкасты по-русски" → `https://nerranetwork.com/ru/index.html`.

**Shorts descriptions**: unchanged. A description link cannot be tapped on a
Short; once Telegram exists, a typeable handle there is an option.

## 6. Lil Words beside it

Lil Words reaches this channel through `engine.sister_brands` on RU
long-forms only (`/play?lang=ru&ui=ru`, campaign `lw_x_nerra`), and RU
long-forms are 3% of the channel's views, so it reaches very few people. The
audience (older men, space, two thirds outside Russia) is not Lil Words' core
of language learners and families, though a Russian word game for native
speakers may suit it. Not measured: whether anyone from @NerraRU has tapped
it; Lil Words' `mission_control_channels` will show `lw_x_nerra` rows if so.
Recommendation: leave it where it is, keep it out of the Shorts comment (one
outside ask per surface), and once Telegram runs, try it in one weekly post
and read `lw_x_nerra` four weeks later.

## 7. Patrick's steps, in order

1. **Native read** of the strings in section 5 and the FF lander copy, before
   merging.
2. **Merge** the pull request. The FF lander and its links go live with the
   next show run and site regeneration.
3. **Deploy the gallery Worker** (from PR 1877) so the first-party landing
   counts start; without it every click stays unmeasured.
4. **Decide on Telegram.** If yes: create the channel (e.g. a public name
   like `nerra_ru`), make three invite links (comment, lander, profile),
   create a bot with BotFather and add it as an admin, then set
   `TELEGRAM_RU_CHANNEL` and `TELEGRAM_RU_INVITES` in `engine/ru_audience.py`
   and the secrets `TELEGRAM_BOT_TOKEN` and `TELEGRAM_RU_CHAT`. Run
   `python scripts/post_ru_telegram.py` to read a dry run before any
   `--send`. A daily workflow comes after the first manual posts look right.
5. **Studio:** paste the profile text; pin the comment on the week's top
   RU Shorts.
