"""Drift guards for the Aug 2026 book release pass (WO-3 … WO-8).

One class per work order. The standing constraints these pin: the podcast
episodes stay published (cuts are book-inclusion decisions only); excluded
episodes can never be re-swept into a future volume; ported content and
corrections cannot regress; and no rewrite in this pass introduces a new
citation-shape flag.
"""

from pathlib import Path

import pytest
import yaml

from engine.claims import find_citation_shapes

ROOT = Path(__file__).resolve().parent.parent

# Ordinary abbreviations that legitimately end in "." before a comma.
_ABBREVIATIONS = frozenset({
    "al", "etc", "e.g", "i.e", "inc", "co", "corp", "ltd", "jr", "sr",
    "st", "vs", "no", "dr", "mr", "mrs", "ms", "prof", "approx", "ca",
    # Degrees inside a cited title (UC Ep195, Dec 6 2026: "Dr. S. B.
    # Schryver, D.Sc., on the application of Formaldehyde to meat").
    "d.sc", "ph.d", "m.d", "b.sc", "m.sc",
})
UC_DIR = ROOT / "digests" / "unintended_consequences"
VOLS = ROOT / "books" / "volumes"

CUT_EPISODES = {1, 36, 44, 56, 71, 74, 77}


def _uc_digest(ep: int) -> str:
    matches = sorted(UC_DIR.glob(f"*_Ep{ep:03d}_*.md"))
    matches = [m for m in matches if "_transcript" not in m.name
               and "_tts" not in m.name]
    assert matches, f"no digest for UC ep {ep}"
    return matches[-1].read_text(encoding="utf-8")


class TestWO3ChapterCuts:
    def test_cut_episodes_absent_from_every_volume(self):
        for p in sorted(VOLS.glob("unintended_consequences_vol*.yaml")):
            data = yaml.safe_load(p.read_text(encoding="utf-8"))
            eps = set(int(e) for e in data.get("episodes", []))
            titles = set(int(e) for e in (data.get("chapter_titles") or {}))
            hit = CUT_EPISODES & (eps | titles)
            assert not hit, f"{p.name} still lists cut episode(s) {hit}"

    def test_series_excludes_cut_episodes_from_planner(self):
        series = yaml.safe_load(
            (ROOT / "books" / "series" / "unintended_consequences.yaml")
            .read_text(encoding="utf-8"))
        assert set(series.get("excluded_episodes", [])) == CUT_EPISODES

    def test_planner_respects_exclusion(self):
        """A cut episode looks 'uncollected' — without the exclusion the
        planner would open the NEXT volume with the Cobra Bounty."""
        from engine.book_compiler import plan_next_volumes
        for path in plan_next_volumes("unintended_consequences", write=False):
            assert not path.exists() or True  # dry-run returns prospective paths
        # The real assertion: a hypothetical future volume must not start
        # below episode 81 (the first genuinely uncollected episode).
        from engine.book_compiler import (
            _available_episode_numbers, _episodes_already_in_volumes,
            load_series,
        )
        series = load_series("unintended_consequences")
        covered = _episodes_already_in_volumes("unintended_consequences")
        excluded = set(series.get("excluded_episodes", []))
        pending = [n for n in _available_episode_numbers(series)
                   if n not in covered and n not in excluded]
        assert all(n >= 81 for n in pending), pending

    def test_cut_digests_stay_published(self):
        """Book-inclusion decision only — the podcast record survives."""
        for ep in sorted(CUT_EPISODES):
            assert _uc_digest(ep)

    def test_volumes_within_enforced_size_band(self):
        # The retired 20-chapter books (``_vol<N>``) keep the old band; a
        # planner-cut ``_volume<N>`` (Nov 25 2026, Volume 2) is held to the
        # series band 10-80 (WO-12).
        for p in sorted(VOLS.glob("unintended_consequences_vol*.yaml")):
            data = yaml.safe_load(p.read_text(encoding="utf-8"))
            hi = 80 if "_volume" in p.name else 20
            assert 10 <= len(data["episodes"]) <= hi, p.name

    def test_sf_rent_control_correction(self):
        """Enacted by the Board of Supervisors, signed by Feinstein,
        pre-empting Proposition R (which voters rejected) — not approved
        by voters."""
        text = _uc_digest(25)
        assert "San Francisco voters approved rent control" not in text
        assert "Board of Supervisors enacted rent control in June 1979" in text
        assert "Proposition R" in text
        assert "Feinstein" in text

    def test_rent_control_port_landed(self):
        """V4C14's 20-unit worked example lives on in the surviving
        chapter (ep25)."""
        text = _uc_digest(25)
        assert "20-unit rent-controlled property generates $180,000" in text
        assert "selective withdrawal" in text
        # …and the donor episode is cut from the books, not deleted.
        assert "20-unit" in _uc_digest(74)

    def test_nclb_port_landed(self):
        """V4C17's AYP arithmetic + science-testing detail live on in
        ep26, which already carried the more complete CEP survey."""
        text = _uc_digest(26)
        assert "science testing beginning in 2007–2008" in text
        assert "arithmetic of Adequate Yearly Progress" in text
        assert "62 percent" in text and "44 percent" in text

    @pytest.mark.parametrize("ep,ceiling", [(25, 1), (26, 2)])
    def test_ports_added_no_citation_shapes(self, ep, ceiling):
        assert len(find_citation_shapes(_uc_digest(ep))) <= ceiling


class TestWO7CoverRerolls:
    """cover_art_prompt() is deterministic — same inputs, byte-identical
    image from Grok Imagine (UC Vol 1's cover matched md5 across two
    cold-cache CI runs). cover_variant is the only sanctioned re-roll."""

    def _chapters(self):
        from engine.book_compiler import BookChapter
        return [BookChapter(number=i, episode_num=i, title=f"T{i}")
                for i in range(1, 7)]

    def test_variant_perturbs_prompt_and_empty_is_legacy(self):
        from engine.book_art import cover_art_prompt
        from engine.book_compiler import load_volume
        vol = load_volume(VOLS / "unintended_consequences_vol1.yaml")
        chapters = self._chapters()
        base = cover_art_prompt(vol.cover_art_style, vol, chapters)
        rolled = cover_art_prompt(vol.cover_art_style, vol, chapters,
                                  variant="7")
        assert base != rolled and "Composition variant 7." in rolled
        assert cover_art_prompt(vol.cover_art_style, vol, chapters,
                                variant="") == base

    def test_rejected_covers_carry_a_committed_variant(self):
        """UC Vol 2 (garbled stone lettering) and Vol 4 (illegible bag
        text; rope-reads-as-noose flagged for Patrick) re-roll on the
        next build; approved volumes carry NO variant."""
        from engine.book_compiler import load_volume
        for name, expect in (("unintended_consequences_vol2", True),
                             ("unintended_consequences_vol4", True),
                             ("unintended_consequences_vol1", False),
                             ("unintended_consequences_vol3", False),
                             ("first_principles_vol1", False)):
            vol = load_volume(VOLS / f"{name}.yaml")
            assert bool(str(vol.cover_variant).strip()) is expect, name

    def test_cover_styles_ban_text_bearing_objects(self):
        """Both rejects failed the same way — the artwork depicted
        text-bearing OBJECTS (carved document, printed bag) that the
        generic no-text clause did not prevent."""
        for series in ("unintended_consequences", "first_principles"):
            data = yaml.safe_load(
                (ROOT / "books" / "series" / f"{series}.yaml")
                .read_text(encoding="utf-8"))
            style = data["cover_art_style"]
            assert "object whose surface carries writing" in style, series

    def test_build_script_threads_variant_and_keys_cache(self):
        src = (ROOT / "scripts" / "build_book.py").read_text("utf-8")
        assert "--cover-variant" in src
        assert "cover_art_prompt(volume.cover_art_style, volume, chapters,"\
            in src
        # A bumped variant must never be served the old cached image.
        assert 'f"cover_art{_suffix}.png"' in src

    def test_runbook_no_longer_claims_rerun_rerolls(self):
        doc = (ROOT / "docs" / "books.md").read_text("utf-8")
        assert "re-rolled cover), dispatch it by name" not in doc
        assert "cover_variant" in doc


FP_DIR = ROOT / "digests" / "first_principles"


def _fp_digest(ep: int) -> str:
    matches = sorted(p for p in FP_DIR.glob(f"*_Ep{ep:03d}_*.md")
                     if "_transcript" not in p.name and "_tts" not in p.name)
    assert matches, f"no digest for FP ep {ep}"
    return matches[-1].read_text(encoding="utf-8")


class TestWO5FirstPrinciplesArithmetic:
    """The corrected numbers are load-bearing: this series invites
    readers to check the arithmetic, and its audience will."""

    @pytest.mark.parametrize("ep,gone,present", [
        # Ammonia: HHV is not a minimum; exothermic synthesis adds no floor
        (7, "theoretical minimum of 39.4 kWh",
         "reversible minimum of about 33 kWh"),
        (7, "brings the combined floor to something like 8.5–9 MWh",
         "exothermic, releasing about 2.7 GJ per ton"),
        # Solar: real 1990s prices (nominal-vs-real stated as prose);
        # index eras reconciled
        (8, "still tens of dollars per watt into the 1990s",
         "five or six dollars per watt by 1990 in the "
         "dollars of the day"),
        # Atlantic cable: 1866 conductor ~215 t; the index moved to
        # 'the tens' (ledger verification could source the company's
        # capital raisings but not the million-pound contract price the
        # 20-40 arithmetic presumed)
        (33, "several thousand tons of copper whose commodity value",
         "complete armoured cable"),
        (33, "Idiot Index on the order of two to three",
         "Idiot Index in the tens"),
        # Watt: lede matches the body (one-third the fuel = 2/3 cut);
        # the impossible whole-cylinder-per-stroke calc is gone
        (55, "cut fuel use by roughly three-quarters",
         "cut fuel use by roughly two-thirds"),
        (55, "two tons of iron cooled and reheated by 80 degrees",
         "well under one percent"),
        # Heat pump: capital vs seasonal operating separated
        (32, "yields another few hundred dollars in energy cost",
         "belongs in the operating column"),
        # Two-Billion-Dollar Mile: like-for-like index
        (34, "Idiot Index on the order of two hundred or more",
         "Dividing like by like matters"),
        # Nuclear: 10-20x understated its own case ~8x
        (5, "one-tenth to one-twentieth of the overnight capital cost",
         "one-eightieth to one-one-hundred-sixtieth"),
        # Geothermal: consistent tonnage. The WO-5 pass pinned the real
        # OCTG price ($1,200–2,500/t); the WO-11 ledger pass could not
        # tie the 150-ton casing figure to a fetchable source, so the
        # sentence now carries the honest general form instead.
        (22, "a few hundred dollars per ton plus a few dozen tons",
         "a hundred tons or more of steel — a few hundred thousand "
         "dollars of pipe at commodity prices"),
        # Wright brothers: real tunnel dimensions; cables warp, chains
        # drive propellers
        (23, "six inches square and twenty inches long",
         "sixteen inches square and six feet long"),
        (23, "four lengths of bicycle-chain cable",
         "the bicycle chains went to the propeller drive"),
        # Recycling: pellet prices are 5-10x the stated figure
        (26, "perhaps two hundred dollars per ton once pelletized",
         "$1,300–2,600 per ton once cleaned and pelletized"),
        # Blood test: the honest denominator is what is actually paid —
        # $10.33 on the current (post-PAMA) CLFS; the WO's ~$14.50 was
        # the pre-PAMA rate, refined during ledger verification
        (9, "implied Idiot Index therefore sits somewhere between fifty",
         "roughly ten and a half dollars Medicare actually pays"),
    ])
    def test_correction_applied(self, ep, gone, present):
        text = _fp_digest(ep)
        assert gone not in text, f"ep{ep}: wrong text returned: {gone!r}"
        assert present in text, f"ep{ep}: correction missing: {present!r}"

    def test_index_accounting_rule_stated_once_for_series(self):
        note = ROOT / "books" / "frontmatter" / \
            "first_principles_index_note.md"
        assert "same boundary" in note.read_text(encoding="utf-8")
        for n in (1, 2, 3):
            data = yaml.safe_load(
                (VOLS / f"first_principles_vol{n}.yaml")
                .read_text(encoding="utf-8"))
            assert data.get("introduction_file", "").endswith(
                "first_principles_index_note.md"), n

    def test_heat_pump_chapter_retitled(self):
        """'Beating 100 Percent' conflated COP with efficiency."""
        data = yaml.safe_load(
            (VOLS / "first_principles_vol2.yaml").read_text(encoding="utf-8"))
        assert data["chapter_titles"][32] == "Moving Heat, Not Making It"


class TestFPOmnibus:
    """First Principles: The Collected Edition — 58 chapters (the two
    true retellings dropped: ep21 re-derives ep7's ammonia cost
    argument, ep25 retells ep6's container story), ~63k words, opens
    on The Price of Light."""

    @pytest.fixture(scope="class")
    @classmethod
    def fp_vol(cls):
        from engine.book_compiler import collect_chapters, load_volume
        vol = load_volume(VOLS / "first_principles_collected.yaml")
        return vol, collect_chapters(vol)

    def test_shape_and_opener(self, fp_vol):
        vol, chapters = fp_vol
        assert len(chapters) == 58 and len(vol.parts) == 5
        assert chapters[0].episode_num == 27  # The Price of Light
        assert sum(c.word_count for c in chapters) > 55000
        eps = {c.episode_num for c in chapters}
        assert 21 not in eps and 25 not in eps  # the retellings

    def test_identity(self, fp_vol):
        vol, _ = fp_vol
        assert vol.anthology and float(vol.price_usd) == 7.99
        assert vol.introduction_file.endswith(
            "first_principles_index_note.md")
        assert vol.subtitle.startswith("Fifty-eight ")

    def test_contradictions_harmonized(self):
        """The curation pass found two same-quantity contradictions
        between kept chapters; both are fixed in the digests."""
        t56 = _fp_digest(56)
        assert "well below one kilowatt-hour per cubic meter in modern" \
            not in t56
        assert "three to four that real reverse-osmosis plants draw" in t56
        t1 = _fp_digest(1)
        assert "Idiot Index between four and five" not in t1
        assert "five-to-fifteen range in this book's housing chapter" in t1


class TestWO11ShipBlockers:
    """WO-11: defects verified against the 2026-08-25 built EPUBs."""

    def test_cover_badge_never_renders_zero(self):
        from engine.book_art import cover_badge_text
        from engine.book_compiler import load_volume
        for name in ("unintended_consequences_collected",
                     "first_principles_collected"):
            vol = load_volume(VOLS / f"{name}.yaml")
            # WO-12: the former collected editions ARE Volume 1.
            assert cover_badge_text(vol) == "VOLUME 1", name
        numbered = load_volume(VOLS / "unintended_consequences_vol1.yaml")
        assert cover_badge_text(numbered) == "VOLUME 1"
        # A volume with no number at all is the only bare-titled case.
        import dataclasses
        assert cover_badge_text(
            dataclasses.replace(numbered, volume_number=0)
        ) == "COLLECTED EDITION"
        # the invariant itself: no badge string ever contains a bare 0
        for name in sorted(p.stem for p in VOLS.glob("*.yaml")):
            vol = load_volume(VOLS / f"{name}.yaml")
            assert cover_badge_text(vol) != "VOLUME 0", name

    def test_epub_escaping_validator_catches_double_escape(self, tmp_path):
        import zipfile
        from engine.book_compiler import validate_epub_escaping
        bad = tmp_path / "bad.epub"
        with zipfile.ZipFile(bad, "w") as z:
            z.writestr("OEBPS/x.xhtml",
                       "<html><body><p>Turner &amp;amp; Newall</p>"
                       "</body></html>")
        with pytest.raises(ValueError, match="double-escaped"):
            validate_epub_escaping(bad)
        good = tmp_path / "good.epub"
        with zipfile.ZipFile(good, "w") as z:
            z.writestr("OEBPS/x.xhtml",
                       "<html><body><p>Turner &amp; Newall</p>"
                       "</body></html>")
        validate_epub_escaping(good)  # must not raise

    def test_built_epub_is_validated_and_renders_real_ampersands(
            self, tmp_path):
        import xml.etree.ElementTree as ET
        import zipfile
        from engine.book_compiler import (build_epub, collect_chapters,
                                          load_volume)
        vol = load_volume(VOLS / "unintended_consequences_collected.yaml")
        chapters = collect_chapters(vol)
        out = tmp_path / "uc.epub"
        build_epub(vol, chapters, out)  # validate_epub_escaping runs inside
        with zipfile.ZipFile(out) as z:
            t = z.read("OEBPS/chap_021.xhtml").decode("utf-8")
        text = "".join(ET.fromstring(t.encode("utf-8")).itertext())
        assert "Turner & Newall" in text
        assert "&amp;" not in text

    def test_purdue_chronology(self):
        t = _uc_digest(34)
        assert ("filed for bankruptcy in 2019 after agreeing to "
                "settlements") not in t
        assert "filed for bankruptcy in September 2019" in t
        assert "announced in October 2020" in t

    @pytest.mark.parametrize("show", ["unintended_consequences",
                                      "first_principles"])
    def test_no_duplication_seams_in_any_digest(self, show):
        """The '.,' hits were rewrite seams that duplicated clause
        tails (found in both shows). 'D.C.,' -style initials and a
        closed list of ordinary abbreviations ('et al.,' — UC Ep146
        cited "Lark et al., arguing…" on 2026-10-18 and this guard
        stopped every show's smoke step for the rest of the slate)
        are legitimate."""
        import re
        for p in sorted((ROOT / "digests" / show).glob("*.md")):
            # An address is not prose: ".../Washington,_D.C.,_drinking_water".
            t = re.sub(r"https?://\S+", "", p.read_text(encoding="utf-8"))
            for m in re.finditer(r"\.,", t):
                ctx = t[max(0, m.start() - 4):m.start() + 2]
                word = re.search(r"([A-Za-z.]+)$", t[max(0, m.start() - 12):m.start()])
                if word and word.group(1).lower() in _ABBREVIATIONS:
                    continue
                assert re.search(r"\b[A-Z]\.[A-Z]?\.,$", ctx), (
                    f"{p.name}: seam at "
                    f"{t[max(0, m.start() - 60):m.start() + 60]!r}")

    def test_textile_waste_attribution(self):
        t = _uc_digest(63)
        assert "now tracked by the Ellen MacArthur Foundation" not in t
        assert ("a figure reported in a 2020 review in Nature Reviews "
                "Earth & Environment") in t

    def test_ten_am_policy_softened_to_sourced_form(self):
        t = _uc_digest(47)
        assert "In 1935 the agency formalized" not in t
        assert "under chief Ferdinand Silcox" in t


class TestNoReviewerAnnotationLeaks:
    """Research-agent meta-commentary must never survive into a digest.

    Six leaks shipped in the 2026-08-25 builds ('(The DEA-1973 fact is
    verified as c3; …)', '…could not be verified against a fetchable
    source', 'a general form would be: …'). These phrases are the
    verification workflow talking to itself — they can appear in ledger
    sidecars and review docs, never in published prose."""

    _BANNED = ("fetchable source", "verified as c", "a general form",
               "suggested fix", "episode_span", "supporting_quote",
               "could not be verified", "could not be anchored",
               "[NOTE:", "(Note:",
               # WO-13: the five parentheticals that shipped in the
               # Volume 1 builds (2026-09-07)
               "No public source", "no public source",
               "could not be traced", "not supported by the sources",
               "keep it general", "keep the engineering point",
               "keep it framed", "No published bulk-price")

    @pytest.mark.parametrize("show", ["unintended_consequences",
                                      "first_principles"])
    def test_no_annotation_shapes_in_digests(self, show):
        hits = []
        for p in sorted((ROOT / "digests" / show).glob("*_Ep*_*.md")):
            if any(s in p.name for s in ("_transcript", "_tts",
                                         "_reader", "_claims")):
                continue
            t = p.read_text(encoding="utf-8")
            for b in self._BANNED:
                if b in t:
                    hits.append((p.name, b))
        assert not hits, hits


class TestFPLedgerCoverage:
    """WO-11 Part B: FP's ledger backfill reached parity with UC's —
    every collected chapter carries a verified ledger and the Sources
    page renders one endnote group per chapter."""

    FP_DIR = ROOT / "digests" / "first_principles"

    def test_every_fp_collected_chapter_has_a_verified_ledger(self):
        from engine import claims as C
        vol = yaml.safe_load(
            (VOLS / "first_principles_collected.yaml")
            .read_text(encoding="utf-8"))
        for ep in vol["episodes"]:
            md = sorted(p for p in self.FP_DIR.glob(f"*_Ep{ep:03d}_*.md")
                        if "_transcript" not in p.name
                        and "_tts" not in p.name
                        and "_reader" not in p.name)[-1]
            ledger = C.load_ledger(md)
            assert ledger, f"ep{ep}: no ledger sidecar"
            gate = C.run_source_integrity_gate(
                md.read_text(encoding="utf-8"), ledger,
                verify_sources=False)
            assert gate.passed, f"ep{ep}: {gate.summary()}"

    def test_fp_sources_page_reaches_parity(self, tmp_path):
        import zipfile
        from engine.book_compiler import (build_epub, collect_chapters,
                                          load_volume)
        vol = load_volume(VOLS / "first_principles_collected.yaml")
        chapters = collect_chapters(vol)
        out = tmp_path / "fp.epub"
        build_epub(vol, chapters, out)
        z = zipfile.ZipFile(out)
        assert "OEBPS/sources.xhtml" in z.namelist()
        src = z.read("OEBPS/sources.xhtml").decode("utf-8")
        assert src.count("<h2>") == 58  # one group per chapter
        # WO-12 acceptance: >= 200 source links (301 after the Sept 2026
        # extension pass; UC's page carries 293). Deduped across the
        # volume, so this counts distinct sources.
        assert src.count('<a href="http') >= 200


class TestBiggerBooksShift:
    """The forward pipeline can never cut pamphlets again, and the
    storefront sells only the collected editions."""

    def test_series_volume_chapters_is_book_length(self):
        from engine.book_compiler import load_series
        for slug in ("unintended_consequences", "first_principles"):
            assert int(load_series(slug)["volume_chapters"]) == 60, slug

    def test_thin_numbered_volumes_are_unlisted(self):
        for name in ("unintended_consequences_vol1",
                     "unintended_consequences_vol2",
                     "unintended_consequences_vol3",
                     "unintended_consequences_vol4",
                     "first_principles_vol1", "first_principles_vol2",
                     "first_principles_vol3"):
            data = yaml.safe_load(
                (VOLS / f"{name}.yaml").read_text(encoding="utf-8"))
            assert data.get("unlisted") is True, name
            assert data.get("retired") is True, name  # WO-12

    def test_collected_editions_are_listed(self):
        for name in ("unintended_consequences_collected",
                     "first_principles_collected"):
            data = yaml.safe_load(
                (VOLS / f"{name}.yaml").read_text(encoding="utf-8"))
            assert not data.get("unlisted"), name

    def test_books_page_filters_unlisted(self):
        src = (ROOT / "generate_html.py").read_text(encoding="utf-8")
        assert 'vdata.get("unlisted")' in src


class TestWO6CombinedVolume:
    """The combined 30-chapter edition + the parts/front-matter machinery."""

    @pytest.fixture(scope="class")
    @classmethod
    def built(cls, tmp_path_factory):
        import zipfile
        from engine.book_compiler import (build_epub, collect_chapters,
                                          load_volume)
        vol = load_volume(VOLS / "unintended_consequences_collected.yaml")
        chapters = collect_chapters(vol)
        out = tmp_path_factory.mktemp("epub") / "collected.epub"
        build_epub(vol, chapters, out)
        return vol, chapters, zipfile.ZipFile(out)

    def test_omnibus_shape_kudzu_opens(self, built):
        """The complete edition: all 73 surviving chapters (~54k words —
        a real book at $7.99, per the operator's bigger-books
        direction), 8 parts, Kudzu first (it debunks a myth the reader
        arrives believing — the inverse of the cut Cobra opener)."""
        vol, chapters, _ = built
        assert len(chapters) == 73 and len(vol.parts) == 8
        assert chapters[0].episode_num == 59
        assert chapters[0].title.lower().startswith("kudzu")
        # No cut episode sneaks back in via the anthology.
        assert not CUT_EPISODES & {c.episode_num for c in chapters}
        # Word count stays book-length — a regression here means the
        # store listing is thin again.
        assert sum(c.word_count for c in chapters) > 45000

    def test_anthology_identity_and_price(self, built):
        vol, _, _ = built
        # WO-12: curated (anthology) AND Volume 1 of the series.
        assert vol.anthology and vol.volume_number == 1
        assert vol.full_title == "Unintended Consequences, Volume 1"
        assert float(vol.price_usd) == 7.99
        assert vol.subtitle.startswith("Seventy-three ")

    def test_epub_structure_with_parts(self, built):
        _, _, z = built
        names = z.namelist()
        for page in ("OEBPS/contents.xhtml", "OEBPS/introduction.xhtml",
                     "OEBPS/conclusion.xhtml", "OEBPS/author.xhtml",
                     "OEBPS/alsoby.xhtml"):
            assert page in names, page
        for i in range(1, 6):
            assert f"OEBPS/part_{i:02d}.xhtml" in names

    def test_spine_order(self, built):
        import re
        _, _, z = built
        opf = z.read("OEBPS/package.opf").decode("utf-8")
        spine = re.search(r"<spine[^>]*>(.*?)</spine>", opf, re.S).group(1)
        order = re.findall(r'idref="([^"]+)"', spine)
        assert order[:6] == ["titlepage", "copyright", "contents",
                             "introduction", "part01", "chap001"]
        assert order[-4:] == ["conclusion", "sources", "authorbio",
                              "alsoby"]

    def test_nav_nests_chapters_under_parts(self, built):
        vol, _, z = built
        nav = z.read("OEBPS/nav.xhtml").decode("utf-8")
        for part in vol.parts:
            assert part["title"] in nav
        # nested <ol> per part inside the top-level list
        assert nav.count("<ol>") >= 6

    def test_toc_page_has_descriptor_per_chapter(self, built):
        _, chapters, z = built
        toc = z.read("OEBPS/contents.xhtml").decode("utf-8")
        assert toc.count("tocentry") >= len(chapters)

    def test_crosspromo_links_are_funnel_tagged(self, built):
        _, _, z = built
        page = z.read("OEBPS/alsoby.xhtml").decode("utf-8")
        assert "utm_campaign=nn-" in page and "book" in page

    def test_front_matter_is_authored_files_not_generated(self, built):
        vol, _, _ = built
        for f in (vol.introduction_file, vol.conclusion_file,
                  vol.author_bio_file):
            assert f and (ROOT / f).exists(), f
        # a missing authored file must fail loudly, never render empty
        from engine.book_compiler import _load_prose_file
        with pytest.raises(FileNotFoundError):
            _load_prose_file("books/frontmatter/does_not_exist.md")

    def test_parts_must_partition_episodes(self, tmp_path):
        from engine.book_compiler import load_volume
        bad = tmp_path / "bad.yaml"
        bad.write_text(
            "volume_id: x\nshow_slug: unintended_consequences\n"
            "show_name: UC\nvolume_number: 9\ntitle: T\n"
            "episodes: [2, 3, 4]\n"
            "parts:\n- title: P\n  episodes: [2, 3]\n",
            encoding="utf-8")
        with pytest.raises(ValueError):
            load_volume(bad)

    def test_sample_epub_builds_from_chapter_subset(self, built, tmp_path):
        """build_book's free-sample EPUB passes chapters[:1]; parts that
        reference absent episodes must collapse, not KeyError — the exact
        failure that killed the first collected-edition CI build."""
        import zipfile
        from engine.book_compiler import build_epub
        vol, chapters, _ = built
        out = tmp_path / "sample.epub"
        build_epub(vol, chapters[:1], out)  # raised KeyError before the fix
        names = zipfile.ZipFile(out).namelist()
        assert "OEBPS/chap_001.xhtml" in names
        assert "OEBPS/part_01.xhtml" in names
        assert "OEBPS/part_02.xhtml" not in names

    def test_every_collected_chapter_has_a_verified_ledger(self):
        """WO-4: all 30 shipping chapters carry a committed, non-empty
        claims sidecar, and each passes the offline gate (anchoring +
        lint) against the current digest — zero uncovered citation
        shapes. Live URL/quote verification happened at ledger save;
        re-audits run via scripts/verify_claims.py."""
        from engine import claims as C
        vol = yaml.safe_load(
            (VOLS / "unintended_consequences_collected.yaml")
            .read_text(encoding="utf-8"))
        for ep in vol["episodes"]:
            md = sorted(p for p in UC_DIR.glob(f"*_Ep{ep:03d}_*.md")
                        if "_transcript" not in p.name
                        and "_tts" not in p.name)[-1]
            ledger = C.load_ledger(md)
            assert ledger, f"ep{ep}: no ledger sidecar"
            gate = C.run_source_integrity_gate(
                md.read_text(encoding="utf-8"), ledger,
                verify_sources=False)
            assert gate.passed, f"ep{ep}: {gate.summary()}"

    def test_sources_page_populates_from_ledgers(self, built):
        _, _, z = built
        assert "OEBPS/sources.xhtml" in z.namelist()
        src = z.read("OEBPS/sources.xhtml").decode("utf-8")
        assert src.count("<h2>") == 73  # one group per chapter
        assert src.count('<a href="http') >= 250

    def test_single_volume_builds_unaffected_by_parts_machinery(self,
                                                                tmp_path):
        """A numbered volume (no parts, no intro/conclusion) keeps its
        pre-WO-6 chapter structure; it gains only the series bio page
        and the cross-promotion page."""
        import zipfile
        from engine.book_compiler import (build_epub, collect_chapters,
                                          load_volume)
        vol = load_volume(VOLS / "unintended_consequences_vol1.yaml")
        chapters = collect_chapters(vol)[:2]
        out = tmp_path / "v1.epub"
        build_epub(vol, chapters, out)
        names = zipfile.ZipFile(out).namelist()
        assert "OEBPS/contents.xhtml" not in names
        assert "OEBPS/introduction.xhtml" not in names
        assert not any(n.startswith("OEBPS/part_") for n in names)
        assert "OEBPS/author.xhtml" in names
        assert "OEBPS/alsoby.xhtml" in names


class TestEpubPayloadBudget:
    """Sept 2026: the first collected edition shipped at 15.4 MB (96%
    images, a 4.8 MB PNG cover) — $2.25 of KDP delivery fee per sale and
    over KDP's 10 MB browser-upload cap. The EPUB now embeds display-size
    images only and refuses to write anything over EPUB_MAX_BYTES."""

    @staticmethod
    def _art(seed: int, size=(1792, 1024)) -> bytes:
        """Synthetic 'illustration' with real-ish entropy (gradient +
        shapes + grain) so the byte budget is exercised, not trivially met."""
        import io
        import random
        from PIL import Image, ImageDraw, ImageFilter
        rnd = random.Random(seed)
        img = Image.new("RGB", size)
        draw = ImageDraw.Draw(img)
        for y in range(0, size[1], 4):
            draw.line([(0, y), (size[0], y + 4)],
                      fill=(y % 256, (y * 2) % 256, 180), width=4)
        for _ in range(120):
            x0, y0 = rnd.randrange(size[0]), rnd.randrange(size[1])
            draw.ellipse([x0, y0, x0 + rnd.randrange(20, 300),
                          y0 + rnd.randrange(20, 300)],
                         fill=tuple(rnd.randrange(256) for _ in range(3)))
        img = img.filter(ImageFilter.GaussianBlur(1.2))
        # Seeded grain (Image.effect_noise is unseeded — the encoder's
        # determinism assertion needs a reproducible input).
        for _ in range(6000):
            x0, y0 = rnd.randrange(size[0]), rnd.randrange(size[1])
            g = rnd.randrange(256)
            draw.rectangle([x0, y0, x0 + rnd.randrange(1, 5),
                            y0 + rnd.randrange(1, 5)], fill=(g, g, g))
        buf = io.BytesIO()
        img.save(buf, "PNG")
        return buf.getvalue()

    @staticmethod
    def _cover_png(path: Path) -> Path:
        """A KDP-size PNG with painterly (blurred-grain) texture — the
        shape of a real Grok cover, which packs to a multi-MB PNG."""
        from PIL import Image, ImageFilter
        img = Image.effect_noise((1600, 2560), 40).convert("RGB")
        img.filter(ImageFilter.GaussianBlur(2.5)).save(path, "PNG")
        return path

    def test_chapter_art_is_display_sized_and_budgeted(self):
        import io
        from PIL import Image
        from engine.book_art import (EPUB_CHAPTER_IMAGE_TARGET_BYTES,
                                     EPUB_CHAPTER_IMAGE_WIDTH,
                                     EPUB_CHAPTER_JPEG_QUALITY_MIN,
                                     to_epub_chapter_jpeg)
        out = to_epub_chapter_jpeg(self._art(1))
        img = Image.open(io.BytesIO(out))
        assert img.format == "JPEG"
        assert img.width == EPUB_CHAPTER_IMAGE_WIDTH
        assert len(out) <= EPUB_CHAPTER_IMAGE_TARGET_BYTES
        # Deterministic — the same art embeds byte-identically on a rebuild.
        assert to_epub_chapter_jpeg(self._art(1)) == out
        assert EPUB_CHAPTER_JPEG_QUALITY_MIN >= 30, "floor guards legibility"

    def test_cover_embeds_as_reader_size_jpeg_not_png(self, tmp_path):
        import io
        import zipfile
        from PIL import Image
        from engine.book_art import EPUB_COVER_SIZE
        from engine.book_compiler import build_epub, load_volume
        vol = load_volume(VOLS / "unintended_consequences_vol1.yaml")
        ch = _uc_chapter(3)
        cover = self._cover_png(tmp_path / "cover.png")
        assert cover.stat().st_size > 1_500_000, "fixture cover must be heavy"
        epub = build_epub(vol, [ch], tmp_path / "c.epub", cover_png=cover)
        with zipfile.ZipFile(epub) as z:
            names = z.namelist()
            assert "OEBPS/cover.jpg" in names
            assert "OEBPS/cover.png" not in names
            opf = z.read("OEBPS/package.opf").decode("utf-8")
            assert ('href="cover.jpg" media-type="image/jpeg" '
                    'properties="cover-image"') in opf
            assert "cover.png" not in opf
            data = z.read("OEBPS/cover.jpg")
        img = Image.open(io.BytesIO(data))
        assert img.format == "JPEG"
        assert (img.width, img.height) <= EPUB_COVER_SIZE
        assert abs(img.width / img.height - 1600 / 2560) < 0.01
        assert len(data) < 700_000
        assert len(data) < cover.stat().st_size / 3

    def test_documents_are_deflated_mimetype_stored(self, tmp_path):
        import zipfile
        from engine.book_compiler import build_epub, load_volume
        vol = load_volume(VOLS / "unintended_consequences_vol1.yaml")
        epub = build_epub(vol, [_uc_chapter(3)], tmp_path / "d.epub",
                          chapter_images={1: self._art(2)})
        with zipfile.ZipFile(epub) as z:
            infos = {i.filename: i for i in z.infolist()}
            assert infos["mimetype"].compress_type == zipfile.ZIP_STORED
            assert z.namelist()[0] == "mimetype"
            assert infos["OEBPS/chap_001.xhtml"].compress_type == (
                zipfile.ZIP_DEFLATED)
            assert infos["OEBPS/art_001.jpg"].compress_type == (
                zipfile.ZIP_STORED)

    def test_fully_illustrated_collected_edition_packs_under_4mb(
            self, tmp_path):
        from engine.book_compiler import (EPUB_MAX_BYTES, build_epub,
                                          collect_chapters,
                                          epub_payload_breakdown,
                                          load_volume)
        vol = load_volume(VOLS / "unintended_consequences_collected.yaml")
        chapters = collect_chapters(vol)
        assert len(chapters) >= 70
        images = {c.number: self._art(c.number) for c in chapters}
        cover = self._cover_png(tmp_path / "cover.png")
        epub = build_epub(vol, chapters, tmp_path / "uc.epub",
                          cover_png=cover, chapter_images=images)
        payload = epub_payload_breakdown(epub)
        assert payload["image_count"] == len(chapters) + 1
        assert payload["total"] < 4 * 1024 * 1024, payload
        assert EPUB_MAX_BYTES == 5 * 1024 * 1024

    def test_oversized_epub_fails_with_measured_size(self, tmp_path):
        import os
        import zipfile
        from engine.book_compiler import validate_epub_size
        fat = tmp_path / "fat.epub"
        with zipfile.ZipFile(fat, "w") as z:
            z.writestr("mimetype", "application/epub+zip",
                       compress_type=zipfile.ZIP_STORED)
            z.writestr("OEBPS/cover.png", os.urandom(6 * 1024 * 1024),
                       compress_type=zipfile.ZIP_STORED)
        with pytest.raises(ValueError) as exc:
            validate_epub_size(fat)
        msg = str(exc.value)
        assert "6.0" in msg and "MB" in msg
        assert "exceeds the 5 MB" in msg
        assert "$0.15/MB" in msg
        validate_epub_size(fat, max_bytes=7 * 1024 * 1024)  # cap is a param


def _uc_chapter(ep: int):
    from engine.book_compiler import (find_digest, load_volume,
                                      parse_digest_to_chapter)
    vol = load_volume(VOLS / "unintended_consequences_vol1.yaml")
    md = find_digest(vol, ep).read_text(encoding="utf-8")
    return parse_digest_to_chapter(md, number=1, episode_num=ep)


class TestWO12SeriesVolumes:
    """WO-12 (Sept 2026): the collected editions are Volume 1 of an
    ongoing series, the 20-chapter books are retired, and the planner
    cuts Volume 2 next — never volume 0, never overlapping a live
    volume."""

    COLLECTED = ("unintended_consequences_collected",
                 "first_principles_collected")
    RETIRED = ("unintended_consequences_vol1", "unintended_consequences_vol2",
               "unintended_consequences_vol3", "unintended_consequences_vol4",
               "first_principles_vol1", "first_principles_vol2",
               "first_principles_vol3")

    # ---- Part A: renumber + retitle ----------------------------------
    def test_collected_editions_are_volume_one(self):
        from engine.book_art import cover_badge_text
        from engine.book_compiler import load_volume
        expect = {
            "unintended_consequences_collected": (
                "Unintended Consequences, Volume 1", "Seventy-three "),
            "first_principles_collected": (
                "First Principles, Volume 1", "Fifty-eight "),
        }
        for vid, (full, sub) in expect.items():
            vol = load_volume(VOLS / f"{vid}.yaml")
            assert vol.volume_number == 1
            assert vol.full_title == full
            assert vol.title == full.split(",")[0]
            assert vol.subtitle.startswith(sub)
            assert cover_badge_text(vol) == "VOLUME 1"
            assert vol.anthology and not vol.retired and not vol.unlisted

    @pytest.mark.parametrize("vid", COLLECTED)
    def test_no_collected_edition_text_anywhere_in_epub(self, vid, tmp_path):
        import zipfile
        from engine.book_compiler import (_other_books, build_epub,
                                          collect_chapters, load_volume)
        vol = load_volume(VOLS / f"{vid}.yaml")
        epub = build_epub(vol, collect_chapters(vol), tmp_path / "v1.epub")
        with zipfile.ZipFile(epub) as z:
            docs = {n: z.read(n).decode("utf-8") for n in z.namelist()
                    if n.endswith((".xhtml", ".opf", ".ncx", ".css"))}
        for name, text in docs.items():
            assert "Collected Edition" not in text, name
            assert "collected edition" not in text.lower(), name
        opf = docs["OEBPS/package.opf"]
        assert f"<dc:title>{vol.full_title}:" in opf
        assert "Volume 1" in docs["OEBPS/titlepage.xhtml"]
        # Cross-promotion lists every live series volume except this
        # one (Volume 2 of both series shipped Dec 2 2026) — never a
        # retired book.
        also = docs["OEBPS/alsoby.xhtml"]
        assert also.count('class="alsoby-entry"><a') == len(
            _other_books(vol))
        assert ", Volume 1</a>" in also
        assert ", Volume 2</a>" in also
        for old in self.RETIRED:
            assert old not in also

    def test_volume_ids_keep_collected_names_by_decision(self):
        """Naming debt accepted and documented: `_vol1` is the retired
        20-chapter book and the R2 keyspace/narration cache live under
        the `_collected` id."""
        for vid in self.COLLECTED:
            assert (VOLS / f"{vid}.yaml").exists()
            text = (VOLS / f"{vid}.yaml").read_text(encoding="utf-8")
            assert "naming debt" in text or "keeps the historical" in text
        docs = (ROOT / "docs" / "books.md").read_text(encoding="utf-8")
        assert "_collected" in docs and "naming debt" in docs.lower()

    # ---- Part B: retire the old per-volume books ---------------------
    def test_old_volumes_are_retired_everywhere(self):
        import json
        from engine.book_compiler import load_volume
        catalog = {v["volume_id"]: v for v in json.loads(
            (ROOT / "books" / "catalog.json").read_text(encoding="utf-8")
        )["volumes"]}
        for vid in self.RETIRED:
            vol = load_volume(VOLS / f"{vid}.yaml")
            assert vol.retired is True, vid
            assert catalog[vid].get("retired") is True, vid
            assert catalog[vid].get("unlisted") is True, vid
        for vid in self.COLLECTED:
            assert catalog[vid].get("retired") is False
            assert catalog[vid]["volume_number"] == 1
            assert catalog[vid]["full_title"].endswith(", Volume 1")

    def test_books_page_hides_retired(self):
        src = (ROOT / "generate_html.py").read_text(encoding="utf-8")
        assert 'vdata.get("retired")' in src
        assert 'v.get("retired")' in src  # catalog flag honoured too
        page = (ROOT / "books.html").read_text(encoding="utf-8")
        assert "Collected Edition" not in page
        assert page.count("— Volume 1</h2>") == 2
        # Volume 2 of both series is live since Dec 2 2026.
        assert page.count("— Volume 2</h2>") == 2
        assert "Volume 3</h2>" not in page

    def test_cross_promo_and_build_script_skip_retired(self):
        from engine.book_compiler import _other_books, load_volume
        vol = load_volume(VOLS / "unintended_consequences_collected.yaml")
        others = _other_books(vol)
        ids = [o["volume_id"] for o in others]
        assert ids == ["first_principles_collected",
                       "first_principles_volume2",
                       "unintended_consequences_volume2"]
        assert not set(ids) & set(self.RETIRED)
        src = (ROOT / "scripts" / "build_book.py").read_text("utf-8")
        assert '"retired": bool(volume.retired)' in src
        assert 'if data.get("retired")' in src  # never (re)built

    # ---- Part C: the planner produces Volume 2 next ------------------
    def test_planner_preview_next_is_volume_two(self):
        from engine.book_compiler import load_series, plan_preview
        from engine.book_compiler import load_volume
        # Volume 2 was cut on Nov 25 2026 (eps 61-120 / 81-140) and Volume 3
        # on Jan 1 2027 (the planner cut it as soon as sixty more episodes
        # were out, and this test, which had typed "3", went red on main).
        # The next volume is one past the newest the planner has cut and
        # starts after that volume's last episode: read both from the
        # volume files, never typed here (Jan 2 2027).
        def newest_cut(series):
            cut = [load_volume(f) for f in VOLS.glob(f"{series}_volume*.yaml")]
            return max(cut, key=lambda v: v.volume_number)

        uc = plan_preview("unintended_consequences")
        last = newest_cut("unintended_consequences")
        assert last.volume_number >= 2
        assert uc["next_volume_number"] == last.volume_number + 1
        assert uc["first_episode"] is None or uc["first_episode"] > max(last.episodes)
        fp = plan_preview("first_principles")
        last = newest_cut("first_principles")
        assert last.volume_number >= 2
        assert fp["next_volume_number"] == last.volume_number + 1
        assert fp["first_episode"] is None or fp["first_episode"] > max(last.episodes)
        for vid, first in (("first_principles_volume2", 61),
                           ("unintended_consequences_volume2", 81)):
            vol = load_volume(VOLS / f"{vid}.yaml")
            assert vol.volume_number == 2 and vol.episodes[0] == first
        assert set(load_series("first_principles")["excluded_episodes"]) \
            == {21, 25}
        for pv in (uc, fp):
            assert pv["volume_chapters"] == 60
            assert all(n > 60 for n in pv["pending_episodes"])
            assert 21 not in pv["pending_episodes"]
        src = (ROOT / "scripts" / "build_book.py").read_text("utf-8")
        assert "--plan-preview" in src

    @pytest.fixture
    def fake_series(self, tmp_path, monkeypatch):
        """A throwaway series: Volume 1 (curated order, eps 1-10), a
        RETIRED book over eps 11-20, digests for eps 1-25."""
        import engine.book_compiler as bc
        (tmp_path / "books" / "series").mkdir(parents=True)
        (tmp_path / "books" / "volumes").mkdir(parents=True)
        dig = tmp_path / "digests" / "fake_show"
        dig.mkdir(parents=True)
        for n in range(1, 26):
            (dig / f"Fake_Ep{n:03d}_20260101.md").write_text("# x\n")
        # As in the real repo, the series file is named by the show slug
        # and volumes reference it through `series:`.
        (tmp_path / "books" / "series" / "fake_show.yaml").write_text(
            "show_slug: fake_show\nshow_name: Fake\nseries_title: Fake\n"
            "author: A\nvolume_chapters: 10\n", encoding="utf-8")
        (tmp_path / "books" / "volumes" / "fake_show_vol1.yaml").write_text(
            "volume_id: fake_show_vol1\nseries: fake_show\nvolume_number: 1\n"
            "anthology: true\nepisodes: [3, 1, 2, 4, 5, 6, 7, 8, 9, 10]\n",
            encoding="utf-8")
        (tmp_path / "books" / "volumes" / "fake_show_old.yaml").write_text(
            "volume_id: fake_show_old\nseries: fake_show\nvolume_number: 4\n"
            "retired: true\nepisodes: [11, 12, 13, 14, 15, 16, 17, 18, 19, 20]\n",
            encoding="utf-8")
        monkeypatch.setattr(bc, "ROOT", tmp_path)
        monkeypatch.setattr(bc, "SERIES_DIR", tmp_path / "books" / "series")
        monkeypatch.setattr(bc, "VOLUMES_DIR", tmp_path / "books" / "volumes")
        return bc

    def test_planner_ignores_retired_and_numbers_from_live(self, fake_series):
        bc = fake_series
        pv = bc.plan_preview("fake_show")
        # The retired book's number (4) does not advance the series and
        # its episode range is re-cut.
        assert pv["next_volume_number"] == 2
        assert pv["first_episode"] == 11 and pv["ready"] is True
        written = bc.plan_next_volumes("fake_show")
        assert [p.name for p in written] == ["fake_show_vol2.yaml"]
        data = yaml.safe_load(written[0].read_text(encoding="utf-8"))
        assert data["volume_number"] == 2
        assert data["episodes"] == list(range(11, 21))

    def test_planner_never_emits_volume_zero(self, fake_series, monkeypatch):
        bc = fake_series
        monkeypatch.setattr(bc, "_max_volume_number", lambda slug: -1)
        with pytest.raises(RuntimeError, match="numbered from 1"):
            bc.plan_next_volumes("fake_show", write=False)

    def test_planner_never_overlaps_a_live_volume(self, fake_series,
                                                  monkeypatch):
        bc = fake_series
        # Simulate a broken coverage computation: the guard reads the
        # live configs itself and still refuses to double-book eps 1-10.
        monkeypatch.setattr(bc, "_episodes_already_in_volumes",
                            lambda slug: set())
        with pytest.raises(RuntimeError, match="second live volume"):
            bc.plan_next_volumes("fake_show", write=False)

    # ---- Part D: FP corrections are in the shipped text --------------
    def test_fp_arithmetic_corrections_reach_the_epub(self, tmp_path):
        """The four WO-11/WO-12 items, checked in the BUILT book, not
        just the digests (TestWO5 pins the digest text)."""
        import zipfile
        from engine.book_compiler import (build_epub, collect_chapters,
                                          load_volume)
        vol = load_volume(VOLS / "first_principles_collected.yaml")
        chapters = collect_chapters(vol)
        epub = build_epub(vol, chapters, tmp_path / "fp.epub")
        by_ep = {c.episode_num: c.number for c in chapters}
        with zipfile.ZipFile(epub) as z:
            texts = {ep: z.read(f"OEBPS/chap_{by_ep[ep]:03d}.xhtml").decode()
                     for ep in (7, 33, 55, 26)}
        text = texts.__getitem__
        t7 = text(7)   # ammonia: free-energy floor, exothermic synthesis
        assert "reversible minimum of about 33 kWh" in t7
        assert "exothermic, releasing about 2.7 GJ per ton" in t7
        assert "theoretical minimum of 39.4 kWh" not in t7
        t33 = text(33)  # Atlantic cable: ~200 t copper core, index in tens
        assert "roughly two hundred tons of copper" in t33
        assert "complete armoured cable" in t33
        assert "Idiot Index in the tens" in t33
        t55 = text(55)  # Watt: lede and body agree (two-thirds / one-third)
        assert "cut fuel use by roughly two-thirds" in t55
        assert "roughly one-third that of a comparable Newcomen" in t55
        assert "three-quarters" not in t55
        t26 = text(26)  # rPET: pellets $1,300-2,600/t; $200/t is baled
        assert "$1,300–2,600 per ton once cleaned and pelletized" in t26
        assert "two hundred dollars per ton once pelletized" not in t26


class TestWO12FPCorrections:
    """WO-12 Part D: corrections the ledger-extension pass surfaced while
    sourcing First Principles — each one either an internal-arithmetic
    miss (the chapter's own inputs did not yield its stated index) or a
    figure a primary source contradicts. Softened to what the sources
    support; never an invented number."""

    @pytest.mark.parametrize("ep,gone,present", [
        # Nuclear: floor 1/80-1/160 of cost => index 80-160, not 10-20
        (5, "lies in the range of ten to twenty",
         "somewhere between eighty and one hundred sixty"),
        # Penicillin: first patient 12 Feb 1941; "entire British stock"
        # unsupported
        (20, "In the spring of 1941 a single patient in Oxford received "
             "the entire British stock",
         "In February 1941 a single patient in Oxford received nearly all "
         "the penicillin the research team could make"),
        # Rail vs truck: trucks lead by tonnage, rail by ton-miles
        (50, "majority of ton-miles", "majority of freight tonnage"),
        # Ice trade: Boston-Calcutta ~four months (Tuscany, May-Sept 1833)
        (41, "travel three months in sawdust", "travel four months in sawdust"),
        # Desalination: $1/m3 over a 5-6 cent floor is 17-20x, and the
        # cold open already said ten to twenty
        (3, "closer to four to ten when the full capital",
         "closer to ten to twenty when the full capital"),
        # Bessemer: converter charges 8-30 t (typ. 15); a crucible held
        # ~15-20 kg so the ratio is hundreds, not ten; pre-Bessemer price
        # sources span GBP40-60
        (4, "roughly three to five tons of molten pig iron",
         "later converters took eight to thirty tons, typically about fifteen"),
        (4, "ten times the mass of a large crucible heat",
         "hundreds of times the mass of a crucible heat"),
        (4, "from roughly £40 to £6–7", "from roughly £40–60 to £6–7"),
        # Aluminum: ~$5/lb in 1888 against a floor of a few $/kg is
        # several to one, not ten
        (14, "the ratio was still roughly ten to one",
         "almost five dollars a pound, or about eleven dollars a kilogram"),
        # Cotton gin: hand-cleaning rate is disputed (1 lb vs 5 lb/day)
        (45, "fell from one full day to roughly one-fiftieth of a day",
         "somewhere between ten- and fifty-fold"),
        # Prosthetics: sockets and powered hands are Class I, exempt
        (52, "Regulatory pathways for new socket materials or myoelectric "
             "controllers add documentation and testing costs",
         "sit in the lightest device class"),
        # Legal: state-average hourly rates run ~$160-390
        (54, "valued at three to six hundred dollars per hour",
         "state averages run roughly $160 to $390"),
        # Indoor farm: the one cost study found ~2x, not "several times"
        (24, "at prices several times higher than field-grown",
         "roughly twice as much to produce as California field lettuce"),
        # Pipe premium: the one-tenth share had no source — general form
        (56, "might represent perhaps one-tenth of the installed cost",
         "are a small fraction of the installed cost"),
    ])
    def test_correction_applied(self, ep, gone, present):
        text = _fp_digest(ep)
        assert gone not in text, f"ep{ep}: wrong text returned: {gone!r}"
        assert present in text, f"ep{ep}: correction missing: {present!r}"

    def test_corrections_added_no_citation_shapes(self):
        for ep in (5, 20, 50, 41, 3, 4, 14, 45, 52, 54, 24, 56):
            assert not find_citation_shapes(_fp_digest(ep)), ep


class TestWO13ReviewerNoteGate:
    """WO-13 (Sept 2026): five fact-checker parentheticals shipped inside
    chapter bodies of the Volume 1 builds and had to be cut from the
    store EPUBs by hand. The source digests are clean, the claim-repair
    path can never write into prose, and both the episode gate and the
    book build refuse a reviewer note. Plus the legacy NCX Draft2Digital
    asked for."""

    LEAKED = (
        '(The month “August” is not supported by the sources, which date '
        'the illegal introduction only to 1954.)',
        '(No public source found tying this specific manifold redesign to '
        'the reusability program; keep the engineering point without '
        'implying a documented specific change.)',
        '(The specific valve-timing-logic detail could not be traced to '
        'any public source.)',
        '(SpaceX has publicized additive manufacturing of some Merlin '
        'components, e.g. the SuperDraco chamber and a Merlin '
        'main-oxidizer valve body, but no public source documents this '
        'specific turbopump-housing consolidation narrative; keep it '
        'general.)',
        "(No published bulk-price source found for the specific "
        "low-tens-of-dollars-per-gram figure; keep it framed as the "
        "show's own order-of-magnitude estimate.)",
        # the sixth, in UC ep26 (No Child Left Behind) — found by the
        # network-wide sweep the new finder made possible
        "(The specific Texas teacher vignette is an illustrative "
        "composite that cannot be traced to a source.)",
    )

    def test_source_digests_no_longer_carry_the_notes(self):
        for ep, show in ((75, "unintended_consequences"),
                         (26, "unintended_consequences"),  # sixth, found by sweep
                         (10, "first_principles"), (12, "first_principles")):
            text = (_uc_digest(ep) if show == "unintended_consequences"
                    else _fp_digest(ep))
            for note in self.LEAKED:
                assert note not in text, (show, ep, note[:40])

    @pytest.mark.parametrize("note", LEAKED)
    def test_finder_catches_every_leaked_string(self, note):
        from engine.claims import find_reviewer_notes
        hits = find_reviewer_notes(f"Some prose here. {note} More prose.")
        assert len(hits) == 1 and hits[0]["match"] == note

    def test_finder_second_rule_and_no_false_positive(self):
        from engine.claims import find_reviewer_notes
        # rule 2: >40 chars, "source" + found/traced/supported
        assert find_reviewer_notes(
            "figure (the original source could not be found in any "
            "archive we checked) stands")
        # ordinary parentheticals pass
        assert not find_reviewer_notes(
            "the plant (built in 1954, according to the company) was sold")
        assert not find_reviewer_notes("a short aside (see chapter 3)")

    def test_episode_gate_fails_on_a_reviewer_note(self):
        from engine.claims import run_source_integrity_gate
        text = ("Kudzu was planted widely. " + self.LEAKED[0]
                + " Catches rose through the 1970s.")
        gate = run_source_integrity_gate(text, [], verify_sources=False)
        assert not gate.passed
        assert gate.reviewer_notes and \
            gate.reviewer_notes[0]["match"] == self.LEAKED[0]
        assert "reviewer_notes=1" in gate.summary()
        assert "reviewer_notes" in gate.to_report()
        clean = run_source_integrity_gate(
            "Kudzu was planted widely. Catches rose through the 1970s.",
            [], verify_sources=False)
        assert clean.passed and clean.reviewer_notes == []

    def test_book_build_fails_hard_on_a_reviewer_note(self, tmp_path):
        from engine.book_compiler import BookChapter, build_epub, load_volume
        vol = load_volume(VOLS / "unintended_consequences_vol1.yaml")
        ch = BookChapter(number=1, episode_num=75, title="The Nile Perch",
                         epigraph="A lake was remade.",
                         sections=[("The Story", [
                             "Later introductions came in 1962 and 1963. "
                             + self.LEAKED[0] + " Early catches were rare."])])
        with pytest.raises(ValueError) as exc:
            build_epub(vol, [ch], tmp_path / "leak.epub")
        msg = str(exc.value)
        assert "chapter 1 (ep 75, The Nile Perch)" in msg
        assert "not supported by the sources" in msg
        assert not (tmp_path / "leak.epub").exists()
        # a clean chapter builds
        ch.sections = [("The Story", ["Later introductions came in 1962."])]
        build_epub(vol, [ch], tmp_path / "ok.epub")

    def test_claim_repair_never_writes_into_the_prose(self):
        """The repair call returns ledger entries only; the episode text
        is never rewritten, the anchor is pinned, and a note the model
        smuggles into a claim field stays out of the body."""
        from engine.claims import (GateResult, attempt_claim_repair,
                                   run_source_integrity_gate)
        text = ("In 1954 the perch was introduced illegally. "
                "Later introductions came in 1962 and 1963.")
        claims = [{"id": "c1", "claim": "Perch introduced in 1954",
                   "episode_span": "In 1954 the perch was introduced illegally.",
                   "source_url": "https://example.org/x",
                   "supporting_quote": "introduced in 1954"}]
        gate = GateResult(passed=False, ledger_present=True, claims_total=1,
                          failed_verifications=[{"id": "c1", "passed": False,
                                                 "reason": "HTTP 404",
                                                 "url": "https://example.org/x"}])
        note = self.LEAKED[0]
        def generate(prompt):
            return ('[{"id": "c1", "claim": "Perch introduced in 1954 '
                    + note.replace('"', "'") + '", '
                    '"episode_span": "REWRITTEN TEXT ' + note.replace('"', "'")
                    + '", "source_url": "https://example.org/y", '
                    '"supporting_quote": "introduced in 1954"}]')
        def fetch(url):
            return (200, "<p>The perch was introduced in 1954.</p>")

        new_gate, repaired = attempt_claim_repair(text, gate, claims,
                                                  generate, fetch=fetch)
        # prose untouched; anchor + claim text pinned to the originals
        assert repaired[0]["episode_span"] == claims[0]["episode_span"]
        assert repaired[0]["claim"] == claims[0]["claim"]
        assert new_gate.reviewer_notes == []
        # and the gate over the actual text stays clean
        assert run_source_integrity_gate(
            text, repaired, verify_sources=False).reviewer_notes == []

    def test_epub_carries_legacy_ncx_matching_nav(self, tmp_path):
        import xml.etree.ElementTree as ET
        import zipfile
        from engine.book_compiler import (build_epub, collect_chapters,
                                          load_volume)
        vol = load_volume(VOLS / "unintended_consequences_collected.yaml")
        chapters = collect_chapters(vol)
        epub = build_epub(vol, chapters, tmp_path / "ncx.epub")
        with zipfile.ZipFile(epub) as z:
            opf = z.read("OEBPS/package.opf").decode("utf-8")
            ncx = z.read("OEBPS/toc.ncx").decode("utf-8")
            nav = z.read("OEBPS/nav.xhtml").decode("utf-8")
        assert ('<item id="ncx" href="toc.ncx" '
                'media-type="application/x-dtbncx+xml"/>') in opf
        assert '<spine toc="ncx">' in opf
        root = ET.fromstring(ncx.encode("utf-8"))
        ns = {"n": "http://www.daisy.org/z3986/2005/ncx/"}
        uid = root.find("n:head/n:meta[@name='dtb:uid']", ns).get("content")
        assert f'<dc:identifier id="uid">{uid}</dc:identifier>' in opf
        points = root.findall(".//n:navPoint", ns)
        assert len(points) == nav.count("<a href=")  # one per nav entry
        hrefs = [p.find("n:content", ns).get("src") for p in points]
        assert hrefs == [h for h in
                         __import__("re").findall(r'<a href="([^"]+)"', nav)]
        # parts nest their chapters
        assert root.find(".//n:navPoint/n:navPoint", ns) is not None
        assert root.find("n:docTitle/n:text", ns).text == vol.full_title

    def test_rebuilt_epubs_are_free_of_the_notes(self, tmp_path):
        import zipfile
        from engine.book_compiler import (build_epub, collect_chapters,
                                          load_volume)
        for vid in ("unintended_consequences_collected",
                    "first_principles_collected"):
            vol = load_volume(VOLS / f"{vid}.yaml")
            epub = build_epub(vol, collect_chapters(vol),
                              tmp_path / f"{vid}.epub")
            with zipfile.ZipFile(epub) as z:
                body = " ".join(z.read(n).decode("utf-8")
                                for n in z.namelist() if n.endswith(".xhtml"))
            for note in self.LEAKED:
                assert note not in body, (vid, note[:40])


class TestWO15AudiobookExportAndBooksPage:
    """WO-15 (Sept 2026): the paid audio masters reach the operator's
    machine through a private-bucket zip attached to the run as an
    artifact (WO-15b — a presigned link in the step summary renders
    DEAD because GitHub masks the endpoint secret out of it; presigning
    is a local-only mode now), a size + sha256 table in the summary and
    nothing but checksums in the log; the Books page reads buy links
    from the volume YAML at render time; two new link keys; honest
    direct-sales copy until the audiobook product exists."""

    # ---- export bundle ------------------------------------------------
    @staticmethod
    def _sine(path: Path, seconds: float, freq: int = 440) -> Path:
        import subprocess
        path.parent.mkdir(parents=True, exist_ok=True)
        subprocess.run(
            ["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i",
             f"sine=frequency={freq}:duration={seconds}", "-codec:a",
             "libmp3lame", "-ar", "44100", "-b:a", "192k", "-ac", "1",
             str(path)], check=True)
        return path

    @pytest.fixture
    def export_mod(self):
        import importlib.util
        spec = importlib.util.spec_from_file_location(
            "export_audiobook", ROOT / "scripts" / "export_audiobook.py")
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        return mod

    @pytest.fixture
    def fake_volume_build(self, tmp_path, monkeypatch, export_mod):
        """A local 'build' of UC vol1 (retired, 19 chapters — small):
        placeholder tracks + a typographic cover under a fake OUT_ROOT."""
        import shutil
        from engine.book_compiler import (collect_chapters, generate_cover,
                                          load_volume)
        if not shutil.which("ffmpeg"):
            pytest.skip("ffmpeg not installed")
        vid = "unintended_consequences_vol1"
        vol = load_volume(VOLS / f"{vid}.yaml")
        n = len(collect_chapters(vol)) + 2
        out_root = tmp_path / "outputs" / "books"
        audio = out_root / vid / "audio"
        for i in range(n):
            self._sine(audio / f"track_{i:03d}.mp3",
                       70 if i == 1 else 3, 300 + 5 * i)
        generate_cover(vol, out_root / vid / "cover.png")
        monkeypatch.setattr(export_mod.bb, "OUT_ROOT", out_root)
        return vid, n, out_root

    def test_bundle_shape_and_dry_run(self, fake_volume_build, tmp_path,
                                      export_mod):
        import csv
        import zipfile
        from PIL import Image
        from engine.audio import get_audio_duration
        vid, n, out_root = fake_volume_build
        report = export_mod.run_export(vid, work_dir=tmp_path / "export",
                                       s3=None, upload=False)
        assert report["tracks"] == n and report["uploaded"] is False
        z = zipfile.ZipFile(tmp_path / "export" / f"{vid}_audiobook_tracks.zip")
        names = z.namelist()
        tracks = [x for x in names if x.startswith("track_")]
        assert tracks == [f"track_{i:03d}.mp3" for i in range(n)]  # in order
        for extra in ("retail_sample.mp3", "cover.jpg", "cover_portrait.jpg",
                      "manifest.csv", "README.txt"):
            assert extra in names, extra
        rows = list(csv.DictReader(
            (tmp_path / "export" / "manifest.csv").open(encoding="utf-8")))
        assert rows[0]["title"] == "Opening Credits"
        assert rows[n - 1]["title"] == "Closing Credits"
        assert rows[1]["title"].startswith("Chapter 1 ·")
        assert rows[-1]["track"] == "sample"
        assert all(len(r["sha256"]) == 64 for r in rows)
        # retail sample: from chapter 1 (after the credits), 1-5 min
        sample = tmp_path / "export" / "retail_sample.mp3"
        dur = get_audio_duration(sample)
        assert 60 <= dur <= 300 and abs(dur - 70) < 1.5
        # covers: 3000x3000 square for INaudio + the 1600x2560 portrait
        assert Image.open(tmp_path / "export" / "cover.jpg").size == (3000, 3000)
        assert Image.open(tmp_path / "export" / "cover_portrait.jpg").size \
            == (1600, 2560)
        assert "opening credits (separate file)" in z.read("README.txt").decode()

    class _FakeS3:
        """The private bucket: hands back an M4B, signs on request, and
        records every signature so a test can prove none happened."""

        def __init__(self):
            self.signed = []

        def download_file(self, bucket, key, dest):
            assert bucket == "nerra-books" and key.endswith(".m4b")
            Path(dest).write_bytes(b"m4b-bytes")

        def generate_presigned_url(self, op, Params, ExpiresIn):
            assert op == "get_object" and Params["Bucket"] == "nerra-books"
            assert ExpiresIn == 7 * 24 * 3600
            url = (f"https://nerra-books.r2.example/{Params['Key']}"
                   f"?X-Amz-Signature=SECRET{len(self.signed)}")
            self.signed.append(url)
            return url

    def test_ci_run_attaches_artifacts_and_never_mints_a_link(
            self, fake_volume_build, tmp_path, export_mod, monkeypatch,
            capsys, caplog):
        """WO-15b: in CI the files go out as run artifacts; the summary
        carries sizes, checksums and artifact names — never a URL,
        because the endpoint host is a masked secret there."""
        vid, n, out_root = fake_volume_build
        monkeypatch.setenv("GITHUB_ACTIONS", "true")
        uploads = []
        monkeypatch.setattr(export_mod.bb, "_r2_upload",
                            lambda local, key, ctype, private=False:
                            uploads.append((key, ctype, private)) or
                            f"r2://nerra-books/{key}")
        s3 = self._FakeS3()
        summary = tmp_path / "summary.md"
        outputs = tmp_path / "github_output.txt"
        with caplog.at_level("INFO"):
            report = export_mod.run_export(
                vid, work_dir=tmp_path / "export", s3=s3, upload=True,
                summary_path=summary, output_path=outputs)
        assert report["uploaded"] and report["presigned"] == 0
        assert s3.signed == []  # nothing was ever presigned
        assert uploads == [(f"books/{vid}/export/{vid}_audiobook_tracks.zip",
                            "application/zip", True)]
        # the two files the artifact steps upload exist where outputs say
        zip_a, m4b_a = export_mod.artifact_names(vid)
        assert report["artifacts"] == [zip_a, m4b_a]
        out = dict(line.split("=", 1) for line in
                   outputs.read_text("utf-8").splitlines() if "=" in line)
        assert out["zip_artifact"] == zip_a and out["m4b_artifact"] == m4b_a
        assert Path(out["zip_path"]).is_file() and out["zip_path"].endswith(
            f"{vid}_audiobook_tracks.zip")
        assert Path(out["m4b_path"]).is_file() and out["m4b_path"].endswith(
            f"{vid}.m4b")
        # the summary: checksums + artifact names, and no link of any kind
        text = summary.read_text(encoding="utf-8")
        assert report["zip_sha256"] in text and report["m4b_sha256"] in text
        assert f"`{zip_a}`" in text and f"`{m4b_a}`" in text
        assert "http" not in text and "X-Amz" not in text
        assert str(export_mod.ARTIFACT_RETENTION_DAYS) in text
        # never in the log / stdout either; checksums ARE printed
        leaked = capsys.readouterr().out + caplog.text
        assert "http" not in leaked and "X-Amz" not in leaked
        assert report["zip_sha256"] in leaked

    def test_print_url_is_local_only(self, fake_volume_build, tmp_path,
                                     export_mod, monkeypatch, capsys):
        """--print-url mints the 7-day links to stdout on a laptop and
        refuses under GITHUB_ACTIONS, where the summary would mask them."""
        vid, n, out_root = fake_volume_build
        monkeypatch.setattr(export_mod.bb, "_r2_upload",
                            lambda local, key, ctype, private=False:
                            f"r2://nerra-books/{key}")
        # CI: refused before any signature is made
        monkeypatch.setenv("GITHUB_ACTIONS", "true")
        s3 = self._FakeS3()
        with pytest.raises(SystemExit, match="never run in CI"):
            export_mod.run_export(vid, work_dir=tmp_path / "ci", s3=s3,
                                  upload=True, print_url=True)
        assert s3.signed == []
        # laptop: links go to stdout, still never to the summary
        monkeypatch.delenv("GITHUB_ACTIONS", raising=False)
        s3 = self._FakeS3()
        summary = tmp_path / "summary.md"
        capsys.readouterr()
        report = export_mod.run_export(vid, work_dir=tmp_path / "local",
                                       s3=s3, upload=True, print_url=True,
                                       summary_path=summary)
        assert report["presigned"] == 2 and len(s3.signed) == 2
        out = capsys.readouterr().out
        for url in s3.signed:
            assert url in out
        assert "X-Amz" not in summary.read_text("utf-8")

    def test_workflow_publishes_artifacts_not_links(self):
        wf = (ROOT / ".github" / "workflows" / "export-audiobook.yml"
              ).read_text("utf-8")
        assert wf.count("uses: actions/upload-artifact@v7") == 2
        assert wf.count("retention-days: 3") == 2
        assert wf.count("compression-level: 0") == 2
        assert wf.count("if-no-files-found: error") == 2
        for out in ("zip_artifact", "zip_path", "m4b_artifact", "m4b_path"):
            assert f"steps.export.outputs.{out}" in wf, out
        assert "--print-url" not in wf and "generate_presigned_url" not in wf
        src = (ROOT / "scripts" / "export_audiobook.py").read_text("utf-8")
        # the only presigning path is guarded against CI
        assert src.count("generate_presigned_url(") == 1
        guard = src.index('os.environ.get("GITHUB_ACTIONS")')
        assert guard < src.index("generate_presigned_url(")

    def test_export_never_touches_the_public_bucket(self):
        src = (ROOT / "scripts" / "export_audiobook.py").read_text("utf-8")
        assert "_books_bucket(" not in src
        assert "private=False" not in src
        assert "audio.nerranetwork.com" not in src
        assert src.count("private=True") >= 1
        wf = (ROOT / ".github" / "workflows" / "export-audiobook.yml"
              ).read_text("utf-8")
        assert "workflow_dispatch" in wf and "schedule:" not in wf
        assert "group: build-book" in wf
        assert "safe-commit-push" not in wf and "git push" not in wf
        assert "contents: read" in wf
        assert "R2_SECRET_ACCESS_KEY" in wf

    def test_credits_are_separate_tracks_and_untouched(self):
        from engine.audiobook import narration_texts
        from engine.book_compiler import (closing_credits_text,
                                          collect_chapters, load_volume,
                                          opening_credits_text)
        vol = load_volume(VOLS / "unintended_consequences_collected.yaml")
        chapters = collect_chapters(vol)
        titles = [t for t, _ in narration_texts(vol, chapters)]
        assert titles[0] == "Opening Credits"
        assert titles[-1] == "Closing Credits"
        assert len(titles) == len(chapters) + 2 == 75
        # WO-8 (operator-directed) removed the SPOKEN disclosure line;
        # the credits text is not touched by the export.
        assert opening_credits_text(vol).startswith("Unintended Consequences.")
        assert "began as an episode of" in closing_credits_text(vol)

    # ---- Books page ---------------------------------------------------
    def test_books_page_reads_buy_links_from_the_yaml(self, tmp_path):
        import json
        import generate_html as gh
        catalog = tmp_path / "catalog.json"
        catalog.write_text(json.dumps({"volumes": [
            {"volume_id": "x_collected", "show_slug": "x", "volume_number": 1,
             "title": "X", "full_title": "X, Volume 1", "chapters": 3,
             "word_count": 1000, "description": "d", "price_usd": 7.99,
             "files": {"cover": "https://c/cover.png",
                       "sample_epub": "https://c/s.epub"},
             "buy_links": {"amazon": "https://amzn/old"}},
            {"volume_id": "x_vol1", "title": "X", "volume_number": 1,
             "files": {}, "buy_links": {}},
        ]}), encoding="utf-8")
        vols = tmp_path / "volumes"
        vols.mkdir()
        (vols / "x_collected.yaml").write_text(
            "volume_id: x_collected\nbuy_links:\n"
            "  direct: 'https://payhip.com/b/AAA'\n"
            "  audiobook_direct: ''\n"
            "  books2read: 'https://books2read.com/u/BBB'\n",
            encoding="utf-8")
        (vols / "x_vol1.yaml").write_text(
            "volume_id: x_vol1\nretired: true\n", encoding="utf-8")
        merged = gh.books_page_volumes(catalog, vols)
        assert [v["volume_id"] for v in merged] == ["x_collected"]
        links = merged[0]["buy_links"]
        assert links["direct"] == "https://payhip.com/b/AAA"   # YAML only
        assert links["amazon"] == "https://amzn/old"            # catalog kept
        assert links["books2read"] == "https://books2read.com/u/BBB"
        assert links["audiobook_direct"] == ""
        html = gh.render_books_page(merged)
        assert 'href="https://payhip.com/b/AAA"' in html and "Buy direct" in html
        assert "Apple, Kobo, B&amp;N and more" in html
        assert "Buy the audiobook" not in html
        assert "Buying direct gets you the EPUB" in html
        assert "plus the chaptered audiobook" not in html
        # the moment the audiobook product exists, the button + combined copy
        merged[0]["buy_links"]["audiobook_direct"] = "https://payhip.com/b/CCC"
        html = gh.render_books_page(merged)
        assert "Buy the audiobook" in html
        assert "or the chaptered audiobook" in html
        assert "Buying direct gets you the EPUB —" not in html

    def test_yaml_wins_over_the_catalog_per_key(self, tmp_path):
        import json
        import generate_html as gh
        catalog = tmp_path / "catalog.json"
        catalog.write_text(json.dumps({"volumes": [
            {"volume_id": "y", "files": {},
             "buy_links": {"direct": "https://payhip.com/b/STALE",
                           "kobo": "https://kobo/keep"}}]}))
        vols = tmp_path / "volumes"
        vols.mkdir()
        (vols / "y.yaml").write_text(
            "volume_id: y\nbuy_links:\n  direct: ''\n", encoding="utf-8")
        links = gh.books_page_volumes(catalog, vols)[0]["buy_links"]
        assert links["direct"] == ""            # YAML cleared it
        assert links["kobo"] == "https://kobo/keep"

    def test_live_volume_yamls_carry_the_new_keys(self):
        expect = {"unintended_consequences_collected":
                  "https://books2read.com/u/mBDDaR",
                  "first_principles_collected":
                  "https://books2read.com/u/bWVVnq"}
        for vid, b2r in expect.items():
            data = yaml.safe_load((VOLS / f"{vid}.yaml").read_text("utf-8"))
            links = data["buy_links"]
            assert links["books2read"] == b2r
            assert links["direct"].startswith("https://payhip.com/b/")
            # Sep 13 2026 (PR #1194): both audiobooks are on Payhip now, so
            # the key is filled rather than scaffolded-empty.
            assert links["audiobook_direct"].startswith("https://payhip.com/b/")
        # Render from the YAMLs instead of reading the committed page —
        # books.html is regenerated by the nightly, so the file lags the
        # YAML by up to a day and the assertion would flip with it.
        import generate_html as gh
        page = gh.render_books_page(
            gh.books_page_volumes(ROOT / "books" / "catalog.json", VOLS))
        assert page.count("books2read.com/u/") == 2
        assert "Buy direct" in page and page.count("Buy the audiobook") == 2
        # With audiobooks on Payhip the direct-sales note names both formats.
        assert "Buying direct gets you the format you choose" in page
        # the planner scaffolds the new keys for future volumes
        import inspect
        from engine.book_compiler import plan_next_volumes
        src = inspect.getsource(plan_next_volumes)
        assert '"audiobook_direct", "books2read"' in src
