"""Dec 16 2026 — a new Nerra Daily subscriber gets something to read now.

Funnel run on Nerra (marketing agents, runs/2026-12-16-funnel.md). Every
sign-up form ended on "your first Nerra Daily arrives at 7:00 AM Eastern"
and nothing else: the welcome email is setup notes, not an edition, so the
first edition a new subscriber could read was up to a day away. ``footer-subscribe.js`` now
adds the newest send's public archive copy to the status line, found at the
moment of the sign-up from the committed send records the site serves
(``digests/nerra_daily/email/<date>.json``). And a newsletter form no longer
returns in silence on an address the browser lets through ("name@gmail").

The behaviour tests run the real script under node with a small stand-in
page; nothing here reads what the pipeline committed.
"""
from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
JS_PATH = ROOT / "assets" / "js" / "footer-subscribe.js"
JS = JS_PATH.read_text(encoding="utf-8")


class TestWiring:
    def test_the_link_is_offered_on_both_success_paths(self):
        assert JS.count("offerLatestEmail(form, list, soft);") == 2

    def test_only_a_real_send_is_ever_linked(self):
        assert "'/digests/nerra_daily/email/'" in JS
        assert "url.indexOf('https://buttondown.com/') === 0" in JS

    def test_the_send_record_still_carries_the_archive_link(self):
        src = (ROOT / "scripts" / "send_nerra_daily_email.py").read_text(encoding="utf-8")
        assert "archive_url" in src

    def test_the_link_is_built_as_an_element_never_as_markup(self):
        region = JS[JS.index("function offerLatestEmail"):JS.index("function bind(form)")]
        assert "innerHTML" not in region and "createElement('a')" in region

    def test_the_click_is_an_event_the_nightly_reads(self):
        assert "'newsletter_first_read'" in JS
        import importlib.util
        spec = importlib.util.spec_from_file_location(
            "fga4_first_read", ROOT / "scripts" / "fetch_ga4_stats.py")
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        assert "newsletter_first_read" in mod.ENGAGEMENT_EVENTS
        assert "newsletter_first_read" not in mod.CONVERSION_EVENTS

    def test_the_experiment_is_registered(self):
        reg = (ROOT / "docs" / "experiments.yaml").read_text(encoding="utf-8")
        assert "id: first-read-after-signup-2026-12-16" in reg


_HARNESS = r"""
const fs = require('fs');
const sc = JSON.parse(process.env.SCENARIO);
function El(tag) {
  this.tag = tag; this.attrs = {}; this.children = []; this.style = {};
  this.textContent = ''; this.listeners = {}; this.parentNode = null; this.value = '';
}
El.prototype.getAttribute = function (k) { return k in this.attrs ? this.attrs[k] : null; };
El.prototype.setAttribute = function (k, v) { this.attrs[k] = String(v); };
El.prototype.removeAttribute = function (k) { delete this.attrs[k]; };
El.prototype.addEventListener = function (n, f) { this.listeners[n] = f; };
El.prototype.appendChild = function (c) { c.parentNode = this; this.children.push(c); return c; };
El.prototype.insertBefore = function (c) { c.parentNode = this; this.children.push(c); return c; };
El.prototype.focus = function () { this.focused = true; };
El.prototype.querySelectorAll = function () { return []; };
El.prototype.querySelector = function (sel) {
  if (sel.indexOf('data-nn-first-read') >= 0) {
    return this.children.find(c => c.attrs && 'data-nn-first-read' in c.attrs) || null;
  }
  if (sel.indexOf('data-nn-subscribe-status') >= 0) {
    return this.children.find(c => c.attrs && 'data-nn-subscribe-status' in c.attrs) || null;
  }
  if (sel.indexOf('button') === 0) return this.children.find(c => c.tag === 'button') || null;
  if (sel.indexOf('input[name=email]') === 0) return this.children.find(c => c.tag === 'input') || null;
  return null;
};
const wrap = new El('div');
const form = new El('form');
Object.keys(sc.form || {}).forEach(k => form.setAttribute(k, sc.form[k]));
const input = new El('input'); input.value = sc.email;
const btn = new El('button');
form.appendChild(input); form.appendChild(btn); wrap.appendChild(form);
if (sc.status_line) {
  const st = new El('p'); st.setAttribute('data-nn-subscribe-status', ''); wrap.appendChild(st);
}
const events = []; const fetched = [];
global.window = {
  location: { search: '', pathname: '/nerra-daily.html', hostname: 'nerranetwork.com' },
  localStorage: { getItem: () => null, setItem: () => {} },
  sessionStorage: { getItem: () => null, setItem: () => {} },
  gtag: function (a, name, payload) { events.push([name, payload]); },
  fetch: function (url) {
    fetched.push(url);
    if (url.indexOf('/api/subscribe') >= 0) {
      const answer = Object.assign({ ok: true }, sc.answer);
      return Promise.resolve({ ok: true, status: 200, json: () => Promise.resolve(answer) });
    }
    const day = url.split('/').pop().replace('.json', '');
    const rec = (sc.records || {})[day];
    if (!rec) return Promise.resolve({ ok: false, status: 404, json: () => Promise.reject(new Error('html')) });
    return Promise.resolve({ ok: true, status: 200, json: () => Promise.resolve(rec) });
  },
};
global.fetch = global.window.fetch;
global.document = {
  readyState: 'complete', referrer: '',
  documentElement: { getAttribute: () => sc.lang || 'en' },
  createElement: t => new El(t),
  createTextNode: t => ({ text: t }),
  querySelectorAll: () => [form],
  querySelector: () => null,
};
global.navigator = {};
const RealDate = Date;
if (sc.now) {
  global.Date = class extends RealDate {
    constructor(...a) { if (a.length) super(...a); else super(sc.now); }
    static now() { return new RealDate(sc.now).getTime(); }
  };
}
(0, eval)(fs.readFileSync(sc.js, 'utf8'));
const out = { days: window.NNSubscribe.latestEmailDays() };
form.listeners.submit({ preventDefault: () => {} });
setTimeout(() => {
  const st = wrap.children.find(c => c.attrs && 'data-nn-subscribe-status' in c.attrs);
  const a = st && st.children.find(c => c.tag === 'a');
  out.status = st ? st.textContent : null;
  out.state = st ? st.getAttribute('data-state') : null;
  out.link = a ? { href: a.attrs.href || a.href, text: a.textContent, rel: a.rel } : null;
  if (a && a.listeners.click) a.listeners.click();
  out.events = events.map(e => e[0]);
  out.fetched = fetched;
  out.button = btn.textContent;
  out.disabled = !!btn.disabled;
  out.focused = !!input.focused;
  console.log(JSON.stringify(out));
}, 60);
"""

HERO = {"data-nn-subscribe": "show-hero", "data-list": "member",
        "data-form-id": "show-nerra_daily-hero-email",
        "data-label-status-done": "You are on the list."}
SENT = {"archive_url": "https://buttondown.com/patricknovak1/archive/nerra-daily-2026-12-15/"}


def _run(**scenario) -> dict:
    scenario.setdefault("js", str(JS_PATH))
    scenario.setdefault("email", "reader@example.com")
    scenario.setdefault("status_line", True)
    scenario.setdefault("form", HERO)
    # 22:00 UTC on Dec 15 is 5 PM Eastern the same day.
    scenario.setdefault("now", "2026-12-15T22:00:00Z")
    res = subprocess.run(["node", "-e", _HARNESS], capture_output=True, text=True,
                         timeout=60, env={"SCENARIO": json.dumps(scenario),
                                          "PATH": __import__("os").environ["PATH"]})
    assert res.returncode == 0, res.stderr
    return json.loads(res.stdout.strip().splitlines()[-1])


@pytest.mark.skipif(shutil.which("node") is None, reason="node not installed")
class TestBehaviour:
    def test_the_days_are_eastern_days_newest_first(self):
        # 03:00 UTC on Dec 16 is still Dec 15 in the East.
        out = _run(now="2026-12-16T03:00:00Z", records={})
        assert out["days"] == ["2026-12-15", "2026-12-14", "2026-12-13"]

    def test_todays_send_is_offered_after_the_confirmation(self):
        out = _run(records={"2026-12-15": SENT})
        assert out["status"] == "You are on the list." and out["state"] == "ok"
        assert out["link"]["href"] == SENT["archive_url"]
        assert out["link"]["text"].startswith("Read today")
        assert "newsletter_signup" in out["events"] and "newsletter_first_read" in out["events"]

    def test_before_seven_the_newest_send_is_yesterdays_and_says_so(self):
        out = _run(now="2026-12-16T10:00:00Z", records={"2026-12-15": SENT})
        assert out["link"]["href"] == SENT["archive_url"]
        assert out["link"]["text"].startswith("Read the latest")

    def test_no_send_record_leaves_the_confirmation_alone(self):
        out = _run(records={})
        assert out["link"] is None and out["status"] == "You are on the list."
        assert out["button"]

    def test_a_record_with_any_other_address_is_never_linked(self):
        out = _run(records={"2026-12-15": {"archive_url": "https://example.com/x"}})
        assert out["link"] is None

    def test_a_form_with_no_status_line_gets_one(self):
        out = _run(status_line=False, records={"2026-12-15": SENT},
                   form={"data-nn-subscribe": "footer"})
        assert out["link"]["href"] == SENT["archive_url"]

    def test_a_page_in_another_language_is_left_as_it_was(self):
        out = _run(lang="ru", records={"2026-12-15": SENT})
        assert out["link"] is None

    def test_a_personal_interest_band_offers_it_only_as_a_newsletter_signup(self):
        soft = {"data-nn-subscribe": "soft-personal", "data-list": "personal-interest"}
        assert _run(form=soft, records={"2026-12-15": SENT})["link"] is None
        out = _run(form={**soft, "data-newsletter": "1"}, records={"2026-12-15": SENT})
        assert out["link"]["href"] == SENT["archive_url"]

    def test_the_weekly_and_russian_lists_are_not_offered_the_daily(self):
        for lst in ("spacex-weekly", "ru-spacex", "ru-tesla"):
            out = _run(form={**HERO, "data-list": lst}, records={"2026-12-15": SENT})
            assert out["link"] is None, lst

    def test_an_address_with_no_dot_says_so_and_sends_nothing(self):
        out = _run(email="name@gmail", records={"2026-12-15": SENT})
        assert "look right" in out["status"] and out["state"] == "error"
        assert out["focused"] and not out["fetched"] and out["events"] == []

    def test_that_message_is_english_only_unless_the_form_has_its_own(self):
        out = _run(email="name@gmail", lang="ru")
        assert not out["status"] and out["focused"] and not out["fetched"]
