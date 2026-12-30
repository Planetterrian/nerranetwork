"""A long video told with the pictures its show already has (Dec 29 2026).

Patrick, Dec 28 2026, on the xAI bill: "Let's do B". Six shows that few people
watch on YouTube stopped drawing a picture for every cut
(``engine/story_body.py``) and draw four a day. The plan they went back to cut
a ten-minute video from seven pictures, each shown five to thirteen times, and
three of the seven were older ones that shared two words with a chapter title:
on First Principles 98% of the time the screen showed another day's picture.

Those shows own 300 to 1,100 full-size wide pictures each, paid for, and the
gallery keeps the sentence every one was drawn from. So here each cut asks for
the picture whose own words are being said:

1. The day's own pictures come first, each on the story it was drawn for. The
   first opens the video.
2. Every other cut takes the older picture that fits it best (:func:`_fits`),
   the show's own or one of a show on the same subjects (:data:`KIN`): what the
   picture opens with is said over the cut or in the story's headline, and a
   second of its words is too, or the company or place it names. A word counts
   by how particular it is (``data/spoken_words.json``), and the two have to be
   near each other in meaning (``engine/word_sense.py``), so that a computer
   mouse never tells of an experiment on mice. In the first seconds only the
   headline counts: what is said there is the map of the day's other stories.
3. A story with less than one picture for every four cuts gets the nearest
   there are.
4. A cut that found none shows one of its story's again, framed another way
   (``story_body.FRAMINGS``), or a calm one of another story. Never the same
   look twice in a row.

A name in the picture has to be named in the story, and a picture of a wreck, a
fire, soldiers or a court needs one there (:data:`_EVENTS`). What a show's own
picture direction rules out ("never screens, papers or people at desks") stays
out of its library too (:func:`_never`): 83% of what MAG 7 had got back was
that. Another show's picture that fits by a country's name alone has to be of
the country (:func:`_shows_the_place`). On a narrative show the four pictures
are of one story and tell it; an older one has to match far better. No picture
is bought and no model is asked.

``youtube.long_form_library_body`` is the switch, and a video that has a new
picture for every cut never comes here. Since Dec 30 2026 the four shows still in
that test do on its other days, which had gone on showing eleven pictures over 36
cuts (Tesla Ep710). A machine drawn before the image model was told what it looks
like stays out (``engine/picture_looks.py``). ``engine/short_library.py`` finds
the older pictures of a Short by the same rules. Nothing raises: anything missing
leaves the plan the caller had.
"""

from __future__ import annotations

import json
import logging
import math
import re
from collections import Counter
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path
from typing import (
    Callable,
    Dict,
    FrozenSet,
    Iterable,
    List,
    Mapping,
    Optional,
    Sequence,
    Set,
    Tuple,
)

from engine import story_body, word_sense
from engine.picture_looks import drawn_as_it_looks

logger = logging.getLogger(__name__)

PROJECT_ROOT = Path(__file__).resolve().parent.parent
SPOKEN_WORDS = PROJECT_ROOT / "data" / "spoken_words.json"

#: Until here the narration is the hook, the show's name and the map of the
#: day's other stories: a word said there counts only if the lead says it again.
OPENING_S = 25.0
#: Narrower ones are from before the shows drew at full size (Sep 2026).
MIN_WIDTH = 1920
#: An older picture is not shown again in the next episodes.
REST_EPISODES = 3
#: A picture starts with its subject and ends with its light and its lens.
SUBJECT_WORDS = 5
#: Whose pictures may stand in where the show's own do not fit (Dec 30 2026:
#: MAG 7 told a bill of Congress about chips for Taiwan with one lorry in six
#: framings, while Omni View had painted the Capitol and Taipei the day before).
#: A narrative show borrows only from the other one: its clothes, cars and
#: buildings belong to a year.
KIN: Dict[str, Tuple[str, ...]] = {
    "mag7": ("omni_view", "ai_chips", "models_agents", "modern_investing", "tesla"),
    "ai_chips": ("mag7", "omni_view", "models_agents", "modern_investing", "tesla"),
    "omni_view": ("mag7", "ai_chips", "modern_investing", "tesla", "spacex",
                  "fascinating_frontiers", "planetterrian"),
    "planetterrian": ("fascinating_frontiers", "omni_view"),
    "models_agents": ("ai_chips", "mag7", "models_agents_beginners"),
    "models_agents_beginners": ("models_agents", "ai_chips"),
    "modern_investing": ("mag7", "omni_view", "ai_chips", "tesla"),
    "first_principles": ("unintended_consequences",),
    "unintended_consequences": ("first_principles",),
}
#: What another show's picture is worth beside one of the show's own, and a
#: dark one beside one in daylight.
KIN_WORTH = 0.85
DARK_WORTH = 0.7
#: How well an older picture has to fit: two of its words on a news show, the
#: one name it shows, and anything on a narrative show's one story.
LEAST = 1.2
NAMED_LEAST = 1.0
NARRATIVE_LEAST = 2.4
#: How near it has to be in meaning (``engine/word_sense.py``), one of the show's
#: own and one of another's: below it the words are shared by accident, a
#: computer mouse over an experiment on mice.
NEAR_LEAST = 0.45
KIN_NEAR_LEAST = 0.55
#: How particular a word has to be to say what a picture shows.
PARTICULAR = 1.3


def enabled(config, today: Optional[story_body.StoryBody] = None) -> bool:
    """Whether a long video of the show is told with the pictures it has. *today*
    is what the story body made of this one: not when it drew for its cuts."""
    return (bool(getattr(getattr(config, "youtube", None),
                         "long_form_library_body", False))
            and not (today is not None and today.active))


# ------------------------------------------------------------------ words

_TOKEN = re.compile(r"[A-Za-z][A-Za-z0-9]*(?:'[a-z]+)?")
_INITIALS = re.compile(r"\b([A-Z])\.\s?([A-Z])\.(?:\s?([A-Z])\.)?")
#: "The New York Times reported" is not about New York.
_OUTLET = re.compile(
    r"\b(?:[A-Z][A-Za-z]+ ){1,3}(?:Times|Post|Journal|Herald|Tribune|Gazette|Mail|"
    r"Observer|Chronicle|Telegraph|Review|News|Today|Express)\b")
_STOP = frozenset(
    "the and for with that this from into over under after before while their there "
    "about than then they them have has had will would could should were been being "
    "which what when where its his her our your who whom whose how why are was not "
    "but can may might must does did done just also only very more most less least "
    "some any all both each every other another such own same too off out".split())
#: How a picture is taken, lit and arranged, and the room around it: not what it
#: is of. Kept as roots, so "shadowed" goes with "shadow".
_CAMERA = (
    "wide medium close closeup shot view viewed angle angled detail detailed ultra low "
    "high overhead aerial macro interior exterior scene setting establishing perspective "
    "camera captured photographed cinematic framed focus focused lens intense sharp "
    "light lighting lit sunlit shadow dramatic dramatically bright brightly dark darkened "
    "darkness dim dimly harsh stark soft warm cool cold beam shaft glow glowing accent "
    "contrast diffuse rim raking bathed backlight sidelight fluorescent lamp streetlamp "
    "spotlight sunlight moonlight daylight illuminated morning afternoon midday noon night "
    "nighttime midnight dusk dawn twilight evening sunset sunrise golden hour overcast "
    "stormy moody sky horizon blue white red black orange yellow green gray grey "
    "foreground background window desk table wooden polished surface room hall floor wall "
    "door chair ceiling bench edge corner section behind beside inside outside above below "
    "beneath across near nearby onto toward amid facing through surrounded stretching "
    "empty quiet vast massive tall large small dense thick flat deep narrow expansive "
    "modern sleek plain busy side row stacked lined filled placed positioned arranged "
    "scattered spread mounted resting seated standing holding showing displaying revealing "
    "reflecting highlighting emphasizing visible rear front distant distance straight "
    "direction streaming cast casting").split()
#: The painter's letters are gibberish, and on a sign they are large enough to
#: read: a plant's fence said "WANGER" five times over.
_WRITTEN_ON = re.compile(
    r"\b(?:signs?(?! of\b)|placards?|banners?|posters?|billboards?|logos?)\b", re.I)
#: A picture with little light in it: most of those from before Dec 28 2026.
_DARK = re.compile(
    r"\b(?:dark\w*|dim\w*|night\w*|midnight|dusk|twilight|shadow\w*|stark|moody|harsh|"
    r"blue (?:light\w*|glow\w*|led)|glow\w*|dramatic\w*)\b", re.I)
#: A show's ``picture_direction`` (Dec 28 2026) names what never belongs in its
#: pictures, and many of those drawn before it show just that. What the direction
#: says after "never", and how a picture says that it shows it.
_NEVER = re.compile(r"\b[Nn]ever\b[^.;]*|;\s*no\b[^.;]*")
_LEFT_OUT = tuple((re.compile(rf"\b(?:{said})\b", re.I),
                   re.compile(rf"\b(?:{shown})\b", re.I | re.X)) for said, shown in (
    ("screen|monitor|chart", r"""
        screens? | monitors? | desktops? | laptops? | keyboards? | holograms? | holographic
      | interfaces? | dashboards? | charts? | graphs? | workstations? | control\ rooms?
      | (?<!quantum\s)computers? | (?:glowing|dark)\ terminals?
      | (?:lines\ of|source|glowing|runs?)\ code | code\ (?:editor|on|running|scroll\w*)"""),
    ("paper|paperwork", r"""
        papers | paperwork | documents? | folders? | contracts? | envelopes?
      | notebooks? | binders? | briefcases? | certificates?"""),
    ("books|cards", r"books? | manuals? | letters? | (?<!graphics\s)(?<!probe\s)cards?"),
    ("desk|meeting|boardroom", r"""
        desks?(?!\ lamp) | podiums? | lecterns? | boardrooms? | conferences?
      | meeting\ (?:rooms?|tables?|halls?) | (?:a|the|board|cabinet|formal)\ meeting
      | (?:round|negotiat\w+)\ tables? | (?:seated|sits?|sitting)\b[^,]*\ tables?"""),
    ("suits?", r"(?:business|dark|tailored|navy|gr[ae]y|in)\ suits? | suited | executives?"),
    ("phone", "(?:smart)?phones? | tablets?"),
    ("office", "offices?"),
    ("object lying", r"""
        (?:on|across)\ (?:[\w-]+\ ){0,4}(?:tables?|tabletops?|(?:work)?bench|shelf|shelves|surface)"""),
    ("electronics", r"""
        circuit\ boards? | motherboards? | cables? | cabling | routers?
      | graphics\ cards? | pc\ (?:case|tower)"""),
    ("server|row of servers", r"""
        servers? | racks? | gpu\ towers? | cloud\ facility | hard\ drives? | computing\ units?
      | storage\ (?:arrays?|units?) | (?<!outside\s)data\ cent(?:er|re)s?"""),
    ("coins|banknotes", "coins? | banknotes? | cash"),
))
#: An aisle of servers is ruled out for being dark. A data centre is welcome from
#: outside, in its landscape, and a desk where a parliament or a court sits.
_SERVERS = re.compile(r"\b(?:servers?|racks?)\b", re.I)
_WELCOME = (
    (re.compile(r"\b(?:exterior|outside|aerial|building|campus|construction|landscape|"
                r"substations?|cooling towers|turbines?|power lines?|desert|fields?|river|lake|"
                r"hills?|coast|city)\b", re.I),
     frozenset({"data center", "data centre", "data centers", "data centres"})),
    (_HALL := re.compile(
        r"\b(?:senate|parliament\w*|legislat(?:ive|ure)|(?:committee|hearing) room|courtroom|"
        r"(?:council|assembly) (?:hall|chamber)|classroom)\b", re.I),
     frozenset({"desk", "desks", "podium", "lectern"})),
)
#: Said and written in capitals without being a name.
_NOT_NAMES = frozenset(
    "ai gpu gpus cpu cpus dna rna mri led tv ct us x ev evs ceo llm api pc".split())
_SUFFIXES = ("ing", "ed", "ers", "er", "ion", "ment", "al", "ic")


def _plain(text) -> str:
    """*text* with initials joined, and without what only looks like a subject."""
    out = _INITIALS.sub(lambda m: "".join(x for x in m.groups() if x), str(text or ""))
    out = out.replace("’", "'").replace("-", " ").replace("‑", " ")
    out = re.sub(r"\bUnited States\b", "US", out)
    return re.sub(r"\b[Rr]are [Ee]arths?\b", "rareearth", _OUTLET.sub(" ", out))


def _never(direction: str) -> Callable[[str], bool]:
    """Whether a picture shows what *direction* says never belongs in one."""
    named = " ".join(_NEVER.findall(str(direction or "")))
    kinds = [shown for said, shown in _LEFT_OUT if said.search(named)]
    dark, servers = (re.search(rf"\b{said}\b", named) for said in ("dark room", "servers"))

    def left_out(text: str) -> bool:
        if _DARK.search(text) and (dark or (servers and _SERVERS.search(text))):
            return True
        shows = {found.lower() for shown in kinds for found in shown.findall(text)}
        for where, welcome in _WELCOME:
            if where.search(text):
                shows -= welcome
        return bool(shows)

    return left_out


def _root(word: str) -> str:
    """"chips" and "chip", "packaging" and "package" are one word."""
    w = word.lower()
    w = (w[:-2] if w.endswith("'s") else w).replace("'", "")
    if len(w) > 4 and w.endswith("ies"):
        w = w[:-3] + "y"
    elif w.endswith(("sses", "shes", "ches", "xes", "zes")):
        w = w[:-2]
    elif len(w) > 3 and w.endswith("s") and not w.endswith(("ss", "us", "is")):
        w = w[:-1]
    for suffix in _SUFFIXES:
        if len(w) - len(suffix) >= 5 and w.endswith(suffix):
            w = w[:-len(suffix)]
            break
    return w[:-1] if len(w) >= 6 and w.endswith("e") else w


_CAMERA_ROOTS = frozenset(_root(w) for w in _CAMERA)


def _roots(plain: str) -> FrozenSet[str]:
    """Every word of it, the ordinary ones too."""
    return frozenset(_root(w) for w in _TOKEN.findall(plain))


def _content(plain: str) -> List[str]:
    """What it is about: its words in order, each once, without the camera's."""
    out: List[str] = []
    for w in _TOKEN.findall(plain):
        lower, root = w.lower(), _root(w)
        if (len(lower) >= 3 and lower not in _STOP and lower not in _NOT_NAMES
                and root not in _CAMERA_ROOTS):
            out.append(root)
    return list(dict.fromkeys(out))


#: One place by its names: a story of Taiwan is told by a picture of Taiwanese
#: engineers. After the slash its capital: said, it stands for the country; a
#: picture of it stands only for a country that the headline names.
_ONE_PLACE = """
africa african | america american / washington | argentina argentine / buenos
australia australian / canberra | austria austrian / vienna | bangladesh bangladeshi / dhaka
belgium belgian | brazil brazilian | britain british / london | canada canadian / ottawa
chile chilean | china chinese / beijing | colombia colombian / bogota | cuba cuban / havana
denmark danish / copenhagen | egypt egyptian / cairo | ethiopia ethiopian
europe european / brussels | finland finnish / helsinki | france french / paris
germany german / berlin | greece greek / athens | india indian / delhi
indonesia indonesian / jakarta | iran iranian / tehran | iraq iraqi / baghdad
ireland irish / dublin | israel israeli | italy italian / rome | japan japanese / tokyo
jordan jordanian / amman | kenya kenyan / nairobi | korea korean / seoul
lebanon lebanese / beirut | malaysia malaysian | mexico mexican | netherlands dutch / amsterdam
nigeria nigerian | norway norwegian / oslo | pakistan pakistani / islamabad
palestine palestinian | philippines philippine filipino / manila | poland polish / warsaw
portugal portuguese / lisbon | qatar qatari / doha | russia russian / moscow kremlin
saudi / riyadh | serbia serbian / belgrade | singapore singaporean
spain spanish / madrid | sudan sudanese / khartoum | sweden swedish / stockholm | switzerland swiss
syria syrian / damascus | taiwan taiwanese / taipei | thailand thai / bangkok
turkey turkish / ankara | ukraine ukrainian / kyiv | venezuela venezuelan / caracas
vietnam vietnamese / hanoi | yemen yemeni / sanaa | congress congressional senate capitol
"""


def _places() -> Tuple[Dict[str, FrozenSet[str]], Dict[str, FrozenSet[str]]]:
    names: Dict[str, FrozenSet[str]] = {}
    whole: Dict[str, FrozenSet[str]] = {}
    for row in re.split(r"[|\n]", _ONE_PLACE):
        land, _slash, seat = (frozenset(_root(w) for w in part.split())
                              for part in (row.partition("/")))
        for root in land | seat:
            names[root], whole[root] = land, land | seat
    return names, whole


_NAMES_OF, _PLACE_OF = _places()
#: What a picture of a place shows when it is only that.
_SCENERY = frozenset(_root(w) for w in """
    building office house apartment residential skyline street road avenue boulevard highway
    traffic crowd commuter district neighborhood suburb suburban village town city capital
    square plaza park garden tree tower bridge gate wall flag column steps stone dome facade
    rooftop market temple station airport port harbor harbour dock pier wharf crane cargo ship
    shipping container river sea ocean water coast coastline shore beach bay island border
    landscape hill mountain field farm countryside parliament capitol legislative chamber seat
    palace ministry embassy government administrative central national state foreign bank
    quarter uplighting""".split())


def _also(roots: Iterable[str], places: Mapping[str, FrozenSet[str]] = _NAMES_OF
          ) -> FrozenSet[str]:
    """*roots*, and the other names of the places among them."""
    roots = frozenset(roots)
    return roots.union(*(places[r] for r in roots if r in places))


@lru_cache(maxsize=1)
def _spoken() -> Tuple[int, Mapping[str, int]]:
    try:
        data = json.loads(SPOKEN_WORDS.read_text(encoding="utf-8"))
        return int(data["shows"]), dict(data["words"])
    except Exception as exc:  # noqa: BLE001 — no table, no older pictures
        logger.warning("story library: %s unreadable (%s)", SPOKEN_WORDS.name, exc)
        return 0, {}


def particular(root: str) -> float:
    """0 for a word every show says, 3 for one that hardly any does."""
    shows, words = _spoken()
    return min(3.0, math.log((shows + 1) / (words.get(root, 0) + 1))) if shows else 0.0


#: What a picture shows happening. It says so about the story it stands in, so
#: the story has to say it too, in one of the words of the same row or of the
#: rows named after it: a wreck may stand for an explosion.
_EVENTS: Dict[str, Tuple[str, Tuple[str, ...]]] = {
    "fire": ("fire burn flame smoke blaze ablaze explosion explode blast bomb missile "
             "drone strike airstrike attack rocket shelling", ()),
    "ruin": ("rubble ruin wreck wreckage crash destroy destroyed damage debris collapse "
             "earthquake quake flood storm hurricane evacuate ash charred shattered",
             ("fire",)),
    "force": ("soldier troop military army weapon gun rifle warship navy naval fighter "
              "commander guard barracks patrol convoy armored artillery war combat",
              ("fire",)),
    "police": ("police riot protest protester clash arrest demonstrator rally handcuffs", ()),
    "court": ("gavel court courtroom judge trial lawsuit lawyer indictment jury "
              "hearing congress congressional senate", ()),
    "jail": ("jail prison prisoner inmate sentenced", ()),
    "outage": ("outage emergency blackout", ()),
    "death": ("funeral coffin grave mourner memorial body corpse ambulance injured wounded "
              "victim refugee", ("fire", "ruin")),
}
_EVENT_OF = {_root(w): kind for kind, (words, _also) in _EVENTS.items() for w in words.split()}


def _events(roots: Iterable[str]) -> FrozenSet[str]:
    return frozenset(_EVENT_OF[r] for r in roots if r in _EVENT_OF)


# --------------------------------------------------------------- pictures

@dataclass(frozen=True, eq=False)
class Picture:
    """A picture, by the words it was drawn from."""

    text: str
    #: How particular each of its words is, and the ones it opens with.
    weights: Mapping[str, float]
    subject: FrozenSet[str]
    names: FrozenSet[str]
    events: FrozenSet[str]
    #: Its gallery row; one of today's has none.
    entry: Optional[dict] = None
    #: What it is worth beside another that fits as well.
    worth: float = 1.0
    #: What it is about (:func:`word_sense.sense`), and how near that has to be.
    sense: object = None
    least: float = NEAR_LEAST
    #: Whether another show drew it.
    kin: bool = False

    @property
    def id(self) -> str:
        return str((self.entry or {}).get("image_id") or "")

    def share(self, words: Iterable[str]) -> float:
        """How much of what it shows is in *words*."""
        return (sum(self.weights[w] for w in set(words))
                / (sum(self.weights.values()) or 1.0))


def _picture(text: str, names: Iterable[str] = (), entry: Optional[dict] = None,
             kin: bool = False) -> Picture:
    plain = _plain(text)
    content = [w for w in _content(plain) if particular(w) >= 0.5]
    weights = {w: particular(w) for w in content}
    return Picture(text, weights,
                   frozenset(content[:SUBJECT_WORDS]), frozenset(names),
                   _events(_roots(plain)), entry,
                   (KIN_WORTH if kin else 1.0) * (DARK_WORTH if _DARK.search(text) else 1.0),
                   word_sense.sense(weights), KIN_NEAR_LEAST if kin else NEAR_LEAST, kin)


def own_pictures(paths: Sequence[Path], stories: Sequence[str],
                 briefs: Sequence[str]) -> List[Tuple[Path, str]]:
    """The day's own pictures (``grok_NN`` = the NNth scene), each with the
    story and the scene it was drawn from."""
    found = story_body.shot_owner_map(paths, range(len(briefs)))
    return [(found[i][0], f"{stories[i] if i < len(stories) else ''} {briefs[i]}")
            for i in sorted(found)]


def _descriptions(prompts: Sequence[str], style: str) -> List[str]:
    """What each picture shows: its prompt up to where the show's style begins
    (the parts that come back in picture after picture)."""
    from engine.grok_imagine import FRAMING_HINT_WIDE

    heads = [p.split(f", {FRAMING_HINT_WIDE}")[0] for p in prompts]
    if style:
        heads = [h[:-len(style)].rstrip(", ") if h.endswith(style) else h for h in heads]
    parts = [h.split(", ") for h in heads]
    seen = Counter(part for row in parts for part in set(row[1:]))
    common = {part for part, n in seen.items() if n >= max(5, 0.02 * len(parts))}
    for row in parts:
        while len(row) > 1 and row[-1] in common:
            row.pop()
    return [", ".join(row).strip(" ,") for row in parts]


def older_pictures(config, episode: int, manifest: Mapping, resting: Iterable[str] = (),
                   *, use: str = "segment_card", seen: Optional[Set[str]] = None
                   ) -> List[Picture]:
    """The full-size pictures that may be shown again: the show's own of other
    episodes, then those of its :data:`KIN`. *use* ``social``: upright ones.
    What has been *seen* is left out, and what is found is added to it."""
    style = str(getattr(config.youtube, "grok_image_descriptor", "") or "").strip()
    left_out = _never(getattr(config.youtube, "picture_direction", ""))
    rest, out = set(resting), []
    seen = set() if seen is None else seen
    for show in (config.slug, *KIN.get(config.slug, ())):
        mine = show == config.slug
        out += _shows_pictures(show, manifest, use, style if mine else "", rest, seen,
                               skip=f"ep{int(episode):03d}" if mine else None, kin=not mine)
    return [p for p in out if not left_out(p.text)]


def _shows_pictures(show: str, manifest: Mapping, use: str, style: str, rest: Set[str],
                    seen: Set[str], *, skip: Optional[str], kin: bool) -> List[Picture]:
    from engine.gallery_library import _candidate_entries
    from engine.scene_briefs import _brief_ok

    side = "width" if use == "segment_card" else "height"
    rows = [r for r in _candidate_entries(
                dict(manifest), show, intended_use=use, exclude_episode_id=skip,
                min_episode_date=None, max_episode_date=None)
            if int(r.get(side) or 0) >= MIN_WIDTH]
    texts = _descriptions([str(r.get("prompt") or "") for r in rows], style)
    # A name is written with a capital wherever it stands, an iPhone's inside.
    tokens = [_TOKEN.findall(_plain(t)) for t in texts]
    small = {_root(w) for row in tokens for w in row if w.islower()}
    inside = {_root(w) for row in tokens for w in row[1:] if not w.islower()}
    out: List[Picture] = []
    for row, text, words in zip(rows, texts, tokens):
        # Two of the same description are the same picture to a viewer.
        key = text.lower()[:60]
        if (key in seen or row.get("image_id") in rest or not _brief_ok(text)
                or _WRITTEN_ON.search(text)
                or not drawn_as_it_looks(text, row.get("episode_date"))):
            continue
        seen.add(key)
        out.append(_picture(text, {
            _root(w) for k, w in enumerate(words)
            if not w.islower() and len(w) > 1 and w.lower() not in _NOT_NAMES
            and _root(w) not in small
            and (k or _root(w) in inside or w[1:] != w[1:].lower())}, row, kin))
    return out


# ------------------------------------------------------------------- cuts

@dataclass
class Cut:
    """One shot of the video and what is said over it."""

    story: Optional[int]
    start: float
    seconds: float
    #: Every word of it, and the ones it is about. Empty in the first seconds.
    all: FrozenSet[str] = frozenset()
    said: FrozenSet[str] = frozenset()
    #: What is being talked about there (:func:`word_sense.sense`).
    sense: object = None


@dataclass
class Story:
    """What a story's headline says, and what it keeps coming back to."""

    all: FrozenSet[str] = frozenset()
    told: FrozenSet[str] = frozenset()
    spoken: FrozenSet[str] = frozenset()
    about: FrozenSet[str] = frozenset()


def _spoken_cuts(shots: Iterable[Tuple[Optional[int], float]],
                 words: Optional[Sequence[dict]]) -> List[Cut]:
    """Every shot with what is said over it. In the first seconds only what its
    story says again later: the rest is the map of the other stories."""
    cuts: List[Cut] = []
    at = 0.0
    for story, seconds in shots:
        plain = _plain(story_body._words_between(words, at, at + seconds))
        cuts.append(Cut(story, at, seconds, _also(_roots(plain)), _also(_content(plain))))
        at += seconds
    for cut in cuts:
        if cut.start < OPENING_S:
            later = [c for c in cuts if c.story == cut.story and c.start >= OPENING_S]
            cut.all &= frozenset().union(*(c.all for c in later))
            cut.said &= frozenset().union(*(c.said for c in later))
    return cuts


def _stories(config, windows, cuts: Sequence[Cut]) -> Dict[int, Story]:
    """Each story's words. A section's own name ("The Teardown") is no subject."""
    markers = getattr(getattr(config, "chapters", None), "section_markers", None) or []
    sections = {story_body._norm_title(getattr(m, "title", "") or "") for m in markers}
    out: Dict[int, Story] = {}
    for i, w in enumerate(windows):
        if not w.shots:
            continue
        title, context = w.title, w.context
        if context == story_body.SHORT_ITEMS:
            context = ""
        if story_body._norm_title(title) in sections or story_body.is_list(title):
            context, title = context.replace(title, "", 1), ""
        plain = _plain(f"{title} {context}")
        told = _also(_content(plain), _PLACE_OF)
        if cuts[0].story == i:          # the hook is the lead's headline too
            told |= cuts[0].said
        said = Counter(word for c in cuts if c.story == i for word in c.said)
        often = max(2.0, sum(c.story == i for c in cuts) / 3)
        out[i] = Story(_also(_roots(plain), _PLACE_OF), told, frozenset(said),
                       told | {word for word, n in said.items() if n >= often})
    return out


def _near(cuts: Sequence[Cut], k: int, story: Optional[Story] = None) -> Cut:
    """What is said in the shots before and after *k* that tell its story, and
    what the three are about."""
    beside = [cuts[j] for j in (k - 1, k + 1)
              if 0 <= j < len(cuts) and cuts[j].story == cuts[k].story]
    said = frozenset().union(*(c.said for c in beside))
    weights = {w: particular(w) * share for words, share in (
        (story.about if story else (), 0.6), (said, 0.5), (cuts[k].said, 1.0)) for w in words}
    return Cut(cuts[k].story, 0.0, 0.0, frozenset().union(*(c.all for c in beside)), said,
               word_sense.sense(weights))


def _may_stand(picture: Picture, words: FrozenSet[str]) -> bool:
    """Whatever it names or shows happening is in *words*."""
    if not picture.names <= words:
        return False
    there = _events(words)
    return all(kind in there or there.intersection(_EVENTS[kind][1])
               for kind in picture.events)


def _on_headline(cut: Cut, near: Cut, story: Story) -> bool:
    """A chapter can go on to something that its headline does not say."""
    return cut.start < OPENING_S or any(
        particular(w) >= 1.5 and (w in cut.said or w in near.said) for w in story.told)


def _nearness(picture: Picture, near: Cut) -> float:
    """How near the two are in meaning: 0 when not near enough, 1 when nobody
    can say."""
    found = word_sense.nearness(picture.sense, near.sense)
    return 1.0 if found is None else found if found >= picture.least else 0.0


def _value(picture: Picture, *where: Tuple[FrozenSet[str], float]) -> float:
    """How much of it is found in those places, each word weighed by the first."""
    found = {w: weight * share for w, weight in picture.weights.items()
             for share in [next((s for words, s in where if w in words), 0.0)] if share}
    return sum(found.values()) * (0.4 + 0.6 * picture.share(found))


def _shows_the_place(picture: Picture, words: FrozenSet[str]) -> bool:
    """Whether another show's picture of a place is of that place, not of what
    that show had to tell from there: a story on chips for China got a Turkish
    prison door, cars in a Korean port and crates of food being inspected."""
    return not picture.kin or sum(
        weight >= PARTICULAR and w not in words and w not in picture.names
        and w not in _SCENERY for w, weight in picture.weights.items()) <= 1


def _fits(picture: Picture, cut: Cut, near: Cut, story: Story,
          known: FrozenSet[str] = frozenset()) -> float:
    """How well *picture* shows what is said over *cut* (0: not at all).

    Something particular that it opens with is said there or stands in the
    headline, and so does a second word of it, or the company or place it
    names; and the two are about the same thing. *known* is where else its
    names and events may be found."""
    close = _nearness(picture, near)
    if not close:
        return 0.0
    told = story.told if _on_headline(cut, near, story) else frozenset()
    if not _may_stand(picture, known | cut.all | near.all | (story.all if told else told)):
        return 0.0
    here = [w for w in picture.weights if w in cut.said or w in told]
    strong = {w for w in here if picture.weights[w] >= PARTICULAR}
    if not strong & picture.subject:
        return 0.0
    value = _value(picture, (cut.said, 1.0), (told, 0.7), (near.said, 0.5))
    named = strong & picture.names
    if ((len(here) >= 2 and value >= LEAST)
            or (named and (value >= NAMED_LEAST or named & story.about)
                and (named - _PLACE_OF.keys()
                     or _shows_the_place(picture, cut.all | near.all | story.all)))):
        return value * close * picture.worth
    return 0.0


# ------------------------------------------------------------------- plan

@dataclass
class LibraryBody:
    """What the long video is cut from; falsy when the caller's plan stays."""

    schedule: List[Tuple[Path, float]] = field(default_factory=list)
    labels: list = field(default_factory=list)
    #: The older pictures it shows, by gallery id.
    older: List[str] = field(default_factory=list)
    reason: str = ""

    def __bool__(self) -> bool:
        return len(self.schedule) >= 2

    def as_metric(self, arm: str = "") -> dict:
        """*arm* is what the story-body test calls this video. Its control is
        the plan this one replaces, so a control day gets a label of its own."""
        if not self:
            return {"long_form_library_body": "fallback",
                    "long_form_library_body_reason": self.reason}
        out = {"long_form_library_body": "on",
               "long_form_library_pictures": len(self.older),
               "long_form_story_slots": len(self.schedule),
               "long_form_story_labels": len(self.labels)}
        if arm == story_body.VARIANT_CONTROL:
            out["long_form_story_body"] = story_body.VARIANT_LIBRARY
        return out


#: Which picture stands in which cut, and where its file is.
Placed = Dict[int, Tuple[Picture, Path]]


def _place_own(cuts: Sequence[Cut], stories: Mapping[int, Story],
               own: Sequence[Tuple[Picture, Path]], narrative: bool) -> Placed:
    """The day's own pictures: the first opens the video, and every other
    stands in the story it was drawn for, where its words are said."""
    placed: Placed = {0: own[0]}
    for picture, path in own[1:]:
        def worth(cut: Cut) -> float:
            story = stories[cut.story]
            return _value(picture, (cut.said, 1.0), (story.told, 0.5), (story.spoken, 0.2))

        def about(i: int) -> float:
            return _value(picture, (stories[i].told, 1.0), (stories[i].spoken, 0.4))

        free = [k for k, c in enumerate(cuts) if c.story is not None and k not in placed]
        if not narrative and free:
            home = max(sorted({cuts[k].story for k in free}), key=about)
            free = [k for k in free if cuts[k].story == home]
        free = [k for k in free if cuts[k].start >= OPENING_S] or free
        if free:
            placed[max(free, key=lambda k: (worth(cuts[k]), -k))] = (picture, path)
    return placed


def _place_older(cuts: Sequence[Cut], stories: Mapping[int, Story],
                 stock: Sequence[Picture], placed: Placed, narrative: bool,
                 fetch: Callable[[dict], Optional[Path]]) -> List[int]:
    """Give the cuts left the older pictures that fit, the best fit first, each
    picture once. Fills *placed*; returns the cuts that show one."""
    from engine.gallery_library import _MAX_CONSECUTIVE_DOWNLOAD_FAILURES

    known = frozenset().union(*(c.all for c in cuts)) if narrative else frozenset()
    used: Set[int] = set()
    shown: List[int] = []
    failed = 0

    def take(found: Iterable[Tuple[float, int, int]], most: int = len(cuts)) -> None:
        nonlocal failed
        for _value_, k, n in sorted(found):
            if (most <= 0 or k in placed or n in used
                    or failed >= _MAX_CONSECUTIVE_DOWNLOAD_FAILURES):
                continue
            # All of those rooms look alike: a story shows one.
            if _HALL.search(stock[n].text) and any(
                    p.entry and _HALL.search(p.text) and cuts[j].story == cuts[k].story
                    for j, (p, _path) in placed.items()):
                continue
            used.add(n)
            path = fetch(stock[n].entry)
            failed = failed + 1 if path is None else 0
            if path is not None:
                placed[k] = (stock[n], Path(path))
                shown.append(k)
                most -= 1

    beside = [_near(cuts, k, stories.get(cuts[k].story)) for k in range(len(cuts))]
    least = NARRATIVE_LEAST if narrative else 0.0
    take((-value, k, n) for k, cut in enumerate(cuts)
         if k not in placed and cut.story is not None
         for n, picture in enumerate(stock)
         for value in [_fits(picture, cut, beside[k], stories[cut.story], known)]
         if value > least)
    # A story that has less than one picture for every four cuts (each has four
    # framings): the nearest there are.
    for i, story in () if narrative else sorted(stories.items()):
        its = [k for k, c in enumerate(cuts) if c.story == i]
        take(((-close * p.worth * _value(p, (story.told | cuts[k].said, 1.0),
                                         (beside[k].said, 0.6), (story.about, 0.4)), k, n)
              for k in its if k not in placed
              for words in [story.told | cuts[k].said | beside[k].said | story.about]
              for n, p in enumerate(stock)
              if len(words.intersection(p.weights)) >= 2
              for close in [_nearness(p, beside[k])]
              if close and _may_stand(p, story.all | cuts[k].all | beside[k].all)),
             math.ceil(len(its) / (1 + len(story_body.FRAMINGS)))
             - sum(k in placed for k in its))
    if failed >= _MAX_CONSECUTIVE_DOWNLOAD_FAILURES:
        logger.warning("story library: %d downloads in a row failed; the video keeps "
                       "what it has", failed)
    return sorted(shown)


def _again(cuts: Sequence[Cut], stories: Mapping[int, Story], placed: Placed,
           narrative: bool) -> List[Tuple[Path, str]]:
    """``(picture, framing)`` for every cut: the pictures *placed*, whole, and
    in the others one of them again, in a framing not seen yet.

    One that fits the cut comes first: the story's own, the one beside it, or
    any whose words are said there. Next another of the same story, and once
    those have been seen, a calm one of another story. Never the same look
    twice in a row, nor the same picture where another one fits."""
    known = frozenset().union(*(c.all for c in cuts)) if narrative else frozenset()
    looks: Dict[int, Tuple[Path, str]] = {k: (path, "") for k, (_p, path) in placed.items()}
    seen = Counter(looks.values())
    framings = ("", *story_body.FRAMINGS)
    for k, cut in enumerate(cuts):
        if k in looks:
            continue
        story = stories.get(cut.story) if cut.story is not None else None
        near = _near(cuts, k, story)

        def rank(j: int) -> int:
            picture = placed[j][0]
            if story is None:           # the closing looks back at the day's own
                return 2 if picture.entry else 1 if picture.events else 0
            home = cuts[j].story == cut.story
            if picture.entry is None and (narrative or (
                    home and _on_headline(cut, near, story))):
                return 0
            if (home and abs(j - k) == 1) or _fits(picture, cut, near, story, known):
                return 0
            if not _may_stand(picture, cut.all | near.all | story.all):
                return 1 if home and picture.entry is None else 3
            return 1 if home else 2

        ranks = {j: rank(j) for j in placed}
        best = min(ranks.values())
        beside = [looks[j] for j in (k - 1, k + 1) if j in looks]
        looks[k] = min(
            ((placed[j][1], how, j) for j, r in ranks.items()
             if r <= max(best, 2) for how in framings),
            key=lambda look: (
                look[:2] in beside, seen[look[:2]] + ranks[look[2]],
                look[0] in [path for path, _how in beside],
                min(framings.index(look[1]), 2), placed[look[2]][0].entry is not None,
                abs(look[2] - k), framings.index(look[1])))[:2]
        seen[looks[k]] += 1
    return [looks[k] for k in range(len(cuts))]


def plan(config, *, episode_num: int, chapters, audio_duration_s: float,
         headlines: Sequence[str], digest_text: str, words: Optional[Sequence[dict]],
         own: Sequence[Tuple[Path, str]], folder: Path,
         manifest: Optional[Mapping] = None,
         fetch: Optional[Callable[[dict], Optional[Path]]] = None) -> LibraryBody:
    """The long video cut by what is said in it, from pictures already paid for.

    *own* are the day's own wide pictures in the order they were drawn, each
    with the story and the scene it was drawn from; *words* the narration on
    the video's clock. Never raises."""
    try:
        today = [(_picture(str(text or "")), Path(p)) for p, text in own or [] if p]
        if not today:
            return LibraryBody(reason="no picture of its own today")
        narrative = bool(getattr(config, "narrative_mode", False))
        windows = story_body.plan_windows(chapters, audio_duration_s, lists=True,
                                          narrative=narrative)
        story_body.attach_story_context(windows, headlines, digest_text)
        told = [i for i, w in enumerate(windows) if w.shots]
        if len(told) < story_body.least_stories(config):
            return LibraryBody(reason=f"{len(told)} stories have a chapter")
        cuts = _spoken_cuts(story_body._cuts(
            windows, told, audio_duration_s, max_hold_s=story_body.MAX_HOLD_S,
            min_hold_s=6.0, transcript_words=words, max_slots=story_body.MAX_SLOTS), words)
        stories = _stories(config, windows, cuts)
        placed = _place_own(cuts, stories, today, narrative)

        from engine import dub_long, gallery_library

        stock = older_pictures(
            config, episode_num, manifest if manifest is not None
            else gallery_library.load_manifest(),
            resting=dub_long.shown_before(config, episode_num, REST_EPISODES))
        shown = _place_older(
            cuts, stories, stock, placed, narrative,
            fetch or (lambda entry: gallery_library._download_entry(entry, Path(folder))))
        schedule = [(story_body.framed(picture, how), cut.seconds) for (picture, how), cut
                    in zip(_again(cuts, stories, placed, narrative), cuts)]
        diff = float(audio_duration_s) - math.fsum(s for _p, s in schedule)
        if schedule and schedule[-1][1] + diff >= 1.0:
            schedule[-1] = (schedule[-1][0], schedule[-1][1] + diff)
        for k in shown:
            logger.info("story library: %5.0fs %s <- %s", cuts[k].start,
                        placed[k][0].text[:90], windows[cuts[k].story].title[:60])
        logger.info("[%s] ep%s: %d cuts from %d pictures of today and %d older ones "
                    "(of %d that could be)", config.slug, episode_num, len(schedule),
                    len(today), len(shown), len(stock))
        return LibraryBody(schedule, story_body.story_labels(windows),
                           [placed[k][0].id for k in shown])
    except Exception as exc:  # noqa: BLE001 — the caller's plan stays
        logger.warning("[%s] ep%s: the long video keeps its chapter plan (%s)",
                       getattr(config, "slug", "?"), episode_num, exc)
        return LibraryBody(reason=f"raised: {exc}")
