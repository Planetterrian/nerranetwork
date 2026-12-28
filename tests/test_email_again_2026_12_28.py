"""What a reader who gets no email is told (subscriptions review, Dec 28 2026).

An address that had unsubscribed was told "You're on the list" by every form,
and nothing ever came. The Worker now answers with ``standing`` (its half is
``workers/gallery/test/email_again_2026_12_28.test.ts``); the forms and My
Nerra say it. Nothing here reads what the pipeline committed.
"""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import pytest

from tests.test_first_read_after_signup_2026_12_16 import HERO, SENT, _run

ROOT = Path(__file__).resolve().parents[1]
needs_node = pytest.mark.skipif(shutil.which("node") is None, reason="node not installed")


def _read(rel: str) -> str:
    return (ROOT / rel).read_text(encoding="utf-8")


@needs_node
class TestTheForms:
    def test_an_address_that_has_to_confirm_is_told_to_open_the_link(self):
        out = _run(answer={"standing": "confirm"}, records={"2026-12-15": SENT})
        assert "open the link in the email" in out["status"] and out["state"] == "ok"
        assert out["button"] == "Check your inbox" and out["disabled"]
        assert out["link"] is None

    def test_an_address_we_cannot_send_to_is_told_so_and_can_be_changed(self):
        for form, line in ((HERO, True), ({"data-nn-subscribe": "footer"}, False),
                           ({"data-nn-subscribe": "soft-personal"}, True)):
            out = _run(answer={"standing": "stopped"}, form=form, status_line=line)
            assert "can’t send email to that address" in out["status"], form
            assert out["state"] == "error" and not out["disabled"]

    def test_a_page_in_another_language_uses_the_forms_own_words(self):
        labels = {**HERO, "data-label-done": "Проверьте почту", "data-label-error": "Ещё раз"}
        for standing, said in (("confirm", "Проверьте почту"), ("stopped", "Ещё раз")):
            out = _run(answer={"standing": standing}, form=labels, lang="ru")
            assert out["button"] == said and not out["status"]


_ACCOUNT = r"""
const sc = JSON.parse(process.env.SCENARIO);
const els = {};
function el(id) { return (els[id] = els[id] || { id: id }); }
const shows = sc.boxes.map(v => ({ value: v }));
global.document = { querySelectorAll: () => shows };
eval(sc.source + '; showEmail(sc.email);');
console.log(JSON.stringify({
  form: !els['nn-email-form'].hidden,
  often: ['daily', 'weekly', 'off'].find(f => (els['nn-email-' + f] || {}).checked),
  shows: shows.filter(s => s.checked).map(s => s.value),
  says: els['nn-email-status'].hidden ? '' : els['nn-email-status'].textContent,
}));
"""


@needs_node
class TestMyNerra:
    def _shown(self, **email) -> dict:
        page = _read("templates/account_page.html.j2")
        source = page[page.index("  function showEmail(e) {"):page.index("  function loadEmail() {")]
        scenario = {"source": source, "boxes": ["tesla", "spacex"],
                    "email": {"frequency": "daily", "shows": ["spacex"], **email}}
        res = subprocess.run(["node", "-e", _ACCOUNT], capture_output=True, text=True, timeout=60,
                             env={"SCENARIO": json.dumps(scenario),
                                  "PATH": __import__("os").environ["PATH"]})
        assert res.returncode == 0, res.stderr
        return json.loads(res.stdout)

    def test_a_reader_sees_their_own_choice(self):
        assert self._shown(subscribed=True, frequency="weekly") == {
            "form": True, "often": "weekly", "shows": ["spacex"], "says": ""}

    def test_an_address_that_gets_none_reads_never_and_can_start_it(self):
        out = self._shown(subscribed=False)
        assert out["form"] and out["often"] == "off"
        assert "then save, and it starts" in out["says"]

    def test_an_address_we_cannot_send_to_gets_no_form(self):
        out = self._shown(subscribed=False, stopped=True)
        assert not out["form"] and "can’t send email" in out["says"]

    def test_only_a_choice_to_get_it_starts_it(self):
        assert "subscribe: often !== 'off'" in _read("templates/account_page.html.j2")


class TestNoFormPromisesSomethingElse:
    def test_every_form_is_the_sites_own(self):
        for page in (ROOT / "templates").glob("*.j2"):
            assert "embed-subscribe" not in page.read_text(encoding="utf-8"), page.name

    def test_the_gallery_names_the_email_it_signs_up_for(self):
        js = _read("assets/js/gallery.js")
        assert "Nerra Daily" in js.split("var GATE_BODY =")[1].split(";")[0]
        assert "occasional" not in js.split("var GATE_BODY =")[1]

    def test_the_dp_pod_says_which_email_its_briefing_is_in(self):
        page = _read("templates/show_page_dp_pod.html.j2")
        pledge = page[page.index('<form class="dpc-pledge-form"'):page.index('<div class="dpc-founding">')]
        assert "inside Nerra Daily" in pledge.split("</form>")[1]
        assert "inside Nerra Daily" in pledge.split("</form>")[0]
