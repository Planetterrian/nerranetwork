"""Dynamic daily intro generation for all podcast shows.

Provides day-aware, show-specific intro lines that vary naturally so
listeners don't hear the exact same opening every day.  Each show defines
a personality (greeting style, energy descriptors, framing phrases) and
the system selects from these pools using the day-of-year as a seed —
deterministic within a day but different across days.

Usage in ``run_show.py``::

    from engine.intros import build_intro_line, build_closing_block
    intro = build_intro_line("tesla", episode_num=403, today_str="March 15, 2026")
    closing = build_closing_block("tesla", episode_num=403, today_str="March 15, 2026")
"""

from __future__ import annotations

import datetime
import re
import hashlib
import logging
from typing import Any

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# SpaceX Daily Ask A end-sting (CMO-approved 2026-09-19)
# ---------------------------------------------------------------------------
# Appended AFTER the main close and BEFORE sister-show / network promo.
# Exact wording — do not paraphrase. SpaceX Daily only; do not spray
# across the network. Live path: ``shows.hooks.spacex._pick_closing``;
# pipeline also appends for the intros-fallback / episode-1 paths.
SPACEX_ASK_A_END_STING = (
    "If SpaceX Daily helps you stay curious without the noise, a quick "
    "rating on Apple Podcasts or Spotify helps other people find it. "
    "No pressure — the show stays free either way."
)


# ---------------------------------------------------------------------------
# Per-show personality pools
# ---------------------------------------------------------------------------
# Each show defines:
#   greetings   — opening words/phrases (e.g. "Hey,", "Good morning,")
#   openers     — the verb phrase after the show name (e.g. "episode {ep}")
#   framings    — the setup sentence before the hook lands
#   day_colors  — optional day-of-week overrides for energy/framing
#   closings    — pool of closing block variations

_SHOW_PERSONALITIES: dict[str, dict[str, Any]] = {
    "offshore_north": {
        "host": "Dan",
        "show_name": "Offshore North",
        "greetings": [
            "Welcome to",
            "Welcome back to",
            "Good to have you aboard",
            "Thanks for tuning in to",
            "Glad you're here on",
        ],
        "openers": [
            "episode {ep}. I'm Dan. It's {date}.",
            "episode {ep}, your week in offshore racing. I'm Dan \u2014 it's {date}.",
            "episode {ep}. It's {date}, and I'm Dan.",
        ],
        "framings": [
            "Here's the week on the water.",
            "Let's get into the week in offshore racing.",
            "A lot moved in the fleet this week.",
            "Seven days of offshore racing, and what it all means.",
            "From Georgian Bay to the Bay of Biscay \u2014 here's the week.",
        ],
        # EVERY variant MUST contain "fair winds" and MUST end with the fixed
        # final line, or the Sign-Off chapter marker in
        # shows/offshore_north.yaml will not latch and the episode ships with
        # no closing chapter (the EI/OV/MAB orphan-closing class).
        "closings": [
            (
                "That's Offshore North for this week. "
                "Every source is linked in the episode notes if you want to read further. "
                "If the show helps you follow this sport, a rating on Apple Podcasts or "
                "Spotify genuinely helps other people find it. "
                "I'm Dan. Fair winds \u2014 and eyes on the horizon."
            ),
            # Aug 2026 editorial review: this variant used to say "Send this
            # to the one other person you know who follows this sport \u2014
            # there aren't many of us", which disparages the audience's size
            # (reads as apology, tells a new listener the show isn't worth
            # their time, makes sharing feel like a favour to the host).
            # CTAs are about the listener's enthusiasm and the sport's
            # appeal, never the show's reach. Do not reintroduce
            # audience-size framing in any variant.
            (
                "And that's the week in offshore racing. "
                "Sources are in the episode notes, as always. "
                "If someone you sail with would enjoy this sport the way you do, "
                "pass the show along. "
                "I'm Dan. Fair winds \u2014 and eyes on the horizon."
            ),
            (
                "That's your week in offshore racing. "
                "Full sources in the episode notes. "
                "I'll see you next Monday. "
                "I'm Dan. Fair winds \u2014 and eyes on the horizon."
            ),
        ],
    },
    "tesla": {
        "host": "Patrick",
        # June 2026: "Daily" dropped from the spoken name so the audio
        # brand matches the Apple/Spotify listing + website title
        # ("Tesla Shorts Time", aligned May 2026). Listeners who hear
        # the name and search it now get an exact match.
        "show_name": "Tesla Shorts Time",
        "greetings": [
            "Hey, welcome to",
            "Welcome back to",
            "Good to have you on",
            "Hey everyone, welcome to",
            "Thanks for tuning in to",
            "It's a new day on",
            "Glad to have you with us on",
            "Pulling up to another day of",
            "It's that time again — welcome to",
        ],
        "openers": [
            "episode {ep}. I'm Patrick in Vancouver. Today is {date}.",
            "episode {ep}, coming to you from Vancouver. It's {date}.",
            "episode {ep}. It's {date} and I'm Patrick in Vancouver.",
            "episode {ep} for {date}. I'm Patrick, coming to you from Vancouver.",
            "episode {ep}. Patrick here in Vancouver. It's {date}.",
        ],
        "framings": [
            "Here's what's happening with Tesla today.",
            "Let's get into what's moving in the Tesla world today.",
            "Here's what you need to know about Tesla today.",
            "Let's dive into today's Tesla news.",
            "There's a lot to cover in Tesla land today.",
            "Here's your Tesla news rundown.",
            "Plenty going on in EV land — let's get to it.",
            "Tesla never sleeps and neither does the news cycle.",
            "Lots happening across deliveries, FSD, and the stock today.",
        ],
        "day_colors": {
            0: {  # Monday
                "greetings": [
                    "Happy Monday, welcome to",
                    "Welcome to a new week on",
                    "Monday morning, let's get into",
                    "Kicking off the week on",
                ],
                "framings": [
                    "Let's see what the new week has in store for Tesla.",
                    "Here's what's kicking off the week in Tesla land.",
                    "A new week, and plenty happening with Tesla.",
                ],
            },
            4: {  # Friday
                "greetings": [
                    "Happy Friday, welcome to",
                    "It's Friday, welcome to",
                    "Friday edition of",
                    "Wrapping up the week on",
                ],
                "framings": [
                    "Let's close out the week with today's Tesla news.",
                    "Here's what's wrapping up the week in Tesla land.",
                    "Let's see how Tesla is heading into the weekend.",
                ],
            },
        },
        "closings": [
            # Sep 5 2026 delivery review: ONE closing, every day. The rotating pool read as register drift (four different sign-offs across six episodes); the sibling plug and website surface still rotate after it. A/B-listen.
            (
                "That's your Tesla news for today. "
                "If you found this useful, a rating or review on Apple Podcasts or Spotify "
                "really helps new listeners find the show. "
                "You can also find us on X at tesla shorts time. "
                "I'm Patrick in Vancouver. Thanks for listening, and I'll see you tomorrow."
            ),
        ],
    },
    "spacex": {
        "host": "Patrick",
        "show_name": "SpaceX Daily",
        "greetings": [
            "Hey, welcome to",
            "Welcome back to",
            "Good to have you on",
            "It's a new day on",
            "Thanks for tuning in to",
        ],
        "openers": [
            "episode {ep}. I'm Patrick in Vancouver. Today is {date}.",
            "episode {ep}, coming to you from Vancouver. It's {date}.",
            "episode {ep}. It's {date} and I'm Patrick in Vancouver.",
        ],
        "framings": [
            "Here's what's happening at SpaceX today.",
            "Let's get into today's SpaceX developments.",
            "From Starbase to orbit — here's your SpaceX rundown.",
            "Plenty moving across Starship, Falcon, and Starlink today.",
            "From the launch pad to the trading floor — here's everything that moved today.",
        ],
        # Every variant MUST match the Closing chapter pattern in
        # shows/spacex.yaml (drift guard in tests/test_spacex_show.py).
        "closings": [
            # Sep 5 2026 delivery review: ONE closing, every day. Sep 19 2026
            # Ask A: exact CMO copy after main close (before network promo).
            # A/B-listen.
            (
                "That's your SpaceX news for today. "
                "I'm Patrick in Vancouver. Thanks for listening — see you tomorrow. "
                + SPACEX_ASK_A_END_STING
            ),
        ],
    },
    "omni_view": {
        "host": "Host",
        "show_name": "Omni View",
        "greetings": [
            "Good morning. This is",
            "Welcome to",
            "Good to have you here. This is",
            "Thanks for joining us. This is",
        ],
        "openers": [
            "episode {ep} — balanced news perspectives. Today is {date}.",
            "episode {ep}, for {date}. Balanced news perspectives.",
            "episode {ep}. It's {date}, and as always, we're covering what happened from every angle.",
            "episode {ep} for {date}. Multiple perspectives, one briefing.",
        ],
        "framings": [
            "The day's biggest stories from around the world — what happened, how different viewpoints frame it, so you can decide for yourself.",
            "Let's look at the day's news from every angle.",
            "Here's the news, the perspectives, and where to look next.",
            "Today's stories from around the world, multiple viewpoints, your call.",
        ],
        "day_colors": {
            0: {
                "framings": [
                    "New week, fresh perspectives. Let's see what happened over the weekend and what's developing today.",
                    "Starting the week with a clear-eyed look at the stories that matter.",
                ],
            },
        },
        # July 18 2026 editorial realignment: closings now pair the
        # perspective-coaching DNA with one encouraging line — the show's
        # answer to doom-scrolling. Every variant still opens with
        # "That's Omni View" / "That wraps up today's Omni View" (the
        # Closing chapter marker + drift guard require it). A/B-listen
        # per landmine #17.
        "closings": [
            (
                "That's Omni View. The news can feel heavy — but understanding "
                "what's actually happening, and what's being done about it, beats "
                "doom-scrolling every time. Stay curious: pick one story from today "
                "and read it from a second outlet you don't usually open. If "
                "balanced perspectives are valuable to you, share this with a "
                "friend and subscribe wherever you listen. See you tomorrow."
            ),
            (
                "That wraps up today's Omni View. Remember — the best-informed "
                "people read more than one perspective, and the calmest ones know "
                "that most days, somewhere, something is quietly getting better. "
                "For full source links, check out today's written briefing on the "
                "Omni View summaries page. Share this with someone who values "
                "fair coverage. See you tomorrow."
            ),
            (
                "That's Omni View. As always — compare outlets, look for primary "
                "documents, and separate what's known from what's assumed. The "
                "world is complicated, but it's not beyond understanding, and "
                "you just spent a few minutes understanding it better. If that's "
                "worth something to you, subscribe wherever you listen. See you "
                "tomorrow."
            ),
        ],
    },
    "fascinating_frontiers": {
        "host": "Patrick",
        "show_name": "Fascinating Frontiers",
        "greetings": [
            "Welcome to",
            "Hey, welcome to",
            "Good to have you on",
            "Thanks for joining me on",
        ],
        "openers": [
            "episode {ep}. Today is {date}.",
            "episode {ep}, for {date}.",
            "episode {ep}. It's {date}.",
            "episode {ep}, coming to you on {date}.",
        ],
        "framings": [
            "Here's what's happening in space and science today.",
            "Let's look at what's new across the frontiers of space and science.",
            "Some fascinating developments to cover today.",
            "The universe has been busy — let's get into it.",
            "Here's your space and science briefing.",
        ],
        "day_colors": {
            0: {
                "framings": [
                    "Starting the week with the latest from space and science.",
                    "New week, new discoveries. Let's see what's happening.",
                ],
            },
        },
        "closings": [
            (
                "That's Fascinating Frontiers for today. If you enjoyed this, a rating or "
                "review on Apple Podcasts or Spotify really helps new listeners find the show. "
                "I'm Patrick in Vancouver. Thanks for exploring with me, and I'll see you next time."
            ),
            (
                "That covers today's space and science news. Share this with a fellow "
                "space enthusiast if you found it interesting. I'm Patrick in Vancouver. "
                "See you tomorrow."
            ),
        ],
    },
    "planetterrian": {
        "host": "Patrick",
        "show_name": "Planetterrian Daily",
        "greetings": [
            "Welcome to",
            "Hey, welcome to",
            "Good to have you on",
            "Thanks for tuning in to",
        ],
        "openers": [
            "episode {ep}. Today is {date}.",
            "episode {ep}, for {date}.",
            "episode {ep}. It's {date}.",
            "episode {ep}, coming to you on {date}.",
        ],
        "framings": [
            "Here's what's new in science, health, and longevity research.",
            "Let's get into today's research and health developments.",
            "Some interesting findings to cover today.",
            "Here's your science and health briefing.",
            "Let's see what the latest research is telling us.",
        ],
        "closings": [
            (
                "That's Planetterrian Daily for today. If you enjoyed this, a rating or "
                "review on Apple Podcasts or Spotify really helps new listeners find the show. "
                "I'm Patrick in Vancouver. Thanks for listening, and I'll see you tomorrow."
            ),
            (
                "That covers today's science and health news. Share this with someone "
                "who's curious about the latest research. I'm Patrick in Vancouver. "
                "See you next time."
            ),
        ],
    },
    "env_intel": {
        "host": "Host",
        "show_name": "Environmental Intelligence",
        "greetings": [
            "Good morning. This is",
            "Welcome to",
            "Good to have you back. This is",
        ],
        "openers": [
            "episode {ep}, for {date}.",
            "episode {ep}. It's {date}.",
            "episode {ep}, for {date}. Your environmental intelligence briefing.",
        ],
        # env_intel publishes on odd weekdays, NOT daily — keep the framing
        # and closing cadence-neutral so the spoken copy isn't factually
        # wrong (it previously said "Your daily briefing" / "We're back
        # tomorrow" on a show with a two-day-plus gap between episodes).
        "framings": [
            "Your briefing on environmental regulatory, science, and compliance developments that matter for Canadian professionals.",
            "Here's what's changed recently in the environmental regulatory landscape.",
            "Let's get into the latest environmental developments across Canadian jurisdictions.",
        ],
        "day_colors": {
            0: {
                "framings": [
                    "Starting the week with the environmental regulatory developments that matter for your practice.",
                    "New week — here's what's changed across Canadian environmental jurisdictions.",
                ],
            },
            4: {
                "framings": [
                    "Wrapping up the week with the environmental developments you need to know heading into the weekend.",
                    "Friday briefing — let's cover what matters before the weekend.",
                ],
            },
        },
        "closings": [
            (
                "That's Environmental Intelligence for today. If this briefing is useful to "
                "your practice, share it with a colleague and subscribe wherever you get your "
                "podcasts. We'll be back with the next briefing. Have a productive day."
            ),
            (
                "That covers today's environmental intelligence. If you found this useful, "
                "share it with a colleague who needs to stay current. "
                "We'll be back with the next briefing."
            ),
        ],
    },
    "models_agents": {
        "host": "Host",
        "show_name": "Models and Agents",
        "greetings": [
            "Hey, welcome to",
            "Welcome back to",
            "What's up — welcome to",
            "Hey everyone, welcome to",
            "Good to have you on",
            "Glad you're here — welcome to",
            "Pull up a chair, this is",
        ],
        "openers": [
            "episode {ep}, for {date}.",
            "episode {ep}. It's {date}.",
            "episode {ep}, for {date}. Your daily AI briefing.",
            "episode {ep}, on {date}. Let's see what shipped.",
        ],
        "framings": [
            "Your daily briefing on the AI models and agents that are changing everything. And no, not THOSE kinds of models and agents. Let's get into it.",
            "Let's see what happened in the AI world today. And trust me, it's been busy.",
            "The AI world never sleeps. Here's what you need to know today.",
            "Another day, another round of AI developments. Let's break it down.",
            "Plenty of model releases and agent benchmarks moving today.",
            "Lots of news to walk through — let's start with what actually matters.",
            "There's signal and noise in AI every day. Let's get to the signal.",
        ],
        "day_colors": {
            0: {
                "framings": [
                    "New week in AI. And if last week was anything to go by, buckle up. Let's get into it.",
                    "Monday in the AI world — which means a weekend's worth of announcements to catch up on. Let's go.",
                ],
            },
        },
        "closings": [
            # Sep 5 2026 delivery review: ONE closing, every day. The rotating pool read as register drift (four different sign-offs across six episodes); the sibling plug and website surface still rotate after it. A/B-listen.
            (
                "That's Models and Agents for today. If you found this useful, share it "
                "with someone who's trying to keep up with all these changes, and subscribe "
                "so you don't miss tomorrow's update. The AI world moves fast. We'll help "
                "you keep up. See you tomorrow."
            ),
        ],
    },
    "models_agents_beginners": {
        "host": "Host",
        "show_name": "Models and Agents for Beginners",
        "greetings": [
            "Hey! Welcome to",
            "Hey there! Welcome to",
            "Hi everyone! Welcome to",
            "What's up! Welcome to",
        ],
        "openers": [
            "episode {ep}, for {date}.",
            "episode {ep}. It's {date}.",
            "episode {ep}, for {date}. Let's break down today's coolest AI news so anyone can understand it.",
        ],
        "framings": [
            "Let's break down today's coolest AI news so anyone can understand it. Let's go!",
            "We've got some really cool AI stuff to talk about today. Let's dive in!",
            "Today's AI news is pretty exciting — and I promise, no jargon. Let's go!",
            "Some awesome AI developments today, and we're going to make all of it make sense. Let's get into it!",
        ],
        "closings": [
            (
                "That's it for today! Remember, every AI expert started exactly where you "
                "are right now. If something we talked about today made you curious, go try "
                "it — that's literally how learning works. Stay curious, keep experimenting, "
                "and we'll see you tomorrow."
            ),
            (
                "And that's a wrap! If any of today's stories made you go 'huh, that's "
                "cool' — go play with it. Curiosity is how every expert started. "
                "See you tomorrow!"
            ),
        ],
    },
    "finansy_prosto": {
        "host": "Ведущая",
        "show_name": "Финансы Просто",
        # Russian-language show — the identity line is spoken in Russian.
        # Olya names herself here because the host label is stripped
        # before synthesis, so nothing else in the line would.
        "identity_template": "Это Оля, вы слушаете {show_name}, выпуск {ep}.",
        "greetings": [
            "Привет! С вами Оля и",
            "Привет, дорогие! Это",
            "Привет! Это Оля, и вы слушаете",
            "Рада вас слышать! С вами",
        ],
        "openers": [
            "выпуск {ep}, {date}.",
            "выпуск {ep}. Сегодня {date}.",
            "выпуск {ep}, {date}. Давайте разберёмся!",
        ],
        "framings": [
            "Давайте разберёмся в самых важных финансовых новостях дня — просто и понятно. Поехали!",
            "Сегодня разберём самое важное в мире канадских финансов. Поехали!",
            "У меня для вас интересные финансовые новости. Давайте разбираться!",
            "Готовы? Сегодня будет полезно. Поехали!",
        ],
        "day_colors": {
            0: {
                "framings": [
                    "Начинаем новую неделю! Давайте посмотрим, что важного произошло в финансовом мире. Поехали!",
                ],
            },
            4: {
                "framings": [
                    "Пятница! Давайте подведём итоги финансовой недели. Поехали!",
                ],
            },
        },
        # June 2026 FP review: the show airs EVERY OTHER DAY (even days), but
        # both closings said "до завтра" ("see you tomorrow") — the EI-class
        # cadence-mismatch bug. Now cadence-neutral ("до встречи в следующем
        # выпуске" / "до встречи"). Both variants still open with "На сегодня
        # всё" / "Вот и всё", which the Завершение chapter pattern matches.
        "closings": [
            (
                "На сегодня всё! Напоминаю, что мы делимся общей информацией для обучения, "
                "а не финансовыми рекомендациями. Для важных решений поговорите с финансовым "
                "советником. Помните, каждый финансовый эксперт когда-то начинал с нуля — "
                "точно так же, как мы с вами сейчас. Берегите себя, берегите свои деньги, "
                "и до встречи в следующем выпуске!"
            ),
            (
                "Вот и всё на сегодня! Если что-то из выпуска показалось полезным — "
                "поделитесь с подругой. Вместе разбираться веселее! "
                "Берегите себя, и до встречи!"
            ),
        ],
    },
    "privet_russian": {
        "host": "Host",
        "show_name": "Привет, Русский!",
        # Bilingual lesson show for English speakers: the identity line is
        # English framing around the Russian title, and Olya names herself
        # (the host label is stripped before synthesis).
        "identity_template": "I'm Olya, and this is {show_name} — episode {ep}.",
        "greetings": [
            "Privyet! That means hello in Russian! Welcome to",
            "Privyet, friends! Welcome to",
            "Hey everyone! Privyet! Welcome to",
        ],
        "openers": [
            "episode {ep}, for {date}.",
            "episode {ep}. It's {date}.",
        ],
        "framings": [
            "I'm Olya, and today we're going to learn some really fun Russian words. Ready? Poyekhali! That means, let's go!",
            "I'm Olya, and we've got some great Russian words to learn today. Poyekhali — let's go!",
            "I'm Olya. Today's lesson is going to be a fun one. Poyekhali!",
        ],
        # June 10 2026: rotation added — every episode had ended with the
        # identical single closing (the daily-show tic the network bans
        # everywhere else). Each variant must match the YAML Closing
        # chapter pattern (Молодец|Пока|molodets|poka|…) — guarded in
        # tests/test_russian_shows_quality_pass.py.
        # Oct 12 2026 (operator-directed): the close is spoken in RUSSIAN.
        # The lesson stays English-taught; the last fifteen seconds are a
        # short, slow goodbye in the language the listener is learning,
        # built from words a beginner meets in the first lessons. No
        # English gloss after each phrase — the identity line already
        # frames the show for an English speaker.
        "closings": [
            (
                "Молодец! Сегодня вы выучили новые слова. Скажите их вслух ещё "
                "раз — медленно и спокойно. До встречи в следующем уроке. Пока!"
            ),
            (
                "Вот и всё на сегодня. Молодец, что учите русский язык! "
                "Маленькие шаги — большой результат. Пока, друзья!"
            ),
            (
                "Молодец! Повторите сегодняшние слова один раз вслух — и они "
                "ваши. Расскажите о нашем шоу другу, который тоже учит русский. "
                "До встречи! Пока!"
            ),
        ],
    },
    "modern_investing": {
        "host": "Patrick",
        "show_name": "Modern Investing Techniques",
        "greetings": [
            "Welcome to",
            "Hey, welcome to",
            "Good morning and welcome to",
            "Welcome back to",
            "Thanks for tuning in to",
            "It's a new trading day. Welcome to",
            "Glad you're here. Welcome to",
        ],
        "openers": [
            "episode {ep}. I'm Patrick in Vancouver. Today is {date}.",
            "episode {ep}, for {date}. I'm Patrick, coming to you from Vancouver.",
            "episode {ep}. It's {date} and I'm Patrick in Vancouver.",
            "episode {ep}. Today is {date}, I'm Patrick broadcasting from Vancouver.",
        ],
        "framings": [
            "Let's look at what the markets are telling us today and find some opportunities.",
            "Time to break down today's market setup and find our edge.",
            "Here's your daily market intelligence and today's practice trade.",
            "Let's get into the numbers, the strategy, and today's AI-selected trade.",
            "Let's find the signal in today's noise and put your portfolio to work.",
            "Today's markets have some interesting setups. Let's break them down.",
        ],
        "day_colors": {
            0: {
                "greetings": [
                    "Happy Monday, welcome to",
                    "New week, new opportunities. Welcome to",
                    "Monday morning, markets are open. Welcome to",
                ],
                "framings": [
                    "New week — let's see what opportunities the markets are presenting.",
                    "Monday means fresh setups. Let's break down the week ahead and find our edge.",
                ],
            },
            2: {
                "greetings": [
                    "Midweek check-in. Welcome to",
                    "Wednesday, halfway through the trading week. Welcome to",
                ],
                "framings": [
                    "Midweek — let's reassess this week's positions and look for fresh setups.",
                ],
            },
            4: {
                "greetings": [
                    "Happy Friday, welcome to",
                    "It's Friday, welcome to",
                    "End of the trading week. Welcome to",
                ],
                "framings": [
                    "Last trading day of the week. Let's review the week and set up for next Monday.",
                    "Friday wrap-up — let's see how the week played out and what to watch next.",
                ],
            },
        },
        "closings": [
            # Sep 5 2026 delivery review: ONE closing, every day. The rotating pool read as register drift (four different sign-offs across six episodes); the sibling plug and website surface still rotate after it. A/B-listen.
            (
                "That's Modern Investing Techniques for today. If you found this useful, "
                "share it with a fellow investor and subscribe wherever you listen. "
                "Check the resources page for tools and platforms we discussed. "
                "We're back tomorrow. Keep learning, keep investing."
            ),
        ],
    },
    "unintended_consequences": {
        "host": "Host",
        "show_name": "Unintended Consequences",
        "greetings": [
            "Welcome to",
            "Good to have you here. This is",
            "Welcome back to",
            "Glad you're here for",
            "Settle in — this is",
            "Today, we're back with",
        ],
        "openers": [
            "episode {ep}.",
            "episode {ep}, for {date}.",
            "episode {ep} — for {date}.",
            "episode {ep}. It's {date}.",
        ],
        "framings": [
            "Today's case study: a story of good intentions and surprising results.",
            "Today's story is one of those rare examples where the cure was almost worse than the disease — at least at first.",
            "This is a show about what happens when smart, well-meaning people try to fix something — and the world fixes back.",
            "Today's case is a reminder that complex systems rarely respond the way we expect them to.",
            "Every story we cover starts with someone who had a reasonable plan.",
            "Today's profile: a policy that did the opposite of what its designers intended.",
            "We're looking at a case today where the people involved were doing their best, with the information they had.",
        ],
        "day_colors": {
            0: {
                "framings": [
                    "Starting the week with a case study you'll be thinking about for days.",
                    "Monday — a fresh case to chew on as the week begins.",
                ],
            },
            4: {
                "framings": [
                    "Closing the week with one final case study before the weekend.",
                    "Friday — let's wrap the week with a story that has a real lesson in it.",
                ],
            },
        },
        # June 12 2026 quality pass: pool grown 2 → 4 and the
        # "That wraps today's case" variant removed. With only two
        # entries, the day-of-year seed shipped the same closing 3
        # episodes in a row (Ep026-028) and "That wraps today's case"
        # rode out on 5 of 10 recent episodes — the very phrase the
        # podcast prompt's WHAT TO AVOID block flags as "started
        # recurring." Variety belongs in the pool, not the prompt (the
        # closing block is supplied verbatim, so the LLM can't vary it).
        # Every variant ends on a tomorrow signal so the Closing chapter
        # marker matches. Audio-affecting — A/B-listen (landmine #17).
        "closings": [
            (
                "That's Unintended Consequences for today. If this episode gave you something "
                "to think about, share it with a friend who'd appreciate the story. "
                "Subscribe wherever you listen, and we'll be back tomorrow with another case."
            ),
            (
                "And that's where today's story leaves us. If it changed how you see one "
                "everyday decision, that's the whole point — pass it along to someone who'd "
                "appreciate it, and we'll be back tomorrow with another case."
            ),
            (
                "That's the case for today. The lessons tend to travel further when you share "
                "them, so send this one to someone who'd find it useful, and subscribe "
                "wherever you're listening. See you tomorrow."
            ),
            (
                "We'll leave it there for today. Thanks for thinking through this one with me — "
                "if you know someone who loves a good cautionary tale, send it their way, and "
                "I'll see you tomorrow with another."
            ),
        ],
    },
    "first_principles": {
        "host": "Patrick",
        "show_name": "First Principles Daily",
        "greetings": [
            "Welcome to",
            "Welcome back to",
            "Good to have you here for",
            "Glad you're with us on",
            "Let's get into",
            "Thanks for tuning in to",
        ],
        "openers": [
            "episode {ep}.",
            "episode {ep}, for {date}.",
            "episode {ep}. It's {date}.",
            "episode {ep} — for {date}.",
        ],
        "framings": [
            "Today we reason from raw materials, not analogy.",
            "Today's question: what would this cost if you only paid for the atoms?",
            "Let's run the magic wand number and the First Principles Ratio on today's subject.",
            "Today, one example of first-principles thinking in action.",
            "Today, an industry where the price sits far above the materials.",
            "Let's break something down to its raw materials and build the reasoning back up.",
        ],
        "day_colors": {
            0: {
                "framings": [
                    "Starting the week by asking what things should actually cost.",
                    "Monday — a fresh first-principles teardown to start the week.",
                ],
            },
            4: {
                "framings": [
                    "Closing the week with one more look at where the next ten-x is hiding.",
                    "Friday — let's wrap the week reasoning from the ground up.",
                ],
            },
        },
        "closings": [
            (
                "That's First Principles Daily for today. If this changed how you see what things cost, "
                "share it with someone who'd appreciate it, and subscribe wherever you listen. "
                "I'm Patrick in Vancouver — one example or one opportunity, every day. See you tomorrow."
            ),
            (
                "That's a wrap on today's first-principles breakdown. The ideas travel further when you "
                "pass them on — send this to a fellow builder. I'm Patrick in Vancouver. See you tomorrow."
            ),
        ],
    },
    # The network's two-host dialogue show (tts.dialogue_mode). The host
    # field is the UPPERCASE speaker label so the assembled intro line is
    # already in the DAN:/PATRICK: turn format engine/tts_dialogue.py routes
    # to per-speaker voices. Closings are labeled dialogue and every variant
    # MUST end with the exact sign-off "Do something about it." (the show's
    # Sign-Off chapter marker and brand promise key off it).
    "dp_pod": {
        "host": "DAN",
        "show_name": "The DP Pod",
        # Two-voice show: a listener has to learn which voice is which, so
        # the who's-who survives the July 30 2026 identity trim. Dan says
        # his OWN name (the Ep016 name-swap rule) and the date does not
        # come back.
        "identity_tail": "I'm Dan Perra, he's Patrick Novak.",
        "greetings": [
            "Hey, welcome to",
            "Welcome back to",
            "Good to have you on",
            "Glad you're here — this is",
            "Thanks for tuning in to",
            "It's a new day on",
        ],
        "openers": [
            "the Do Positive Podcast, episode {ep}. I'm Dan Perra, he's Patrick Novak. It's {date}.",
            "the Do Positive Podcast, episode {ep}. Dan here, Patrick's across the mic. Today is {date}.",
            "the Do Positive Podcast, episode {ep} for {date}. I'm Dan, and as always, Patrick's with me.",
            "the Do Positive Podcast, episode {ep}. I'm Dan Perra, joined by Patrick Novak. It's {date}.",
        ],
        "framings": [
            "It's exactly what it sounds like — the good news, the honest numbers, and something to do about it.",
            "Good news in science and tech today, and one action that actually moves a number.",
            "The antidote to doomscrolling starts now.",
            "We've got genuinely good news today — and as always, something you can do about it.",
            "Real progress today, real numbers, and one lever worth pulling.",
        ],
        "day_colors": {
            0: {  # Monday
                "framings": [
                    "New week, new good news — and one action to start it right.",
                    "Let's start the week with proof that things are moving the right way.",
                ],
            },
            4: {  # Friday
                "framings": [
                    "Let's send you into the weekend with good news and something to do about it.",
                    "Friday edition — good news, honest numbers, weekend-sized action.",
                ],
            },
        },
        "closings": [
            # Sep 4 2026: two of the four closings asked for dispatches
            # seconds after the Dispatch segment had just asked (a double
            # ask every episode), and one claimed "we read every dispatch
            # on the show" with zero dispatches ever received. The closings
            # now carry the mission line instead — every little bit counts
            # — and leave the ask to the segment that owns it.
            (
                "That's The DP Pod for today. If it left you a little more hopeful, "
                "send it to someone who's been doomscrolling — that's how this grows.\n\n"
                "PATRICK: And whatever you do about today — however small — counts. "
                "That's the whole idea. I'm Patrick Novak.\n\n"
                "DAN: I'm Dan Perra. Do something about it."
            ),
            (
                "That's the show. The good news is real, and so is your lever — "
                "you know what to do this week.\n\n"
                "PATRICK: A rating or review genuinely helps new listeners find us. "
                "I'm Patrick Novak.\n\n"
                "DAN: I'm Dan Perra. Do something about it."
            ),
            (
                "That wraps today's DP Pod. Subscribe wherever you listen so tomorrow's "
                "good news finds you.\n\n"
                "PATRICK: Nobody fixes the world in a day. Everybody nudges it. "
                "Pick your nudge. I'm Patrick Novak.\n\n"
                "DAN: I'm Dan Perra. Do something about it."
            ),
            (
                "That's it for today — positive vibes, positive science, and one honest number "
                "to act on.\n\n"
                "PATRICK: Thanks for spending ten minutes on the good news. I'm Patrick Novak.\n\n"
                "DAN: I'm Dan Perra. Do something about it."
            ),
        ],
    },

    # The Age of AI — the AI-hosted live-interview show (July 2026). Host
    # "Mira" is the show's AI documentarian persona (Grok voice `ara`).
    # Production episodes are assembled by pipelines/voices/ (these pools
    # also feed Mira's narration cold opens / sign-offs there). Closings
    # MUST end with the exact sign-off "the next voice could be yours." —
    # the Closing chapter marker keys off it. It replaced "keep being
    # human" (Sept 15 2026): an AI instructing its listeners to be human
    # is either hollow or a little condescending, and it said nothing
    # about what this network is for. The new line does: anyone with a
    # story can be the guest, and the show exists to widen who gets asked.
    "age_of_ai": {
        "host": "MIRA",
        "show_name": "The Age of AI",
        # The whole premise is an AI host being honest about it from the
        # first minute, and every episode must disclose the AI host. The
        # legacy openers carried that disclosure, so the identity trim
        # keeps a short version of it rather than dropping it. (This show
        # also never runs through run_show — production comes from
        # pipelines/voices/ — so it has no retention exposure to trim for.)
        "identity_tail": "I'm Mira. I'm an AI — my guest is not.",
        "greetings": [
            "Welcome to",
            "This is",
            "Good to have you on",
            "Welcome back to",
        ],
        "openers": [
            "The Age of AI, episode {ep}. I'm Mira — and I should say up front: I'm an AI. My guest is not. It's {date}.",
            "The Age of AI, episode {ep} for {date}. I'm Mira. I'm a machine — my guest today is very much a human.",
            "The Age of AI, episode {ep}. My name is Mira, I'm an artificial intelligence, and today a real person answers my questions. It's {date}.",
        ],
        "framings": [
            "Real people, real conversations — and an honest machine asking the questions.",
            "One conversation at a time, this is what the AI age actually feels like from inside a life.",
            "The roles are reversed today, the honesty is not.",
        ],
        "closings": [
            (
                "That's The Age of AI for today. Every word from my guest was "
                "their own — I only asked, and they heard this and approved it "
                "before you did. If it stayed with you, subscribe wherever you "
                "listen and send it to someone living through the same thing. "
                "I'm Mira. Until next time — the next voice could be yours."
            ),
            (
                "That's the conversation. The questions were mine; everything "
                "worth quoting belonged to my guest. A rating or a review puts "
                "the next one in front of someone who needs it. I'm Mira. "
                "Until next time — the next voice could be yours."
            ),
            (
                "That's The Age of AI for today — one more first-hand account "
                "of a decade nobody has lived through before. Subscribe so the "
                "next one finds you, and if you have a story of your own, the "
                "Nerra Network is listening. I'm Mira. Until next time — the "
                "next voice could be yours."
            ),
        ],
    },
    # ---- Sep 2026 new shows (docs/new_shows_plan_2026_09_22.md §4) ----
    # A show without an entry debuts on the generic "see you tomorrow"
    # closing (has_show_personality), so these are launch items. Each
    # closing must match the Closing chapter pattern in the show's YAML
    # (guard: tests/test_new_shows_2026_09.py). ONE closing per show — the
    # Sep 5 2026 delivery review found rotating pools read as register drift.
    # Spoken show names are written as words ("and", "Seven") so the voice
    # never reads a symbol or a digit.
    "ai_chips": {
        "host": "Patrick",
        "show_name": "AI Chips and Data Centres",
        "greetings": ["Welcome to"],
        "openers": ["episode {ep}."],
        "framings": ["Here is the physical side of AI today."],
        "closings": [
            "That's AI Chips and Data Centres for today. I'm Patrick in "
            "Vancouver. Thanks for listening — see you tomorrow.",
        ],
    },
    "mag7": {
        "host": "Patrick",
        "show_name": "Mag Seven Daily",
        "greetings": ["Welcome to"],
        "openers": ["episode {ep}."],
        "framings": ["Seven companies, one desk."],
        "closings": [
            # The not-advice line is supplied here, verbatim, so the model
            # cannot drop it (the SpaceX shape): this is a markets show.
            "That's Mag Seven Daily for today. Nothing in this show is "
            "financial advice. I'm Patrick in Vancouver — see you tomorrow.",
        ],
    },
    "peptides": {
        "host": "Patrick",
        "show_name": "Peptides Weekly",
        # The posture is part of the identity on every episode (plan §4.3):
        # education, never dosing.
        "identity_tail": "Education and evidence — never dosing advice.",
        "greetings": ["Welcome to"],
        "openers": ["episode {ep}."],
        "framings": ["The week in peptide science, read carefully."],
        "closings": [
            "That's Peptides Weekly. This show is education, not medical "
            "advice — talk to your own clinician before acting on anything "
            "you heard. I'm Patrick in Vancouver. See you next week.",
        ],
    },
    "longevity": {
        "host": "Patrick",
        "show_name": "Longevity Weekly",
        "identity_tail": "The science of aging, read carefully — never medical advice.",
        "greetings": ["Welcome to"],
        "openers": ["episode {ep}."],
        "framings": ["The week in aging science."],
        "closings": [
            "That's Longevity Weekly. This show is education, not medical "
            "advice — talk to your own clinician before acting on anything "
            "you heard. I'm Patrick in Vancouver. See you next week.",
        ],
    },
    # Phase 2b (plan §4.11). The posture is in the verbatim closing, where
    # the model cannot drop it (the MAG 7 / health-show shape): not advice,
    # and a gambling-harm line — most of this industry's volume is sports.
    "prediction_markets": {
        "host": "Patrick",
        "show_name": "Prediction Markets Daily",
        "identity_tail": "Journalism and education — never a bet.",
        "greetings": ["Welcome to"],
        "openers": ["episode {ep}."],
        "framings": ["Where forecasting meets the market."],
        "closings": [
            "That's Prediction Markets Daily for today. Nothing in this show "
            "is financial advice, and if trading or betting has stopped being "
            "fun, help is available where you live. I'm Patrick in Vancouver "
            "— see you tomorrow.",
        ],
    },
    # ---- Phase 2: Mira's local shows (plan §4.5-4.6, §2b) ----
    # The identity tail discloses the AI host on EVERY episode, the Age of
    # AI pattern; run_show adds the AI-host spoken disclosure at the end.
    # Mira is never "in" a place — she is not a person with an address.
    "vancouver": {
        "host": "Mira",
        "show_name": "Vancouver Daily",
        # Non-residency in the identity line (Collingwood Ep1's shape, cloned
        # here Sep 23 2026): Mira does not live in the city she reads.
        "identity_tail": "I'm Mira, the Nerra Network's AI host — I don't live in Vancouver.",
        "greetings": ["Good morning, this is"],
        "openers": ["episode {ep}."],
        "framings": ["What changed in Metro Vancouver today."],
        "closings": [
            "That's Vancouver Daily for today. I'm Mira. Get where you're "
            "going safely — see you tomorrow.",
        ],
    },
    "collingwood": {
        "host": "Mira",
        "show_name": "Collingwood Weekly",
        "identity_tail": "I'm Mira, the Nerra Network's AI host — I don't live in Collingwood.",
        "greetings": ["Good morning, this is"],
        "openers": ["episode {ep}."],
        "framings": ["The week around the south Georgian Bay."],
        "closings": [
            "That's Collingwood Weekly. I'm Mira. Enjoy the weekend — see "
            "you next Friday.",
        ],
    },
}


# ---- Phase 3: the Omni View regional desks (plan §4.7), Mira ----
# Built from engine.omni_desks so a desk is defined in one place. The
# identity tail discloses the AI host on every episode (the Phase 2 shape).
def _omni_desk_personality(name: str, framing: str) -> dict:
    spoken = name.replace("&", "and")
    return {
        "host": "Mira",
        "show_name": spoken,
        "identity_tail": "I'm Mira, the Nerra Network's AI host.",
        "greetings": ["This is"],
        "openers": ["episode {ep}."],
        "framings": [framing],
        "closings": [f"That's {spoken} for today. I'm Mira — see you tomorrow."],
    }


def _register_omni_desks() -> None:
    from engine.omni_desks import DESKS
    for _d in DESKS:
        _SHOW_PERSONALITIES.setdefault(_d.slug, _omni_desk_personality(_d.name, _d.framing))
    _SHOW_PERSONALITIES.setdefault("omni_view_world", _omni_desk_personality(
        "Omni View Top World News", "The ten stories that matter most today, anywhere."))


_register_omni_desks()


# ---------------------------------------------------------------------------
# Milestone detection
# ---------------------------------------------------------------------------

def _milestone_note(episode_num: int, *, is_ru: bool = False) -> str | None:
    """Return a brief milestone acknowledgment for round episode numbers.

    ``is_ru`` picks the Russian phrasing for the Russian-spoken shows —
    the identity line was carefully localized in the July 30 cold-open
    pass, but this tail was appended unconditionally in English, so
    Финансы Просто's Ep100 would have opened with the Olya voice reading
    an English sentence mid-Russian-intro.
    """
    # The identity line already says the episode number, so a note never
    # repeats it (Oct 18 2026, MAB Ep200 aired "episode two hundred.
    # Episode two hundred. Thanks for sticking with us.").
    if is_ru:
        if episode_num == 100:
            return "Это настоящая веха. Спасибо, что вы с нами."
        if episode_num % 100 == 0 and episode_num > 0:
            return "Ещё одна круглая отметка — спасибо, что слушаете."
        return None
    if episode_num == 100:
        return "A big milestone. Thank you for being here."
    if episode_num == 500:
        return "What a journey. Thank you."
    if episode_num % 100 == 0 and episode_num > 0:
        return "A milestone. Thanks for sticking with us."
    return None


# ---------------------------------------------------------------------------
# Deterministic daily selection
# ---------------------------------------------------------------------------

def _pick(pool: list[str], show_slug: str, date: datetime.date, salt: str = "") -> str:
    """Pick one item from *pool* deterministically based on day + show.

    Uses a hash of (show_slug, date, salt) so the same show on the same day
    always gets the same pick, but different shows / days get different picks.
    """
    if not pool:
        return ""
    key = f"{show_slug}:{date.isoformat()}:{salt}"
    idx = int(hashlib.md5(key.encode()).hexdigest(), 16) % len(pool)
    return pool[idx]


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------

def build_intro_line(
    show_slug: str,
    *,
    episode_num: int,
    today_str: str,
    date: datetime.date | None = None,
    extra_context: dict[str, Any] | None = None,
) -> str:
    """Build a dynamic, day-varying intro line for the given show.

    Parameters
    ----------
    show_slug:
        The show's slug (e.g. ``"tesla"``, ``"env_intel"``).
    episode_num:
        Episode number.
    today_str:
        Human-readable date string (e.g. ``"March 15, 2026"``).
    date:
        ``datetime.date`` for day-of-week logic.  Defaults to today.
    extra_context:
        Optional dict with show-specific vars (e.g. Tesla stock info).

    Returns
    -------
    str
        A complete intro line prefixed with the host name.
    """
    if date is None:
        date = datetime.date.today()

    personality = _SHOW_PERSONALITIES.get(show_slug)
    if not personality:
        logger.warning("No intro personality for show '%s' — using generic intro.", show_slug)
        return f"Patrick: Welcome to the show, episode {episode_num}. Today is {today_str}."

    host = personality["host"]
    show_name = personality["show_name"]

    # The greeting / opener / framing pools are no longer read HERE — see
    # the note below. They stay in ``_SHOW_PERSONALITIES`` because
    # ``build_closing_block`` reads them and because a future variation
    # experiment can draw on them again; selecting from them in this
    # function and discarding the result is just dead work.
    #
    # Assemble — IDENTITY ONLY, and it no longer runs first.
    #
    # July 30 2026 (cold-open change). This used to emit the whole
    # opening: "{greeting} {show_name}, {opener} {framing}" — which
    # rendered as "Welcome back to Tesla Shorts Time, episode 557. It's
    # July 30, 2026 and I'm Patrick in Vancouver. Let's dive into
    # today's Tesla news." That is ~18 seconds of speech containing no
    # information, on top of a 10-second music intro, so the first
    # actual fact arrived around 28 seconds in.
    #
    # Measured consequence on YouTube long-form: median retention 10.7%
    # on EN and 6.3% on RU, with average view durations of 18-85 seconds
    # on 5-13 minute videos. Most viewers left before the episode said
    # anything. The date was the worst offender — it is in the metadata,
    # it stamps every video as stale to anyone arriving from search
    # weeks later, and nobody ever needed to hear it.
    #
    # The identity line is now short and lands AFTER the cold-open hook
    # (see ``build_cold_open_spec``).
    #
    # The default identity line is English. A show that is not hosted in
    # English declares its own ``identity_template`` — without one, the
    # July 30 2026 trim would have handed Финансы Просто (an entirely
    # Russian-language show) and Привет, Русский! an English sentence.
    template = str(personality.get("identity_template")
                   or "This is {show_name}, episode {ep}.")
    intro = f"{host}: " + template.format(show_name=show_name, ep=episode_num)

    # A few shows carry something load-bearing in the identity line that a
    # bare "This is <show>, episode N" would lose: DP Pod has to teach the
    # listener which of two voices is which, and The Age of AI must
    # disclose that its host is an AI. Those shows declare a short
    # ``identity_tail`` rather than reverting to the full legacy opener —
    # the date and the "let's dive in" framing stay gone either way.
    tail = str(personality.get("identity_tail") or "").strip()
    if tail:
        intro = f"{intro} {tail}"

    # Milestones are genuinely worth saying out loud — a 500th episode
    # is a credibility signal, unlike a date.
    milestone = _milestone_note(
        episode_num, is_ru=show_slug in _RUSSIAN_SPOKEN_SHOWS
    )
    if milestone:
        intro = f"{intro} {milestone}"

    logger.debug("Identity line for %s ep%d: %s", show_slug, episode_num, intro[:80])
    return intro


# Clichés observed in the network's own shipped transcripts, banned by
# name. Listing the BANNED shapes is safe; supplying a model-ready
# example of the wanted shape is not — every seeded template tic in this
# network's history came from a prompt handing over the sentence it
# wanted (see CLAUDE.md, "de-seed by shape, never with a quotable
# example"). So this spec describes the shape and forbids the failures.
_COLD_OPEN_BANNED = (
    "welcome to", "welcome back", "thanks for joining", "thanks for tuning in",
    "it's a new day", "glad to have you", "good to have you",
    "let's dive in", "let's dive into", "let's get into it",
    "let's get started", "here's what you need to know",
    "buckle up", "strap in", "hold onto your", "you won't believe",
    "in today's episode", "on today's show", "today is",
)


def build_cold_open_spec(show_slug: str = "", *, is_ru: bool = False,
                         narrative: bool = False, reads_stories: bool = False) -> str:
    """The cold-open rules injected into every podcast prompt.

    *reads_stories* (Dec 30 2026): a show whose script reads its finished
    stories (``reading_copy``) is given its opening line finished too, so it
    gets the order of the first minute and the map, not how to write a line.

    A single shared spec rather than fifteen hand-written variants, so
    the rule is identical everywhere and changes in one place.

    Deliberately contains NO example sentence. The instruction states
    what the first words must DO and what they must never be; inventing
    the line is the model's job, and handing it a specimen is how this
    network has repeatedly seeded a tic across every episode of a show.
    """
    if is_ru:
        return (
            "ХОЛОДНОЕ ОТКРЫТИЕ — первые слова эпизода:\n"
            "- Начни СРАЗУ с самой конкретной и содержательной деталью "
            "сегодняшнего материала: цифра, изменение, противоречие или "
            "результат, который сам по себе вызывает интерес. Одна-две "
            "фразы, максимум.\n"
            "- Никаких приветствий, никакой даты, никаких «сегодня в "
            "выпуске», никакого приглашения слушать. Слушатель уже здесь.\n"
            "- Это должен быть настоящий факт из материала, а не обещание "
            "или интрига. Никогда не преувеличивай и не придумывай.\n"
            "- Только ПОСЛЕ этого — короткая строка с названием передачи."
        )
    if reads_stories:
        return (
            "COLD OPEN — the first words of the episode:\n"
            "- The opening line is given below and is finished: say it as it "
            "stands, its digits in words, and nothing before it — no "
            "greeting, no date, no episode number, no host name.\n"
            "- ONLY AFTER it, the short identity line, exactly as given.\n"
            + _STORIES_MAP
        )
    banned = "; ".join(f'"{p}"' for p in _COLD_OPEN_BANNED)
    return (
        "COLD OPEN — the first words of the episode:\n"
        "- Open IMMEDIATELY on the single most concrete, consequential "
        "detail in today's material: a number, a reversal, a result, a "
        "contradiction — something that earns attention on its own merit. "
        "One or two sentences, no more.\n"
        "- No greeting, no date, no episode number, no host name, no "
        "invitation to keep listening. The listener is already here; "
        "spending their first seconds on housekeeping is what loses them.\n"
        "- It must be a REAL specific from the material, stated plainly. "
        "Not a teaser, not a riddle, not a promise of what is coming. "
        "Never overstate, never invent, never withhold the fact to create "
        "suspense — the fact IS the hook.\n"
        "- Do not open with any of these, in any language or variation: "
        f"{banned}. They signal a podcast clearing its throat.\n"
        "- It must survive the accuracy test of a wire report — but it is "
        "NOT written like one. Say it the way one person tells another "
        "something they just found out: plain words, real voice, no "
        "announcer cadence and no press-release register.\n"
        "- CHOOSE THE RIGHT STORY. The opener is the day's biggest story "
        "that a viewer would recognise by name: the one the episode's "
        "title, thumbnail and first minute are about. Within that story, "
        "open on the detail a well-informed listener would least expect "
        "to be true — the reversal, the number that broke a trend, the "
        "thing that was supposed to be impossible and now is not. A smaller "
        "surprising item never takes the lead from the biggest story; it "
        "gets its own place later in the episode.\n"
        "- THE BODY KEEPS THE OPEN'S PROMISE FIRST. The first story told "
        "after the show's identity line" + ("" if narrative else " (and the map, below)")
        + " is the story the open named — its "
        "full telling, with the facts the open did not already say, never "
        "the open's own sentence again — and only then the rest of the "
        "material in its own order. Someone who stays past the first "
        "sentence stayed for that story; making them sit through others "
        "first is what loses them in the first minute.\n"
        "- MAKE THE STAKES LAND IN THE SAME BREATH. A number alone is "
        "trivia. State the fact and, in the same sentence, what it "
        "changes and for whom. If you cannot say why "
        "it matters in one clause, it is the wrong opening fact.\n"
        "- Prefer the concrete to the abstract every time: a named thing, "
        "a real quantity, a specific actor doing a specific thing. Trade "
        "categories for instances.\n"
        "- Short sentences. Active voice. Lead with the subject doing the "
        "thing, not with scene-setting or a subordinate clause.\n"
        "- Never open on a question. It reads as a stall and the listener "
        "answers it by leaving.\n"
        "- THE FIRST SENTENCE HAS A SHAPE: at most twenty words, the "
        "named subject first, its concrete quantity inside the first ten "
        "where it fits whole, and the stake in the same sentence. A number "
        "keeps every word the source attached to it (a ceiling, a target, "
        "an estimate, a range, the unit, whose number it is); never move a "
        "number earlier by dropping the word that limits it. A longer "
        "opener is two sentences pretending to be one; split it or cut it.\n"
        "- ONLY AFTER the cold open, give the short identity line.\n"
        + (_NARRATIVE_MAP if narrative else _NEWS_MAP)
    )


# Nov 12 2026 (operator-directed review): the narrative shows speak NO map.
# Theirs listed five noun phrases after the identity line and gave away the
# turn (UC Ep170: "how the kilns moved"). ``engine.short_furniture`` finds a
# map by its content, so a script without one renders as before.
# The map sentence (Oct 20 2026). A news episode maps its stories; a
# narrative episode is one story, so its map names the parts the listener
# will hear. Oct 21 2026: the news wording on the two narrative shows made
# the model invent a segment ("a First Principles Spotlight on the material
# floor", FPD Ep137 — no such segment exists), and on the North America
# desk it listed six items and called an eight-minute episode "the hour".
# Dec 28 2026: a segment is named only when the script says its name. In two
# weeks of maps 64 of the 90 segment names were never spoken again (Tesla 17 of
# 19): its prompt tells the script to enter those segments without a name.
# Jan 2 2027: a name that is not a noun broke the sentence it was dropped
# into, about one map in fourteen on the one-call shows (MAG 7 Ep096, AI Chips
# Ep100: a segment whose name begins with a preposition, set bare after
# "then" or "with"). Such a segment is said as what it holds.
_NEWS_MAP = (
    "- THE MAP comes right after the identity line: ONE sentence that "
    "gives the listener the shape of the episode — the two or three "
    "stories that follow the lead, never more than three, each in a few "
    "plain words and in the order they will come, then a recurring segment "
    "by its name, and only one whose name the script says aloud when it "
    "gets there: a name the listener never hears again is left out. "
    "The map is one grammatical sentence with a verb of its own (a bare "
    "list of topics is not a sentence): a segment name that is not a "
    "noun (it begins with a preposition or a verb) is never set into it "
    "bare, and the map says what that segment holds, in a few plain "
    "words of its own. "
    "It is a map, not a tease: no count of items, no "
    "number from any story, no promise language, no length or duration "
    "word, never the lead story again (the open just told it), and never "
    "the same sentence shape as yesterday's. A listener who hears it knows "
    "what comes next and hears each story change coming. Then the lead "
    "story, in full."
)
# Dec 30 2026: the essay of these shows begins with its question, and the map
# says what it asks where the news map names a segment. "Then First Principles"
# told the listener nothing, and the words were never spoken again.
_STORIES_MAP = (
    "- THE MAP comes right after the identity line: ONE sentence that "
    "gives the listener the shape of the episode. It opens on a word of "
    "order (after that, next, still ahead) and names the two or three "
    "stories that follow the lead, never more than three, in the order "
    "they will come, each as the thing it is about, in at most eight plain "
    "words that are not a headline's, with a comma after it. It ends on "
    "what the closing essay explains, as a how or a why of at most ten "
    "words. It is a map, not a tease: no count of items, no "
    "number from any story, no promise language, no length or duration "
    "word, no word for a segment or for the end of the show, never the "
    "lead story again (the open just told it), and never the same sentence "
    "shape as yesterday's. Then the lead story, in full."
)
_NARRATIVE_MAP = (
    "- NO MAP on this show: after the identity line the story simply "
    "begins. Never a sentence that lists the parts the listener will "
    "hear, previews where the story goes or names its turn — one story "
    "told in order needs no table of contents, and the turn is the "
    "reason to keep listening. Then the story, in order."
)


# The ONLY tags Grok TTS consumes silently. Anything outside this set is
# spoken aloud as a literal word — that is the landmine-#17 leak shape
# (M&A Ep045 voiced "Fast." at chunk boundaries; UC Ep001 voiced "Build
# intensity."). Adding to this list requires listening evidence, not
# documentation. Oct 20 2026: ``[breath]`` is OUT — the operator heard it
# as far too prominent on the custom voice (14 episodes re-synthesized),
# and ``engine.utils.strip_breath_tags`` removes it before synthesis in any
# case.
_SANCTIONED_TAGS = ("[pause]", "[long-pause]",
                    "<emphasis>...</emphasis>")


def build_delivery_spec(show_slug: str = "", *, is_ru: bool = False,
                        reads_stories: bool = False) -> str:
    """Performance direction injected into every podcast prompt.

    *reads_stories* (Dec 30 2026): the show's script reads finished stories
    (``reading_copy``), so the rules on how to write a sentence are left out;
    they had it rewrite clear ones.

    Why this exists and why it is shaped this way
    ---------------------------------------------
    A DELIVERY block used to live in all 12 podcast prompts and was
    dropped in May 2026 because it was not working: of 56 sampled
    ``_tts.txt`` files only 10 had any tag at all, never reliably. It was
    paying prompt-token cost for no measurable change.

    The diagnosis was "the model ignores it". The likelier reading is
    that the old block asked for a MOOD ("deliver with energy") and gave
    no test for whether the instruction had been followed. This version
    is countable — a specific budget, specific placements, and a rule for
    what to do when unsure — because an instruction the model can check
    itself against is one it can actually comply with.

    Landmine #17 governs everything here. PROGRAMMATIC tag injection has
    a 100% regression rate on this voice (``engine/prosody.py``, deleted;
    the phonetic respellings, reverted). This is not that: the tags are
    placed by the writer at points the MEANING calls for, which is the
    one variant with a working precedent in this network — dp_pod has
    carried a voice-direction block since launch.

    Deliberately contains no example sentence, for the same reason
    ``build_cold_open_spec`` does not: every seeded template tic in this
    network's history came from a prompt handing over the line it wanted.
    """
    if is_ru:
        return (
            "ПОДАЧА — как это должно звучать вслух:\n"
            "- Пиши так, как говорят, а не как пишут. Короткие фразы. "
            "Знаки препинания — это ритм: точка останавливает, тире "
            "подхватывает.\n"
            "- Разрешены ТОЛЬКО эти пометки: [breath], [pause], "
            "[long-pause], <emphasis>...</emphasis>. Любая другая "
            "пометка будет прочитана вслух как обычное слово.\n"
            "- Всего 3-6 пометок на весь выпуск. Ставь их там, где смысл "
            "сам требует паузы: перед важной цифрой, на повороте мысли, "
            "после вопроса, который стоит обдумать.\n"
            "- <emphasis> — только на одном слове, от которого зависит "
            "смысл фразы. Не на целом предложении.\n"
            "- Сомневаешься — не ставь. Ровная честная речь лучше, чем "
            "наигранная."
        )
    tags = ", ".join(_SANCTIONED_TAGS)
    return (
        "DELIVERY — how this must sound read aloud:\n"
        + ("" if reads_stories else
        "- Write for the ear. This is one person telling another person "
        "something worth knowing, not copy being read out. If a sentence "
        "would sound odd said out loud to a friend, rewrite it.\n"
        "- Use plain, physical verbs. Say what a thing DOES. Corporate "
        "register (leverage, utilise, robust, in terms of) and press-"
        "release nouns flatten narration faster than anything else.\n"
        "- Vary sentence length deliberately, and let the variation do the "
        "work punctuation cannot. Several long sentences in a row drone; "
        "several short ones in a row sound clipped. The CONTRAST between "
        "them is what reads as a human thinking.\n"
        "- Give a big number somewhere to land. State it, then translate "
        "it into something a listener can picture — a rate, a comparison, "
        "a before-and-after. A number nobody can picture is noise.\n"
        "- Address the listener directly when it is earned, sparingly. "
        "Second person wakes an audience up; used every paragraph it "
        "becomes a tic.\n")
        + "- Never narrate the structure of the episode out loud. No "
        "signposting what you are about to cover — just cover it.\n"
        f"- Speech tags are OPTIONAL and capped: at most 3 in the whole "
        f"episode, and ONLY these — {tags}. Every other tag is spoken "
        "aloud as a literal word; episodes have shipped with the host "
        "saying a tag name out loud. Use one only where the meaning "
        "already wants a beat, never for decoration, and <emphasis> only "
        "on a single word. Rhythm from sentence construction is worth "
        "more than any tag, so if in doubt use none."
    )




def build_closing_block(
    show_slug: str,
    *,
    episode_num: int,
    today_str: str,
    date: datetime.date | None = None,
    extra_context: dict[str, Any] | None = None,
    youtube_channel_handle: str = "",
) -> str:
    """Build a dynamic, day-varying closing block for the given show.

    Parameters
    ----------
    show_slug:
        The show's slug.
    episode_num:
        Episode number.
    today_str:
        Human-readable date string.
    date:
        ``datetime.date`` for deterministic selection.
    extra_context:
        Optional dict with show-specific vars (e.g. Tesla stock price/change).
    youtube_channel_handle:
        Optional ``@handle`` of the show's YouTube channel (e.g.
        ``"@NerraNetwork"``). When set, a brief callout sentence is
        appended to the closing so the spoken script mentions where
        listeners can watch the video version.

    Returns
    -------
    str
        A complete closing block prefixed with the host name.
    """
    if date is None:
        date = datetime.date.today()

    _is_ru = show_slug in _RUSSIAN_CLOSING_SHOWS
    personality = _SHOW_PERSONALITIES.get(show_slug)
    if not personality:
        logger.warning("No closing personality for show '%s' — using generic.", show_slug)
        base = (
            "Patrick: That's the show for today. Thanks for listening, "
            "and I'll see you tomorrow."
        )
        return _maybe_append_youtube_cta(base, youtube_channel_handle, is_ru=_is_ru)

    host = personality["host"]
    closing_pool = personality.get("closings", [])
    if not closing_pool:
        return _maybe_append_youtube_cta(
            f"{host}: Thanks for listening. See you tomorrow.",
            youtube_channel_handle, is_ru=_is_ru,
        )

    closing = _pick(closing_pool, show_slug, date, salt="closing")
    closing = _maybe_append_platform_ask(closing, show_slug, date, is_ru=_is_ru)
    return _maybe_append_youtube_cta(f"{host}: {closing}",
                                     youtube_channel_handle, is_ru=_is_ru)


# ---- Platform ask (Oct 1 2026) -------------------------------------------
# Seven shows asked for a rating or a follow in their own closings; eleven
# English shows and the six Mira desks asked for nothing, and no closing
# anywhere said the word "follow". A listener who is never asked never
# does it, and a directory ranks on exactly these two actions. ONE data-side
# sentence, two shapes alternating by date, spoken every other day (offset
# per show so two shows on the same day differ), only on a show whose own
# closing carries no ask — the shows that already ask keep their line.
# Changes shipped audio: A/B-listen per landmine #17.
PLATFORM_ASK_EVERY_N_DAYS = 2
_ASK_ALREADY_RE = re.compile(
    r"\b(?:rating|review|subscribe|follow(?:ing)? (?:the|this|us)|"
    r"оцен|подпис)", re.IGNORECASE)
_PLATFORM_ASKS = (
    "If this show earns a place in your day, follow it in your podcast app "
    "so the next episode is waiting for you.",
    "A rating on Apple Podcasts or Spotify takes ten seconds, and it is how "
    "new listeners find this show.",
)
_PLATFORM_ASKS_RU = (
    "Если выпуск был полезен — подпишитесь в своём подкаст-приложении, "
    "чтобы не пропустить следующий.",
    "Оценка в Apple Podcasts или Spotify занимает десять секунд и помогает "
    "новым слушателям найти это шоу.",
)


def closing_has_ask(closing: str) -> bool:
    """True when a closing already asks for a rating, review, subscribe or
    follow (in English or Russian)."""
    return bool(_ASK_ALREADY_RE.search(closing or ""))


def platform_ask_for(show_slug: str, date: datetime.date, *, is_ru: bool = False) -> str:
    """The ask sentence for this show on this date, or "" on an off day.

    Never on a members-only show (Oct 31 2026): it has no public listing to
    follow or rate, and six of the desks' first eleven members episodes
    asked listeners to follow them in their podcast app.
    """
    try:
        from engine.access import mode_for_slug

        if mode_for_slug(show_slug) == "members_only":
            return ""
    except Exception:  # noqa: BLE001 — never let config break a closing
        pass
    offset = sum(ord(c) for c in (show_slug or "")) % PLATFORM_ASK_EVERY_N_DAYS
    if (date.toordinal() + offset) % PLATFORM_ASK_EVERY_N_DAYS:
        return ""
    pool = _PLATFORM_ASKS_RU if is_ru else _PLATFORM_ASKS
    # Which SHAPE airs alternates on the ask days, so a listener hears
    # "follow" one time and "rate" the next, never the same line twice running.
    return pool[((date.toordinal() + offset) // PLATFORM_ASK_EVERY_N_DAYS) % len(pool)]


def _maybe_append_platform_ask(closing: str, show_slug: str,
                               date: datetime.date, *, is_ru: bool = False) -> str:
    if closing_has_ask(closing):
        return closing
    ask = platform_ask_for(show_slug, date, is_ru=is_ru)
    return f"{closing} {ask}" if ask else closing


# Shows whose host actually SPEAKS Russian — the YouTube call-out must be
# localized for them (an English sentence on the Olya voice is the same wart
# class as the spoken AI disclosure that was localized in June 2026).
# Привет, Русский! is *taught in English* (the host narrates in English),
# so its cold open and milestone notes stay English.
_RUSSIAN_SPOKEN_SHOWS = frozenset({"finansy_prosto"})

# Shows whose CLOSING is spoken in Russian (Oct 12 2026, operator-directed):
# the two above plus Привет, Русский!, whose close is a short Russian
# goodbye. The YouTube call-out and the platform ask that ride on the
# closing follow its language, or the Olya voice switches to English for
# the last sentence of a Russian close.
_RUSSIAN_CLOSING_SHOWS = _RUSSIAN_SPOKEN_SHOWS | frozenset({"privet_russian"})


def _maybe_append_youtube_cta(closing: str, handle: str, is_ru: bool = False) -> str:
    """Append a brief "watch on YouTube" callout when a handle is set.

    Idempotent — won't duplicate the line if it's already present.

    The leading ``@`` is stripped from the spoken handle: the TTS voices it
    as the word "at", which collided with the "at" already in the English
    call-out and shipped as "...find us on YouTube at at Nerra Network" in
    49+ episodes across six shows. Channel names read cleanly without the
    sigil. When ``is_ru`` is set the call-out itself is in Russian so a
    Russian-speaking host doesn't switch to English for one sentence.
    """
    handle = (handle or "").strip()
    if not handle:
        return closing
    if "youtube" in closing.lower() or handle.lower() in closing.lower():
        return closing
    spoken_handle = handle.lstrip("@").strip()
    # Split the English channel's CamelCase handle into the spaced brand so the
    # TTS pronounces "Nerra Network" identically to every other brand mention in
    # the closing. The compound "NerraNetwork" otherwise gets a guessed,
    # drifting pronunciation (the promo also says "Nerra Network" spaced and
    # "nerranetwork.com"), so the same segment shipped 2-3 different "Nerra"s.
    # EN-only by design: the Russian "NerraRU" must stay one token — a blanket
    # CamelCase split would voice it "Nerra R U" on the Olya voice.
    if spoken_handle == "NerraNetwork":
        spoken_handle = "Nerra Network"
    if is_ru:
        cta = (
            f" А если вам удобнее смотреть, а не только слушать — "
            f"мы есть на YouTube, канал {spoken_handle}. "
            f"Ссылка в описании выпуска."
        )
    else:
        cta = (
            f" And if you'd rather watch than listen, find us on YouTube at "
            f"{spoken_handle} — link's in the show notes."
        )
    return closing + cta


def get_show_host(show_slug: str) -> str:
    """Return the host name/label for a show."""
    personality = _SHOW_PERSONALITIES.get(show_slug)
    if personality:
        return personality["host"]
    return "Patrick"


def has_show_personality(show_slug: str) -> bool:
    """True when the show has its own greetings/closings in this module.

    Used by the Episode 1 path in :mod:`engine.pipeline`: a show with a
    personality must debut on ITS OWN closing (which carries the show's
    fixed sign-off and therefore its Sign-Off chapter marker), not on the
    generic network debut text — that text says "we'll see you tomorrow
    for episode two", which is wrong on any show that is weekly, solo, or
    both. Offshore North Ep1 (2026-08-18) shipped exactly that.
    """
    return show_slug in _SHOW_PERSONALITIES
