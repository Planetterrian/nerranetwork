"""The deploy gives the account Worker the keys it lacks (Dec 28 2026).

"Manage plan & billing" had never worked on My Nerra: the live Worker had no
STRIPE_SECRET_KEY, while the operator list said it was set (this repository
had it). ``scripts/ensure_account_worker.py`` closes that at every deploy.
The fake below answers for Cloudflare, Stripe and the live Worker.
"""
from __future__ import annotations

import importlib.util
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[1]
_spec = importlib.util.spec_from_file_location(
    "ensure_account_worker", ROOT / "scripts" / "ensure_account_worker.py")
mod = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(mod)

ENV = {"CLOUDFLARE_API_TOKEN": "cf-value", "CLOUDFLARE_ACCOUNT_ID": "acct",
       "STRIPE_SECRET_KEY": "stripe-value", "PERSONAL_BATCH_DISPATCH_TOKEN": "gh-value",
       "PERSONAL_DEMAND_TOKEN": "counts-value"}


class World:
    """What the three services hold, and every write made to them."""

    def __init__(self):
        self.settings: dict[str, str] = {"JWT_SECRET": "x"}
        self.pages: list[dict] = []
        self.refuses: dict[str, int] = {}     # part of "METHOD url" -> status
        self.writes: list[tuple[str, str]] = []

    def call(self, method, url, token, *, form=None, body=None, basic=False):
        for fragment, status in self.refuses.items():
            if fragment in f"{method} {url}" and not (method == "GET" and "configurations" in url):
                return status, {}
        path = url.split(".com", 1)[1]
        if "/workers/scripts/" in url:
            assert token == "cf-value" and not basic
            if method == "PUT":
                self.settings[body["name"]] = body["text"]
                self.writes.append(("worker", body["name"]))
            return 200, {"success": True, "result": [{"name": n} for n in self.settings]}
        if "stripe.com" in url:
            assert token == "stripe-value" and basic
            return self.stripe(method, path, form or {})
        assert token == "counts-value"
        return 200, {"settings": {"billing_page": "STRIPE_SECRET_KEY" in self.settings,
                                  "first_edition": "GITHUB_DISPATCH_TOKEN" in self.settings}}

    def stripe(self, method, path, form):
        if path == "/v1/billing_portal/sessions" or "permission_probe" in path:
            return 400, {"error": {"message": "No such object"}}
        if path.startswith("/v1/payment_links?"):
            return 200, {"data": [{"url": u, "id": f"plink_{i}"}
                                  for i, u in enumerate(mod.PERSONAL_LINK_URLS)]}
        if "/line_items" in path:
            n = path.split("plink_")[1][0]
            return 200, {"data": [{"price": {"id": f"price_{n}", "product": f"prod_{n}"}}]}
        assert "/billing_portal/configurations" in path
        if method == "GET":
            return 200, {"data": self.pages}
        self.writes.append(("stripe", path))
        meta = {"nerra": form["metadata[nerra]"], "form": form["metadata[form]"]}
        self.pages = [{"id": "bpc_nerra", "metadata": meta}]
        return 200, self.pages[0]


@pytest.fixture
def world(monkeypatch):
    w = World()
    monkeypatch.setattr(mod, "call", w.call)
    monkeypatch.setattr(mod.time, "sleep", lambda s: None)
    for name, value in ENV.items():
        monkeypatch.setenv(name, value)
    return w


def test_a_worker_without_its_keys_gets_them_once(world, capsys):
    # This repo's logs are public: no name but this script's own is printed.
    world.settings["ANOTHER_SETTING"] = "x"
    assert mod.main([]) == 0
    assert world.settings["STRIPE_SECRET_KEY"] == "stripe-value"
    assert world.settings["GITHUB_DISPATCH_TOKEN"] == "gh-value"
    assert world.settings["STRIPE_PORTAL_CONFIG"] == "bpc_nerra"
    log = capsys.readouterr().out
    assert "ANOTHER_SETTING" not in log and "JWT_SECRET" not in log
    assert not any(v in log for v in ENV.values())
    assert "billing_page yes, first_edition yes" in log

    world.writes.clear()
    assert mod.main([]) == 0
    assert world.writes == []


def test_a_key_put_there_by_hand_stays_until_a_refresh(world):
    world.settings["STRIPE_SECRET_KEY"] = "narrower"
    assert mod.main([]) == 0
    assert world.settings["STRIPE_SECRET_KEY"] == "narrower"
    assert mod.main(["--refresh"]) == 0
    assert world.settings["STRIPE_SECRET_KEY"] == "stripe-value"


@pytest.mark.parametrize("path,status,said", [
    ("/billing_portal/sessions", 403, "may not open the billing page"),
    ("/billing_portal/sessions", 503, "did not say whether it may open"),
    # The app must be able to delete an account, and that cancels its plan.
    ("POST https://api.stripe.com/v1/subscriptions/", 403, "may not cancel a membership")])
def test_a_key_that_cannot_serve_members_is_not_handed_over(world, capsys, path, status, said):
    world.refuses[path] = status
    assert mod.main([]) == 1
    assert "STRIPE_SECRET_KEY" not in world.settings
    assert world.settings["GITHUB_DISPATCH_TOKEN"] == "gh-value"
    log = capsys.readouterr().out
    assert said in log and "no member can open the billing page" in log


def test_without_nerras_own_page_the_shared_one_stays_in_use(world, capsys):
    world.refuses["/billing_portal/configurations"] = 400
    assert mod.main([]) == 0
    assert world.settings["STRIPE_SECRET_KEY"] == "stripe-value"
    assert "STRIPE_PORTAL_CONFIG" not in world.settings
    assert "the default page stays in use" in capsys.readouterr().out


def test_a_refusal_by_cloudflare_fails_the_step(world):
    world.refuses["/workers/scripts/"] = 403
    assert mod.main([]) == 1


def test_a_changed_form_updates_the_same_page(world):
    world.pages = [{"id": "bpc_nerra", "metadata": {"nerra": "member-portal", "form": "older"}},
                   {"id": "bpc_other", "metadata": {}}]
    assert mod.main([]) == 0
    assert ("stripe", "/v1/billing_portal/configurations/bpc_nerra") in world.writes


def test_the_page_offers_our_two_plans_and_a_switch_keeps_the_trial():
    form = mod.portal_form([("prod_0", "price_0"), ("prod_1", "price_1")])
    offered = {v for k, v in form.items() if "subscription_update][products]" in k}
    assert offered == {"prod_0", "price_0", "prod_1", "price_1"}
    assert form["features[subscription_update][trial_update_behavior]"] == "continue_trial"
    assert form["features[subscription_cancel][mode]"] == "at_period_end"
    # They sign in with the address the membership is known by.
    assert "email" not in form.values()
    assert len(form["business_profile[headline]"]) <= 60      # Stripe's limit


def test_the_links_are_the_ones_the_setup_script_owns():
    text = (ROOT / "scripts" / "stripe_personal_trial.py").read_text(encoding="utf-8")
    for url in mod.PERSONAL_LINK_URLS:
        assert url in text


def test_the_deploy_runs_it_after_the_gallery_worker_only():
    doc = yaml.safe_load((ROOT / ".github/workflows/deploy-workers.yml").read_text(encoding="utf-8"))
    steps = doc["jobs"]["deploy"]["steps"]
    names = [s["name"] for s in steps]
    step = next(s for s in steps if "ensure_account_worker.py" in s.get("run", ""))
    assert names.index("Deploy") < steps.index(step)
    assert "steps.creds.outputs.ok == 'true'" in step["if"] and "matrix.worker == 'gallery'" in step["if"]
    assert step["working-directory"] == "."
    # It can only give what the step hands it.
    assert set(ENV) <= set(step["env"])
    toml = (ROOT / "workers/gallery/wrangler.toml").read_text(encoding="utf-8")
    assert f'name = "{mod.WORKER}"' in toml
