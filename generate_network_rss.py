#!/usr/bin/env python3
"""Generate a combined Nerra Network RSS feed from all show feeds."""

import xml.etree.ElementTree as ET
from email.utils import parsedate_to_datetime, format_datetime
from datetime import datetime, timezone
from pathlib import Path

FEEDS = [
    "podcast.rss",
    "omni_view_podcast.rss",
    "fascinating_frontiers_podcast.rss",
    "planetterrian_podcast.rss",
    "env_intel_podcast.rss",
    "models_agents_podcast.rss",
    "models_agents_beginners_podcast.rss",
    "finansy_prosto_podcast.rss",
    "privet_russian_podcast.rss",
    "modern_investing_podcast.rss",
    "unintended_consequences_podcast.rss",
    "dp_pod_podcast.rss",
    "offshore_north_podcast.rss",
    # Dec 8 2026: the feed stopped at the thirteen shows of July. Every
    # public show since is listed here; tests/test_site_audit_2026_12_08.py
    # fails when a public show's feed is missing. Left out on purpose:
    # nerra_daily (it splices the episodes already here) and the five
    # members-only Omni View desks.
    "first_principles_podcast.rss",
    "spacex_podcast.rss",
    "ai_chips_podcast.rss",
    "mag7_podcast.rss",
    "peptides_podcast.rss",
    "longevity_podcast.rss",
    "vancouver_podcast.rss",
    "collingwood_podcast.rss",
    "prediction_markets_podcast.rss",
    "omni_view_world_podcast.rss",
    "age_of_ai_podcast.rss",
    "nerra_voices_podcast.rss",
]

# Deliberately not in FEEDS (see above).
EXCLUDED_FEEDS = frozenset({
    "nerra_daily_podcast.rss",
    "tesla_podcast.rss",  # byte alias of podcast.rss
})

MAX_EPISODES = 50
OUTPUT = "network.rss"

NETWORK_TITLE = "Nerra Network"
NETWORK_DESCRIPTION = (
    "Daily podcasts keeping you informed about exciting changes in the world. "
    "Unbiased, multi-perspective coverage of Tesla, world news, space, science, AI, "
    "the environment, modern investing, financial literacy, Russian language learning, "
    "and the unintended consequences of well-meant ideas."
)
NETWORK_LINK = "https://nerranetwork.com/"
# Dec 8 2026: was the 1200x400 SVG wordmark. Apple and most podcast apps
# accept only a square JPEG/PNG of 1400-3000 px, so the feed showed no art.
NETWORK_IMAGE = "https://nerranetwork.com/assets/covers/nerra-network.jpg"
NETWORK_FEED_URL = "https://nerranetwork.com/network.rss"
ITUNES = "{http://www.itunes.com/dtds/podcast-1.0.dtd}"
ATOM = "{http://www.w3.org/2005/Atom}"


def parse_pub_date(text: str) -> datetime:
    """Parse an RFC-2822 pubDate string to a timezone-aware datetime."""
    try:
        return parsedate_to_datetime(text)
    except Exception:
        return datetime.min.replace(tzinfo=timezone.utc)


def main() -> None:
    # Register namespaces BEFORE parsing so they serialize with proper prefixes
    ET.register_namespace("itunes", "http://www.itunes.com/dtds/podcast-1.0.dtd")
    ET.register_namespace("podcast", "https://podcastindex.org/namespace/1.0")
    ET.register_namespace("atom", "http://www.w3.org/2005/Atom")

    project_root = Path(__file__).resolve().parent
    episodes = []

    for feed_file in FEEDS:
        feed_path = project_root / feed_file
        if not feed_path.exists():
            print(f"SKIP: {feed_file} not found")
            continue

        try:
            tree = ET.parse(feed_path)
            root = tree.getroot()
            for item in root.findall(".//item"):
                # Store the raw XML element and its parsed date for sorting
                pub_el = item.find("pubDate")
                pub_date = parse_pub_date(pub_el.text if pub_el is not None else "")
                episodes.append((pub_date, item))
        except Exception as e:
            print(f"ERROR parsing {feed_file}: {e}")
            continue

    # Sort newest first and limit
    episodes.sort(key=lambda x: x[0], reverse=True)
    episodes = episodes[:MAX_EPISODES]

    print(f"Merged {len(episodes)} episodes from {len(FEEDS)} feeds")

    # Build the combined RSS — namespace declarations are handled by
    # ET.register_namespace above; no need for manual xmlns:* attributes.
    rss = ET.Element("rss", version="2.0")

    channel = ET.SubElement(rss, "channel")
    self_link = ET.SubElement(channel, ATOM + "link")
    self_link.set("href", NETWORK_FEED_URL)
    self_link.set("rel", "self")
    self_link.set("type", "application/rss+xml")
    ET.SubElement(channel, "title").text = NETWORK_TITLE
    ET.SubElement(channel, "description").text = NETWORK_DESCRIPTION
    ET.SubElement(channel, "link").text = NETWORK_LINK
    ET.SubElement(channel, "language").text = "en"
    ET.SubElement(channel, "lastBuildDate").text = format_datetime(
        datetime.now(timezone.utc)
    )

    image = ET.SubElement(channel, "image")
    ET.SubElement(image, "url").text = NETWORK_IMAGE
    ET.SubElement(image, "title").text = NETWORK_TITLE
    ET.SubElement(image, "link").text = NETWORK_LINK

    itunes_image = ET.SubElement(channel, "{http://www.itunes.com/dtds/podcast-1.0.dtd}image")
    itunes_image.set("href", NETWORK_IMAGE)
    ET.SubElement(channel, ITUNES + "author").text = NETWORK_TITLE
    owner = ET.SubElement(channel, ITUNES + "owner")
    ET.SubElement(owner, ITUNES + "name").text = NETWORK_TITLE
    ET.SubElement(channel, ITUNES + "explicit").text = "false"
    ET.SubElement(channel, ITUNES + "type").text = "episodic"
    category = ET.SubElement(channel, ITUNES + "category")
    category.set("text", "News")

    for _, item in episodes:
        # Each show numbers its own episodes, so a merged feed carried
        # "episode 70" seven times; apps that sort by number scrambled it.
        # The title is left as the show wrote it (engine/titles.py owns
        # the 100-character budget, and a show-name prefix would break it).
        for tag in ("episode", "season", "episodeType"):
            for el in item.findall(ITUNES + tag):
                item.remove(el)
        channel.append(item)

    tree = ET.ElementTree(rss)
    ET.indent(tree, space="  ")
    tree.write(
        project_root / OUTPUT,
        xml_declaration=True,
        encoding="unicode",
        method="xml",
    )
    print(f"Wrote {OUTPUT}")


if __name__ == "__main__":
    main()
