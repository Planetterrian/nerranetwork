"""Dec 1 2026: a fact card names what its number measures, in words the
host said, or it does not show (engine/fact_labels.py)."""
from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace

import engine.generator as gen
from engine import fact_labels as fl

_ROOT = Path(__file__).resolve().parents[1]


def _words(text, t0=10.0, step=0.3):
    return [{"word": w, "start": t0 + i * step, "end": t0 + i * step + 0.25}
            for i, w in enumerate(text.split())]


SENT = ("Earlier talk. Tesla's energy storage deployments rose 80% in the quarter. "
        "Then more.")


class TestSentence:
    def test_the_sentence_around_the_figure(self):
        w = _words(SENT)
        t = next(x["start"] for x in w if x["word"] == "80%")
        assert fl.sentence_at(w, t) == ("Tesla's energy storage deployments rose 80% "
                                        "in the quarter.")


class TestLabelOk:
    S = "Tesla's energy storage deployments rose 80% in the quarter."

    def test_words_from_the_sentence_pass(self):
        assert fl.label_ok("Energy storage deployments", self.S, "80%")

    def test_an_invented_word_fails(self):
        assert not fl.label_ok("Megapack revenue growth", self.S, "80%")

    def test_the_figure_and_a_dangling_end_fail(self):
        assert not fl.label_ok("Deployments up 80", self.S, "80%")
        assert not fl.label_ok("Storage deployments in", self.S, "80%")

    def test_one_word_or_too_long_fails(self):
        assert not fl.label_ok("Deployments", self.S, "80%")
        assert not fl.label_ok("Tesla energy storage deployments rose in quarter", self.S, "80%")


class TestLabelCards:
    def _model(self, monkeypatch, out):
        monkeypatch.setattr(gen, "_call_grok", lambda p, **k: (json.dumps(out), {}))

    def test_model_label_replaces_and_unlabelled_card_drops(self, monkeypatch):
        w = _words(SENT + " The stock closed at $161.58 today.")
        t80 = next(x["start"] for x in w if x["word"] == "80%")
        t161 = next(x["start"] for x in w if x["word"] == "$161.58")
        self._model(monkeypatch, ["Energy storage deployments", ""])
        cards, stats = fl.label_cards([(t80, "80%", ""), (t161, "$161.58", "")], w)
        assert cards == [(t80, "80%", "Energy storage deployments")]
        assert stats["model_labels"] == 1 and stats["dropped"] == 1

    def test_a_bad_model_label_keeps_the_transcript_label(self, monkeypatch):
        w = _words(SENT)
        t = next(x["start"] for x in w if x["word"] == "80%")
        self._model(monkeypatch, ["Record Megapack profit"])
        cards, _ = fl.label_cards([(t, "80%", "in the quarter")], w)
        assert cards == [(t, "80%", "in the quarter")]

    def test_a_failed_call_never_raises(self, monkeypatch):
        def boom(p, **k):
            raise RuntimeError("down")
        monkeypatch.setattr(gen, "_call_grok", boom)
        w = _words(SENT)
        cards, _ = fl.label_cards([(10.0, "80%", "kept")], w)
        assert cards == [(10.0, "80%", "kept")]


class TestSwitch:
    def test_default_is_transcript(self):
        from engine.config import YouTubeConfig
        assert YouTubeConfig().fact_card_labels == "transcript"
        assert fl.mode(SimpleNamespace(youtube=SimpleNamespace())) == "transcript"
        assert fl.mode(SimpleNamespace(youtube=SimpleNamespace(fact_card_labels="model"))) == "model"

    def test_run_show_labels_only_in_model_mode_and_records_it(self):
        src = (_ROOT / "run_show.py").read_text(encoding="utf-8")
        assert 'fact_labels.mode(config) == "model"' in src
        pipe = (_ROOT / "engine" / "pipeline.py").read_text(encoding="utf-8")
        assert "fact_card_labels_model" in pipe


class TestFailureChangesNothing:
    def test_a_failed_call_drops_no_card(self, monkeypatch):
        def boom(p, **k):
            raise RuntimeError("down")
        monkeypatch.setattr(gen, "_call_grok", boom)
        w = _words(SENT)
        cards = [(10.0, "80%", ""), (11.0, "$5", "kept")]
        assert fl.label_cards(cards, w)[0] == cards
