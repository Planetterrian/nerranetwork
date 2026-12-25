"""
Shared pytest fixtures for Tesla Shorts Time test suite.

These fixtures provide sample data for testing the pure functions
that exist across the podcast generation scripts.
"""

import os
import sys
import textwrap
from pathlib import Path

import pytest

# ---------------------------------------------------------------------------
# Path helpers
# ---------------------------------------------------------------------------

PROJECT_ROOT = Path(__file__).resolve().parent.parent
DIGESTS_DIR = PROJECT_ROOT / "digests"

# Ensure the digests package is importable (scripts live there today).
sys.path.insert(0, str(DIGESTS_DIR))


# ---------------------------------------------------------------------------
# Tests never send real mail (Oct 22 2026)
# ---------------------------------------------------------------------------
# On Oct 19 a local test run with the real keys in the shell emailed Patrick
# "Sheldon Poon wrote to me: needs you" with a link to thread "t6": both are
# fixtures from test_the_first_reply_does_the_work.py, whose hold note was
# not mocked. Every test starts with the providers' keys removed; a test that
# needs one sets a fake value itself (and mocks the request).
_REAL_SENDERS = ("RESEND_API_KEY", "POSTMARK_TOKEN", "SLACK_WEBHOOK",
                 "NOTIFICATION_WEBHOOK_URL", "TWILIO_AUTH_TOKEN", "TELNYX_API_KEY")


@pytest.fixture(autouse=True)
def _no_real_mail(monkeypatch):
    for key in _REAL_SENDERS:
        monkeypatch.delenv(key, raising=False)


@pytest.fixture(autouse=True)
def _fresh_host_breaker():
    """The fetcher's paced-host circuit breaker is process state (Dec 1 2026):
    one test's refused Reddit feeds must never skip another test's request."""
    import sys
    fetcher = sys.modules.get("engine.fetcher")
    if fetcher is not None and hasattr(fetcher, "_host_refusals"):
        fetcher._host_refusals.clear()
    yield


@pytest.fixture
def prices_licensed(monkeypatch):
    """Share prices on, for a test of how a quote is drawn (Dec 25 2026: the
    site ships with ``engine.share_prices.PRICES_LICENSED`` off)."""
    from engine import share_prices
    monkeypatch.setattr(share_prices, "PRICES_LICENSED", True)


# ---------------------------------------------------------------------------
# Sample digest / transcript text
# ---------------------------------------------------------------------------

@pytest.fixture
def sample_tesla_text():
    """A representative snippet of Tesla digest text with acronyms, numbers,
    currencies, dates, times, and percentages."""
    return textwrap.dedent("""\
        Tesla's TSLA stock surged +3.59% to $430.17 on November 19, 2025,
        as FSD v13.2 rolled out via OTA update. The new AI-powered system
        handles 4680 battery EVs and ICE vehicle detection with improved
        HW4 sensors.  SpaceX launched its Starship at 02:30 PM PST.
        NASA confirmed the EPA rating of 350 MPGe for the refreshed
        Model 3 LFP variant.  Robotaxis are expected to begin V2G
        integration by Q2 2026, with DC fast-charging at 250 kW.
        The $3 Trillion milestone is within reach.
    """)


@pytest.fixture
def sample_omni_text():
    """Text typical of the Omni View show — multi-topic with currencies,
    percentages, dates, and ordinals."""
    return textwrap.dedent("""\
        The Federal Reserve held rates steady at 5.25% on February 10th,
        while the EU proposed a €500 billion infrastructure plan.
        Meanwhile, UK inflation fell to 3.2%, bringing the £1.27 exchange
        rate into focus.  Markets reacted: $AAPL rose $12.50 and the
        S&P 500 gained 1.4%.  The 3rd quarter GDP revision is due at
        10:30 AM EST on March 1, 2026.
    """)


@pytest.fixture
def sample_rss_xml():
    """Minimal but structurally complete podcast RSS feed for testing
    the RSS parser without touching real files."""
    return textwrap.dedent("""\
        <?xml version='1.0' encoding='UTF-8'?>
        <rss xmlns:itunes="http://www.itunes.com/dtds/podcast-1.0.dtd"
             xmlns:atom="http://www.w3.org/2005/Atom"
             version="2.0">
          <channel>
            <title>Test Podcast</title>
            <link>https://example.com</link>
            <description>A test podcast feed.</description>
            <language>en-us</language>
            <copyright>Copyright 2025</copyright>
            <generator>python-feedgen</generator>
            <lastBuildDate>Sun, 15 Feb 2026 11:15:50 +0000</lastBuildDate>
            <itunes:author>Tester</itunes:author>
            <itunes:category text="Technology"/>
            <itunes:image href="https://example.com/image.jpg"/>
            <itunes:explicit>no</itunes:explicit>
            <itunes:owner>
              <itunes:name>Tester</itunes:name>
              <itunes:email>test@example.com</itunes:email>
            </itunes:owner>
            <itunes:summary>A test summary.</itunes:summary>
            <item>
              <title>Episode 1</title>
              <description>First episode.</description>
              <guid isPermaLink="false">test-ep001</guid>
              <enclosure url="https://example.com/ep001.mp3"
                         length="1234567" type="audio/mpeg"/>
              <pubDate>Mon, 01 Jan 2026 08:00:00 +0000</pubDate>
              <itunes:duration>05:00</itunes:duration>
              <itunes:episode>1</itunes:episode>
              <itunes:season>1</itunes:season>
              <itunes:episodeType>full</itunes:episodeType>
              <itunes:explicit>no</itunes:explicit>
            </item>
            <item>
              <title>Episode 2</title>
              <description>Second episode.</description>
              <guid isPermaLink="false">test-ep002</guid>
              <enclosure url="https://example.com/ep002.mp3"
                         length="2345678" type="audio/mpeg"/>
              <pubDate>Tue, 02 Jan 2026 08:00:00 +0000</pubDate>
              <itunes:duration>07:30</itunes:duration>
              <itunes:episode>2</itunes:episode>
              <itunes:season>1</itunes:season>
              <itunes:episodeType>full</itunes:episodeType>
              <itunes:explicit>no</itunes:explicit>
            </item>
          </channel>
        </rss>
    """)


# ---------------------------------------------------------------------------
# RSS feed file paths (real files in the repo)
# ---------------------------------------------------------------------------

RSS_FEEDS = {
    "tesla": PROJECT_ROOT / "podcast.rss",
    "omni": PROJECT_ROOT / "omni_view_podcast.rss",
    "planetterrian": PROJECT_ROOT / "planetterrian_podcast.rss",
    "frontiers": PROJECT_ROOT / "fascinating_frontiers_podcast.rss",
    "env_intel": PROJECT_ROOT / "env_intel_podcast.rss",
    "models_agents": PROJECT_ROOT / "models_agents_podcast.rss",
}

# Minimum episode counts — tests use >= to avoid breaking when new episodes
# are published.  Update these only when episodes are removed.
EXPECTED_EPISODE_COUNTS = {
    "tesla": 49,
    "omni": 4,
    "frontiers": 22,
    "planetterrian": 13,
    "env_intel": 2,
    "models_agents": 2,
}


@pytest.fixture(params=list(RSS_FEEDS.keys()))
def rss_feed_info(request):
    """Parametrized fixture that yields (show_name, rss_path, expected_count)
    for each of the four podcast RSS feeds."""
    name = request.param
    return name, RSS_FEEDS[name], EXPECTED_EPISODE_COUNTS[name]


# ---------------------------------------------------------------------------
# Mock API responses (for future integration tests)
# ---------------------------------------------------------------------------

@pytest.fixture
def mock_openai_digest_response():
    """Shape of a typical OpenAI/xAI digest generation response."""
    return {
        "id": "chatcmpl-test123",
        "object": "chat.completion",
        "choices": [
            {
                "index": 0,
                "message": {
                    "role": "assistant",
                    "content": "Here is today's Tesla news digest...",
                },
                "finish_reason": "stop",
            }
        ],
        "usage": {
            "prompt_tokens": 5000,
            "completion_tokens": 2000,
            "total_tokens": 7000,
        },
    }


@pytest.fixture
def mock_yfinance_data():
    """Shape of typical yfinance stock data."""
    return {
        "symbol": "TSLA",
        "regularMarketPrice": 430.17,
        "regularMarketChange": 14.92,
        "regularMarketChangePercent": 3.59,
        "regularMarketVolume": 125_000_000,
        "regularMarketOpen": 416.50,
        "regularMarketDayHigh": 432.00,
        "regularMarketDayLow": 415.10,
        "regularMarketPreviousClose": 415.25,
    }


# ---------------------------------------------------------------------------
# A registered show that has published nothing
# ---------------------------------------------------------------------------

#: The show the "nothing published yet" guards render. Until 2026-10-08 these
#: guards used Nerra Voices itself, which had no feed; its first episode went
#: out that day and ten guards about the PRE-launch page failed at once on
#: main. The behaviour they protect is for the next show that launches, so
#: they now render a registered show with its feed and summaries pointed at
#: files that do not exist — the exact state a scaffolded show is in.
UNPUBLISHED_SLUG = "nerra_voices"


@pytest.fixture
def unpublished_show(monkeypatch):
    """Make ``UNPUBLISHED_SLUG`` look like a show with no episodes.

    Returns the slug. Everything that derives "has a feed" or "has episodes"
    reads the registry entry at call time, so patching the entry is enough.
    """
    import generate_html as G

    cfg = dict(G.NETWORK_SHOWS[UNPUBLISHED_SLUG])
    cfg["rss_file"] = "unpublished_show_podcast.rss"
    cfg["json_path"] = "digests/_unpublished_show/summaries_unpublished.json"
    assert not (PROJECT_ROOT / cfg["rss_file"]).exists()
    assert not (PROJECT_ROOT / cfg["json_path"]).exists()
    monkeypatch.setitem(G.NETWORK_SHOWS, UNPUBLISHED_SLUG, cfg)
    return UNPUBLISHED_SLUG


# ---------------------------------------------------------------------------
# Tests that read the network's live output (Nov 30 2026)
# ---------------------------------------------------------------------------
# A test listed in tests/live_data_tests.txt asserts something about what the
# pipeline committed (today's digests, dubs, chapters, analytics snapshots).
# It carries the ``live_data`` marker: Run Tests (the merge gate) deselects it
# with ``-m "not live_data"`` and the Data checks workflow runs it nightly and
# after every episode, without blocking a merge. A data test goes red on a new
# episode, never on the pull request that merges next. The list is kept true
# by tests/_live_data_probe.py + scripts/live_data_tests.py --check.
LIVE_DATA_LIST = Path(__file__).resolve().parent / "live_data_tests.txt"


def _live_data_entries() -> tuple[str, ...]:
    try:
        lines = LIVE_DATA_LIST.read_text(encoding="utf-8").splitlines()
    except FileNotFoundError:
        return ()
    return tuple(line.strip() for line in lines
                 if line.strip() and not line.lstrip().startswith("#"))


def pytest_configure(config):
    config.addinivalue_line(
        "markers",
        "live_data: reads pipeline output that changes daily; runs in Data checks, not the merge gate",
    )


def pytest_collection_modifyitems(config, items):
    entries = _live_data_entries()
    if not entries:
        return
    exact = set(entries)
    for item in items:
        base = item.nodeid.split("[", 1)[0]
        if item.nodeid in exact or base in exact or any(
                base.startswith(e + "::") for e in exact):
            item.add_marker(pytest.mark.live_data)


# Nov 30 2026: Run Tests runs in shards (``NERRA_TEST_SHARD=i/n``, 1-based).
# Whole FILES go to a shard, so module fixtures stay together, balanced by
# how many selected tests each file holds (largest first, to the lightest
# shard). Every shard collects the same tests, so they agree without talking.
# trylast: runs after ``-m``/``--deselect`` have removed what is not run.
@pytest.hookimpl(trylast=True, specname="pytest_collection_modifyitems")
def pytest_collection_modifyitems_shard(config, items):
    spec = os.environ.get("NERRA_TEST_SHARD", "").strip()
    if not spec:
        return
    index, total = (int(x) for x in spec.split("/", 1))
    if not 1 <= index <= total:
        raise pytest.UsageError(f"NERRA_TEST_SHARD={spec!r}: index out of range")
    by_file: dict[str, int] = {}
    for item in items:
        path = item.nodeid.split("::", 1)[0]
        by_file[path] = by_file.get(path, 0) + 1
    loads = [0] * total
    owner: dict[str, int] = {}
    for path, count in sorted(by_file.items(), key=lambda kv: (-kv[1], kv[0])):
        shard = loads.index(min(loads))
        owner[path] = shard
        loads[shard] += count
    keep, drop = [], []
    for item in items:
        (keep if owner[item.nodeid.split("::", 1)[0]] == index - 1 else drop).append(item)
    if drop:
        config.hook.pytest_deselected(items=drop)
        items[:] = keep


# ---------------------------------------------------------------------------
# The suite never writes the repository (Dec 8 2026)
# ---------------------------------------------------------------------------
# The Nov 30 review found a test rewriting the root login.html on every run
# (``TestClaimsPageWiring``'s ``--network`` dispatch stubbed a hand-kept list
# of page writers and missed eight). A test that writes a tracked page also
# races every xdist worker reading it. The controller snapshots
# ``git status`` before and after the session; anything the suite changed or
# created fails the run in CI (``CI`` set) and is printed everywhere.
def _tree_state(root: Path) -> set[str]:
    import subprocess
    try:
        out = subprocess.run(
            ["git", "status", "--porcelain", "--untracked-files=all"],
            cwd=root, capture_output=True, text=True, timeout=60, check=True,
        ).stdout
    except Exception:  # noqa: BLE001 - not a git checkout: nothing to guard
        return set()
    return {line for line in out.splitlines() if line.strip()}


def pytest_sessionstart(session):
    if hasattr(session.config, "workerinput"):
        return
    session.config._nn_tree_before = _tree_state(PROJECT_ROOT)


def pytest_sessionfinish(session, exitstatus):
    before = getattr(session.config, "_nn_tree_before", None)
    if before is None:
        return
    changed = sorted(_tree_state(PROJECT_ROOT) - before)
    if not changed:
        return
    msg = ("The test suite changed the repository (a test must write under "
           "tmp_path, never the checkout):\n  " + "\n  ".join(changed[:40]))
    reporter = session.config.pluginmanager.get_plugin("terminalreporter")
    if reporter is not None:
        reporter.write_sep("=", "repository written by tests", red=True)
        reporter.write_line(msg)
    else:
        print(msg)
    if os.environ.get("CI") and session.exitstatus == 0:
        session.exitstatus = 1
