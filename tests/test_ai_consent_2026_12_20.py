"""Dec 20 2026: a member who declined AI use of their details in the app
(App Store guideline 5.1.2(i)) gets a spec with nothing personal in it.

The Worker marks the spec ``ai_personal: false``
(workers/gallery/test/ai_consent_push_2026_12_20.test.ts); here the
builder's trust boundary drops every field a prompt would read.
"""

from engine.personal_edition import validate_spec

FULL = {
    "token": "a" * 32,
    "shows": ["spacex", "tesla"],
    "tier": "personal_local",
    "first_name": "Dana",
    "cities": ["Halifax"],
    "topics": ["fusion"],
    "profile": "I fly drones on weekends",
    "tickers": ["TSLA"],
    "routes": [{"from": "Home", "to": "Work", "days": ["mon"], "leave": "08:00"}],
    "trips": [{"place": "Lisbon", "start": "2099-01-02", "end": "2099-01-09"}],
    "story_votes": [{"t": "Starship flies", "v": 1}],
    "sports": ["Toronto Maple Leafs"],
}


def test_declined_spec_carries_nothing_personal():
    spec = validate_spec({**FULL, "ai_personal": False})
    assert spec is not None
    assert spec.shows == ["spacex", "tesla"]
    assert spec.first_name == "" and spec.city == "" and spec.cities == []
    assert spec.topics == [] and spec.profile == ""
    assert spec.tickers is None and spec.routes == [] and spec.trips == []
    assert spec.story_votes == []


def test_granted_or_never_asked_keeps_everything():
    for extra in ({}, {"ai_personal": True}):
        spec = validate_spec({**FULL, **extra})
        assert spec.first_name == "Dana"
        assert spec.cities == ["Halifax"]
        assert spec.profile
        assert spec.tickers == ["TSLA"]
        assert spec.story_votes


def test_consent_lists_what_the_privacy_policy_lists():
    """The app's permission screen and the privacy policy name the same
    details, so neither promises less than the edition sends."""
    from pathlib import Path

    from engine import brand

    policy = Path("templates/privacy_policy.html.j2").read_text()
    consent = " ".join(brand.AI_DATA_CONSENT_LINES)
    for detail in ("first name", "cities", "subjects", "stocks you follow",
                   "routes and trips", "stories you rate", "note to Mira"):
        assert detail in consent, detail
        assert detail in policy, detail
    assert "never receives your email address" in policy
    assert "never receives your email address" in consent
    assert brand.AI_DATA_CONSENT_VERSION == "2026-12-20"
