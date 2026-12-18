"""Dec 18 2026: which episode posts search engines may index.

engine/index_policy.py owns the decision (docs/index_policy.md). These
guards build their own posts and pass their own date, so they never depend
on today's committed pages.
"""

from __future__ import annotations

import importlib.util
from datetime import date
from pathlib import Path

import yaml

import generate_html as G
from engine import index_policy as ip

ROOT = Path(__file__).resolve().parent.parent
TODAY = date(2026, 12, 18)

_spec = importlib.util.spec_from_file_location(
    "apply_index_policy", ROOT / "scripts" / "apply_index_policy.py")
apply_script = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(apply_script)


def _post(published: str, extra_head: str = "") -> str:
    return (
        '<!DOCTYPE html>\n<html lang="en">\n<head>\n'
        '    <meta charset="UTF-8">\n'
        f'    <meta name="viewport" content="width=device-width">{extra_head}\n'
        '    <script type="application/ld+json">\n'
        f'    {{"datePublished": "{published}"}}\n'
        '    </script>\n</head>\n<body><p>Story.</p></body>\n</html>\n'
    )


class TestTheRule:
    def test_settings_name_real_shows_and_whole_numbers(self):
        policy = ip.load_policy()
        assert policy["fresh_days"] >= 1
        known = set(G.NETWORK_SHOWS)
        assert policy["always_index"] <= known
        assert set(policy["earned"]) <= known
        # An always-index show needs no earned list: it would never be read.
        assert not (policy["always_index"] & set(policy["earned"]))
        raw = yaml.safe_load(ip.POLICY_PATH.read_text(encoding="utf-8"))
        for nums in raw["earned"].values():
            assert nums == sorted(set(nums))

    def test_a_news_post_is_indexable_inside_the_window_only(self):
        fresh = ip.load_policy()["fresh_days"]
        assert ip.is_indexable("tesla", 1, "2026-12-18", TODAY)
        on_edge = date.fromordinal(TODAY.toordinal() - fresh).isoformat()
        past = date.fromordinal(TODAY.toordinal() - fresh - 1).isoformat()
        assert ip.is_indexable("tesla", 1, on_edge, TODAY)
        assert not ip.is_indexable("tesla", 1, past, TODAY)

    def test_an_earned_post_and_an_always_index_show_never_age_out(self):
        earned = sorted(ip.load_policy()["earned"]["tesla"])[0]
        assert ip.is_indexable("tesla", earned, "2026-01-01", TODAY)
        assert ip.is_indexable("first_principles", 3, "2026-01-01", TODAY)
        assert ip.is_indexable("age_of_ai", 3, "2026-01-01", TODAY)

    def test_an_undated_post_stays_indexable(self):
        assert ip.is_indexable("tesla", 1, "", TODAY)
        assert ip.is_indexable("tesla", 1, "not a date", TODAY)

    def test_a_show_nobody_classified_is_a_news_show(self):
        assert not ip.is_indexable("a_show_added_later", 1, "2026-01-01", TODAY)
        assert ip.is_indexable("a_show_added_later", 1, "2026-12-17", TODAY)


class TestTheTag:
    def test_the_tag_is_not_the_redirect_stub_mark(self):
        assert G._REDIRECT_STUB_MARK not in ip.ROBOTS_TAG
        assert "noindex" in ip.ROBOTS_TAG and "follow" in ip.ROBOTS_TAG
        assert "nofollow" not in ip.ROBOTS_TAG

    def test_apply_adds_once_removes_and_changes_nothing_else(self):
        html = _post("2026-01-01")
        pruned = ip.apply_to_html(html, indexable=False)
        assert pruned.count(ip.ROBOTS_TAG) == 1
        assert ip.has_tag(pruned) and not ip.has_tag(html)
        assert ip.apply_to_html(pruned, indexable=False) == pruned
        assert ip.apply_to_html(pruned, indexable=True) == html
        assert pruned.replace("    " + ip.ROBOTS_TAG + "\n", "") == html

    def test_a_page_with_no_charset_line_is_left_alone(self):
        html = "<html><head><title>x</title></head></html>"
        assert ip.apply_to_html(html, indexable=False) == html

    def test_the_template_writes_the_same_line_the_script_does(self):
        base = (ROOT / "templates" / "base.html.j2").read_text(encoding="utf-8")
        assert ('<meta charset="UTF-8">{% if robots_tag %}\n'
                '    {{ robots_tag }}{% endif %}\n') in base
        blog = (ROOT / "engine" / "blog.py").read_text(encoding="utf-8")
        assert '"robots_tag": _index_policy.robots_meta(' in blog


class TestTheScript:
    def _tree(self, tmp_path):
        blog = tmp_path / "blog"
        for slug, num, published in [
            ("tesla", 1, "2026-01-01"),       # old news: pruned
            ("tesla", 2, "2026-12-10"),       # fresh news: indexable
            ("first_principles", 1, "2026-01-01"),  # essay: indexable
        ]:
            d = blog / slug
            d.mkdir(parents=True, exist_ok=True)
            (d / f"ep{num:03d}.html").write_text(_post(published), encoding="utf-8")
        stub = _post("2026-01-01", '<meta http-equiv="refresh" content="0; url=/">')
        (blog / "tesla" / "ep003.html").write_text(stub, encoding="utf-8")
        return blog, stub

    def test_dry_run_writes_nothing_and_apply_is_idempotent(self, tmp_path):
        blog, stub = self._tree(tmp_path)
        before = {p: p.read_text(encoding="utf-8") for p in blog.glob("*/ep*.html")}
        counts = apply_script.run(blog, apply=False, today=TODAY)
        assert counts["changed"] == 1 and counts["pruned"] == 1
        assert counts["indexable"] == 2 and counts["redirect_stub"] == 1
        assert before == {p: p.read_text(encoding="utf-8") for p in before}

        apply_script.run(blog, apply=True, today=TODAY)
        assert ip.has_tag((blog / "tesla" / "ep001.html").read_text(encoding="utf-8"))
        assert not ip.has_tag((blog / "tesla" / "ep002.html").read_text(encoding="utf-8"))
        assert not ip.has_tag((blog / "first_principles" / "ep001.html").read_text(encoding="utf-8"))
        assert (blog / "tesla" / "ep003.html").read_text(encoding="utf-8") == stub
        assert apply_script.run(blog, apply=True, today=TODAY).get("changed", 0) == 0

    def test_the_sitemap_question_reads_the_tag_and_the_rule(self, tmp_path):
        blog, _ = self._tree(tmp_path)
        old = blog / "tesla" / "ep001.html"
        assert not ip.file_is_indexable(old, today=TODAY)       # by the rule
        fresh = blog / "tesla" / "ep002.html"
        assert ip.file_is_indexable(fresh, today=TODAY)
        fresh.write_text(ip.apply_to_html(fresh.read_text(encoding="utf-8"), False),
                         encoding="utf-8")
        assert not ip.file_is_indexable(fresh, today=TODAY)     # by the tag

    def test_the_weekly_archive_job_runs_the_script_and_commits_posts(self):
        wf = yaml.safe_load((ROOT / ".github" / "workflows" /
                             "refresh-blog-archive.yml").read_text(encoding="utf-8"))
        steps = wf["jobs"]["refresh"]["steps"]
        runs = [s.get("run", "") for s in steps]
        render = next(i for i, r in enumerate(runs) if "refresh_blog_archive.py" in r)
        apply_at = next(i for i, r in enumerate(runs)
                        if "apply_index_policy.py --apply" in r)
        commit = next(i for i, s in enumerate(steps)
                      if "safe-commit-push" in str(s.get("uses", "")))
        assert render < apply_at < commit
        assert "blog/*/ep*.html" in steps[commit]["with"]["add-paths"]
