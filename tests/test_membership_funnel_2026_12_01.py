"""Nerra Personal funnel, Dec 1 2026: from email reader to paying member.

* The welcome series (days 2, 4, 7, 12): Patrick's voice, every link
  measured with its own variant, a paying member never pitched, the trial
  only when it exists, the published price.
* The Nerra Daily email's Personal card names the price and the sample.
* Checkout attribution: both checkout pages load checkout-touch.js, and the
  join page attaches a reference for every visitor who is not a member.
* The pay stage: build_member_metrics keeps the Worker's acquisition counts
  (never an address), build_funnel credits memberships to shows and emails
  by parsing the campaign, null when unread.
* The join page answers "why pay when Nerra Daily is free" and tells an
  email subscriber to sign in before buying.
"""

from __future__ import annotations

import html
import re
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from engine import nerra_daily_email as nde  # noqa: E402
from engine import nerra_welcome_sequence as seq  # noqa: E402
from engine.funnel import parse_campaign_id  # noqa: E402

sys.path.insert(0, str(ROOT / "scripts"))
import build_funnel  # noqa: E402
import build_member_metrics  # noqa: E402

HREF = re.compile(r'href="([^"]+)"')


def _text(body: str) -> str:
    """The words a reader sees: tags stripped, entities decoded."""
    no_tags = re.sub(r"<[^>]+>", " ", re.sub(r"\{%.*?%\}", " ", body))
    return html.unescape(no_tags)


def _body_only(body: str) -> str:
    """The letter itself, between the greeting and the sign-off (the
    branding wrapper's footer is shared with every Nerra email)."""
    start = body.index("Hi There,")
    end = body.index("Patrick</p>", start)
    return body[start:end]


@pytest.fixture(scope="module")
def emails():
    return seq.compose_sequence(trial_days=7)


class TestWelcomeSeries:
    def test_four_emails_on_the_published_days(self, emails):
        assert [e.day for e in emails] == list(seq.SEQUENCE_DAYS) == [2, 4, 7, 12]
        assert len({e.subject for e in emails}) == 4
        for e in emails:
            assert e.subject and e.preheader and e.body

    def test_patricks_voice(self, emails):
        for e in emails:
            letter = _body_only(e.body)
            words = _text(letter)
            assert "Hi There," in e.body
            assert "Sincerely," in e.body and "Patrick</p>" in e.body
            assert "—" not in words, f"em dash in day {e.day}"
            assert "!" not in words, f"exclamation mark in day {e.day}"
            for banned in ("Best,", "Cheers", "Regards", "Hello "):
                assert banned not in words
            assert "—" not in e.subject + e.preheader

    def test_every_site_link_is_measured_with_its_days_variant(self, emails):
        for e in emails:
            assert e.links, f"day {e.day} has no links"
            for url in e.links:
                assert url.startswith("https://nerranetwork.com/")
                assert "utm_source=newsletter" in url and "utm_medium=email" in url
                camp = re.search(r"utm_campaign=([^&#]+)", url).group(1)
                parsed = parse_campaign_id(camp)
                assert parsed is not None, camp
                assert parsed.show == "nerra_daily" and parsed.variant == f"welcome_d{e.day}"
            # Every site link in the letter is one the module built.
            letter_links = {html.unescape(h) for h in HREF.findall(_body_only(e.body))}
            assert letter_links <= set(e.links)

    def test_a_paying_member_is_never_pitched(self, emails):
        for e in emails:
            member = nde.render_for(e.body, ["nerra-member", nde.PAID_TAG])
            assert "join.html" not in _body_only(member), f"day {e.day} pitches a member"
            assert "days are free" not in member
        archive = nde.render_for(emails[2].body, [], subscriber=False)
        assert "utm_content=cta#plans" in archive  # the archive reads as a reader's copy

    def test_the_offer_states_price_trial_and_cancelling(self, emails):
        day7 = _text(nde.render_for(emails[2].body, ["nerra-member"]))
        assert f"{nde.PERSONAL_PRICE} a month" in day7
        assert "first 7 days are free" in day7
        assert "cancel in one click" in day7
        assert "five-minute sample" in day7

    def test_no_trial_is_promised_when_there_is_none(self):
        for e in seq.compose_sequence(trial_days=0):
            assert "days are free" not in e.body
            assert "free for" not in _text(e.body).lower().replace("free for anyone", "")

    def test_the_starter_shows_are_real_pages(self):
        for slug, page, name, _color, _blurb in seq.STARTER_SHOWS:
            assert (ROOT / page).exists(), page
            assert name in (ROOT / page).read_text(encoding="utf-8")

    def test_the_cli_writes_one_file_per_email(self, tmp_path):
        assert seq.main([str(tmp_path), "--trial-days", "7"]) == 0
        assert sorted(p.name for p in tmp_path.iterdir()) == [
            "welcome_d12.html", "welcome_d2.html", "welcome_d4.html", "welcome_d7.html"]


class TestDailyEmailCard:
    def test_the_card_names_the_price_and_links_the_sample(self):
        block = nde.personal_block(edition_ep=80, trial_days=7)
        reader = nde.render_for(block, ["nerra-member"])
        assert "Try it free for 7 days, then $4.99 a month." in _text(reader)
        assert "variant" not in reader
        samples = [h for h in HREF.findall(reader) if "join.html" in h and "#sample" in h]
        assert samples and "personal_sample" in samples[0]

    def test_without_a_trial_it_says_from_the_price(self):
        reader = nde.render_for(nde.personal_block(edition_ep=80, trial_days=0), ["nerra-member"])
        assert "From $4.99 a month." in _text(reader)
        assert "free for" not in reader

    def test_the_price_matches_the_join_page(self):
        tpl = (ROOT / "templates" / "join_page.html.j2").read_text(encoding="utf-8")
        assert f'{nde.PERSONAL_PRICE}<small>/month</small>' in tpl


class TestCheckoutAttribution:
    @pytest.mark.parametrize("tpl", ["join_page.html.j2", "account_page.html.j2"])
    def test_both_checkout_pages_load_the_touch_script(self, tpl):
        src = (ROOT / "templates" / tpl).read_text(encoding="utf-8")
        assert 'assets/js/checkout-touch.js' in src
        assert "nnCheckoutRefs(" in src

    def test_the_join_page_attaches_a_ref_for_every_non_member(self):
        src = (ROOT / "templates" / "join_page.html.j2").read_text(encoding="utf-8")
        script = src.split("{% block scripts %}", 1)[1]
        # A visitor with no account, or a just-joined form session, is no
        # longer skipped (it used to return before asking for a ref).
        assert "if (!acct) { attach(false); return; }" in script
        assert "if (!m || acct.verify_required) { attach(true); return; }" in script

    def test_the_script_sends_no_identifier(self):
        js = (ROOT / "assets" / "js" / "checkout-touch.js").read_text(encoding="utf-8")
        assert "document.cookie" not in js
        assert "pv_first_touch" in js
        assert "client_reference_id" in js
        # Only the path of the page, never the full URL with its query.
        assert "location.href" not in js and "window.location.pathname" in js


class TestPayStage:
    WORKER_ANSWER = {
        "by_first_touch_source": {"youtube": 2, "(before capture)": 2, "me@example.com": 1},
        "by_first_touch_campaign": {"nn-spacex-en-long-ep158-email": 1,
                                    "nn-tesla-en-short-ep700": 1,
                                    "(before capture)": 2},
        "by_last_touch_campaign": {"nn-nerra_daily-en-email-ep000-welcome_d7": 1,
                                   "nn-nerra_daily-en-email-ep081-personal": 1,
                                   "(before capture)": 2},
        "by_checkout_page": {"/join.html": 2, "(before capture)": 2},
    }

    def test_member_metrics_keeps_counts_and_drops_anything_like_an_address(self):
        clean = build_member_metrics._clean_acquisition(self.WORKER_ANSWER)
        assert clean["by_first_touch_source"] == {"(before capture)": 2, "youtube": 2}
        assert build_member_metrics._clean_acquisition(None) is None
        assert build_member_metrics._clean_acquisition({"by_first_touch_source": {}}) is None

    def test_the_funnel_credits_shows_and_emails(self):
        members = {"configured": True, "paid_active_total": 4, "mrr_usd": 27.96,
                   "trialing": 1,
                   "acquisition": build_member_metrics._clean_acquisition(self.WORKER_ANSWER)}
        pay = build_funnel._pay(members, None)
        assert pay["configured"] and pay["paid_active_total"] == 4
        assert pay["by_first_touch_show"] == {"(before capture)": 2, "spacex": 1, "tesla": 1}
        assert pay["by_last_touch_variant"] == {"(before capture)": 2, "personal": 1,
                                                "welcome_d7": 1}
        assert pay["checkout_starts"] is None  # GA4 unread: null, never 0

    def test_unread_is_null_never_zero(self):
        pay = build_funnel._pay(None, None)
        assert pay["configured"] is False and pay["paid_active_total"] is None
        older = build_funnel._pay({"configured": True, "paid_active_total": 2}, None)
        assert older["configured"] and older["acquisition_configured"] is False
        assert older["by_first_touch_show"] is None


class TestJoinPageOffer:
    @pytest.fixture
    def tpl(self):
        return (ROOT / "templates" / "join_page.html.j2").read_text(encoding="utf-8")

    def test_it_answers_why_pay_when_nerra_daily_is_free(self, tpl):
        assert "How is Personal different from the free Nerra Daily?" in tpl
        assert "Nerra Daily stays free" in tpl

    def test_the_two_nerra_daily_products_are_told_apart(self, tpl):
        assert "Nerra Daily podcast</h3>" in tpl and "Nerra Daily email</h3>" in tpl

    def test_an_email_subscriber_is_told_to_sign_in_first(self, tpl):
        assert "data-jn-signin-note" in tpl
        assert "account.html#nn-membership" in tpl

    def test_the_committed_page_is_rendered_from_the_template(self):
        page = (ROOT / "join.html").read_text(encoding="utf-8")
        assert "How is Personal different from the free Nerra Daily?" in page
        assert "assets/js/checkout-touch.js" in page
