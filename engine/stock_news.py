"""News about the stocks a member follows (Dec 25 2026).

Nerra holds no licence to show or read share prices, so a member's stock
list drives news instead. Three sources, each free for commercial use:

* **Nerra's own shows**: a story whose headline names the company, from the
  committed digests, linked to its public post (which carries its sources).
* **SEC EDGAR**: the company's own filings, from ``data.sec.gov``. The SEC
  calls them public information that "may be copied or further distributed".
* **GDELT**: headlines and links from news sites worldwide. GDELT allows
  "unlimited and unrestricted use for any academic, commercial, or
  governmental use" with a citation and a link (:data:`GDELT_CREDIT`).

Rules this module keeps:

* No model writes or reads any of it. A headline is quoted as published,
  with its publisher named; a filing is described by its form.
* No share price, percentage move or price target: such headlines are left
  out (:func:`is_price_story`).
* "Nothing new" is said only when every source that covers the company
  answered. A source that failed is a gap, never an absence.
* A ticker that matches no company we know is reported as unknown. A
  foreign listing is never matched to a US ticker by dropping its suffix
  (``T.TO`` is Telus, ``T`` is AT&T).

The per-company store in R2 (:data:`STORE_PREFIX`) is shared by everyone who
follows the company and holds nothing about members.
"""

from __future__ import annotations

import datetime as dt
import functools
import json
import logging
import re
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Dict, Iterable, List, Optional, Sequence, Tuple
from urllib.parse import urlsplit

logger = logging.getLogger(__name__)

ROOT = Path(__file__).resolve().parent.parent

#: SEC's public list of listed companies: ``{ticker: [cik, registrant name]}``.
COMPANIES_PATH = ROOT / "data" / "stock_companies.json"

#: How often a member hears about their stocks. Mirrored as STOCK_NEWS in
#: workers/gallery/src/personal.ts (drift-guarded).
CADENCES: Tuple[str, ...] = ("daily", "weekly", "monthly")
DEFAULT_CADENCE = "daily"
#: Days of news each cadence covers. Mirrored as WINDOW_DAYS in
#: workers/gallery/src/stocknews.ts (drift-guarded).
WINDOW_DAYS: Dict[str, int] = {"daily": 2, "weekly": 7, "monthly": 31}
#: Headlines spoken per stock, and in the whole segment.
SPOKEN_PER_STOCK = {"daily": 1, "weekly": 2, "monthly": 3}
SPOKEN_TOTAL = {"daily": 6, "weekly": 10, "monthly": 14}

#: Mirrored in workers/gallery/src/stocknews.ts (drift-guarded).
STORE_PREFIX = "stock-news/v1"
KEEP_DAYS = 35
KEEP_ITEMS = 60
#: A company refreshed this recently is not asked for again (a member's
#: rebuild an hour after the morning run costs no request).
REFRESH_AFTER_HOURS = 8

GDELT_API = "https://api.gdeltproject.org/api/v2/doc/doc"
GDELT_CREDIT = "Wider news found with the GDELT Project"
GDELT_URL = "https://www.gdeltproject.org/"
#: GDELT asks for one request every five seconds.
GDELT_SPACING_S = 6.0
#: Two refusals in a row and the run stops asking: the limit is per address
#: and GitHub's runners share theirs.
GDELT_MAX_REFUSALS = 2
#: At most this many companies are looked up in the wider news per run.
GDELT_MAX_PER_RUN = 60

SEC_SUBMISSIONS = "https://data.sec.gov/submissions/CIK{cik:010d}.json"
SEC_SPACING_S = 0.2

#: How the segment opens. engine.personal_layout drops it when Your morning
#: has already turned to the stocks.
SPOKEN_LABELS = {"daily": "Your stocks.", "weekly": "Your stocks this week.",
                 "monthly": "Your stocks this month."}

Item = Dict[str, str]  # title, source, url, date (YYYY-MM-DD), kind


# ---------------------------------------------------------------------------
# Which company a ticker is
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class Company:
    symbol: str
    name: str                      # as Mira says it and the page shows it
    names: Tuple[str, ...]         # what a headline may call it
    cik: int = 0                   # 0 = files nothing with the SEC


#: Everyday names where the registrant's differs from what headlines say.
_COMMON: Dict[str, Tuple[str, ...]] = {
    "TSLA": ("Tesla",), "SPCX": ("SpaceX",), "NVDA": ("Nvidia",),
    "GOOGL": ("Alphabet", "Google"), "GOOG": ("Alphabet", "Google"),
    "AMZN": ("Amazon",), "META": ("Meta",), "AMD": ("AMD", "Advanced Micro Devices"),
    "IBM": ("IBM",), "GM": ("General Motors", "GM"), "F": ("Ford",),
    "T": ("AT&T",), "KO": ("Coca-Cola",), "PEP": ("PepsiCo",),
    "JPM": ("JPMorgan",), "BAC": ("Bank of America",), "WFC": ("Wells Fargo",),
    "GS": ("Goldman Sachs",), "MS": ("Morgan Stanley",), "C": ("Citigroup", "Citi"),
    "BRK-B": ("Berkshire Hathaway",), "BRK-A": ("Berkshire Hathaway",),
    "BRK.B": ("Berkshire Hathaway",), "BRK.A": ("Berkshire Hathaway",),
    "TSM": ("TSMC", "Taiwan Semiconductor"), "NVO": ("Novo Nordisk",),
    "LLY": ("Eli Lilly",), "JNJ": ("Johnson & Johnson",), "MRK": ("Merck",),
    "PLTR": ("Palantir",), "SMCI": ("Supermicro", "Super Micro"),
    "INTC": ("Intel",), "MU": ("Micron",), "AVGO": ("Broadcom",),
    "QCOM": ("Qualcomm",), "TXN": ("Texas Instruments",), "ARM": ("Arm",),
    "ASML": ("ASML",), "CRM": ("Salesforce",), "ORCL": ("Oracle",),
    "DIS": ("Disney",), "WMT": ("Walmart",), "HD": ("Home Depot",),
    "MCD": ("McDonald's",), "XOM": ("Exxon Mobil", "ExxonMobil", "Exxon"),
    "CVX": ("Chevron",), "V": ("Visa",), "MA": ("Mastercard",),
    "COIN": ("Coinbase",), "HOOD": ("Robinhood",), "SQ": ("Block",),
    "XYZ": ("Block",), "MSTR": ("MicroStrategy", "Strategy"),
    "BABA": ("Alibaba",), "UBER": ("Uber",), "SNAP": ("Snap",),
    "COST": ("Costco",), "NKE": ("Nike",), "SBUX": ("Starbucks",),
    "GE": ("GE Aerospace",), "LMT": ("Lockheed Martin",), "RTX": ("RTX",),
    "NOC": ("Northrop Grumman",), "ASTS": ("AST SpaceMobile",),
    "LUNR": ("Intuitive Machines",), "BB": ("BlackBerry",),
    "RY": ("Royal Bank of Canada", "RBC"), "TD": ("TD Bank", "Toronto-Dominion"),
    "BNS": ("Scotiabank",), "BMO": ("Bank of Montreal", "BMO"),
    "CM": ("CIBC",), "CNI": ("Canadian National Railway", "CN Rail"),
    "CP": ("Canadian Pacific Kansas City", "CPKC"), "TU": ("Telus",),
    "BCE": ("BCE", "Bell Canada"), "CCJ": ("Cameco",),
}

#: Listings outside the US, matched only when they are written here:
#: ``symbol: the US ticker of the same company`` (its SEC filings apply).
_SAME_COMPANY = {
    "SHOP.TO": "SHOP", "RY.TO": "RY", "TD.TO": "TD", "BNS.TO": "BNS",
    "BMO.TO": "BMO", "CM.TO": "CM", "ENB.TO": "ENB", "CNQ.TO": "CNQ",
    "SU.TO": "SU", "CNR.TO": "CNI", "CP.TO": "CP", "T.TO": "TU",
    "BCE.TO": "BCE", "TRP.TO": "TRP", "CCO.TO": "CCJ", "BB.TO": "BB",
    "ABX.TO": "B", "MFC.TO": "MFC", "SLF.TO": "SLF", "OTEX.TO": "OTEX",
}
#: ... and companies with no SEC filings of their own.
_NOT_SEC: Dict[str, Tuple[str, ...]] = {
    "AC.TO": ("Air Canada",), "CSU.TO": ("Constellation Software",),
    "ATD.TO": ("Couche-Tard",), "DOL.TO": ("Dollarama",),
    "L.TO": ("Loblaw",), "NA.TO": ("National Bank of Canada",),
    "BBD-B.TO": ("Bombardier",), "WCN.TO": ("Waste Connections",),
    "BTC-USD": ("Bitcoin",), "ETH-USD": ("Ethereum",), "SOL-USD": ("Solana",),
    "^GSPC": ("S&P 500",), "^IXIC": ("Nasdaq Composite",), "^DJI": ("Dow Jones",),
    "^GSPTSE": ("S&P/TSX",), "GC=F": ("Gold prices",), "CL=F": ("Oil prices",),
}

#: One-word names that are also ordinary words. A headline from outside
#: Nerra must say something about a company beside one of these.
_ORDINARY_WORDS = frozenset(
    "apple meta visa target gap snap block unity shell ford arm strategy "
    "intel oracle amazon alphabet snowflake crown match best root square "
    "roku chewy carvana peloton coach ball ally lemonade opera sprout zoom "
    "affirm progressive southern travelers discover carnival celsius shift "
    "duke dow nucor fox news dish trade hims toast olo onto sage box "
    "strategy matterport nextdoor robinhood upwork joby archer nu sea".split())
#: ... of which the shows' own headlines nearly always mean the company.
_COMPANIES_HERE = frozenset("apple meta amazon intel oracle alphabet robinhood".split())
_COMPANY_CUE = re.compile(
    r"\b(?:ceo|cfo|shares?|stock|investors?|earnings|revenue|profits?|sales|"
    r"quarter(?:ly)?|company|inc|corp|lawsuit|sues?|sued|antitrust|regulators?|"
    r"acquir\w+|acquisition|merger|deal|layoffs?|jobs|workers|employees|"
    r"launch\w*|unveils?|recalls?|factory|plant|stores?|chips?|app|ai|"
    r"court|fined?|partners?hip|supplier|customers?)\b", re.IGNORECASE)

_SUFFIX_RE = re.compile(
    r"(?:[\s,&]+(?:inc|incorporated|corp|corporation|co|company|companies|com|ltd|"
    r"limited|plc|holdings?|group|platforms|technologies|s\.?a\.?|a/?s|a s|ag|"
    r"n\.?v\.?|se|lp|llc|adr|the|new|class [a-z]|cl [a-z]|/[a-z]{2}/?))+\.?$",
    re.IGNORECASE)


@functools.lru_cache(maxsize=1)
def _registrants() -> Dict[str, list]:
    try:
        return json.loads(COMPANIES_PATH.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        logger.warning("company list unreadable: %s", exc)
        return {}


def tidy_name(registrant: str) -> str:
    """"SHOPIFY INC." -> "Shopify": the registrant's name without its
    corporate ending, and out of capitals."""
    name = " ".join(str(registrant or "").split())
    name = re.sub(r"\s*/\s*[A-Za-z]{2,4}\s*/?$", "", name)   # "... INC / MA"
    prev = None
    while name and name != prev:
        prev = name
        name = _SUFFIX_RE.sub("", name).strip(" ,.&")
    name = name or str(registrant or "").strip()
    if name.isupper():
        name = " ".join(w if len(w) <= 3 and w not in {"OF", "AND", "THE", "FOR"}
                        else w.capitalize() for w in name.split())
        name = re.sub(r"\b(Of|And|The|For|OF|AND|THE|FOR)\b",
                      lambda m: m.group(0).lower(), name)
    return name[:1].upper() + name[1:]


def company_for(symbol: str) -> Optional[Company]:
    """The company behind *symbol*, or None when we do not know it."""
    sym = str(symbol or "").strip().upper()
    if sym in _NOT_SEC:
        return Company(sym, _NOT_SEC[sym][0], _NOT_SEC[sym])
    base = _SAME_COMPANY.get(sym, sym)
    row = _registrants().get(base) or _registrants().get(base.replace(".", "-"))
    if base in _COMMON:
        names = _COMMON[base]
        return Company(sym, names[0], names, int(row[0]) if row else 0)
    if not row:
        return None
    name = tidy_name(row[1])
    return Company(sym, name, (name,), int(row[0]))


def known_names() -> Dict[str, str]:
    """``{symbol: name}`` for every listing written in this module, for My
    Nerra (the rest come from :data:`COMPANIES_PATH`)."""
    symbols = [s for s in _COMMON if "." not in s] + list(_SAME_COMPANY) + list(_NOT_SEC)
    return {s: c.name for s in symbols if (c := company_for(s)) is not None}


def _name_re(name: str) -> "re.Pattern[str]":
    body = r"[\s\-]+".join(re.escape(p) for p in re.split(r"[\s\-]+", name))
    # A one-word name keeps its capital ("Target", never "target").
    flags = 0 if len(name.split()) == 1 else re.IGNORECASE
    if flags == 0:
        body = f"(?:{body}|{re.escape(name.upper())})"
    return re.compile(rf"(?<![A-Za-z0-9]){body}(?![A-Za-z0-9])", flags)


def names_company(text: str, company: Company, *, strict: bool = False) -> bool:
    """True when *text* names the company. A name that is also a plain word
    ("Target") needs a business word beside it; ``strict`` (headlines from
    outside Nerra) asks that of Apple and Meta too."""
    ordinary = _ORDINARY_WORDS if strict else _ORDINARY_WORDS - _COMPANIES_HERE
    for name in company.names:
        m = _name_re(name).search(text or "")
        if not m:
            continue
        if name.lower() not in ordinary:
            return True
        if _COMPANY_CUE.search(text[:m.start()] + " " + text[m.end():]):
            return True
    return False


# ---------------------------------------------------------------------------
# Headlines
# ---------------------------------------------------------------------------

_PRICE_RE = re.compile(
    r"price target|target price|stock price|share price|52-week|trading (?:up|down)|"
    r"\b(?:shares?|stock)\b.{0,40}\b(?:up|down|rise|rises|rose|fall|falls|fell|gain\w*|"
    r"drop\w*|jump\w*|surge\w*|slid\w*|slump\w*|tumbl\w*|soar\w*|plung\w*|climb\w*|"
    r"rall\w+|clos\w+|open\w*|slip\w*|sink\w*|sank|dip\w*|hit\w*|bought|sold|acquired|"
    r"purchased|buys|sells|position|stake)\b|"
    r"\b(?:buys?|bought|sells?|sold|purchase[sd]?|acquires?|trims?|boosts?|cuts?)\b"
    r".{0,30}\b(?:shares|stake|position|holdings)\b|"
    r"\b(?:closes?|closed|trades?|trading) (?:at|above|below|near)\b|"
    r"\d%? (?:higher|lower) than\b|\b(?:dividend )?yield\b|\bipo price\b|\bmarket cap\b|\bmoving average\b|\bshort interest\b|\bprice(?:d)? at \$|"
    r"(?:up|down|rises?|falls?|gains?|drops?|jumps?|slides?|slips?) \d+(?:\.\d+)?\s?%",
    re.IGNORECASE)
_ADVICE_RE = re.compile(
    r"\b(?:should you (?:buy|sell)|stocks? to (?:buy|watch|sell|own)|(?:strong )?buy rating|"
    r"(?:up|down)graded?|outperform|overweight|underweight|buy the dip|is it a buy|"
    r"better buy|millionaire|undervalued|overvalued|zacks|class action|law firm|"
    r"investor alert|shareholder alert|reminds investors)\b", re.IGNORECASE)


def is_price_story(title: str) -> bool:
    """A headline about the share price or what to do about it. We have no
    licence for prices and give no advice, so these are left out."""
    return bool(_PRICE_RE.search(title or "") or _ADVICE_RE.search(title or ""))


def clean_title(raw: str, limit: int = 180) -> str:
    from engine.titles import clip_words

    text = re.sub(r"<[^>]*>|https?://\S+", " ", str(raw or ""))
    text = re.sub(r"[\x00-\x1f\x7f*_`#<>\[\]{}|]+", " ", text)
    text = re.sub(r"\s+([,.;:!?%)])", r"\1", re.sub(r"\s+", " ", text)).strip(" -–—:")
    return clip_words(text, limit)


def _tokens(title: str) -> frozenset:
    return frozenset(w for w in re.findall(r"[a-z0-9]+", title.lower()) if len(w) > 3)


def dedupe(items: Iterable[Item]) -> List[Item]:
    """The first telling of each story: same link, or most of the same
    words. Order is kept, so callers sort by what they prefer first."""
    out: List[Item] = []
    seen_urls: set = set()
    seen: List[frozenset] = []
    for it in items:
        toks = _tokens(it["title"])
        if it["url"] in seen_urls:
            continue
        if it["kind"] != "filing" and toks and any(
                len(toks & s) * 2 > min(len(toks), len(s)) and len(toks & s) >= 3
                for s in seen):
            continue
        seen_urls.add(it["url"])
        if it["kind"] != "filing":
            seen.append(toks)
        out.append(it)
    return out


# ---------------------------------------------------------------------------
# Source 1: Nerra's own shows
# ---------------------------------------------------------------------------

_DIGEST_NAME = re.compile(r"_Ep(\d+)_(\d{8})\.md$")
_NUMBER_RE = re.compile(r"^\s*(?:\d+[.)]\s*)?")


def split_headline(line: str) -> Tuple[str, str]:
    """(headline, outlet) from a digest story's first line, in the shapes the
    shows write: ``**Title: Outlet**``, ``**Title — Outlet**`` and
    ``3. **Title** — Outlet``. The outlet is "" when the line gives none."""
    text = _NUMBER_RE.sub("", line or "")
    m = re.match(r"\*\*(.+?)\*\*\s*(.*)$", text)
    title, tail = (m.group(1), m.group(2)) if m else (text, "")
    outlet = ""
    m2 = re.match(r"[—–-]\s*([^.]{2,40})$", tail.strip())
    if m2:
        outlet = m2.group(1)
    else:
        m3 = re.match(r"(.+?)(?::|\s[—–])\s+([^:—–]{2,40})$", title.strip().rstrip(":"))
        if m3 and len(m3.group(2).split()) <= 5:
            title, outlet = m3.group(1), m3.group(2)
    return clean_title(title), clean_title(outlet, 40)


def _shows(root: Path) -> Dict[str, Tuple[str, str]]:
    """``{slug: (name, digest folder)}``, English shows only: a member's
    briefing is in English."""
    out: Dict[str, Tuple[str, str]] = {}
    for path in sorted((root / "shows").glob("*.yaml")):
        head = path.read_text(encoding="utf-8")
        name = re.search(r"^name:\s*[\"']?(.+?)[\"']?\s*$", head, re.M)
        slug = re.search(r"^slug:\s*[\"']?([\w-]+)", head, re.M)
        lang = re.search(r"^language:\s*[\"']?(\w+)", head, re.M)
        if name and slug and (not lang or lang.group(1).lower().startswith("en")):
            folder = re.search(r"^\s+output_dir:\s*[\"']?(digests/[\w/-]+)", head, re.M)
            out[slug.group(1)] = (name.group(1), folder.group(1) if folder
                                  else f"digests/{slug.group(1)}")
    return out


def network_stories(root: Path, today: dt.date, days: int = KEEP_DAYS) -> List[Item]:
    """Every story headline in the shows' digests over the last *days*, newest
    first. Only an episode with a public post counts: that page carries the
    story's sources, and a members-only episode has none."""
    from engine.digest_lint import story_items

    out: List[Item] = []
    first = today - dt.timedelta(days=days)
    for slug, (show, folder) in _shows(root).items():
        for path in (root / folder).glob("*_Ep*_*.md"):
            m = _DIGEST_NAME.search(path.name)
            if not m:
                continue
            try:
                day = dt.datetime.strptime(m.group(2), "%Y%m%d").date()
            except ValueError:
                continue
            rel = f"blog/{slug}/ep{int(m.group(1)):03d}.html"
            if not first <= day <= today or not (root / rel).is_file():
                continue
            for pos, block in enumerate(story_items(path.read_text(encoding="utf-8"))):
                title, outlet = split_headline(block.splitlines()[0])
                if len(title.split()) < 3 or is_price_story(title):
                    continue
                out.append({"title": title, "source": outlet, "show": show,
                            "slug": slug, "url": f"https://nerranetwork.com/{rel}",
                            "date": day.isoformat(), "kind": "nerra", "_pos": pos})
    out.sort(key=lambda i: (i["date"], -i["_pos"]), reverse=True)
    for it in out:
        it.pop("_pos")
    return out


#: City and region news: "Tesla driver struck two firefighters" is not news
#: about the company, so a headline here needs a business word as well.
_LOCAL_SHOWS = frozenset({"vancouver", "collingwood", "offshore_north"})


def own_stories(company: Company, stories: Sequence[Item], per_episode: int = 2) -> List[Item]:
    """The shows' stories that name the company, at most *per_episode* from
    one episode (every Tesla Shorts Time story names Tesla)."""
    out: List[Item] = []
    count: Dict[str, int] = {}
    for it in stories:
        if count.get(it["url"], 0) >= per_episode or not names_company(it["title"], company):
            continue
        if it["slug"] in _LOCAL_SHOWS and not _COMPANY_CUE.search(it["title"]):
            continue
        count[it["url"]] = count.get(it["url"], 0) + 1
        out.append(it)
    return out


# ---------------------------------------------------------------------------
# Source 2: the company's own filings
# ---------------------------------------------------------------------------

_FORMS = {
    "10-K": "filed its annual report", "10-Q": "filed its quarterly report",
    "20-F": "filed its annual report", "40-F": "filed its annual report",
    "S-1": "registered shares for a public offering",
    "S-4": "registered shares for a merger or exchange",
    "DEF 14A": "sent shareholders its proxy statement",
}
#: The 8-K items worth a line, most telling first.
_EVENTS = (
    ("1.03", "reported a bankruptcy or receivership"),
    ("4.02", "said earlier financial statements should no longer be relied on"),
    ("1.05", "reported a material cybersecurity incident"),
    ("3.01", "reported a notice about its stock exchange listing"),
    ("2.02", "reported its financial results"),
    ("2.01", "completed an acquisition or a sale of assets"),
    ("5.01", "reported a change in control"),
    ("5.02", "reported a change among its directors or senior executives"),
    ("4.01", "changed its auditor"),
    ("1.01", "signed a material agreement"),
    ("1.02", "ended a material agreement"),
    ("2.05", "reported restructuring costs"),
    ("2.06", "reported a material impairment"),
    ("5.07", "reported the results of a shareholder vote"),
)


def filings_from(company: Company, payload: dict, today: dt.date,
                 days: int = KEEP_DAYS) -> List[Item]:
    """The filings in one ``submissions`` answer worth a line, newest first."""
    recent = ((payload or {}).get("filings") or {}).get("recent") or {}
    first = (today - dt.timedelta(days=days)).isoformat()
    out: List[Item] = []
    for date, form, codes, acc, doc in zip(*(recent.get(k) or [] for k in (
            "filingDate", "form", "items", "accessionNumber", "primaryDocument"))):
        if not first <= date <= today.isoformat():
            continue
        said = _FORMS.get(form)
        if form == "8-K":
            have = {c.strip() for c in str(codes or "").split(",")}
            said = next((text for code, text in _EVENTS if code in have), None)
        if not said or not re.fullmatch(r"[\d-]+", acc or ""):
            continue
        folder = f"https://www.sec.gov/Archives/edgar/data/{company.cik}/{acc.replace('-', '')}/"
        out.append({"title": f"{company.name} {said}", "source": f"SEC filing, form {form}",
                    "url": folder + (doc if re.fullmatch(r"[\w.\-/]+", doc or "") else ""),
                    "date": date, "kind": "filing"})
    return out


def _user_agent() -> str:
    """The SEC asks automated readers to say who they are and how to reach
    them; this is the address already published on the site."""
    try:
        from engine.brand import CONTACT_EMAIL
        return f"Nerra Network {CONTACT_EMAIL}"
    except Exception:  # noqa: BLE001
        return "Nerra Network (nerranetwork.com)"


def fetch_filings(company: Company, today: dt.date, *, http) -> Optional[List[Item]]:
    """None when the SEC did not answer (never read as "no filings")."""
    try:
        resp = http.get(SEC_SUBMISSIONS.format(cik=company.cik), timeout=15,
                        headers={"User-Agent": _user_agent()})
        if resp.status_code != 200:
            logger.warning("SEC answered %s", resp.status_code)
            return None
        return filings_from(company, resp.json(), today)
    except Exception as exc:  # noqa: BLE001 — news never sinks an edition
        logger.warning("SEC unreachable: %s", exc)
        return None


# ---------------------------------------------------------------------------
# Source 3: the wider news
# ---------------------------------------------------------------------------

_OUTLETS = {
    "reuters.com": "Reuters", "apnews.com": "the Associated Press", "cnbc.com": "CNBC",
    "bbc.com": "the BBC", "bbc.co.uk": "the BBC", "theguardian.com": "the Guardian",
    "nytimes.com": "the New York Times", "wsj.com": "the Wall Street Journal",
    "bloomberg.com": "Bloomberg", "ft.com": "the Financial Times",
    "techcrunch.com": "TechCrunch", "theverge.com": "the Verge", "cbc.ca": "the CBC",
    "theglobeandmail.com": "the Globe and Mail", "financialpost.com": "the Financial Post",
    "arstechnica.com": "Ars Technica", "engadget.com": "Engadget", "cnn.com": "CNN",
    "finance.yahoo.com": "Yahoo Finance", "forbes.com": "Forbes",
    "businessinsider.com": "Business Insider", "electrek.co": "Electrek",
    "spacenews.com": "SpaceNews", "cnet.com": "CNET", "marketwatch.com": "MarketWatch",
}
#: Sites that publish machine-written notes about share trades.
_SKIP_SITES = frozenset({
    "marketbeat.com", "tickerreport.com", "defenseworld.net", "etfdailynews.com",
    "themarketsdaily.com", "americanbankingnews.com", "dailypolitical.com",
    "zolmax.com", "watchlistnews.com", "fool.com", "investorideas.com",
    "transcriptdaily.com", "thecerbatgem.com", "baseballnewssource.com",
    "wkrb13.com", "modernreaders.com", "theenterpriseleader.com", "gurufocus.com",
})


def outlet_name(domain: str) -> str:
    d = re.sub(r"^www\.", "", str(domain or "").lower())
    return _OUTLETS.get(d, d)


def articles_from(company: Company, payload: dict, today: dt.date,
                  days: int = KEEP_DAYS) -> List[Item]:
    """The articles in one GDELT answer whose headline names the company, one
    per site per day, price and trading notes left out."""
    first = (today - dt.timedelta(days=days)).isoformat()
    out: List[Item] = []
    seen: set = set()
    for a in (payload or {}).get("articles") or []:
        if not isinstance(a, dict) or str(a.get("language") or "English") != "English":
            continue
        url, title = str(a.get("url") or ""), clean_title(a.get("title"))
        parts = urlsplit(url)
        domain = re.sub(r"^www\.", "", (parts.hostname or "").lower())
        m = re.match(r"(\d{4})(\d\d)(\d\d)T", str(a.get("seendate") or ""))
        if parts.scheme not in ("http", "https") or not domain or not m \
                or domain in _SKIP_SITES:
            continue
        date = "-".join(m.groups())
        if not first <= date <= today.isoformat() or (domain, date) in seen \
                or len(title.split()) < 4 or is_price_story(title) \
                or not names_company(title, company, strict=True):
            continue
        seen.add((domain, date))
        out.append({"title": title, "source": outlet_name(domain), "url": url[:500],
                    "date": date, "kind": "news"})
    # A named outlet first within a day: it is the telling dedupe keeps.
    out.sort(key=lambda i: (i["date"], i["source"] in _OUTLETS.values()), reverse=True)
    return dedupe(out)


def gdelt_query(company: Company) -> str:
    names = [f'"{n}"' for n in company.names if len(n) >= 3]
    who = f"({' OR '.join(names)})" if len(names) > 1 else (names or [f'"{company.name}"'])[0]
    return f"{who} (company OR shares OR earnings OR investors) sourcelang:english"


class WiderNews:
    """GDELT within the rate it asks for. One instance per run: it spaces its
    requests and stops asking after :data:`GDELT_MAX_REFUSALS` refusals."""

    def __init__(self, http, *, sleep: Callable[[float], None] = time.sleep,
                 max_requests: int = GDELT_MAX_PER_RUN) -> None:
        self._http, self._sleep, self._left = http, sleep, max_requests
        self._refusals = 0
        self._asked = False

    @property
    def open(self) -> bool:
        return self._left > 0 and self._refusals < GDELT_MAX_REFUSALS

    def fetch(self, company: Company, today: dt.date, days: int) -> Optional[List[Item]]:
        """None when GDELT was not asked or did not answer."""
        if not self.open:
            return None
        if self._asked:
            self._sleep(GDELT_SPACING_S)
        self._asked = True
        self._left -= 1
        try:
            resp = self._http.get(GDELT_API, timeout=25, params={
                "query": gdelt_query(company), "mode": "artlist", "format": "json",
                "sort": "datedesc", "maxrecords": 150, "timespan": f"{max(1, days)}d"},
                headers={"User-Agent": "NerraNetwork/1.0 (+https://nerranetwork.com)"})
            if resp.status_code != 200:
                raise ValueError(f"status {resp.status_code}")
            payload = json.loads(resp.text or "{}", strict=False)
        except Exception as exc:  # noqa: BLE001 — a bonus source, never a blocker
            self._refusals += 1
            logger.warning("GDELT did not answer: %s", exc)
            return None
        self._refusals = 0
        return articles_from(company, payload, today)


# ---------------------------------------------------------------------------
# The shared store
# ---------------------------------------------------------------------------

def store_key(symbol: str) -> str:
    """Mirrored by storeKey in workers/gallery/src/stocknews.ts."""
    return f"{STORE_PREFIX}/{re.sub(r'[^A-Z0-9.-]', '_', symbol.upper())}.json"


def _hours_since(stamp: object, now: dt.datetime) -> float:
    try:
        then = dt.datetime.fromisoformat(str(stamp).replace("Z", "+00:00"))
        return (now - then).total_seconds() / 3600
    except (TypeError, ValueError):
        return float("inf")


def refresh(symbols: Sequence[str], *, root: Path, today: dt.date, http,
            load: Callable[[str], Optional[dict]],
            save: Callable[[str, dict], None],
            now: Optional[dt.datetime] = None,
            sleep: Callable[[float], None] = time.sleep) -> Dict[str, dict]:
    """One record per symbol: ``{symbol, name, known, items, checked}``.

    ``checked`` holds when each source last answered; a source that failed
    keeps its older time, so a reader can tell quiet from unknown. Each
    company is stored as it is done. Never raises."""
    now = now or dt.datetime.now(dt.timezone.utc)
    stamp = now.isoformat(timespec="seconds").replace("+00:00", "Z")
    out: Dict[str, dict] = {}
    wanted = list(dict.fromkeys(s.upper() for s in symbols))
    if not wanted:
        return out
    stories = network_stories(root, today)
    wider = WiderNews(http, sleep=sleep)
    first = (today - dt.timedelta(days=KEEP_DAYS)).isoformat()
    for sym in wanted:
        company = company_for(sym)
        if company is None:
            out[sym] = {"symbol": sym, "name": "", "known": False, "items": [], "checked": {}}
            _save(save, sym, out[sym])
            continue
        try:
            old = load(store_key(sym)) or {}
        except Exception:  # noqa: BLE001
            old = {}
        if old.get("symbol") != sym:
            old = {}
        checked = dict(old.get("checked") or {})
        kept = [i for i in old.get("items") or [] if isinstance(i, dict)
                and i.get("kind") in ("filing", "news") and str(i.get("date", "")) >= first]
        filings = [i for i in kept if i["kind"] == "filing"]
        news = [i for i in kept if i["kind"] == "news"]
        if company.cik and _hours_since(checked.get("filings"), now) >= REFRESH_AFTER_HOURS:
            got = fetch_filings(company, today, http=http)
            sleep(SEC_SPACING_S)
            if got is not None:
                filings, checked["filings"] = got, stamp
        since = _hours_since(checked.get("news"), now)
        if since >= REFRESH_AFTER_HOURS:
            days = KEEP_DAYS if since > KEEP_DAYS * 24 else int(since // 24) + 2
            got = wider.fetch(company, today, days)
            if got is not None:
                news, checked["news"] = got + news, stamp
        checked["nerra"] = stamp
        own = own_stories(company, stories)
        rank = {"nerra": 0, "filing": 1, "news": 2}
        items = sorted(own + filings + news, key=lambda i: rank[i["kind"]])
        items.sort(key=lambda i: i["date"], reverse=True)
        out[sym] = {"symbol": sym, "name": company.name, "known": True,
                    "files_with_sec": bool(company.cik),
                    "items": dedupe(items)[:KEEP_ITEMS], "checked": checked}
        _save(save, sym, out[sym])
    logger.info("stock news: %d of %d stock(s) known, %d with something new since yesterday, "
                "wider news %s", sum(r["known"] for r in out.values()), len(out),
                sum(1 for r in out.values() if in_window(r, today, 2)),
                "answered" if wider.open else "stopped answering")
    return out


def own_records(symbols: Sequence[str], root: Path, today: dt.date) -> Dict[str, dict]:
    """Records from the shows' own stories alone, with no request made."""
    stories = network_stories(root, today)
    out: Dict[str, dict] = {}
    for sym in symbols:
        company = company_for(sym)
        if company is not None:
            out[sym] = {"symbol": sym, "name": company.name, "known": True, "checked": {},
                        "items": dedupe(own_stories(company, stories))[:KEEP_ITEMS]}
    return out


def _save(save: Callable[[str, dict], None], sym: str, record: dict) -> None:
    try:
        save(store_key(sym), record)
    except Exception as exc:  # noqa: BLE001 — the page keeps yesterday's copy
        logger.warning("stock news for one company not stored: %s", exc)


def in_window(record: dict, today: dt.date, days: int) -> List[Item]:
    first = (today - dt.timedelta(days=days - 1)).isoformat()
    return [i for i in record.get("items") or [] if first <= i["date"] <= today.isoformat()]


def fully_checked(record: dict, today: dt.date) -> bool:
    """Every source that covers the company answered today or yesterday."""
    since = (today - dt.timedelta(days=1)).isoformat()
    checked = record.get("checked") or {}
    want = ["nerra", "news"] + (["filings"] if record.get("files_with_sec") else [])
    return all(str(checked.get(k) or "") >= since for k in want)


# ---------------------------------------------------------------------------
# When, and what Mira says
# ---------------------------------------------------------------------------

def clean_cadence(raw: object) -> str:
    return raw if raw in CADENCES else DEFAULT_CADENCE


def is_due(cadence: str, today: dt.date, last_heard: Optional[str]) -> bool:
    """Daily: every edition. Weekly: Monday's. Monthly: the 1st's. The first
    edition made after that day carries it when that day had none, and a
    member who has never heard one hears it in their next edition."""
    if cadence == "daily" or not last_heard:
        return True
    anchor = (today - dt.timedelta(days=today.weekday()) if cadence == "weekly"
              else today.replace(day=1))
    return str(last_heard) < anchor.isoformat()


def _stop(text: str) -> str:
    return text if text[-1:] in ".!?" else text + "."


def _spoken_item(item: Item, name: str, also: bool) -> str:
    """One full sentence: the first names the company, so it stands alone
    when Your morning leads with it (engine.personal_layout)."""
    if item["kind"] == "filing":
        when = dt.date.fromisoformat(item["date"])
        link = " with the SEC on" if " filed its " in item["title"] else ", in an SEC filing on"
        return f"{item['title']}{link} {when:%B} {when.day}."
    who = item.get("show") or item["source"]
    lead = f"Also from {who}" if also else f"On {name}, from {who}"
    return f"{lead}: {_stop(item['title'])}"


def pick_items(record: dict, cadence: str, today: dt.date,
               skip_shows: Iterable[str] = ()) -> List[Item]:
    """What is said about one stock. A story from a show in this edition is
    left for the show itself, which tells it in full."""
    skip = set(skip_shows)
    items = [i for i in in_window(record, today, WINDOW_DAYS[cadence])
             if not (i["kind"] == "nerra" and i.get("slug") in skip
                     and i["date"] == today.isoformat())]
    # Our own reporting and the company's own words before other headlines.
    rank = {"nerra": 0, "filing": 0, "news": 1}
    items.sort(key=lambda i: rank[i["kind"]])
    picked: List[Item] = []
    for it in items:                       # one per show or outlet first
        if len(picked) >= SPOKEN_PER_STOCK[cadence]:
            break
        if all((p.get("show") or p["source"]) != (it.get("show") or it["source"])
               for p in picked):
            picked.append(it)
    return picked


def _and(names: List[str]) -> str:
    return names[0] if len(names) == 1 else ", ".join(names[:-1]) + " and " + names[-1]


def spoken_segment(symbols: Sequence[str], records: Dict[str, dict], cadence: str,
                   today: dt.date, *, shows_today: Sequence[Tuple[str, str, str]] = ()
                   ) -> Tuple[str, List[Item]]:
    """(what Mira says, the items it quotes), or ("", []) when there is
    nothing to say. ``shows_today`` is (slug, name, text) for each episode in
    this edition. Deterministic, no model call."""
    slugs = [s for s, _n, _t in shows_today]
    lines: List[str] = []
    used: List[Item] = []
    quiet: List[str] = []
    for sym in symbols:
        rec = records.get(sym)
        company = company_for(sym)
        if not rec or not rec.get("known") or company is None:
            continue
        picked = [i for i in pick_items(rec, cadence, today, slugs)
                  if i["url"] not in {u["url"] for u in used} or i["kind"] == "nerra"]
        picked = picked[:max(0, SPOKEN_TOTAL[cadence] - len(used))]
        coming = [name for _s, name, text in shows_today if names_company(text, company)][:2]
        if picked:
            said = " ".join(_spoken_item(i, company.name, n > 0) for n, i in enumerate(picked))
            tail = f" There is more on it in today's {_and(coming)}." if coming else ""
            lines.append(said + tail)
            used += picked
        elif coming:
            lines.append(f"{company.name} comes up in today's {_and(coming)}.")
        elif fully_checked(rec, today) and not in_window(rec, today, WINDOW_DAYS[cadence]):
            quiet.append(company.name)
    if not lines and cadence == "daily":
        return "", []                      # a quiet day is not a segment
    if not lines and not quiet:
        return "", []
    if quiet:
        lines.append(f"Nothing new that we found on {_and(quiet)}"
                     + {"daily": " today.", "weekly": " this week.",
                        "monthly": " this month."}[cadence])
    return f"{SPOKEN_LABELS[cadence]} " + " ".join(lines), used


def notes_html(items: Sequence[Item], esc: Callable[[str], str]) -> str:
    """The links behind the segment, for the episode notes, with GDELT's
    citation when one of them came from there."""
    if not items:
        return ""
    rows = "".join(
        f'<li><a href="{esc(i["url"])}">{esc(i["title"])}</a> '
        f'({esc(i.get("show") or i["source"])}, {esc(i["date"])})</li>' for i in items)
    credit = (f'<p>{GDELT_CREDIT}: <a href="{GDELT_URL}">gdeltproject.org</a>.</p>'
              if any(i["kind"] == "news" for i in items) else "")
    return ("<p><strong>Your stocks: the stories</strong></p><ul>" + rows + "</ul>" + credit
            + "<p>News, not investment advice.</p>")
