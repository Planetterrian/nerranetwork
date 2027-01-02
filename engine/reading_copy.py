"""The copy the host reads from (Dec 30 2026, SpaceX Daily and Tesla Shorts Time).

Since Dec 28 2026 a flagship's stories are finished before its script is
written: ``engine/lead_writer.py``, ``engine/item_writer.py`` and
``engine/essay_writer.py`` tell each of them for the ear from its own articles,
and a checker reads every sentence beside those articles. The first whole run
of that, on Dec 29, then lost much of it on the way to the microphone. The
script step still ran the rule of the days when a digest was notes ("source
material, not a draft: write every sentence yourself"), and thought for four
minutes about how to say clear sentences differently. "The buyer is Matt Holm,
a Texas real estate agent" aired as "Matt Holm, CarScoops reports, is a Texas
real estate agent ..., the private buyer who took that first steering-wheel-less
Cybercab"; sixteen stories of Tesla Ep710 had their outlet wedged between two
commas after the subject, because the rule let it stand nowhere else.

A show with ``reading_copy: true`` is handed this copy instead of the cleaned
digest, and its script prompt (``_shared/finished_stories.txt``) asks for it to
be read, not told again. Code takes away what is never spoken (the title, the
opening line, which the prompt carries, the price line, links, Source lines, the
sign-off) and puts in the one thing the sentences do not have: who reported the
story, once, at the front of its second or third sentence, where a newsreader
says it, by a name a person can say. The outlet is the one that sentence rests
on in the episode's own claims ledger. A figure no listener can hold (2,975,910)
is rounded, a software build is named by its family, and of a day's posts the
ones that say the most are read; the page keeps all of it.

Deterministic, no model call. The caller falls back to the cleaned digest when
anything here fails, and a show without the flag never comes here.
"""

from __future__ import annotations

import datetime
import math
import re
from dataclasses import dataclass, field
from typing import Dict, Iterable, List, Optional, Sequence, Tuple
from urllib.parse import urlsplit

from engine.digest_lint import ALSO_TODAY_SECTION, DEEP_DIVE_DISTINCT_SECTIONS, urls_in
from engine.lead_writer import _lines, _norm_url
from engine.listener_noise import strip_reader_only_sections

ESSAYS = frozenset(DEEP_DIVE_DISTINCT_SECTIONS)
#: The section of the closing price, which the closing block speaks. What
#: stands there with a source of its own is a story.
QUOTE_SECTION = "Market Watch"

_HEADER_RE = re.compile(r"^\s*#{2,6}\s+(.+?)\s*$")
_RULE_RE = re.compile(r"^\s*(?:━+|[-─═=*_]{3,})\s*$")
_HEAD_RE = re.compile(r"^\s*(?:\d+[.)]\s*)?\*\*(.+?)\*\*(.*)$")
_NUMBER_RE = re.compile(r"^\s*(?:\d+[.)]|[-•*])\s+")
#: What stands beside a headline when it is the outlet, not the story.
_OUTLET_RE = re.compile(r"^\s*(?:[—–:-]\s*)?[^!?]{0,60}$")
#: "The update is live at the official site." is the story, "24/7 Wall St." is not.
_SENTENCE_RE = re.compile(r"(?:\S+\s+){4,}\S+[.!?][”\"]?\s*$")
_OPENS_NAMED_RE = re.compile(r"^([^:!?]{2,45}?):\s+([^\s].*)$", re.DOTALL)
_NAMED_BODY_RE = re.compile(r"^\s*[—–-]\s*([^:.!?]{2,45}(?:\.\w[^:.!?]{0,30})?):\s+(\S.*)$")
_SOURCE_RE = re.compile(
    r"\s*\*{0,2}\b(?:Sources?|Post|Read more)\s*:\*{0,2}\s*(?=\[|https?://|www\.|[\w-]+\.[a-z]{2,}).*$",
    re.IGNORECASE)
_SIGN_OFF_RE = re.compile(r"^\s*\**(?:one[- ]sentence\s+)?sign[- ]?off\b", re.IGNORECASE)
_LINK_RE = re.compile(r"\[([^\]]*)\]\([^)]*\)")
_SYMBOL_RE = re.compile(
    r"[\U0001F000-\U0001FAFF☀-➿⭐⭕■-◿─-▟]+")


@dataclass
class Story:
    headline: str = ""
    #: What the digest prints beside the headline.
    outlet: str = ""
    #: The outlet opened the text ("Visual Capitalist: It ranks 41 markets"),
    #: so a sentence that begins with "It" means the outlet.
    speaks: bool = False
    #: One entry per paragraph; only an essay has more than one.
    paragraphs: List[str] = field(default_factory=list)
    urls: List[str] = field(default_factory=list)

    @property
    def text(self) -> str:
        return " ".join(self.paragraphs)


@dataclass
class Section:
    title: str
    stories: List[Story] = field(default_factory=list)


@dataclass
class ReadingCopy:
    text: str
    stories: int = 0
    credits: int = 0
    #: Lines with words in them that the copy leaves out, for the log.
    dropped: List[str] = field(default_factory=list)


def _names_page(name: str, urls: Sequence[str], links: Sequence[str]) -> bool:
    """Whether *name* is what one of the story's pages is called, by its link's
    text or its address ("The result:" names none)."""
    squeezed = re.sub(r"[\W_]+", "", name.lower())
    labels = [re.sub(r"[\W_]+", "", x.lower()) for x in links]
    for url in urls:
        labels += [p for p in _host(url).split(".")[:-1] if len(p) > 2 and p not in _CARRIERS]
    return any(len(x) > 2 and (x in squeezed or squeezed in x) for x in labels)


def _plain(text: str) -> str:
    text = _LINK_RE.sub(r"\1", text)
    text = re.sub(r"https?://\S+", "", text)
    text = re.sub(r"\*{1,3}([^*]+)\*{1,3}", r"\1", text)
    return " ".join(_SYMBOL_RE.sub(" ", text).split())


# ---------------------------------------------------------------------------
# The digest, section by section
# ---------------------------------------------------------------------------

#: What a numbered list is called when the digest gave it no header.
UNNAMED_LIST = "Top stories"
_LISTED_FIRST_RE = re.compile(r"\s*1[.)]\s+\*\*")


def parse(digest: str) -> Tuple[List[Section], List[str]]:
    """The digest's sections and their stories, and the lines left out."""
    blocks: List[Tuple[str, List[str]]] = [("", [])]
    for line in strip_reader_only_sections(digest or "").split("\n"):
        header = _HEADER_RE.match(line)
        if header:
            blocks.append((_plain(header.group(1)), []))
        else:
            blocks[-1][1].append(line)
    # Above the first section: the title, the price line and the opening line.
    above = blocks[0][1]
    # A numbered list up there is the day's stories under a header the digest
    # call left off (Fascinating Frontiers, Dec 27 2026 and the rehearsal of
    # Jan 1 2027, where the copy held three stories of ten and the episode
    # was too thin to publish).
    first = next((i for i, x in enumerate(above) if _LISTED_FIRST_RE.match(x)), None)
    if first is not None:
        blocks.insert(1, (UNNAMED_LIST, above[first:]))
        above = above[:first]
    dropped = [_plain(x) for x in above if x.strip() and not _RULE_RE.match(x)]
    sections = [_section(title, lines, dropped) for title, lines in blocks[1:]]
    return [s for s in sections if s.stories], dropped


def _section(title: str, lines: Sequence[str], dropped: List[str]) -> Section:
    name = title.split(":")[0].strip()
    essay = name in ESSAYS
    out = Section(title=name)
    cur: Optional[Story] = None
    raw: List[str] = []
    links: List[str] = []
    ruled = False

    def _close() -> None:
        nonlocal cur, raw, links
        if cur is not None:
            paragraphs = [" ".join(p.split()) for p in "\n".join(raw).split("\n\n")]
            cur.paragraphs = [p for p in paragraphs if p]
            if not essay:
                cur.paragraphs = [" ".join(cur.paragraphs)] if cur.paragraphs else []
                named = _OPENS_NAMED_RE.match(cur.text)
                if named and not cur.outlet and _names_page(named.group(1), cur.urls, links):
                    cur.outlet, cur.paragraphs, cur.speaks = named.group(1), [named.group(2)], True
            if cur.paragraphs or cur.headline:
                out.stories.append(cur)
        cur, raw, links = None, [], []

    for line in lines:
        if _RULE_RE.match(line):
            _close()
            ruled = True
            continue
        if not line.strip():
            raw.append("")
            continue
        source = _SOURCE_RE.search(line)
        urls = urls_in(source.group(0)) if source else []
        body = line[:source.start()] if source else line
        head = None if essay else _HEAD_RE.match(body)
        if head:
            _close()
            ruled = False
            cur = Story(headline=_plain(head.group(1)).rstrip(":").strip())
            rest = head.group(2)
            named = _NAMED_BODY_RE.match(rest)
            if named:  # "**Headline** — CNBC: Uber shares ended ..."
                cur.outlet, body = named.group(1), named.group(2)
            elif _OUTLET_RE.match(rest) and not _SENTENCE_RE.search(rest):
                cur.outlet, body = rest.strip(), ""
            else:
                body = rest.lstrip(" —–:-")
        elif (_SIGN_OFF_RE.match(line) or "@teslashortstime" in line
              or (not source and (ruled or (cur is None and out.stories)
                                  or name == QUOTE_SECTION))):
            # After a rule, or after a story whose Source line closed it, words
            # without a source of their own are the digest's sign-off. The
            # price is the closing's to say.
            dropped.append(_plain(line))
            continue
        if cur is None:
            cur = Story()
        if body.strip():
            raw.append(_plain(_NUMBER_RE.sub("", body) if not (essay or head) else body))
        cur.urls += [u for u in urls if u not in cur.urls]
        if source:
            links += _LINK_RE.findall(source.group(0))
            _close()
    _close()
    if len(out.stories) > 1 and out.stories[1].headline and not (out.stories[0].headline or out.stories[0].urls):
        dropped.append(out.stories.pop(0).text)  # "What's breaking in the Tesla world today!"
    return out


# ---------------------------------------------------------------------------
# Who reported it
# ---------------------------------------------------------------------------

#: What an outlet is called on air, where its feed or its address says less.
SAID_AS = {
    "wsj": "The Wall Street Journal",
    "associated press": "the Associated Press",
    "ap": "the Associated Press",
    "24/7 wall st.": "24/7 Wall Street",
    "tikr": "Tikr",  # said "ticker"
    "marketscreener": "MarketScreener",
    "supercarblondie": "Supercar Blondie",
    "notateslaapp": "Not A Tesla App",
    "driveteslacanada": "Drive Tesla Canada",
    "teslanorth": "Tesla North",
    "insideevs": "InsideEVs",
    "thecooldown": "The Cool Down",
    "cbsnews": "CBS News",
    "nasaspaceflight": "NASASpaceflight",
    "spaceflightnow": "Spaceflight Now",
    "spacenews": "SpaceNews",
    "arstechnica": "Ars Technica",
    "carnewschina": "CarNewsChina",
    "techcrunch": "TechCrunch",
    # A feed's name for one of its sections is not the outlet's name, and an
    # address run together is not how anyone says it (Jan 1 2027: "Nbcnews").
    "phys.org space": "Phys.org",
    "nasa breaking": "NASA",
    "nasa image of the day": "NASA",
    "space.com rss": "Space.com",
    "sciencedaily space & time": "ScienceDaily",
    "sciencedaily medical": "ScienceDaily",
    "science daily": "ScienceDaily",
    "sciencedaily": "ScienceDaily",
    "scitechdaily": "SciTechDaily",
    "sciencealert": "ScienceAlert",
    "universetoday": "Universe Today",
    "medicalxpress": "Medical Xpress",
    "newscientist": "New Scientist",
    "livescience": "Live Science",
    "newatlas": "New Atlas",
    "statnews": "STAT News",
    "biorxiv": "bioRxiv",
    "medrxiv": "medRxiv",
    "nbcnews": "NBC News",
    "abcnews": "ABC News",
    "foxnews": "Fox News",
    "nytimes": "The New York Times",
    "theguardian": "The Guardian",
}
#: Where a page was found is not who reported it.
_CARRIERS = frozenset("howl google googlenews youtube facebook instagram tiktok x t msn unknown web".split())
#: Sites whose name without its ending is a word of the sentence it stands in.
_WORDS = frozenset("""technology investing investors space electric energy business motor cars driving drive money
                      science fortune time guardian independent engineering news region watchers securities astronomy
                      vietnam newspress phys earth military lifespan bioengineer""".split())
_SECOND_LEVEL = frozenset("co com org net gov ac go or ne edu".split())
_DOMAIN_RE = re.compile(r"^(?:https?://)?(?:www\.)?([\w-]+(?:\.[\w-]+)+)/?$", re.IGNORECASE)
#: Longest address label printed as a name: past it the words run together.
MAX_LABEL = 11
MAX_NAME_WORDS = 6
REDDIT = "a post on Reddit"


def _host(url: str) -> str:
    try:
        return urlsplit(url or "").hostname or ""
    except ValueError:
        return ""


def _site_name(host: str) -> str:
    """``TIKR.com`` is Tikr, ``kfgo.com`` KFGO, ``technology.org`` itself."""
    labels = [p for p in host.split(".") if p and p.lower() != "www"]
    if len(labels) < 2:
        return ""
    ending = labels.pop()
    if len(labels) > 1 and labels[-1].lower() in _SECOND_LEVEL:
        ending = labels.pop()
    label = labels[-1]
    if label.lower() in SAID_AS:
        return SAID_AS[label.lower()]
    if label.lower() in _WORDS:
        return f"{label[:1].upper()}{label[1:]}.{ending.lower()}"
    if label != label.lower():
        return label
    if re.fullmatch(r"[kw][a-z]{3}|[a-z]{1,3}|[^aeiouy\d]{1,5}", label):
        return label.upper()  # a station's call sign, or initials
    # "qoo10" is said "Q ten", and past eleven letters the words run together.
    return "" if len(label) > MAX_LABEL or re.search(r"\d", label) else label.replace("-", " ").title()


def said(name: str, url: str = "") -> str:
    """The outlet by the name a person would say, "" when there is none: a feed
    can name itself in Korean, by its address, or as "The Mighty 790 KFGO"."""
    name = re.sub(r"(?:\s*\([^)]*\))+\s*$", "", _plain(name or "").strip(" —–:-"))
    if re.match(r"/?r/\w+$", name) or name.lower() == "reddit":
        return REDDIT
    name = re.split(r"\s+[|–—-]\s+|\s*\|\s*|:\s", name)[0].strip().lstrip("@")
    name = re.sub(r"\s+Official$", "", name)
    domain = _DOMAIN_RE.match(name)
    if domain or not re.search(r"[A-Za-z]", name) or name.lower() in _WORDS:
        name = _site_name(domain.group(1) if domain else _host(url))
    name = SAID_AS.get(name.lower(), name)
    if name in SAID_AS.values():
        return name
    words = name.split()
    if (len(re.sub(r"[^A-Za-z]", "", name)) < 3 and not name.isupper()) or len(words) > MAX_NAME_WORDS or "," in name:
        return ""  # with a comma it is a list of outlets, and which of them this is stands nowhere
    if name.lower().replace(" ", "") in _CARRIERS or any(re.fullmatch(r"[\d./]+", w) for w in words):
        return ""
    # "Ming highlights Tesla's confidence level" stood where an outlet stands.
    if len(words) > 1 and any(w.islower() and len(w) > 4 for w in words):
        return ""
    return name


def _is_post(url: str, outlet: str) -> bool:
    return bool(re.search(r"\(X\)", outlet) or re.match(r"https?://(?:www\.|mobile\.)?(?:x|twitter)\.com/", url))


class Outlets:
    """Which outlet a sentence of the digest rests on, and what it is called."""

    def __init__(self, ledger: Iterable[dict] = (), articles: Iterable[dict] = ()):
        self.names: Dict[str, str] = {}
        for a in articles or ():
            for key in ("url", "x_url", "resolved_url"):
                url = _norm_url(str(a.get(key) or ""))
                if url:
                    self.names.setdefault(url, str(a.get("source_name") or ""))
        self.spans: List[Tuple[str, str]] = []
        for c in ledger or ():
            span = _flat(str((c or {}).get("episode_span") or ""))
            url = str((c or {}).get("source_url") or "")
            if len(span) >= 20 and url:
                self.spans.append((span, url))

    def under(self, sentence: str, story: Story) -> List[str]:
        """The addresses of the pages *sentence* rests on, the story's own when
        the ledger has none for it and the story names a single one."""
        flat = _flat(sentence)
        found = [url for span, url in self.spans if span in flat or flat in span]
        whose = {u.split("/status/")[0].lower() for u in story.urls}  # two posts of one account are one source
        return list(dict.fromkeys(found)) or (story.urls[:1] if len(whose) == 1 else [])

    def name(self, url: str, story: Story) -> Tuple[str, bool]:
        """What the outlet at *url* is called, and whether it is a post on X."""
        own = not story.urls or _norm_url(url) == _norm_url(story.urls[0])
        listed = self.names.get(_norm_url(url), "")
        beside = story.outlet if own else ""
        post = _is_post(url, listed or beside)
        for name in filter(None, (listed, beside)):
            if said(name, url):
                return said(name, url), post
        # Named nowhere: only a site whose name is known.
        return "" if post else next(
            (SAID_AS[p] for p in _host(url).split(".") if p in SAID_AS), ""), post


def _flat(text: str) -> str:
    return " ".join(re.findall(r"[^\W_]+", (text or "").lower()))


#: Shorter than this a sentence is a fragment, and carries no credit.
MIN_WORDS = 5
#: A sentence that says who it is from needs no second one in front.
_ATTRIBUTED_RE = re.compile(
    r"\b(?:said|says|told|tells|wrote|writes|posted|posts|tweeted|announced|reported|according to|estimated|"
    r"estimates|claims|claimed|notes|noted|argued|confirmed|described|(?<!is )(?<!are )(?<!was )(?<!were )called)\b"
    r"|\w+ report\b(?! (?:on|of|names|lists|says|from|does))", re.IGNORECASE)
#: After an outlet's name "it may only run in Miami" is the outlet's.
_POINTS_BACK_RE = re.compile(
    r"(?:he|she|it|they|his|her|its|their|this|that|these|those|both|such|but|and|so|yet|or|however|still|then|"
    r"also|instead|meanwhile)\b|[“\"'‘(]", re.IGNORECASE)
#: Words that lose their capital in the middle of a sentence.
_SMALL = frozenset("""a an the in on at by for from with without to of as if when while where after before since
    until during under over about around nearly almost more most less many some all each every no not one two three
    four five six seven eight nine ten last next early late once only another other any few several there what how
    who because although though despite between among across through against within eleven twelve twenty owners
    drivers engineers staff crews workers officials regulators researchers scientists analysts investors users
    customers police observers critics groups sponsors residents reports journalists local special limited solar
    federal state neither either""".split())


#: "Warming the pack takes that heat from the grid".
_GERUND_RE = re.compile(r"[A-Z][a-z]+ing (?:an?|the|its|their|his|her|your)\b")


def _within(sentence: str, common: frozenset) -> str:
    """*sentence* as it stands after "according to X,"."""
    if _GERUND_RE.match(sentence):
        return sentence[0].lower() + sentence[1:]
    first = re.match(r"([A-Z][a-z]*)(?=[\s,-])(\s+[A-Z\d])?", sentence)
    if first and (first.group(1).lower() in _SMALL
                  or not first.group(2) and first.group(1).lower() in common):  # "Booster 24", "Model Y"
        return sentence[0].lower() + sentence[1:]
    return sentence


def _common_words(prose: str, pages: str = "") -> frozenset:
    """Words the digest or its articles write in lower case, and the digest
    never with a capital in the middle of a sentence ("House Democrats")."""
    lower = set(re.findall(r"\b[a-z][a-z]+\b", f"{prose} {pages}"))
    names = re.findall(r"(?<=[a-z,;] )[A-Z][a-z]+\b", prose)
    return frozenset(lower - {n.lower() for n in names})


#: Someone's own words, which stand after a colon and never after "according to".
_OWN_WORDS_RE = re.compile(r"\b(?:I|I['’]m|I['’]ve|[Ww]e|[Oo]ur|us|[Mm]y)\b|\?\s*$")


def _own_words(sentence: str) -> bool:
    return bool(_OWN_WORDS_RE.search(re.sub(r"[“\"][^”\"]*[”\"]", "", sentence)))


#: "The post states that ...", "The article examines ...": a page speaking of
#: itself. A listener has no page, so the one who wrote it takes its place.
_ITSELF_RE = re.compile(
    r"(?P<who>(?:The|This) (?:article|piece|post|story|column|explainer|guide|ranking|analysis|author|outlet)|It) "
    r"(?P<verb>states|says|notes|claims|argues|suggests|mentions|adds|reports|warns|predicts|estimates|finds|asks|"
    r"examines|calculates|explores|lists|compares|explains|outlines|reviews|ranks|looks|describes|details|discusses|"
    r"covers|considers|weighs|highlights|shows|shares|tracks|traces|walks|breaks|offers|gives|names|tests|rates)\b"
    r"(?P<rest>\s+\S.*)$", re.DOTALL)


#: A post told as "the poster believes…": who that is stands in no sentence
#: ("The poster believes FSD can handle Bangkok" aired so on Tesla Ep711).
_POSTER_RE = re.compile(
    r"(?P<who>The (?:poster|account|user)) (?P<verb>believes|thinks|expects|hopes|wants|says|said|writes|wrote|posted|"
    r"states|notes|noted|adds|added|argues|argued|asks|asked|claims|claimed|suggests|describes|described|details|"
    r"highlights|highlighted|shows|shared|shares|stressed|emphasizes|emphasized|recommended|points|framed)\b"
    r"(?P<rest>\s+\S.*)$", re.DOTALL)


def _itself(story: Story, sentence: str = "") -> Optional[re.Match]:
    """The first sentence of *story* where a page speaks of itself in it."""
    sentence = sentence or story.text
    found = _ITSELF_RE.match(sentence) or (
        _POSTER_RE.match(sentence) if story.urls and _is_post(story.urls[0], "") else None)
    return found if found and (found.group("who") != "It" or story.speaks) else None


def _told_in(story: Story) -> str:
    """What the first sentence tells, without the page that tells it."""
    found = _itself(story)
    return re.sub(r"^that\s+", "", found.group("rest").strip()) if found else story.text


def _without_page(itself: re.Match, name: str, post: bool, again: bool) -> str:
    """The sentence of which a page is the subject, with *name* in its place."""
    verb = {"states": "says", "notes": "says"}.get(itself.group("verb"), itself.group("verb"))
    lead = name[:1].upper() + name[1:]
    who = f"{lead} also" if again else f"On X, {name}" if post else lead
    return f"{who} {verb}{itself.group('rest')}"


def _inside(sentences: Sequence[str]) -> List[bool]:
    """Which sentences begin inside someone's words: a quotation of two
    sentences is split between them, and only its speaker says the second."""
    out, open_ = [], 0
    for sentence in sentences:
        out.append(open_ > 0)
        straight = sentence.count('"') % 2 * (-1 if open_ else 1)
        open_ = max(0, open_ + sentence.count("“") - sentence.count("”") + straight)
    return out


def _credited(sentence: str, name: str, post: bool, turn: int, common: frozenset) -> str:
    rest = _within(sentence, common)
    if post:
        own = _own_words(sentence) or re.match(r"Your?\b", sentence)
        return f"{name} wrote on X: {sentence}" if own else f"According to {name} on X, {rest}"
    lead = name[:1].upper() + name[1:]
    if _ATTRIBUTED_RE.search(sentence) or "report" in sentence.lower():
        turn = 1  # never "reports that the final report"
    return (f"{lead} reports that {rest}", f"According to {name}, {rest}", f"{lead} says {rest}")[turn % 3]


def _credit(sentences: List[str], story: Story, outlets: Outlets, turn: int, last: str, common: frozenset,
            *, posts_only: bool = False) -> str:
    """Says who reported *story* in one of its *sentences* (changed in place).
    Returns the name, "" when the story has none to say or says it already."""
    text = " ".join(sentences).lower()
    for name, post in (outlets.name(u, story) for u in story.urls):
        # "CBS News called the trip 4.2 miles"; a company's own post, whose
        # headline names it.
        if name and re.sub(r"^the ", "", name.lower()) in (f"{story.headline} {text}".lower() if post else text):
            return ""

    def _place(i: int) -> str:
        for url in outlets.under(sentences[i], story):
            name, post = outlets.name(url, story)
            if name and (post or not posts_only and not _own_words(sentences[i])):
                if name != last:
                    sentences[i] = _credited(sentences[i], name, post, turn, common)
                return name
        return ""

    if not sentences or "according to" in sentences[0].lower() and len(sentences) == 1:
        return ""
    if story.urls and _itself(story):
        name, post = outlets.name(story.urls[0], story)
        if name:
            sentences[0] = _without_page(_itself(story, sentences[0]), name, post, name == last)
            return name
    # What rests on a post alone says so before anything else.
    if len(sentences) == 1 or story.urls and all(_is_post(u, "") for u in story.urls):
        return _place(0)
    inside = _inside(sentences)
    free = [i for i in range(1, len(sentences)) if len(sentences[i].split()) >= MIN_WORDS
            and not inside[i] and not _POINTS_BACK_RE.match(sentences[i])]
    open_ = [i for i in free if not _ATTRIBUTED_RE.search(sentences[i])][:3]
    order = open_[1:2] + open_[:1] if turn % 2 and len(sentences) > 3 else open_
    for i in order + open_ + free[:3] + [0]:
        name = _place(i)
        if name:
            return name
    return ""


# ---------------------------------------------------------------------------
# Figures for the ear
# ---------------------------------------------------------------------------

_FIGURE_RE = re.compile(r"(?<![\w.,-])((?:[A-Z]{1,3})?[$€£¥])?(?:(\d{1,3}(?:,\d{3})+)(\.\d+)?"
                        r"|(\d+)(\.\d{2,})(?=\s+(million|billion|trillion)\b))(?![\w]|[.,]\d)")
_UNITS = {"million": 1e6, "billion": 1e9, "trillion": 1e12}
_QUOTED_RE = re.compile(r"“[^”]*”|\"[^\"]*\"")
#: How far a rounded figure may stand from its own, and how far apart two of
#: one sentence are when their difference is not what the sentence is about.
SLACK = 0.01
APART = 0.05
#: What stands before a figure says on which side of it the rounded one stays.
_AT_MOST_RE = re.compile(r"\b(?:less than|fewer than|under|below|up to|at most|no more than|nearly|almost|as many as)\s+$", re.I)
_AT_LEAST_RE = re.compile(r"\b(?:more than|over|above|at least|exceed(?:s|ed|ing)?|past|passed|topp(?:ed|ing)|beyond|"
                          r"as few as|no fewer than|upwards? of)\s+$", re.I)
_ABOUT_RE = re.compile(r"\b(?:about|around|roughly|approximately|some|estimated|close to)\s+$", re.I)
_EXACT_RE = re.compile(r"\b(?:exactly|precisely|No\.|number)\s+$", re.I)
#: "the 2.7 million cars", "its current 1,250 megawatts": no "about" after these.
_DETERMINED_RE = re.compile(
    r"(?:\b(?:the|an?|its|their|his|her|our|your|this|that|these|those|all|every|each)|\w['’]s|\ws['’])"
    r"\s+(?:[\w-]+\s+)?$", re.I)
#: "for $30,000 or less", "the limit of 5,000": beside it $29,990 is said as it
#: stands, because which side of the limit it falls on is the news.
_OR_LESS_RE = re.compile(r"\s*(?:\w+\s+)?or\s+(?:less|more|fewer|under|below|above|over|lower|higher|cheaper)\b", re.I)
_LIMIT_RE = re.compile(r"\b(?:limit|cap|target|goal|threshold|promise|ceiling|floor|bar)\s+(?:of|at|to)\s+$", re.I)
_ANY_FIGURE_RE = re.compile(r"(?<![\w.,-])[$€£¥]?(\d{1,3}(?:,\d{3})+|\d+)(\.\d+)?(?:\s+(million|billion|trillion)\b)?")


def _near(value: float, way: int, limits: frozenset = frozenset(), unit: float = 1.0) -> float:
    """*value* in as few digits as keep it, two or three, and in more where
    those make it one of the story's *limits*; *way* -1 for one that may not
    grow ("more than"), 1 for one that may not shrink ("nearly")."""
    for digits in range(2, 12):
        step = 10.0 ** (math.floor(math.log10(value)) + 1 - digits)
        steps = value / step
        near = step * (math.floor(steps) if way < 0 else math.ceil(steps) if way > 0 else math.floor(steps + 0.5))
        if abs(near - value) <= SLACK * value and round(near * unit, 2) not in limits:
            return near
    return value


def _limits(text: str) -> frozenset:
    """The figures *text* names as a limit something stays under or passes."""
    found = set()
    for m in _ANY_FIGURE_RE.finditer(text):
        before = text[:m.start()]
        if (_OR_LESS_RE.match(text[m.end():]) or _LIMIT_RE.search(before)
                or _AT_MOST_RE.search(before) or _AT_LEAST_RE.search(before)):
            value = float(m.group(1).replace(",", "") + (m.group(2) or ""))
            found.add(round(value * _UNITS.get(m.group(3) or "", 1.0), 2))
    return frozenset(found)


def _rounded(text: str, *, inside: bool = False, limits: frozenset = frozenset()) -> str:
    """*text* with every figure of more than three digits that matter as a
    person says it ("from 11,164 to 11,188" stays as it is). *inside*: it
    begins in the middle of a quotation, which is never rounded."""
    quoted = [m.span() for m in _QUOTED_RE.finditer(text)]
    if inside:
        quoted.append((0, next((i for i, c in enumerate(text) if c in "”\""), len(text))))
    if text.rfind("“") > text.rfind("”"):
        quoted.append((text.rfind("“"), len(text)))
    found: List[Tuple[re.Match, float, float, str]] = []
    for m in _FIGURE_RE.finditer(text):
        whole = (m.group(2) or m.group(4)).replace(",", "")
        rest = m.group(3) or m.group(5) or ""
        value = float(whole + rest)
        before = text[:m.start()]
        # "$15,000,000" is fifteen million; "11,100" is said as it stands.
        plain = len((whole + rest[1:]).strip("0")) <= 3 and not m.group(3)
        if (plain and (value < 1e6 or m.group(6)) or _EXACT_RE.search(before)
                or any(a <= m.start() < b for a, b in quoted)):
            continue
        way = 1 if _AT_MOST_RE.search(before) else -1 if _AT_LEAST_RE.search(before) else 0
        unit = _UNITS.get(m.group(6) or "", 1.0)
        near = _near(value, way, limits - {round(value * unit, 2)}, unit)
        if not plain and math.isclose(near, value):
            continue
        hedged = plain or way or _ABOUT_RE.search(before) or _DETERMINED_RE.search(before)
        opens = not before.strip() or before.rstrip().endswith((".", "!", "?"))
        found.append((m, value, near, "" if hedged else "About " if opens else "about "))
    out, at = [], 0
    whole_value = [value * _UNITS.get(m.group(6) or "", 1.0) for m, value, _n, _a in found]
    for (m, _value, near, about), value in zip(found, whole_value):
        if any(0 < abs(value - other) <= APART * max(value, other) for other in whole_value):
            continue
        size, name = next(((s, n) for s, n in ((1e9, " billion"), (1e6, " million")) if near >= s), (1.0, ""))
        said = f"{near / size:,.2f}".rstrip("0").rstrip(".") + name
        out += [text[at:m.start()], about, m.group(1) or "", said]
        at = m.end()
    return "".join(out) + text[at:]


#: "2026.44.25.15" is said "2026.44", the family of builds an owner knows;
#: "2026.44.25 or later" is a limit and stays.
_BUILD_RE = re.compile(r"\b(20\d\d\.\d{1,2})(?:\.\d{1,3})+\b(?!\s+(?:or|and)\s+(?:later|newer|above|earlier|older)\b)")
#: Nobody can say "ECE-TRANS-WP.29_2026-86e.pdf": the sentence stays on the page.
_FILE_RE = re.compile(r"\S+\.(?:pdf|docx?|xlsx?|html?|php|csv|zip)\b", re.IGNORECASE)


def _for_the_ear(sentences: Sequence[str]) -> str:
    limits = _limits(" ".join(sentences))
    return " ".join(_rounded(_BUILD_RE.sub(r"\1", x), inside=inside, limits=limits)
                    for x, inside in zip(sentences, _inside(sentences)))


_YEAR_RE = re.compile(r"(?<![\d.,$€£¥])20[1-9]\d(?!\d|[.,]\d)")


def years_as_said(script: str, copy: str) -> str:
    """*script* with every year of the *copy* said in its two halves. Half the
    episodes of December said "two thousand twenty-six" and the other half
    "twenty twenty-six" (``assets.pronunciation`` says the second)."""
    from assets.pronunciation import _year_to_words, number_to_words

    for year in {int(y) for y in _YEAR_RE.findall(copy or "")}:
        if f"{year:,}" in copy:
            continue  # 2,026 of something as well
        tail = re.sub(r"[- ]", "[- ]", number_to_words(year % 100))
        script = re.sub(rf"\b(t)wo thousand (?:and )?{tail}\b(?![- ](?:one|two|three|four|five|six|seven|eight|nine)\b)",
                        lambda m, said=_year_to_words(year): m.group(1) + said[1:], script, flags=re.IGNORECASE)
    return script


# ---------------------------------------------------------------------------
# The copy
# ---------------------------------------------------------------------------

#: How many posts of a day are read: the ones that say the most, in their order.
POSTS_READ = {"Tesla X Takeover": 4, "Community Buzz": 3}
#: How a first sentence opens that points at news it does not give ("The claim
#: came in response to a chart", "Both missions from Vandenberg"). Only then,
#: or where a story says less than its headline ("Eric Berger posted the updated
#: target on X."), does the reader get the headline. Given with every story it
#: was read as one more fact, and "Tesla's 100GW Factory Has to Catch Up" became
#: Elon Musk's. A capital after the article is a name: "The European Union ...".
_LEANS_RE = re.compile(
    r"(?:(?:On|In|Last|Late|Early|Since)\b[^,]{2,40},\s+)?"
    r"(?:(?i:the|both|this|that|these|those|such|another)\s+(?=[a-z\d])|(?i:it|he|she|they|its|his|her|their)\b)")


#: A story no longer than this that is shorter than its headline is a pointer.
POINTER_WORDS = 10
#: "It is good news for Tesla Energy", "There is no need to pivot plans": a
#: post in so few words that opens like this answers something nobody told.
_ANSWERS_RE = re.compile(r"(?:it|there|this|that|these|those|they|he|she)\b", re.IGNORECASE)


def _quoted_before(story: Story, heard: str) -> bool:
    """A post that is little more than a quotation an earlier story has read."""
    quotes = [_flat(q) for q in re.findall(r"[“\"]([^”\"]{12,})[”\"]", story.text)]
    around = re.sub(r"[“\"][^”\"]*[”\"]", "", story.text)
    return bool(quotes) and len(around.split()) < POINTER_WORDS and all(q in heard for q in quotes)


def _most_said(stories: List[Story], most: int) -> List[Story]:
    saying = [s for s in stories if len(_told_in(s).split()) >= POINTER_WORDS or not _ANSWERS_RE.match(_told_in(s))]
    said_most = sorted(saying, key=lambda s: -len((s.text or s.headline).split()))[:most]
    return [s for s in stories if any(s is kept for kept in said_most)]


def _told_twice(sections: Sequence[Section]) -> List[Section]:
    """The essays that rest only on a page one of the copy's stories was told
    from: the digest call chose a story of the day for its essay, and an essay
    is read whole. An essay that names no page, or one page no story has, is a
    second story and stays."""
    told = {_norm_url(u) for sec in sections if sec.title not in ESSAYS for s in sec.stories for u in s.urls}
    pages = {id(sec): {_norm_url(u) for s in sec.stories for u in s.urls} for sec in sections}
    essays = [sec for sec in sections if sec.title in ESSAYS and pages[id(sec)]]
    out = [sec for sec in essays if pages[id(sec)] <= told]
    # Two essays from one page (Planetterrian's rehearsal of Jan 1 2027: the
    # Spotlight and the Deep Dive both told a history of sleep): the fuller one
    # is read and the other is left to the page.
    kept = [sec for sec in essays if sec not in out]
    for i, first in enumerate(kept):
        for second in kept[i + 1:]:
            if first in out or second in out:
                continue
            a, b = pages[id(first)], pages[id(second)]
            if a <= b or b <= a:
                out.append(min((first, second), key=lambda sec: (_words_of(sec), sec is first)))
    return [sec for sec in sections if sec in out]


def _where(section: Section, sections: Sequence[Section], again: Sequence[Section]) -> str:
    """"above" for an essay whose page an earlier section told, "further on"
    for one left out for the fuller essay after it."""
    pages = {_norm_url(u) for s in section.stories for u in s.urls}
    for other in sections:
        if other is section:
            return "further on"
        if any(other is x for x in again):
            continue
        if pages <= {_norm_url(u) for s in other.stories for u in s.urls}:
            return "above"
    return "above"


def _words_of(section: Section) -> int:
    return sum(len(p.split()) for s in section.stories for p in s.paragraphs)


#: An essay with fewer words than this is what a checker left of one, and a
#: line read alone between two stories is no essay (Planetterrian's rehearsal
#: of Jan 1 2027: the second reading took a Spotlight down to one sentence).
ESSAY_MIN_WORDS = 40

#: A gene, a variant, a compound: two capitals and a digit in one token.
_LAB_CODE_RE = re.compile(r"(?<![\w-])(?=[\w/+.-]*\d)(?=(?:[\w/+.-]*[A-Z]){2})[A-Za-z0-9][\w/+.-]*[A-Za-z0-9+]")
#: The ones a listener has heard said.
_SAID_CODES = frozenset("CO2 COVID-19 SARS-CoV-2 H5N1 H1N1 GLP-1 PM2.5 CRISPR-Cas9 HbA1c".split())


def lab_codes(text: str) -> List[str]:
    """The lab names in *text* that cannot be followed by ear. December 2026
    on Planetterrian: 3 of 274 stories carried three or more, and each was a
    preprint's abstract as written."""
    found = {m.group(0).rstrip(".") for m in _LAB_CODE_RE.finditer(text or "")}
    return sorted(c for c in found if c not in _SAID_CODES and not re.fullmatch(r"\d[\d.,]*[A-Z]{0,2}", c))


def essay_to_write(digest: str, section: str = "") -> str:
    """Why the essay under *section* (any essay when "") is not one the host
    can read, "" when it is: it tells a story the episode has told, or too
    little of it is left. What ``reading_copy_essay_once`` would leave to the
    page is what ``essay_writer_when_retold`` has written again."""
    sections, _ = parse(digest)
    mine = [sec for sec in sections if sec.title in ESSAYS and (not section or sec.title.lower() == section.lower())]
    again = _told_twice(sections)
    for sec in mine:
        if any(sec is x for x in again):
            return "it tells a story the episode has told"
        if _words_of(sec) < ESSAY_MIN_WORDS:
            return f"{_words_of(sec)} words of it are left"
    return ""


def build(digest: str, *, ledger: Iterable[dict] = (), articles: Iterable[dict] = (),
          date: Optional[datetime.date] = None, aired: Iterable[str] = (),
          essay_once: bool = False, codes_max: int = 0) -> ReadingCopy:
    """What the host reads: every section by its name, every story by its
    headline and its sentences, and who reported it said once in them.
    *aired* are the headlines an earlier episode has told word for word.
    *essay_once* (``reading_copy_essay_once``): an essay written from the page
    of a story the copy tells is left to the page, and so is an essay under
    ``ESSAY_MIN_WORDS``. *codes_max* (``reading_copy_codes_max``, 0 = off): a
    story that carries more lab codes than this stays on the page."""
    sections, dropped = parse(digest)
    if essay_once:
        again = _told_twice(sections)
        dropped += [f"told {_where(sec, sections, again)}, from the same page: {sec.title}" for sec in again]
        sections = [sec for sec in sections if not any(sec is x for x in again)]
        thin = [sec for sec in sections if sec.title in ESSAYS and _words_of(sec) < ESSAY_MIN_WORDS]
        dropped += [f"too little left to read ({_words_of(sec)} words): {sec.title}" for sec in thin]
        sections = [sec for sec in sections if not any(sec is x for x in thin)]
    if codes_max > 0:
        lead_story = sections[0].stories[0] if sections and sections[0].stories else None
        for section in sections:
            coded = [s for s in section.stories if s is not lead_story and len(lab_codes(s.text)) > codes_max]
            dropped += [f"in lab codes ({', '.join(lab_codes(s.text))}), on the page only: {s.headline or s.text[:80]}"
                        for s in coded]
            section.stories = [s for s in section.stories if not any(s is c for c in coded)]
    before = {_flat(h) for h in aired} - {""}
    heard = ""
    lead = sections[0].stories[0] if sections else None  # the opening line sells it
    for section in sections:
        told = [s for s in section.stories if s is not lead and _flat(s.headline) in before]
        dropped += [f"told before: {s.headline}" for s in told]
        section.stories = [s for s in section.stories if not any(s is t for t in told)]
        if section.title in POSTS_READ:
            read = _most_said([s for s in section.stories if not _quoted_before(s, heard)],
                              POSTS_READ[section.title])
            dropped += [f"on the page only: {s.headline or s.text[:80]}"
                        for s in section.stories if not any(s is kept for kept in read)]
            section.stories = read
        heard += " " + _flat(" ".join(s.text for s in section.stories))
    sections = [s for s in sections if s.stories]
    outlets = Outlets(ledger, articles)
    prose = " ".join(s.text for sec in sections for s in sec.stories)
    words = _common_words(prose, " ".join(
        str(a.get(key) or "") for a in articles or () for key in ("full_text", "content_text", "description")))
    out: List[str] = [f"DATE: {date:%A, %B} {date.day}, {date.year}"] if date else []
    n = turn = credits = 0
    last = ""
    for section in sections:
        out.append(f"=== {section.title} ===")
        for story in section.stories:
            if section.title in ESSAYS:
                out += [_for_the_ear(_lines(p)) for p in story.paragraphs]
                continue
            sentences = []
            for sentence in _lines(story.text):
                (dropped if _FILE_RE.search(sentence) else sentences).append(sentence)
            words_told = len(" ".join(sentences).split())
            leans = n and (  # the opening line has told the lead's news
                words_told < min(POINTER_WORDS + 1, len(story.headline.split()))
                or _LEANS_RE.match(_told_in(story) if _itself(story) else sentences[0]))
            short = section.title == ALSO_TODAY_SECTION
            name = _credit(sentences, story, outlets, turn, last, words, posts_only=short)
            if name and name != last:
                credits += 1
                turn += 1
            last = name or last if short else name
            n += 1
            label = f"{'ITEM' if short else 'STORY'} {n}"
            if story.headline and leans:
                label += f". HEADLINE: {story.headline}"
            out.append(f"{label}\n{_for_the_ear(sentences)}".rstrip())
    return ReadingCopy("\n\n".join(out), stories=n, credits=credits, dropped=dropped)
