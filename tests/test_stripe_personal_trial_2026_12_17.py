"""Guards for scripts/stripe_personal_trial.py (Dec 17 2026)."""
from __future__ import annotations

import importlib.util
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location(
    "stripe_personal_trial", ROOT / "scripts" / "stripe_personal_trial.py")
mod = importlib.util.module_from_spec(spec)
spec.loader.exec_module(mod)

END = "subscription_data[trial_settings][end_behavior][missing_payment_method]"


def test_a_trial_without_a_card_cancels_never_pauses():
    # The Worker stops serving on `canceled`; `paused` and `past_due` are
    # not in its DEAD_STATUSES, so either would keep an unpaid feed live.
    assert mod.WANTED[END] == "cancel"
    worker = (ROOT / "workers/gallery/src/personal.ts").read_text()
    assert '"canceled"' in worker.split("DEAD_STATUSES")[1].split(")")[0]


def test_only_changed_parameters_are_sent():
    link = {"payment_method_collection": "always",
            "subscription_data": {"trial_settings": {
                "end_behavior": {"missing_payment_method": "cancel"}}}}
    assert mod.changes_for(link) == {"payment_method_collection": "if_required"}
    done = {"payment_method_collection": "if_required",
            "subscription_data": {"trial_settings": {
                "end_behavior": {"missing_payment_method": "cancel"}}}}
    assert mod.changes_for(done) == {}


def test_the_links_are_the_ones_the_site_sells():
    join = (ROOT / "join.html").read_text(errors="ignore")
    for url in mod.PERSONAL_LINK_URLS:
        assert url in join, url
