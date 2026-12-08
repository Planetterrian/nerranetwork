"""Landing counts (Dec 8 2026; Planetterrian attribution convention v1 §4).

A tagged link landing on nerranetwork.com adds one to nerra-voices
private.landing_daily, so the weekly campaign review can score Super Pools'
and Lil Words' house ads into Nerra without GA4. Guards: the browser sends
only the four utm_* values and the path, never a cookie or the referrer,
only for a tagged visit, once per campaign per tab; the table is closed to
the public key and its writer is the one RPC.
"""
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
JS = (ROOT / "assets/js/tracking.js").read_text()
SQL = (ROOT / "supabase/migrations/20261208_landing_daily.sql").read_text()


def _block() -> str:
    return JS.split("function countLanding()", 1)[1].split("// ----- Outbound", 1)[0]


class TestTheBrowserSide:
    def test_it_runs_on_every_page_that_loads_tracking(self):
        assert "countLanding();" in JS.split("function init()", 1)[1]

    def test_only_a_tagged_visit_is_sent_once_per_tab(self):
        b = _block()
        assert "if (!campaign) return;" in b
        assert "'pv_landed_' + campaign" in b and "sessionStorage" in b

    def test_it_sends_the_tags_and_the_path_and_nothing_else(self):
        b = _block()
        for field in ("p_source", "p_medium", "p_campaign", "p_content", "p_page"):
            assert field in b
        for never in ("document.referrer", "document.cookie", "location.href", "localStorage"):
            assert never not in b

    def test_it_posts_to_the_nerra_voices_rpc_with_the_publishable_key(self):
        assert "mosbymmshvagdgcajkwr.supabase.co/rest/v1/rpc/landing_hit" in JS
        assert "sb_publishable_" in JS and "service_role" not in JS


class TestTheDatabaseSide:
    def test_the_table_is_closed_to_the_public_key(self):
        assert "revoke all on private.landing_daily from public, anon, authenticated" in SQL

    def test_the_one_writer_is_callable_by_anyone(self):
        assert "security definer" in SQL
        assert "grant execute on function public.landing_hit(text, text, text, text, text) to anon" in SQL

    def test_an_untagged_or_misshapen_campaign_is_dropped(self):
        assert "if c !~ '^[a-z0-9][a-z0-9_.-]{0,63}$' then return; end if;" in SQL

    def test_a_day_cannot_grow_without_limit(self):
        assert ">= 2000" in SQL
