"""The stories of the day that the digest call left out (Dec 28 2026).

One call chooses the day's stories and writes them, and its answer comes out
about as long as it always does, however many stories there are. On Dec 24 2026
SpaceX Daily had the clearance for a million data-center satellites and the
report of a $250 billion chip order in its list and told neither; on Dec 27
Tesla Shorts Time passed over Japan dropping its steering-wheel rule for cars
like the Cybercab. Asked for a longer list, the call wrote a shorter one
(``docs/reviews/flagship_depth_review_2026_12_28.md``).

So a second reader gets the list and the episode side by side, once the digest
is final, and names what is missing (at most ``missed_stories``). Code takes a
story only when its articles exist, none of them is cited and no told headline
is about the same thing, and when its figures and names are its articles' own.
A story whose page opens joins its section as the last numbered item, one
sentence long, and the next step writes it from that page like every other item
(``engine/item_writer.py``). One whose page stays shut becomes a sentence in
Also Today.

Opt-in per show (``missed_stories: <the most stories a run may add>``); 0 is
byte-identical. A digest that numbers fewer than :data:`FEWEST_STORIES` takes
as many more as it lacks: SpaceX Ep206 told three of the day's 38 articles.
Like the steps after it, it needs a script that is written after the digest.
⚠️ AUDIO: the script tells what the digest carries.
"""
from __future__ import annotations

import datetime as _dt
import logging
from dataclasses import dataclass, field, replace
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple

from engine import lead_writer as lw
from engine.digest_lint import ALSO_TODAY_SECTION, sections
from engine.lead_story import STRONG_SHARED, StoryTokens

logger = logging.getLogger(__name__)

PROMPT_PATH = lw._PROMPTS / "missed_stories.txt"
AGAIN_PATH = lw._PROMPTS / "missed_again.txt"
RULES_PATH = lw._PROMPTS / "interesting_first.txt"
#: Characters of an article's beginning the second reader sees.
BEGINS = 260
#: Headlines of the past week it is shown: all of them, on most days.
MOST_RECENT = 220
#: Outlets whose page is opened for one story.
PAGES = 2
#: Words of a sentence that tells a story.
FEWEST_WORDS = 8
#: Seconds the whole step may take.
MISSED_DEADLINE_S = 90.0
#: Numbered stories a news episode should have when the day gives them.
FEWEST_STORIES = 8
#: Also Today is a list to the ear beyond this many (``also_today.txt``).
MOST_SHORT = 5
#: The digest lints that ask for a missing story. The whole digest used to be
#: drawn again for them; the second reader adds the story to the one there is.
MENDS = ("broad_story_told", "thin_selection")


@dataclass
class Missed:
    headline: str
    sentence: str
    section: str = ""
    articles: List[dict] = field(default_factory=list)
    #: Why it is not in the digest after all, or "".
    left: str = ""


@dataclass
class Completed:
    digest: str
    #: Added as numbered items, and as one sentence of Also Today.
    items: List[Missed] = field(default_factory=list)
    short: List[Missed] = field(default_factory=list)
    left: List[Missed] = field(default_factory=list)

    @property
    def metrics(self) -> Dict[str, Any]:
        return {"missed_stories_named": len(self.items) + len(self.short) + len(self.left),
                "missed_stories_added": len(self.items), "missed_stories_short": len(self.short)}


def news_sections(digest: str) -> List[str]:
    """The sections a missed story can join: numbered lists, save the ones
    that are built from posts."""
    out: Dict[str, bool] = {}
    for item in lw.numbered_items(digest):
        out[item.section] = out.get(item.section, False) or any("//x.com/" not in u for u in item.urls)
    return [name for name, articles in out.items() if articles]


def told_lines(digest: str) -> List[str]:
    """What the episode tells: every numbered item, then every other section."""
    items = list(lw.numbered_items(digest))
    listed = {item.section.lower() for item in items}
    rest = ((name, " ".join(lw._prose(body).replace("*", " ").split())) for name, body in sections(digest))
    return ([f"{item.headline}: {item.body}" for item in items]
            + [f"{name}: {prose}" for name, prose in rest
               if name and prose and not any(s.startswith(name.lower()) for s in listed)])


def _beginning(article: dict) -> str:
    text = " ".join(lw._article_text(article).split())
    return text[:BEGINS].rsplit(" ", 1)[0] if len(text) > BEGINS else text


def _listed(a: dict) -> str:
    begins = _beginning(a)
    return (f"{' '.join(str(a.get('title') or '').split())} | "
            f"{lw._outlet(str(a.get('source_name') or ''), str(a.get('url') or ''))} | "
            f"{lw._date_label(lw._article_date(a))}" + (f" | {begins}" if begins else ""))


def prompt(*, show_name: str, beat: str, episode_date: _dt.date, told: Sequence[str],
           recent: Sequence[str], articles: Sequence[dict], names: Sequence[str], most: int) -> str:
    lines = [f"[{n}] {_listed(a)}" for n, a in enumerate(articles, 1)]
    return PROMPT_PATH.read_text(encoding="utf-8").format_map({
        "show_name": show_name, "beat": " ".join((beat or "").split()),
        "episode_date": lw._date_label(episode_date), "most": most,
        "told": "\n".join(f"- {line}" for line in told),
        "recent": "\n".join(f"- {line}" for line in list(dict.fromkeys(recent))[-MOST_RECENT:]) or "- none",
        "articles": "\n".join(lines), "sections": "; ".join(names),
        "rules": RULES_PATH.read_text(encoding="utf-8").split("\n", 1)[1].strip()})


def _foreign(story: Missed) -> str:
    """The figures and names of the headline and the sentence that its articles
    do not give, or ""."""
    held = "\n".join(
        f"{a.get('title') or ''}\n{a.get('source_name') or ''}\n"
        f"{lw._outlet(str(a.get('source_name') or ''), str(a.get('url') or ''))}\n{lw._article_text(a)}"
        for a in story.articles)
    text = f"{story.headline}. {story.sentence}"
    figures = lw.unsupported_figures(text, lw.known_figures(held))
    names = dict.fromkeys(lw.unsupported_names(text, held))
    return ", ".join(map(str, list(figures) + list(names)))


def _told(entry: dict) -> Tuple[str, str]:
    """An answer's headline and sentence."""
    return tuple(" ".join(str(entry.get(k) or "").split()).strip("* ") for k in ("headline", "sentence"))


def say_again(stories: Sequence[Missed], ask: Callable[[str], str]) -> None:
    """The stories that name something their articles do not (NASA, for "a Mars
    award"), each written again without it in one call. One that still does
    stays as it is, and so does every one when no answer comes."""
    if not stories:
        return
    blocks = []
    for n, story in enumerate(stories, 1):
        about = "\n".join(f"- {_listed(a)}" for a in story.articles)
        blocks.append(f"[{n}] {story.headline}: {story.sentence}\nNot in its articles: {_foreign(story)}\n"
                      f"Its articles (headline; outlet; day; how it begins):\n{about}")
    try:
        answer = ask(AGAIN_PATH.read_text(encoding="utf-8").format_map({"stories": "\n\n".join(blocks)}))
    except Exception as exc:  # noqa: BLE001 - the stories stay out, as before
        logger.warning("Missed stories: none was written again (%s)", exc)
        return
    for entry in lw.parse_answer(answer, "again"):
        n, (headline, line) = lw._int(entry.get("story")), _told(entry)
        if 0 < n <= len(stories) and len(line.split()) >= FEWEST_WORDS:
            story = stories[n - 1]
            again = replace(story, headline=headline or story.headline, sentence=line)
            if not _foreign(again):
                story.headline, story.sentence = again.headline, line


def named(answer: str, *, digest: str, articles: Sequence[dict], tokens: StoryTokens,
          names: Sequence[str]) -> List[Missed]:
    """The stories in the second reader's answer, each with why it cannot be
    taken, when it cannot."""
    items = list(lw.numbered_items(digest))
    cited = {lw._norm_url(u) for u in lw.urls_in(digest)}
    told = [tokens.tokens(item.headline) for item in items]
    out: List[Missed] = []
    for entry in lw.parse_answer(answer, "missed"):
        numbers = entry.get("articles") if isinstance(entry.get("articles"), list) else [entry.get("articles")]
        story = Missed(*_told(entry),
                       section=next((n for n in names if n == entry.get("section")), names[0]),
                       articles=[articles[n - 1] for n in dict.fromkeys(map(lw._int, numbers))
                                 if 0 < n <= len(articles)])
        about = tokens.tokens(story.headline)
        if not story.articles or len(story.headline.split()) < 4 or len(story.sentence.split()) < FEWEST_WORDS:
            story.left = "no article, or nothing told"
        elif any(lw._norm_url(str(a.get("url") or "")) in cited for a in story.articles):
            story.left = "the digest cites its article"
        elif any(len(about & t) >= STRONG_SHARED for t in told):
            story.left = "the digest tells it"
        else:
            told.append(about)
        out.append(story)
    return out


def _source(story: Missed) -> str:
    return "Source: " + ", ".join(dict.fromkeys(str(a["url"]) for a in story.articles[:lw.MAX_SOURCE_URLS]))


def _insert(digest: str, at: int, block: Sequence[str]) -> str:
    lines = digest.split("\n")
    return "\n".join(lines[:at] + ["", *block] + lines[at:])


def add_item(digest: str, story: Missed) -> str:
    """*story* as the last numbered item of its section."""
    last = [item for item in lw.numbered_items(digest) if item.section == story.section][-1]
    number = lw._int(last.head.strip().split(".")[0].strip("*# ")) + 1
    return _insert(digest, last.end, [
        f"{number}. **{story.headline}**", f"   {story.sentence}", f"   {_source(story)}"])


def add_short(digest: str, story: Missed) -> Optional[str]:
    """*story* as the last sentence of Also Today, or None when the digest has
    no such section or it is full."""
    lines = digest.split("\n")
    start = next((i for i, line in enumerate(lines) if (m := lw._SECTION_RE.match(line))
                  and m.group(1).strip().lower() == ALSO_TODAY_SECTION.lower()), None)
    if start is None:
        return None
    end = start + 1
    while end < len(lines) and not (lw._SECTION_RE.match(lines[end]) or lw._RULE_RE.match(lines[end])):
        end += 1
    if sum(line.lstrip().startswith("**") for line in lines[start:end]) >= MOST_SHORT:
        return None
    while not lines[end - 1].strip():
        end -= 1
    return _insert(digest, end, [f"**{story.headline}:** {story.sentence} {_source(story)}"])


def complete(
    digest: str,
    *,
    show_name: str,
    beat: str,
    episode_date: _dt.date,
    articles: Sequence[dict],
    tokens: StoryTokens,
    ask: Callable[[str], str],
    fetch_more: Callable[[List[dict]], Any],
    most: int,
    recent: Sequence[str] = (),
) -> Completed:
    """*digest* with the stories it left out, at most *most* of them, or as
    many as a thin one lacks. *ask* takes the prompt and returns the answer's
    text; *fetch_more* reads the pages of a story's articles in place."""
    out = Completed(digest=digest)
    listed = [a for a in articles if not lw._is_post(a) and a.get("url")]
    names = news_sections(digest)
    if not (listed and names and most > 0):
        return out
    most = max(most, FEWEST_STORIES - sum(1 for _ in lw.numbered_items(digest)))
    stories = named(
        ask(prompt(show_name=show_name, beat=beat, episode_date=episode_date, told=told_lines(digest),
                   recent=recent, articles=listed, names=names, most=most)),
        digest=digest, articles=listed, tokens=tokens, names=names)
    fresh = [story for story in stories if not story.left]
    for story in fresh:
        fetch_more(story.articles)
    say_again([story for story in fresh if _foreign(story)], ask)
    for story in stories:
        if not story.left and len(out.items) + len(out.short) >= most:
            story.left = "enough stories"
        if not story.left:
            foreign = _foreign(story)
            story.left = f"not in its articles: {foreign}" if foreign else ""
        if story.left:
            out.left.append(story)
            continue
        if any(lw._read_whole(a) for a in story.articles):
            out.digest = add_item(out.digest, story)
            out.items.append(story)
            continue
        longer = add_short(out.digest, story)
        if longer is None:
            story.left = "no page of it opens"
            out.left.append(story)
        else:
            out.digest = longer
            out.short.append(story)
    return out


def report_lines(done: Completed) -> List[str]:
    """The step in the run's log."""
    rows: List[Tuple[str, Missed]] = ([("added", s) for s in done.items] + [("one sentence", s) for s in done.short]
                                      + [(f"left out ({s.left})", s) for s in done.left])
    return [f"{what}: {s.headline} [{s.section}; " + ", ".join(
        lw._outlet(str(a.get("source_name") or ""), str(a.get("url") or "")) for a in s.articles) + f"] {s.sentence}"
        for what, s in rows]
