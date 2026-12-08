"""An outlet is spoken by its name, never its web address (Dec 8 2026).

The Russian shows attribute a story to its outlet ("Согласно ...",
"По данным ...") and the model writes the outlet as the bare domain from
the digest's Source link. The Olya voice reads a domain as a garble: Finansy
Prosto Ep095 aired "Согласно колкаин.c" (kalkine.ca), Ep093 "По данным
MoneySense.C" and "БНН-Блюмберг.чтсей", and "theglobeandmail dot com" came
out as "заглобан Mail". The Dec 7 review counted the class in seven of the
last ten episodes; the English shows do not write bare domains (0 in the
Dec 1-7 scripts outside the nerranetwork.com ask).

:func:`speak_outlet_names` rewrites a bare outlet domain (``kalkine.ca``,
``theglobeandmail dot com``) as the outlet's name: a known publisher by
the name it publishes under, any other by the domain's own first label
(``kalkine``) so the TLD is never read. Nothing else changes: a word is
never added or dropped beyond the TLD, a URL with a path or an ``@`` handle
is left to the existing URL scrub, and the network's own address
(nerranetwork.com, the listener ask) is never touched. Deterministic; no
model call. Applied on Russian-language scripts only (``applies_to``).
"""

from __future__ import annotations

import re
from typing import Tuple

#: Publisher names by registered domain. Names stay in the outlet's own
#: spelling (Latin), as the scripts already write "The Globe and Mail".
OUTLET_NAMES = {
    "theglobeandmail.com": "The Globe and Mail",
    "bnnbloomberg.ca": "BNN Bloomberg",
    "moneysense.ca": "MoneySense",
    "financialpost.com": "Financial Post",
    "kalkine.ca": "Kalkine",
    "kalkinemedia.com": "Kalkine",
    "fool.ca": "Motley Fool",
    "fool.com": "Motley Fool",
    "cbc.ca": "CBC",
    "ctvnews.ca": "CTV News",
    "globalnews.ca": "Global News",
    "biv.com": "BIV",
    "vancouversun.com": "Vancouver Sun",
    "theprovince.com": "The Province",
    "milliondollarjourney.com": "Million Dollar Journey",
    "cicnews.com": "CIC News",
    "canadianmortgagetrends.com": "Canadian Mortgage Trends",
    "wealthsimple.com": "Wealthsimple",
    "youngandthrifty.ca": "Young and Thrifty",
    "bankofcanada.ca": "Bank of Canada",
    "canada.ca": "Canada.ca",
    "reddit.com": "Reddit",
    "reuters.com": "Reuters",
    "bloomberg.com": "Bloomberg",
    "cnbc.com": "CNBC",
    "investopedia.com": "Investopedia",
    "morningstar.ca": "Morningstar",
    "morningstar.com": "Morningstar",
    "yahoo.com": "Yahoo Finance",
}

#: Never rewritten: the network's own address is the listener ask.
KEEP = ("nerranetwork",)

_TLDS = r"(?:com|ca|org|net|co|io|ai|gov|edu|ru|news)"
# A bare domain token: not glued to a path, an @handle, a scheme or a
# longer word; "www." optional. Written form ("kalkine.ca") or the spoken
# form the model also writes ("theglobeandmail dot com").
_DOMAIN_RE = re.compile(
    r"(?<![\w/@.:-])(?:www\.)?"
    r"(?P<name>[A-Za-z0-9][A-Za-z0-9-]*(?:\.[A-Za-z0-9-]+)*?)"
    r"(?:\.|\s+dot\s+)(?P<tld>" + _TLDS + r")\b(?![/\w@-]|\.[A-Za-z])",
    re.IGNORECASE,
)


def applies_to(language_code: str) -> bool:
    return str(language_code or "").lower().startswith("ru")


def _spoken(name: str, tld: str) -> str:
    domain = f"{name}.{tld}".lower()
    if domain.startswith("www."):
        domain = domain[4:]
    if domain in OUTLET_NAMES:
        return OUTLET_NAMES[domain]
    # A subdomain of a known outlet (finance.yahoo.com).
    for known, spoken in OUTLET_NAMES.items():
        if domain.endswith("." + known):
            return spoken
    # Unknown: the domain's own first label, so the TLD is never read.
    return name.split(".")[-1] if "." in name else name


def speak_outlet_names(text: str) -> Tuple[str, int]:
    """``(text, n)``: every bare outlet domain spoken as its name."""
    if not text:
        return text, 0
    count = 0

    def sub(m: "re.Match[str]") -> str:
        nonlocal count
        name = m.group("name")
        if any(k in name.lower() for k in KEEP):
            return m.group(0)
        count += 1
        return _spoken(name, m.group("tld"))

    out = _DOMAIN_RE.sub(sub, text)
    return out, count
