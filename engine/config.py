"""Show configuration schema and YAML loader for the podcast pipeline.

Each show is defined by a YAML file under ``shows/``.  The ``load_config()``
function parses the YAML and returns a typed ``ShowConfig`` dataclass.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, List, Optional

import yaml

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Dataclass hierarchy
# ---------------------------------------------------------------------------

#: Oct 19 2026 — articles the digest prompt lists (ShowConfig.max_prompt_articles
#: = 0). 40 from May to Oct 19 2026; 60 since the Also Today run gave the
#: remaining qualifying stories a place in every news digest.
DEFAULT_MAX_PROMPT_ARTICLES = 60

@dataclass
class SourceConfig:
    url: str
    label: str = ""
    # When true, the fetch stage reports this feed's newest entry (date +
    # title) into the digest prompt's {campaign_freshness} block even when
    # that entry falls outside the recency window. Powers the Aug 2026
    # offshore_north verified-absence rule: "the team's site was last
    # updated on [date], with [subject]" is checkable; "no news this week"
    # is not. Default false — shows without the flag are untouched.
    freshness_report: bool = False
    # Per-feed recency window in hours, overriding the show's fetch ladder
    # for THIS feed only (Sep 18 2026, Offshore North round-1 fix 5). A
    # campaign does not generate news weekly: Ep005 (2026-09-14) found
    # nothing from Canada Ocean Racing inside its 7-day window and reported
    # the boat as still in Canada when it had crossed the Atlantic. 0 =
    # the ladder's window, exactly as before.
    window_hours: int = 0
    # The most articles one run takes from THIS feed (Dec 25 2026,
    # Planetterrian's Nature feed: 57 items on one Wednesday). 0 = the
    # fetcher's own cap, exactly as before.
    max_articles: int = 0


@dataclass
class XAccountConfig:
    """An X/Twitter account to pull recent posts from via xAI search."""
    handle: str  # e.g. "sawyermerrit" (no @ prefix)
    label: str = ""  # Human-readable name for attribution
    max_posts: int = 10  # Max posts to fetch per run
    # Nov 19 2026: a broad account (Musk, a commentator) posts about many
    # subjects; True keeps only posts whose headline or text names one of the
    # show's ``keywords``. False (default) = every post, as before.
    on_topic_only: bool = False
    # Dec 1 2026: words that ALSO count as on topic for this one account,
    # beside the show's ``keywords``. A space reporter on SpaceX Daily posts
    # about competitors the show covers as context (Blue Origin, ULA, NASA)
    # and about his own car; the show's keywords alone would drop both, so
    # his account adds the industry's words and only the car goes.
    topic_keywords: List[str] = field(default_factory=list)


@dataclass
class LLMConfig:
    provider: str = "xai"
    # grok-4.3 — the 2026-08-18 grok-4.6 upgrade was REVERTED the same
    # day (4.6 digest latency 5-10× 4.3; 7 of 12 shows failed). Future
    # upgrades follow docs/model_upgrade_playbook.md (staged, one show
    # first, latency-gated).
    model: str = "grok-4.3"
    system_prompt_file: str = ""
    digest_prompt_file: str = ""
    podcast_prompt_file: str = ""
    digest_temperature: float = 0.7
    podcast_temperature: float = 0.7
    max_tokens: int = 3500
    podcast_max_tokens: int = 0  # 0 = use max_tokens for both
    min_podcast_words: int = 1500  # Minimum word count to trigger retry
    # Sep 12 2026 simplification: write the digest AND the podcast script
    # in ONE model call (PART 1 / marker / PART 2). The script stage used
    # to re-tell a finished document, and the Sep 5-9 rewrite gate showed
    # it could copy the digest (55-77 % verbatim) or lose its facts (20-40
    # coverage points), never both right. Off (default on the dataclass;
    # _defaults.yaml turns it on network-wide) = the two-pass path.
    # Narrative, dialogue and episode-1 runs always stay two-pass, and any
    # response without the marker falls back to the script call — a
    # combined run can never cost an episode. See docs/reviews/
    # simplification_plan_2026_09_12.md.
    combined_generation: bool = False
    # Absolute hard floor below which the runner aborts the episode as
    # "clearly broken" (see run_show.py:1580). Network default 600 is
    # tuned for the news-show shape where 600 words ~ 4 minutes — well
    # under what a real episode should ever produce. Specialist shows
    # with structurally thinner content surfaces (env_intel's
    # alt-cadence BC environmental policy beat is the canonical
    # example) historically come in at 700–900 words on a normal day
    # and can dip into the 500s on a narrow news day without the
    # output being "broken" — set their floor lower so a thin-but-
    # legitimate episode ships instead of being skipped.
    min_podcast_word_floor: int = 600
    # Oct 11 2026: the word count below which the runner SKIPS an episode
    # as too thin. 0 = the network rule, 60 % of ``min_podcast_words``
    # (engine.generator.publication_floor owns it). Set it when a show's
    # target and its story ceiling disagree: Fascinating Frontiers' 12-item
    # ceiling (Oct 10) left a 1,700-word target whose 1,020 floor a dense
    # Sunday could not clear, and the day was lost at 1,013 words.
    min_podcast_publish_words: int = 0
    # Nov 14 2026 (remaining-shows review): the spoken-word CEILING the
    # podcast prompt states. 0 = none. The newer shows wrote 25-60% past
    # their targets (AI Chips median 1,976 against 1,400; Prediction
    # Markets 2,289 against 1,400) and a script past ~2,200 words splits
    # the single-call TTS request, which drops the <fast> wrap (landmine
    # #17: tts_speech_wrap_dropped) so the episode reads at a different
    # pace. The prompt states the number; run_show records
    # ``script_over_ceiling`` and never trims or retries (a podcast-side
    # length lever is do_not_retry). tests/test_remaining_shows_review_
    # 2026_11_14.py pins the prompt's number to this value.
    max_podcast_words: int = 0
    # June 2026 (Tesla quality pass): when true, the one-shot expansion
    # retry in generate_podcast_script fires whenever the script lands
    # under the FULL min_podcast_words target instead of only near the
    # 60%-of-target skip floor. Costs one extra LLM call on short days.
    podcast_expand_below_target: bool = False
    # July 18 2026 (Omni View realignment): flavor of the podcast-stage
    # expansion retry. "" = legacy behavior (news shows get "cover more
    # stories"; narrative_mode shows get the deepen-the-brief variant).
    # "deepen" = expand by deepening the stories already covered, never
    # adding stories — for news shows whose prompt requires a FIXED story
    # slate, where "cover more stories" would fight the format.
    podcast_expansion_style: str = ""
    # June 2026 (First Principles quality pass): digest-stage analogue of
    # ``podcast_expand_below_target``. When ``digest_expand_below_target`` is
    # true AND the generated digest/brief is under ``min_digest_words``,
    # generate_digest fires ONE deepen-the-brief retry. Opt-in (default 0 /
    # False = byte-for-byte no-op). Added for narrative shows whose brief is
    # the substrate the podcast expands from: FP briefs shipped 848-1116w vs
    # the prompt's 1600 floor, capping the podcast even after the podcast-
    # stage retry. ``min_digest_words`` is the retry trigger, NOT a hard
    # target — set it below the observed grok-4.3 ~1200-1500w plateau so it
    # rescues genuinely-thin briefs without fighting the ceiling.
    min_digest_words: int = 0
    digest_expand_below_target: bool = False
    # Dec 28 2026 (operator, xAI spend): which second drafts of a finished
    # digest are bought. "all" = every retry below; "publish_risk" = the
    # expansion only when the digest is short enough to put the episode under
    # its publication floor (engine.generator.DIGEST_PUBLISH_RISK_SHARE), and
    # no redraw for repeated phrases. The script-side retries that decide
    # whether an episode publishes are not touched by it.
    rewrite_retries: str = "all"
    # Nov 3 2026 (digest fact floor, one flagship first): when > 0 the
    # expansion retry fires on FACTS, never on words — story-item
    # sentences that carry a number, a name, a date or a quote the digest
    # had not given before (engine.generator.digest_fact_count) — after
    # the Oct 19 stories floor, and the retry is kept only when the fact
    # count rose. ``min_digest_words`` stays as the recorded number. The
    # word floor fired on 7/7 flagship episodes in the week to Nov 2 and
    # the padding it bought was the best predictor of a Repetitive audit
    # flag; a short, dense episode is the trade (Oct 10). Calibrate from
    # the show's last 14 committed digests so an ordinary day clears it
    # (Planetterrian: median 20, floor 18 fires on 2 of 14). 0 = the word
    # test, byte-identical.
    min_digest_facts: int = 0
    # Oct 14 2026 (slate readout): how many expansion passes a digest may
    # get. The pass is judged on PROSE (the ledger never counts) and a
    # second pass runs only when the first left the digest under
    # ``DIGEST_EXPANSION_SECOND_PASS_SHARE`` of the floor — Tesla's one
    # pass added 80 prose words (1,154 -> 1,231 against 1,600) and was
    # logged as +630 because the old check counted the ledger it grew.
    # 1 = the one-shot retry every other show has had since June.
    digest_expansion_attempts: int = 1
    podcast_chain: bool = False  # Two-stage generation: outline then expand
    # Dec 8 2026 (script repetition pass): what the chain's outline asks for.
    # "legacy" = title, 2-3 key-point bullets, a suggested angle and a
    # transition idea per story (byte-identical to before). "facts" = each
    # story's facts listed ONCE under the one story that owns them, no angle
    # and no transition, and nothing listed for the deep dive, the teaser or
    # the close that a story already owns: the outline the script follows is
    # then a one-owner-per-fact plan instead of a second summary of every
    # story. An unknown value is read as "legacy" with a warning.
    podcast_outline: str = "legacy"
    # Model used when the primary refuses after educational retry. A
    # different model (or different variant of the same family) often
    # has different refusal thresholds and can succeed where the primary
    # won't. Back on grok-4.20-reasoning with the 2026-08-18 revert —
    # the primary is grok-4.3 again, so 4.3 cannot be its own fallback.
    fallback_model: str = "grok-4.20-reasoning"
    # Podcast SCRIPT stage override (2026-07-31). Empty = use ``model``
    # (byte-identical). Exists so a newer Grok release can be A/B'd on
    # the prose stage of ONE show without touching the facts-first
    # digest/fetch stage: grok-4.5 (2026-07-08) is a large capability
    # jump but measures worse on confident-hallucination benchmarks, so
    # the digest keeps grok-4.3 while a script-stage trial is cheap
    # (~15k tokens/ep). Setting this changes shipped audio — per-show
    # A/B-listen required (landmine #17).
    podcast_model: str = ""
    # Reasoning effort for the SCRIPT call when ``podcast_model`` is set
    # (Oct 11 2026). Empty = the show's ``reasoning_effort`` (byte-identical).
    # A grok-4.7 script arm on a 4.3 show needs ``low`` — the 4.7 cohort runs
    # there, and a default-effort 4.7 call is the slow shape that fell back
    # in September — without moving the digest's effort with it.
    podcast_reasoning_effort: str = ""
    # Synthesizer (weekly newsletter, monthly report, cross-show briefing)
    # defaults. Empty synth_model means "use model". grok-4.6 since the
    # 2026-08-18 staged trial (staged-grok-46-trial) — mirrors
    # shows/_defaults.yaml.
    synth_model: str = "grok-4.6"
    synth_max_tokens: int = 8000
    synth_temperature: float = 0.4
    # Episode quality reviewer defaults. grok-4.6 since the 2026-08-18
    # staged trial (staged-grok-46-trial) — mirrors shows/_defaults.yaml,
    # including the instrument-change caveat documented there.
    # 2026-09-21: grok-4.7, kept in lockstep with shows/_defaults.yaml.
    # These two must never disagree — a caller that builds LLMConfig()
    # without YAML would otherwise silently run a different reviewer than
    # production, and the audit's factual-flag rates would be two
    # instruments blended into one series.
    reviewer_model: str = "grok-4.7"
    reviewer_max_tokens: int = 1500
    reviewer_temperature: float = 0.3
    # Optional xAI reasoning depth for models that support it (grok-4.5:
    # low|medium|high). Empty string = omit the parameter (byte-identical
    # to pre-wiring requests on grok-4.3). Do NOT set on digest/podcast
    # paths without an A/B listen when the model change alters prose.
    reasoning_effort: str = ""
    # Sep 24 2026 (grok-4.7 resilience): read digest/script completions as
    # a stream. xAI's guidance for its reasoning models; a non-streaming
    # request that sends nothing for minutes is what the launch cohort's
    # dropped connections were. False = the exact pre-existing request
    # (every established show). See engine.generator._stream_completion.
    stream: bool = False
    # Same-model retries on a transient error (timeout / dropped connection
    # / 429) before a PINNED model falls back to the network default. 0 =
    # the Sep 23 behaviour (one failure switches). Budget-gated in
    # engine.generator._call_pinned; a 5xx never retries.
    pinned_model_retries: int = 1


@dataclass
class TTSConfig:
    # Network default since May 2026: Grok TTS with the operator's
    # English voice `kdif6sqjcyiq`, used for every English show on
    # the network for a single consistent host identity. Replaced
    # the prior `b4cusb2omvkz` voice in May 2026.
    # Russian shows (FP/PR) override voice_id to their custom Olya
    # (`0b875ae2`) and language_code to `ru`. No show is on ElevenLabs
    # in production; the legacy fields below remain only for emergency
    # rollback.
    provider: str = "grok"
    voice_id: str = "kdif6sqjcyiq"
    language_code: str = "en"  # BCP-47 (Grok) / ISO 639-1 (ElevenLabs); shows override for non-English
    max_chars: int = 10000
    # ---- Legacy ElevenLabs baseline ----
    # No show overrides ``provider: elevenlabs`` in production. Kept
    # here so emergency rollback is a one-line flip. Grok path ignores.
    model: str = "eleven_flash_v2_5"
    stability: float = 0.5
    similarity_boost: float = 0.75
    style: float = 0.0
    use_speaker_boost: bool = True
    speed: float = 1.0  # Speech speed (0.7–1.2); Flash v2.5 supports this range
    apply_text_normalization: str = "on"  # "auto", "on", or "off"; helps with number/date pronunciation
    # ---- Speech tag wrap (May 13 2026: re-enabled via single-call path) ----
    # The chunk wrap previously got dropped because Grok TTS occasionally
    # voiced "Fast." aloud at section-TTS boundaries (M&A Ep045, May 11).
    # Re-enabled May 13 2026 via the network ``_defaults.yaml`` after the
    # operator asked for whole-script ``<fast>`` energy on all podcasts.
    # The leak-safe implementation pairs the wrap with
    # ``use_section_tts: False`` and a larger ``max_chars`` so each
    # episode synthesises in a single Grok API call — no boundaries, no
    # leak surface. If ``use_section_tts`` is True AND the wrap is set,
    # the wrap will be applied per-section per-chunk and CAN leak (the
    # historical failure mode). The defaults below preserve backwards-
    # compat at the dataclass level; the network-wide flip lives in
    # ``shows/_defaults.yaml``.
    speech_wrap_open: str = ""
    speech_wrap_close: str = ""
    # When True, the runner splits the script at chapter boundaries
    # and synthesises each section as a separate Grok TTS call,
    # stitching transition stings between. When False, the whole
    # script goes through ``synthesize()`` as a single call (no
    # stings, no boundaries — required for whole-script speech wrap
    # to apply safely). The network default in ``_defaults.yaml`` is
    # False as of May 13 2026.
    use_section_tts: bool = True
    # Oct 20 2026 (engine/story_tags.py): speech tags at every story
    # boundary story_breaks finds, inserted before synthesis so the voice
    # marks a new story the way a reader does (a breath to open it, and
    # optionally a wrapping tag around the previous story's last sentence
    # so it lands). Dataclass default off = byte-identical TTS text; the
    # network value lives in shows/_defaults.yaml. ``story_tag_close`` is a
    # bare tag NAME ("low" -> <low>...</low>), set only from probe
    # evidence on the custom voice — an unknown tag is spoken aloud.
    story_tags: bool = False
    # Nov 25 2026 (engine/single_call_fit.py): when the final script is too
    # long for one voice call, whole items are removed from the END of the
    # spoken Also Today run until it fits, so the delivery wrap survives.
    # Off = byte-identical. Opt-in per show.
    fit_single_call: bool = False
    story_tag_open: str = "[breath]"
    story_tag_close: str = ""
    # Post-TTS transcription validation (opt-in)
    validate_transcription: bool = False
    whisper_model: str = "base"  # "tiny", "base", "small", "medium"
    whisper_threshold: float = 0.7  # Minimum match score (0.0–1.0)

    # Tag-leak hard block (quick win from May 2026 full codebase review)
    # When True, scan_transcript() finding any spoken speech tag after Grok TTS
    # causes the pipeline to hard-fail the episode (before audio mix / publish).
    # Default False keeps the historical best-effort behaviour (metric + warning).
    # Per-show override allowed once the detector's false-positive rate is
    # calibrated on real episodes for that voice/show.
    tag_leak_hard_block: bool = False

    # ---- Spoken-text gate (Sep 14 2026, Tesla Ep605) ----
    # After Whisper, ``engine.spoken_text_gate`` checks that the audio's
    # words are the script's words: the opening must match and no run of
    # ``spoken_text_gate_max_unmatched_run`` spoken words may be absent
    # from the script. Grok's server-side text normalizer read its own
    # reasoning aloud for 45 s at the top of Ep605 and every existing
    # check passed. ``enforce`` re-synthesises once, then skips the
    # episode; ``shadow`` records + warns (forced for non-English
    # transcripts); ``off`` disables. Dataclass defaults are the
    # network-wide values in ``_defaults.yaml``.
    spoken_text_gate: str = "enforce"
    spoken_text_gate_retries: int = 1
    spoken_text_gate_min_opening_match: float = 0.5
    spoken_text_gate_max_unmatched_run: int = 40
    # Nov 5 2026 (Peptides Weekly Ep008): audio that stops before the
    # script does. ``engine.spoken_text_gate.DEFAULT_MIN_SCRIPT_COVERAGE``.
    spoken_text_gate_min_script_coverage: float = 0.65

    # ---- Two-host dialogue mode (July 2026, dp_pod) ----
    # When True, the podcast script is speaker-labeled dialogue (one turn
    # per paragraph, e.g. ``DAN: ...`` / ``PATRICK: ...``) and TTS routes
    # each speaker's turns to that speaker's Grok voice via
    # ``engine.tts_dialogue.synthesize_dialogue``. The three pipeline
    # layers that strip host prefixes are gated on this flag so the
    # labels survive to synthesis. Dialogue mode never applies
    # ``speech_wrap_*`` (per-turn wraps are the historical "Fast." leak
    # shape multiplied by every speaker handoff). Default False is a
    # byte-for-byte no-op for single-host shows.
    dialogue_mode: bool = False
    # Uppercase speaker label -> Grok voice ID, e.g.
    # ``{PATRICK: kdif6sqjcyiq, DAN: 0vscf8u8yrxc}``. ``voice_id`` above
    # stays the single-voice fallback when a script arrives unlabeled.
    dialogue_voices: dict = field(default_factory=dict)
    # Trailing silence (ms) padded onto each speaker turn-group so
    # handoffs breathe instead of crossfading mid-word.
    dialogue_pause_ms: int = 300


@dataclass
class AudioConfig:
    music_file: Optional[str] = None
    background_music_file: Optional[str] = None
    transition_sting: Optional[str] = None
    # ---- Debut full-song outro (July 2026, The DP Pod Ep1) ----
    # When ``debut_song_file`` is set AND the episode number equals
    # ``debut_song_episode``, the full song is appended once after the
    # normal outro (the script's closing introduces it on air). Defaults
    # are a no-op for every show/episode.
    debut_song_file: Optional[str] = None
    debut_song_episode: int = 0
    # Music timing — May 13 2026 outro retune (intro shape unchanged
    # from May 12). Operator listened to TST Ep471 and asked for the
    # outro to "let music run by itself for 20 seconds more and fade
    # out" rather than ramping under the final 20 s of voice +
    # sustaining only 5 s + fading 15 s. Outro now starts AFTER voice
    # ends (no pre-voice-end crossfade), gives ~20 s of clearly-
    # audible music alone, then fades.
    #
    # Intro (unchanged May 12 shape):
    #   * intro_duration 10 s — music alone before voice
    #   * overlap_duration 15 s — music sits with voice
    #   * fade_duration 30 s — slow log-fade under voice
    #   * Total intro music presence = 10+15+30 = 55 s
    #
    # Outro (May 13 retune):
    #   * outro_crossfade 0 s — music does NOT ramp under final voice
    #   * outro_duration 30 s — total post-voice music presence
    #   * outro_fade_out_duration 10 s — clean log-fade-out tail
    #   * Resulting shape: 6 s fade-in + ~14 s sustain + 10 s fade-out
    #     ≈ 20 s music "by itself" before fading, matching operator
    #     direction.
    #
    # ``voice_intro_delay`` MUST stay >= ``intro_duration`` so the
    # voice doesn't enter while the music intro is still in its
    # alone-period (10 >= 10 holds).
    intro_duration: float = 10.0
    overlap_duration: float = 15.0
    fade_duration: float = 30.0
    outro_duration: float = 30.0
    outro_fade_out_duration: float = 10.0
    intro_volume: float = 0.6
    overlap_volume: float = 0.5
    fade_volume: float = 0.4
    # ``outro_volume`` matches ``intro_volume`` (May 15 2026) so the
    # post-voice outro stands out clearly from the ducked-and-fading
    # music that was playing during voice. Setting it equal to
    # ``fade_volume`` (the prior default) created the perceptual
    # equivalence operator caught on TST Ep473: "no music outro at
    # all" — the music WAS playing, but at the same level the
    # listener had been hearing it under-voice for the prior 30 s,
    # so they registered no "music is back" transition.
    outro_volume: float = 0.6
    voice_intro_delay: float = 10.0
    outro_crossfade: float = 0.0
    # July 16 2026 — adeclick + afftdn stage in normalize_voice()
    # (measured hiss/tick cleanup; see engine/audio.py
    # _voice_norm_full_cmd docstring). Per-show opt-out:
    # ``audio.voice_denoise: false`` restores the pre-July-16 chain.
    voice_denoise: bool = True
    # Oct 29 2026: ``adeclick`` strength in the voice chain
    # (``engine.audio.DECLICK_FILTERS``). ``strong`` on the shows Mira
    # hosts: her Grok voice leaves ~1 click a minute through the standard
    # pass. Patrick's voice measures clean and stays ``standard``.
    voice_declick: str = "standard"
    # Nov 3 2026: the voice chain's dynamics stage by name
    # (``engine.audio.VOICE_DYNAMICS``). Empty = the module default
    # (``engine.audio.DEFAULT_VOICE_DYNAMICS``, the 4:1 ``legacy``
    # compressor every show has shipped since May 2026); ``glue`` is the
    # 2:1 soft-knee trial on Tesla and Top World first (⚠️ AUDIO). The
    # network flips in engine/audio.py by one constant after the operator's
    # listen, never here and never in _defaults.yaml ahead of it. An unknown
    # name raises at load (``_audio_config``).
    voice_dynamics: str = ""
    # Oct 13 2026 (engine/story_breaks.py): seconds of silence spliced into
    # the voice track where a new story starts, before the music mix. 0 =
    # off (the dataclass default — the exact pre-change audio); the network
    # value lives in shows/_defaults.yaml. Dialogue shows never get it.
    story_break_seconds: float = 0.0
    # Oct 14 2026: story_break_seconds is the TOTAL pause at a story change
    # (the voice's own pause is measured and only the difference spliced),
    # and when this is on, a soft swell of the show's theme is laid under
    # each pause in the music mix (engine.audio.breather_offsets). Shows
    # with no music file get the pause alone. Oct 20 2026: OFF network-wide
    # (operator: the swells read as interludes — 13 in a 9-minute Tesla
    # episode, 5-10 dB under the voice); the story change is marked by the
    # voice instead (tts.story_tags). The code stays for a per-show opt-in.
    story_break_cue: bool = False


@dataclass
class PublishingConfig:
    rss_file: str = "podcast.rss"
    # Optional extra feed filenames written as byte copies of rss_file after
    # each update (atom:link rel=self stays on rss_file so directories do not
    # split). Used for Tesla's legacy ``podcast.rss`` → ``tesla_podcast.rss``
    # alias so the pattern other shows use does not 404.
    rss_aliases: list = field(default_factory=list)
    rss_title: str = "Podcast"
    rss_description: str = ""
    rss_summary: str = ""
    rss_link: str = ""
    rss_author: str = "Patrick"
    rss_email: str = "contact@example.com"
    rss_image: str = ""
    rss_category: str = "Technology"
    # Apple Podcasts allows a category + sub-category pair; the
    # sub-category drives the curated charts inside Apple. Per-show YAML
    # supplies the value.
    #
    # CORRECTION (July 2026): the May 6 2026 audit noted here that every
    # show emitted a single-level category and was "missing the sub".
    # That was wrong for the Technology shows — Apple's Technology
    # category has NO subcategories, so there was never one to add. They
    # showed a single genre in Podcasts Connect because that is correct.
    # What they actually lacked is a SECOND category (below).
    rss_subcategory: str = ""
    # Apple allows a SECOND category (primary + secondary), each with its
    # own subcategory. The second appears on its own category page, so it
    # is a free discoverability slot. Note Technology has no subcategories
    # at all — see engine/feed_categories.py; a Technology show widens
    # reach via this field, not via rss_subcategory.
    rss_category2: str = ""
    rss_subcategory2: str = ""
    # ``itunes:keywords`` was officially deprecated by Apple but is
    # still indexed by every other major aggregator (Spotify, Pocket
    # Casts, Fountain, Podcast Index). Cheap SEO win — comma-separated
    # list of 5-10 phrases per show.
    rss_keywords: str = ""
    rss_language: str = "en-us"
    guid_prefix: str = "podcast"
    base_url: str = "https://nerranetwork.com"
    audio_subdir: str = "digests"
    summaries_json: str = "digests/summaries.json"
    summaries_podcast_name: str = ""
    player_html: str = ""
    summaries_html: str = ""
    x_enabled: bool = True
    x_env_prefix: str = "X_"
    x_teaser_template: str = ""
    x_hashtags: str = ""
    # Cross-promo reply tweet under the daily teaser (June 2026 growth
    # pass). x_handle is the @handle the show posts as (used for the
    # "Follow @…" line; leave empty to omit the line). x_cross_promo
    # gates the whole reply — false is a byte-for-byte no-op.
    x_handle: str = ""
    x_cross_promo: bool = False
    # "link" (default): the teaser carries the episode link. "clip" (Oct 10
    # 2026, @nerranetwork): the episode's first Short goes up as native
    # video with the hook and no link, falling back to the show cover and
    # then to text; no cross-promo reply. On X's pay-per-use API a post with
    # a URL costs $0.20, a clip about $0.03 (upload + post).
    x_post_format: str = "link"
    # ISO date of the show's first X post (Oct 11 2026): the second wave of
    # shows was switched on in config with a start date, so it begins
    # without another deploy. Empty = no hold.
    x_start_date: str = ""
    # Oct 17 2026: post the full long-form episode as a reply under the
    # show's X post (engine/x_queue.enqueue_reply). Clip-format shows only;
    # needs the x_post_replies table (supabase/migrations/20261017_*). X
    # takes up to 20 minutes on a default account.
    x_long_form: bool = False
    host_name: str = "Patrick"
    # "human" (default) or "ai". An AI host (Mira) must never be given the
    # human-host disclosure ("synthesis of MY voice — analysis my own",
    # "curated by Patrick"): run_show picks the AI variant from this field
    # (Sep 2026 new-shows Phase 0, docs/new_shows_plan_2026_09_22.md §2b).
    host_kind: str = "human"


@dataclass
class EpisodeConfig:
    prefix: str = "Podcast"
    filename_pattern: str = "{prefix}_Ep{num:03d}_{date:%Y%m%d_%H%M%S}.mp3"
    output_dir: str = "digests"
    mp3_glob: str = "*_Ep*.mp3"


@dataclass
class StorageConfig:
    provider: str = "github"  # "github" (default) or "r2"
    bucket: str = "podcast-audio"
    endpoint_env: str = "R2_ENDPOINT_URL"
    access_key_env: str = "R2_ACCESS_KEY_ID"
    secret_key_env: str = "R2_SECRET_ACCESS_KEY"
    public_base_url: str = ""


@dataclass
class GrokLeadsConfig:
    """@grok on X as a research desk for the deep dive (Oct 11 2026; see
    ``engine.grok_leads``). Leads are angles, never sources: each one is
    kept only when ``min_sources`` primary pages were fetched for it."""
    enabled: bool = False
    #: What the x_search asks Grok's replies to be about (the show's beat).
    topics: str = ""
    max_leads: int = 2
    min_sources: int = 2
    research_max: int = 4
    lookback_hours: int = 48


@dataclass
class MultilingualConfig:
    """Opt-in multilingual *audio* settings for a show (June 2026).

    When ``enabled``, the post-hoc translation stage
    (``scripts/generate_translations.py`` + ``engine/translate.py``) can
    render alternate-language audio tracks of an already-finalized English
    episode, voiced by the operator's cloned Grok voice. English remains
    the canonical master + site fallback; translations are derived
    artifacts surfaced on the website (never in the canonical podcast RSS).

    Fields are declared here (not read via getattr on the raw dict) so
    ``_build_nested`` doesn't silently drop them — see landmine #20.
    """
    enabled: bool = False
    # When True, the daily pipeline (run_show.py) auto-generates the
    # configured languages for each newly published episode — best-effort
    # and non-blocking (a failure never breaks the English publish). When
    # False, translations are produced only via the manual driver.
    auto: bool = False
    # BCP-47 codes to render. Default empty; the driver also accepts a
    # ``--languages`` override so a show with no block can still be run.
    languages: List[str] = field(default_factory=list)
    # Operator has listened to a ZH sample for THIS show and approved batch
    # Chinese (generate_translations.py's --zh-approved checkpoint). The
    # multilingual workflow reads this per-show instead of passing the flag
    # blanket for every show, which defeated the listen-first gate.
    zh_approved: bool = False
    # Name of the env var holding the cloned Grok voice ID. The ID itself
    # is NEVER stored in YAML/git — it's pasted into ``.env``. The TTS
    # call reads it at runtime and fails loud if unset.
    cloned_voice_env: str = "GROK_CLONED_VOICE_ID"
    # Sep 22 2026: the spoken-text gate (landmine #25) on every translated
    # track — Whisper the rendered MP3 and compare it with the translated
    # script BEFORE the R2 upload that feeds the per-language podcast feed
    # and the RU/FR YouTube dubs. ``shadow`` records and warns, never
    # blocks (the measures are uncalibrated on non-English audio;
    # ``resolve_gate_mode`` downgrades ``enforce`` to shadow for any
    # non-English transcript anyway); ``off`` skips the Whisper run.
    spoken_text_gate: str = "shadow"


@dataclass
class VideoPodcastConfig:
    """Opt-in **video podcast** feed for a show (July 2026 pilot).

    Apple Podcasts accepts video episodes through an ordinary RSS
    ``<enclosure>`` (MOV / MP4 / M4V). Its 2026 HLS video experience is
    gated to a short list of hosting partners and does not support
    ``podcast:alternateEnclosure``, so for a self-hoster the MP4 enclosure
    is the *only* route in — and Apple's own guidance is to publish the
    video version as a **separate show**, not to mix formats in one feed.

    So this emits ``<show>_podcast.video.rss`` beside the canonical audio
    feed. The audio feed is never touched: a video-podcast episode is a
    second product built from an asset the network already renders (the
    long-form 1920x1080 MP4 the YouTube stage produces), which is why the
    marginal cost is one R2 upload and zero extra render time.

    **Rendering is decoupled from YouTube publishing.** The MP4 is a
    by-product of the long-form render, which used to be gated on the
    adaptive YouTube policy — so a shorts-only tier silently stopped the
    video feed growing while the audio feed kept publishing daily, and
    Apple de-ranks a dormant feed. ``run_show`` now renders whenever
    *either* product wants the MP4 and uploads to YouTube only when the
    policy says so. The cost on a shorts-only day is render time, not API
    spend: the visual plan is already built by then.

    Fields are declared here (not read via getattr on the raw dict) so
    ``_build_nested`` doesn't silently drop them — see landmine #20.
    """
    enabled: bool = False
    # R2 key prefix for the hosted MP4s, under the same bucket as the
    # episode audio: ``<prefix>/<slug>/<filename>.mp4``. Kept distinct from
    # the audio keyspace so a lifecycle rule can target video alone.
    r2_prefix: str = "video"
    # Channel-title suffix. Apple lists the audio and video shows side by
    # side, so they need to be tellable apart at a glance — and Apple
    # rejects a new show whose title duplicates an existing one, so this is
    # load-bearing rather than cosmetic.
    title_suffix: str = " — Video Edition"
    # Rolling feed window. An episode MP4 is ~40x its MP3, so the video
    # feed carries recent episodes rather than the whole back catalogue.
    # This is a real knob as of the durable index (engine.video_index):
    # before it, summaries' own 30-record truncation capped the feed no
    # matter what was set here, and episodes silently left the feed — which
    # Apple treats as a de-listing.
    max_episodes: int = 30
    # Optional overrides; empty means "derive from publishing.*".
    rss_file: str = ""          # default: <audio rss>.video.rss
    channel_description: str = ""
    channel_image: str = ""
    # Dec 28 2026: while the show's YouTube long-form is held
    # (youtube.long_form_hold_until), make no video for this feed alone. For a
    # feed nobody plays: docs/video_podcasts.md, "Who watches the feeds". The
    # feed keeps its episodes and grows again when the hold ends.
    pause_with_youtube: bool = False


@dataclass
class AnalyticsConfig:
    enabled: bool = False
    prefix_url: str = "https://op3.dev/e/"


@dataclass
class NewsletterConfig:
    enabled: bool = False
    platform: str = "buttondown"
    api_key_env: str = "BUTTONDOWN_API_KEY"
    status: str = "about_to_send"  # "about_to_send", "draft", or "scheduled"
    # Buttondown tag DISPLAY NAME. Used for per-show subscriber
    # filtering AND as the subscribe-form checkbox value on every show
    # page / blog post / the network page — subscribers carry tag names,
    # so this must stay human-readable.
    tag: str = ""
    # Optional Buttondown tag IDENTIFIER (e.g. ``sub_tag_…``). When set,
    # the SEND FILTER uses it instead of resolving ``tag`` through
    # Buttondown's hand-edited Tags page, so renaming a tag there cannot
    # silently break the show's send. Never reaches the subscribe form.
    tag_id: str = ""
    # Nov 1 2026: ``nerra_daily`` = a section of the one network email
    # (engine/nerra_daily_email.py) and no per-show daily/weekly send;
    # ``own`` = the show sends its own daily email (the Russian shows).
    # The dataclass default stays ``own`` so a caller that bypasses the YAML
    # behaves as before; _defaults.yaml sets the network to ``nerra_daily``.
    delivery: str = "own"
    # June 10 2026: these fields were set in show YAMLs and read via
    # getattr() on this dataclass — but never DECLARED here, so
    # _build_nested silently dropped them and the getattr defaults always
    # won. Most damaging: requires_financial_disclaimer was always False,
    # so the financial-show newsletters shipped without the disclaimer
    # their YAML requested. (Template paths that read the RAW yaml dict
    # were unaffected — the two access styles had silently diverged.)
    short_label: str = ""
    emoji: str = ""
    newsletter_start_date: str = ""
    # Sep 2026 (Peptides / Longevity Weekly): education-not-medical-advice
    # callout, sibling of requires_financial_disclaimer. Read by
    # engine.newsletter_template straight from the show YAML, so every
    # caller of wrap_with_branding (daily + weekly) renders it.
    requires_health_disclaimer: bool = False
    requires_financial_disclaimer: bool = False
    length_target_words: int = 0
    adjacent_shows: list = field(default_factory=list)
    network_adjacencies: dict = field(default_factory=dict)


@dataclass
class FunnelConfig:
    """Where a show's published surfaces send people, per channel.

    Read exclusively through :mod:`engine.funnel` (``destination_for`` /
    ``capture_tags``) — the module docstring there explains why every
    funnel link, campaign id and capture tag has exactly one builder.

    ``destinations`` is keyed by YouTube channel token (``en`` / ``ru`` /
    ``fr``) with a ``default`` fallback. Empty = the show page
    (``publishing.rss_link``), i.e. the pre-funnel behaviour.

    ``capture_tag`` is the Buttondown tag a signup from this show's
    landing page carries, so ``scripts/build_funnel.py`` can count
    captures per pilot rather than per network.
    """

    enabled: bool = True
    destinations: dict = field(default_factory=dict)
    capture_tag: str = ""


@dataclass
class AccessConfig:
    """Who a show publishes for (Oct 13 2026, Nerra Personal gating; read
    through :mod:`engine.access`).

    ``mode``:
      - ``public`` (default): every episode publishes everywhere — the
        pre-gating behaviour, byte-identical.
      - ``members_only``: no episode is ever public. The show runs only on
        a day at least ``min_members`` paying Nerra Personal members have
        it in their lineup; the audio goes to the private bucket and the
        episode reaches members inside their Personal edition.
      - ``public_weekly``: the ``public_weekday`` episode publishes
        everywhere as normal; every other day is members-only, as above.

    ``public_weekday`` is 0 = Monday … 6 = Sunday. ``min_members: 0``
    produces every scheduled day whatever the demand (the operator's
    override to keep a gated show running while it has no members).
    ``unknown_demand`` (Oct 15 2026) is what a members day does when the
    member counts cannot be read: ``produce`` (default) or ``skip``.
    """

    mode: str = "public"
    public_weekday: int = 0
    min_members: int = 1
    unknown_demand: str = "produce"


@dataclass
class SectionMarker:
    pattern: str = ""
    title: str = ""
    # Optional positional constraint: "start" = only match in the opening
    # ~10% of the script, "end" = only in the closing ~15%, "" = anywhere.
    # Added June 2026 after the Tesla closing ("find us on X at tesla
    # shorts time") re-matched the case-insensitive Introduction marker on
    # every episode, titling the closing "Introduction" in podcast apps.
    where: str = ""
    # Optional digest heading prefix (Oct 5 2026). When the spoken anchor
    # does not match — the model wrote the section but skipped the phrase
    # (Models & Agents Ep178/185/189/190 had no "pop the hood", all on the
    # combined-generation path; AI Chips Ep9 said "take the flexible queue
    # apart") — the chapter starts where the digest section's own content
    # begins in the script (``engine.chapters._digest_section_anchor``).
    # Empty = the marker is regex-only, exactly as before.
    digest_section: str = ""


@dataclass
class ChaptersConfig:
    enabled: bool = True
    section_markers: List[SectionMarker] = field(default_factory=list)
    # Aug 27 2026 (spacex Ep077): when true, chapters come ONLY from the
    # show's section_markers — the auto-segment fallback (which titles
    # inserted chapters with digest headlines / first sentences) is
    # disabled. For shows whose prompts speak a full, fixed section set,
    # headline-titled insertions are listener-facing spam, not navigation.
    known_sections_only: bool = False


#: The closed vocabulary ``SourceIntegrityConfig.on_failure`` accepts.
SOURCE_INTEGRITY_FAILURE_MODES = ("block", "strip", "flag")


@dataclass
class SourceIntegrityConfig:
    """Claim-ledger + verification gate (Aug 2026, engine/claims.py).

    ``enabled`` injects the ledger constraint into digest generation,
    extracts the fenced claims block, verifies it (URL resolves +
    supporting quote appears in the source) and lints citation-shaped
    prose against it — in SHADOW mode: loud warnings + metrics, never a
    blocked episode. ``enforce`` makes the gate BLOCKING (skip before the
    digest is saved / the topic-queue slot is burned). Enforcement rolls
    out per show, narrative shows first — never a network-wide day-one
    flip (model-upgrade-playbook lesson).
    """
    enabled: bool = False
    enforce: bool = False
    # What an enforce-mode failure does after the one repair pass
    # (Sep 12 2026, network-wide enforcement):
    #   "block" — skip the episode (the narrative-show contract: UC / FPD,
    #             where a blocked episode costs a rerun, never a queue slot).
    #   "strip" — REMOVE every sentence the gate could not vouch for (a
    #             claim whose source failed or was unreachable, a malformed
    #             ledger entry, an uncovered citation shape whose item has
    #             no resolving Source URL, a reviewer note) from the digest
    #             and, in step, from the script; re-run the mechanical gate
    #             on what is left; block only if it still fails. Nothing
    #             unverified is published and a news day is not lost.
    #   "flag"  — (Oct 1 2026, the network default) PUBLISH with the status
    #             visible and VERIFY AGAIN afterwards: nothing is removed
    #             from the digest or the script; every ledger entry in the
    #             committed sidecar carries a ``status`` (verified /
    #             unverified_unreachable / unverified_not_found /
    #             unverified_quote_mismatch / unverified_uncovered /
    #             malformed), the unverified sentences are listed for the
    #             surfaces, and scripts/reverify_claims.py re-checks the
    #             unverified entries nightly for a week (verified_later).
    #             Reviewer-note parentheticals are still removed — they
    #             are the model's notes, never news. Chosen because strip
    #             removed TRUE sentences (SpaceX Ep104, MIT Ep187,
    #             Prediction Markets 10-01) and block cost UC 11 of 28 days:
    #             the model's training data lags the 24-hour cycle, so
    #             "cannot verify against memory" must never drop a sourced,
    #             timely story.
    # Never a warning: an enforce-mode failure always changes what ships
    # (block / strip) or what the record SAYS about it (flag).
    on_failure: str = "block"
    # Skip the HTTP source checks (span-anchoring + lint still run). For
    # offline/test runs; production leaves this on.
    verify_sources: bool = True

    def __post_init__(self) -> None:
        mode = str(self.on_failure or "").strip().lower()
        if mode not in SOURCE_INTEGRITY_FAILURE_MODES:
            raise ValueError(
                f"source_integrity.on_failure must be one of "
                f"{SOURCE_INTEGRITY_FAILURE_MODES}, got {self.on_failure!r}"
            )
        self.on_failure = mode



@dataclass
class ContentTrackingConfig:
    """Cross-episode content tracking configuration.

    If ``section_patterns`` is provided, these regex patterns override the
    hardcoded ``SHOW_SECTION_PATTERNS`` registry in ``content_tracker.py``.
    """
    enabled: bool = True
    max_days: int = 14
    section_patterns: dict = field(default_factory=dict)
    quote_author_cooldown_days: int = 30


@dataclass
class SlowNewsConfig:
    """Slow News Day configuration — evergreen segments instead of skipping."""
    enabled: bool = False
    library_file: str = ""          # e.g. "shows/segments/tesla.json"
    max_segments: int = 2           # Max evergreen segments per slow-news episode
    cooldown_days: int = 30         # Don't reuse a segment within this window
    selection_mode: str = "round_robin"  # "round_robin" or "random"
    repeat_trigger_threshold: int = 3  # Cross-episode repeats that trigger slow news
    # Ratio gate added in the May 2026 content audit. Slow-news mode
    # only fires when BOTH the absolute threshold above AND the
    # repeats-as-fraction-of-digest ratio are exceeded. Raised from
    # 0.40 → 0.55 so daily news shows that legitimately revisit 3-6
    # ongoing stories don't fall back to evergreen segments on
    # healthy news days.
    repeat_trigger_ratio: float = 0.55


@dataclass
class DeepDiveConfig:
    """Per-episode deep-dive override (May 2026).

    Lets a normally news-driven show (e.g. Modern Investing) produce an
    occasional standalone single-subject deep-dive episode without
    permanently switching to ``narrative_mode``. The runner checks
    ``queue_file`` at the start of each run; if a topic is scheduled for
    today (``date: YYYY-MM-DD``) or flagged ``when: next``, that single
    episode bypasses the news fetch + slow-news + digest-validation path
    and runs off the topic with the deep-dive prompt files, then
    auto-reverts to the normal daily pipeline. A specific topic can also
    be forced on demand via ``run_show.py <show> --deep-dive <id>``,
    regardless of schedule. Queue entries share the
    ``shows/topic_queues`` schema (id / title / brief / produced /
    episode_number / produced_date) plus the optional ``date`` / ``when``
    scheduling keys.
    """
    enabled: bool = False
    queue_file: str = ""            # e.g. "shows/deep_dives/modern_investing.yaml"
    # Prompt overrides used only on a deep-dive run. Empty = fall back to
    # the show's normal llm.*_prompt_file (rarely what you want — a deep
    # dive has a different shape than a daily news episode).
    digest_prompt_file: str = ""    # outline / brief expansion prompt
    podcast_prompt_file: str = ""   # full-script prompt
    system_prompt_file: str = ""    # optional system-prompt override
    # Deep dives want more depth than a daily episode. When > 0, this overrides
    # the show's llm.min_podcast_words for a deep-dive run, so the thin-script
    # retry + length gate push the episode to full length instead of accepting
    # a daily-sized script (MIT Ep059 shipped 1,252 words against a 1,300 daily
    # target — far short of a real deep dive). 0 = inherit the show's value.
    min_podcast_words: int = 0
    # Model override for deep-dive runs only (2026-08-19, experiment
    # grok-46-funnel-and-ops). Specials are where depth is the whole
    # point and latency doesn't matter (manual-force, no daily slot), so
    # a show whose daily digest stays on grok-4.3 can run its specials
    # on grok-4.6. Empty = inherit the show's llm.model.
    model: str = ""
    # Digest token budget for a deep-dive run (Nov 10 2026). A special's
    # digest is several times a daily's: the Flight 15 run was cut at the
    # daily 4000 and the 6000 retry, which broke its claims ledger. 0 =
    # inherit the show's llm.max_tokens.
    max_tokens: int = 0


@dataclass
class ContentFreshnessConfig:
    """Per-show article freshness filter overrides."""
    lookback_days: int = 0          # 0 = use pipeline default (1 or 3 based on episode count)
    similarity_threshold: float = 0.0  # 0.0 = use pipeline default


@dataclass
class YouTubeConfig:
    """Per-show YouTube publishing configuration.

    Network-wide defaults live in ``shows/_defaults.yaml`` under
    ``youtube:``; show YAMLs override individual fields. The synthesized
    voice means every upload sets ``status.containsSyntheticMedia=True``
    (the API field YouTube introduced in October 2024 for AI disclosure).
    """
    enabled: bool = False
    channel: str = "en"                    # "en" or "ru" — picks refresh token
    category_id: int = 28                  # 28 = Science & Tech (sane default)
    default_language: str = "en"
    privacy_status: str = "public"         # "public" | "unlisted" | "private"
    publish_long_form: bool = True
    publish_shorts: bool = True
    # ---- Adaptive publishing policy (July 2026) ----
    # When true (default), the publish stage consults the committed
    # api/youtube_policy.json (nightly, velocity-gated per channel — see
    # scripts/update_youtube_policy.py) and lets it override long-form
    # on/off + Shorts count for this show. The policy never edits YAML and
    # never touches audio (outside landmine #17). Set false per show to pin
    # the YAML publish shape regardless of analytics.
    adaptive_publishing: bool = True
    # Generate a click-optimized long-form title via Grok (separate from the
    # spoken hook) + A/B variants. One cheap LLM call/episode; pure metadata,
    # no audio impact. Set false for a fully deterministic hook-based title.
    optimized_titles: bool = True
    # Burn captions into the long-form PIXELS. Default False: the runner
    # uploads a real caption track for every long-form video, and doing
    # both showed two sets of captions the moment a viewer pressed CC.
    # Shorts are unaffected (they have no caption UI). Set True only for a
    # surface that will not render a sidecar track.
    long_form_burn_in_captions: bool = False
    # Dec 1 2026 (engine/caption_text.py): the caption track takes the
    # reader script's spelling of names Whisper misheard. False = Whisper's
    # words exactly, as before.
    caption_script_text: bool = True
    short_duration_seconds: float = 35.0
    # Seconds into the final mixed MP3 where the Shorts clip begins.
    # When unset, ``shorts_start_mode`` picks the offset (default ``voice``
    # = ``audio.voice_intro_delay`` only — not intro_duration + delay).
    shorts_start_offset: Optional[float] = None
    # ``voice`` | ``first_chapter`` — see engine.youtube_shorts.
    shorts_start_mode: str = "voice"
    # Smart-selector noise floor: candidate Shorts windows scoring below
    # this fall back to the legacy voice start. June 10 2026 fix: this
    # field was MISSING from the dataclass, so Tesla's 3.5 YAML override
    # (May 2026 retune) was silently dropped by _build_nested and every
    # episode ran at the 5.0 default — Ep505's "best score 3.0 below
    # threshold 5.0" fallback was this bug, not a quiet news day.
    shorts_min_score_threshold: float = 5.0
    # July 18 2026: when the multi-Shorts selector finds fewer than the
    # requested N windows above the threshold, fill the remaining slots
    # with the best non-overlapping sub-threshold windows (score >= 0)
    # instead of shipping fewer Shorts. The requested count is a policy
    # decision; before this, FF shipped 1-of-2 on every July episode.
    shorts_fill_to_requested: bool = True
    # July 31 2026 (operator directive): the FIRST Short on every channel
    # is the episode's opening hook sequence (since the July-30 cold-open
    # pass, t~=0 IS the hook — the strongest editorially-chosen beat).
    # Remaining Shorts keep the smart selector's windows. The hook Short
    # is labeled window="hook" in the video index so the analytics loop
    # can compare it against smart windows. False = pre-directive
    # behavior (spacex pins false until the Shorts motion A/B reads out —
    # flipping it mid-experiment would confound arm position with window
    # choice).
    shorts_first_is_hook: bool = True
    # ``always`` | ``alternate_episodes`` — skip Shorts on odd episode
    # numbers to halve upload quota during phased rollout.
    shorts_upload_schedule: str = "always"
    tags: List[str] = field(default_factory=list)
    synthetic_disclosure: str = ""
    podcast_playlist_id: Optional[str] = None
    # Optional playlist for Shorts. Shorts used to be inserted into
    # ``podcast_playlist_id`` — the playlist YouTube Music ingests as the
    # show's podcast — so every episode added 1-3 vertical 35 s clips as
    # "podcast episodes" beside the real one. Shorts now go here, or
    # nowhere when unset (never into the podcast playlist).
    shorts_playlist_id: Optional[str] = None
    # ---- Russian-dub YouTube (June 2026) ----
    # When true, the decoupled multilingual flow also builds a Russian-dubbed
    # video from the show's auto-generated `ru` audio track (reusing the same
    # gallery scene images) and uploads it to the @NerraRU channel
    # (channel=ru token). English upload is unaffected. Off by default →
    # byte-for-byte no-op. See engine.ru_dub / docs/ru_youtube_dubs.md.
    ru_dub_enabled: bool = False
    # ---- Generalized language dubs (July 2026 — first language: FR) ----
    # Registry languages (engine.lang_dub.DUB_LANGUAGES) this show publishes
    # dubbed videos for, e.g. ``dub_languages: [fr]`` → @NerraFR. Each
    # language needs its channel token (YOUTUBE_REFRESH_TOKEN_<CH>) — the
    # pipeline no-ops cleanly until the operator adds it. RU stays on the
    # bespoke ``ru_dub_enabled`` flag (engine.ru_dub). Empty by default →
    # byte-for-byte no-op.
    dub_languages: List[str] = field(default_factory=list)
    # Per-language playlist ids on the language channels, e.g.
    # ``dub_playlist_ids: {fr: PL...}`` (operator creates + flags each in
    # Studio — landmine #15).
    dub_playlist_ids: Dict[str, str] = field(default_factory=dict)
    # @NerraRU playlist for this show's RU dubs (operator creates + flags it
    # in Studio per landmine #15; uploads still publish without it, warned).
    ru_podcast_playlist_id: Optional[str] = None
    # ---- Slideshow imagery (Pexels search) ----
    # Curated, disambiguated search phrases. When non-empty, these are
    # used verbatim and the show's ``keywords:`` list is ignored. This
    # is the safer path for shows whose keywords collide with photography
    # terms — e.g. Tesla "model 3" returns fashion models on Pexels, not
    # cars. Keep entries short, concrete, and always include the show's
    # primary subject (e.g. "tesla supercharger", not "supercharger").
    image_queries: List[str] = field(default_factory=list)
    # Fallback prefix prepended to each ``keywords:`` entry when
    # ``image_queries:`` is empty. Disambiguates collision-prone tokens
    # like "model 3" / "bonds" / "growth". Trailing space is required if
    # you want a space between prefix and keyword (e.g. "tesla ").
    image_query_prefix: str = ""
    # Pexels result safety filter. Any photo whose pexels URL slug or
    # alt text contains one of these substrings (case-insensitive) is
    # discarded. Set per-show to suppress people-only / off-topic
    # results that slip through even disambiguated queries. The default
    # list catches the worst Tesla / news-show offenders; shows whose
    # subject IS people (e.g. a hypothetical "Founders" show) should
    # override with an empty list or a narrower one.
    image_safe_skip_terms: List[str] = field(default_factory=lambda: [
        "topless", "panties", "lingerie", "nude", "bikini",
        "girl-with", "blonde-girl", "adolescent",
        "silhouette-of-woman", "woman-in-spotlight",
        "model-in", "topless-model",
    ])
    # ---- Image provider (May 2026 rollout) ----
    # ``pexels``  — free Pexels search (default; safe / well-tested).
    # ``grok``    — fresh per-episode images via Grok Imagine for both
    #               long-form AND Shorts, with separate prompt sets so
    #               the two formats no longer share imagery (operator's
    #               complaint May 6 2026). Costs ~$0.32 / episode at
    #               the standard ``grok-imagine-image`` model rate.
    # ``hybrid``  — Pexels for long-form, Grok for Shorts. Halfway
    #               option for shows that want unique Shorts content
    #               without paying for long-form re-rendering.
    image_provider: str = "pexels"
    # ``grok-imagine-image`` ($0.02/image, 300 req/min) is the safe
    # default for new shows. ``grok-imagine-image-quality`` ($0.05/image,
    # 300 req/min; released 2026-04-03, supersedes the old
    # ``grok-imagine-image-pro`` id) is the higher-quality tier the
    # YouTube-image shows opt into via their YAML.
    grok_image_model: str = "grok-imagine-image"
    # Dec 28 2026: another picture model on half the show's episodes
    # (engine.grok_imagine.picture_model, a hash of show and episode), so the
    # two can be told apart on the same weeks' stories. "" = no trial. A pinned
    # id, never a floating alias.
    grok_image_model_trial: str = ""
    # Optional one-line tone descriptor injected into every Grok prompt.
    # Defaults to a generic photojournalism cue; shows can override
    # (e.g. UC's narrative tone might want "documentary archival photo").
    grok_image_descriptor: str = "photorealistic news photo"
    # Dec 28 2026: what this show's pictures show and never show, in a few
    # plain sentences, for the models that WRITE the scenes
    # (engine.scene_briefs.house_style: the day's stories, the long-form's
    # shots, the Shorts' storyboards). Never sent to the image model, which
    # draws what it is told to leave out. "" changes nothing. Describe the
    # kind of picture, never a scene somebody could copy.
    picture_direction: str = ""

    # ---- Video generation (June 2026 Grok Video experiment) ----
    # When set to "grok", generates full-length videos from the podcast
    # script instead of still-image slideshows. Pricing: $0.05-0.07/second
    # depending on resolution. Falls back to image slideshow on any failure.
    # When empty/null, uses the image provider path instead.
    video_provider: str = ""
    # Video resolution: "720p" (HD) or "480p" (standard). 720p is YouTube
    # quality; 480p is cheaper but lower quality. Default empty = not used.
    video_resolution: str = ""
    # Aspect ratio for video generation. "16:9" for full-length episodes,
    # "9:16" for Shorts. Default empty = not used.
    video_aspect_ratio: str = ""

    # ---- Show-specific video prompt customization ----
    # Genre/category for the show (e.g., "automotive-tech-news", "aerospace-engineering",
    # "science-space-discovery"). Used to guide Grok's visual generation.
    video_genre: str = ""
    # Emotional mood/tone for the video (e.g., "energetic-professional",
    # "awe-inspiring-technical", "curious-wonder-educational").
    video_mood: str = ""
    # Keywords/topics specific to the show. Injected into video prompts
    # so Grok knows what to visualize (e.g., Tesla cars, rockets, AI concepts).
    video_keywords: List[str] = field(default_factory=list)
    # Multi-line visual style descriptor. Example:
    # "Cinematic product reveals, technical demos, factory automation,
    #  futuristic concept renders, engineering close-ups, real-world EV footage"
    # This provides detailed visual direction to Grok beyond just the genre.
    video_visual_style: str = ""

    # ---- Hybrid short video clips (Phase 4, June 2026) ----
    # Interleave a few SHORT Grok clips among the still slideshow for motion
    # (the cheap fix for YouTube's static-slideshow penalty). Distinct from
    # video_provider="grok" (full-episode replacement, ~$50/ep). When enabled,
    # ~video_clips_count clips of ~video_clip_seconds each are generated via
    # engine.grok_video_clips and mixed in by engine.video.build_long_form_video.
    # Cost ≈ count × seconds × $0.05-0.07. Best-effort: falls back to all-stills
    # on any failure. Default off → byte-for-byte legacy behaviour.
    video_clips_enabled: bool = False
    video_clips_count: int = 3
    video_clip_seconds: int = 5
    video_clips_resolution: str = "720p"

    # ---- Shorts motion A/B (July 2026, SpaceX pilot) ----
    # Operator-requested experiment: on a show that publishes >= 2 Shorts
    # per episode, keep Short #1 exactly as it ships today (Grok Imagine
    # STILLS + Ken Burns) and render Short #2 over Grok Imagine VIDEO
    # clips, so the two motion treatments can be compared on the same
    # episode, same audio, same day, same channel — the only clean way to
    # A/B a format on one channel.
    #
    # Deliberately NOT a revival of `video_clips_enabled` (retired June
    # 2026 for the long-form: ~1/3 clip success at ~$0.35/ep and a render
    # that crowded the 40-min pipeline timeout). The differences that
    # make this safe are the cost ceiling, the wall-clock budget, and the
    # scope: one 35 s Short needs ~3 clips, not a 12-minute slideshow.
    # Any shortfall silently ships the stills variant and records
    # ``fallback`` so the report never credits a video Short that was
    # actually stills. See engine/shorts_ab.py.
    shorts_ab_enabled: bool = False
    # Which Short indexes (0-based) get the video treatment. Everything
    # else stays on stills — the control.
    shorts_ab_video_indexes: List[int] = field(default_factory=lambda: [1])
    shorts_ab_clips: int = 3
    shorts_ab_clip_seconds: int = 5
    shorts_ab_resolution: str = "720p"
    # Hard wall-clock budget for clip generation on ONE Short. The clip
    # step runs after the audio is already published, so overrunning
    # costs a render, never an episode.
    shorts_ab_budget_seconds: float = 420.0
    # Hard per-episode spend ceiling for the experiment. Clips are only
    # requested while the projected spend stays under it.
    shorts_ab_max_cost_usd: float = 1.25
    # Minimum clips that must land before the video variant is used. Below
    # this the Short ships as stills (recorded as a fallback) rather than
    # as a two-clip loop that would misrepresent the treatment.
    shorts_ab_min_clips: int = 2

    # ---- Hook-Short motion retry (Sep 22 2026, engine/hook_short_motion) ----
    # ONE ~4 s Grok video clip opens the HOOK Short (the one that earns
    # the views) on tesla/spacex/FF; stills from the clip onward. Cost
    # gate before any request ($0.07/s x 4 s = $0.28), its own wall-clock
    # budget under the pipeline's, and a shortfall ships stills recorded
    # as `hook_stills` (never the A/B's "stills"). Off network-wide.
    hook_short_motion: bool = False
    hook_short_motion_seconds: int = 4
    hook_short_motion_max_cost_usd: float = 0.30
    hook_short_motion_budget_seconds: float = 150.0
    # Oct 18 2026: the clip runs on alternate days so the motion arm has a
    # same-show control (engine.hook_short_motion.is_control_day).
    hook_short_motion_alternate: bool = False
    # Nov 29 2026 (experiment hook-short-motion-i2v-2026-11-29): the clip's
    # model. An image-to-video model (engine.grok_video.IMAGE_TO_VIDEO_MODELS)
    # animates the Short's own first scene; the default is the text-to-video
    # model every earlier clip used.
    hook_short_motion_model: str = "grok-imagine-video"
    # Nov 29 2026: one day in N is the control (N > 0 supersedes the
    # alternate-day split, which read HIT and has done its job). 0 = off.
    hook_short_motion_holdout_every: int = 0
    # Nov 29 2026: the dub hook Shorts (RU/FR) open on the EN hook Short's
    # clip of the same episode (engine/hook_motion_share.py); no model cost.
    hook_short_motion_dubs: bool = True
    # Dec 28 2026 (register hook-short-full-motion-2026-12-28): the hook
    # Short's next three beats are clips of their own pictures as well
    # (engine.hook_short_motion.plan_story_motion; needs shorts_storyboard).
    # "off" | "ab" (half a show's episodes, a hash) | "on". About $0.48 a
    # Short on 1.5-lite; the ceiling covers these clips, not the opening one.
    hook_short_full_motion: str = "off"
    hook_short_full_motion_seconds: int = 5
    hook_short_full_motion_max_cost_usd: float = 0.60
    hook_short_full_motion_budget_seconds: float = 180.0

    # ---- Visual reuse + chapter-aligned scenes (June 2026) ----
    # These gate engine/visual_reuse.py, the composition layer over
    # engine.gallery_library + engine.scene_scheduler. All default ON and
    # all are render/metadata-only (no audio → outside landmine #17);
    # every path is best-effort and degrades to the legacy render.
    #
    # Blend already-generated gallery scenes (pulled from the nerra-gallery
    # R2 bucket via the committed manifest) into the fresh per-episode
    # Grok Imagine sets, ranked by hook/chapter-title relevance. Zero new
    # image-generation cost; caps below bound the download volume.
    gallery_blend_enabled: bool = True
    # July 2026: raised 8 -> 16. Only 4 fresh 16:9 images are generated per
    # episode, and the chapter-aligned scheduler can place up to 24 slots,
    # so a 12-image pool meant every image appeared two to six times in a
    # single episode. Library scenes are already generated and already paid
    # for — the only cost of a bigger pool is R2 download volume during the
    # render, which is free egress. Generating more *fresh* images is the
    # alternative and it is not free: ~$0.02 each across eleven daily shows.
    # Sep 2026: back to 8. With one fresh scene PER STORY (scene briefs)
    # the episode's own imagery covers its chapters; the library only
    # fills gaps, and only with on-topic images (gallery_blend_min_overlap).
    # Sep 22 2026: 8 -> 3 and overlap 1 -> 2. Measured on the flagships
    # this week: 13 fresh vs 14 library images per long-form, so half of
    # what a viewer saw was an older episode's picture matched on ONE
    # salient token. Every image on screen should be this episode's own;
    # the library fills a gap only when it shares two salient tokens.
    gallery_blend_max_long: int = 3    # 16:9 library scenes per long-form
    # Minimum token overlap (context = hook + chapter titles) a library
    # scene needs to be blended at all; 0 = legacy rank-only behaviour.
    gallery_blend_min_overlap: int = 2
    # ---- Story-driven scene briefs (Sep 2026, engine.scene_briefs) ----
    # One Grok text call per episode writes a concrete visual scene per
    # story; those briefs LEAD the Grok Imagine prompts. False = the
    # deterministic headline-subject briefs (no LLM). Images per episode:
    # one 16:9 scene per story up to scenes_per_episode (was a fixed 4
    # generic images), and short_scenes_per_episode 9:16 scenes.
    scene_briefs_enabled: bool = True
    scenes_per_episode: int = 8
    short_scenes_per_episode: int = 5
    gallery_blend_max_short: int = 2   # 9:16 library scenes per Short (Sep 22 2026: 6 -> 2)
    # Align long-form scene switches with the episode's chapters.json
    # boundaries (engine.scene_scheduler.plan_chapter_schedule) instead of
    # the uniform timer. <2 usable chapters falls back to uniform.
    chapter_aligned_scenes: bool = True
    # Use the episode's first fresh 16:9 scene as the long-form thumbnail
    # base (cover fallback), and render up to `thumbnail_variants` extra
    # composites from OTHER scenes for the operator's Studio
    # "Test & Compare" A/B (uploaded to the gallery R2 bucket, tiny files).
    long_form_thumbnail_from_scene: bool = True
    thumbnail_variants: int = 2
    # Sunday weekly recaps reuse the past week's gallery scenes (both
    # aspects) instead of generating new imagery — the recap summarises
    # stories whose imagery the network already paid for. Requires ≥2
    # pooled images per aspect; below that, generates as usual.
    recap_reuse_scenes: bool = True
    # When Grok Imagine produces <2 usable scenes, fall back to the show's
    # historical gallery scenes before degrading to the static cover.
    gallery_fallback_enabled: bool = True
    # Snap Shorts scene changes to sentence boundaries from the Whisper
    # word-level transcript (engine.scene_scheduler.sentence_cut_times)
    # instead of the flat 7 s grid.
    shorts_sentence_cuts: bool = True
    # Sep 22 2026: the same for long-form — the interior scene cuts
    # inside each chapter snap to the nearest sentence end (within
    # engine.scene_scheduler._LONG_SNAP_TOLERANCE_S) instead of the
    # equal split. Chapter boundaries and slot counts are unchanged.
    long_form_sentence_cuts: bool = True
    # Interleave curated evergreen b-roll clips (digests/<dir>/broll.json,
    # published by scripts/build_broll_pool.py) into the long-form
    # slideshow. A clean no-op until the operator publishes a pool.
    evergreen_broll: bool = True
    # How many pool clips one long-form episode uses. The pool is
    # rotated per episode, so this is the WIDTH of each episode's slice,
    # not which clips it gets. Capped by engine.video._MAX_BROLL_CLIPS.
    broll_clips_per_episode: int = 3
    # Fill Shorts backgrounds from the same pool (real footage between
    # the stills, via the motion-A/B's hybrid path). Clean no-op until a
    # pool is published; suppressed automatically while a Shorts motion
    # A/B is enrolled so neither arm changes mid-experiment.
    shorts_broll: bool = True

    # Optional path (relative to repo root) to a text template for the
    # long-form description body. Placeholders: {hook}, {episode_num},
    # {show_name}, {today_str}. When empty, uses digest paragraphs.
    description_prompt_file: str = ""
    # Appended to the description as an operator copy-paste block (YouTube
    # has no API for pinned comments without extra scopes).
    pinned_comment_template: str = ""
    # July 18 2026 (operator-approved): post a real channel comment on each
    # upload via commentThreads.insert — the pinned-comment template on
    # long-form, a "Full episode: <link>" funnel comment on Shorts. The
    # API can't pin it (operator pins manually); a 403 is a graceful no-op.
    auto_comment: bool = True
    # July 18 2026 (operator-approved): thumbnails render a 2-4 word
    # ALL-CAPS punch text (LLM-generated with the title bundle) as the
    # dominant element instead of the full hook sentence. False = legacy
    # hook rendering.
    thumbnail_punch_text: bool = True
    # Nov 29 2026 (engine/thumbnail_v2.py, experiment thumbnail-v2-ab-2026-11-29):
    # "v1" today's thumbnail, "v2" the redesign over a picture drawn for the
    # headline, "ab" half and half by a hash of show and episode.
    thumbnail_design: str = "v1"
    # When true and vertical scene images exist, build a 1080×1920 Shorts
    # thumbnail instead of reusing the 1280×720 long-form thumb.
    shorts_thumbnail_from_scene: bool = True

    # Fact cards on long-form (Sep 2026, engine/fact_cards.py): the spoken
    # figures ($, %, million/billion, big counts) appear as timed on-screen
    # cards driven by the Whisper word transcript. Render-only, best-effort;
    # experiment long-form-fact-cards (tesla/spacex/FF on, the rest control).
    fact_cards_enabled: bool = False
    # Dec 1 2026 (engine/fact_labels.py): "model" names each card's figure
    # from its spoken sentence (one Grok text call, checked against the
    # sentence); "transcript" keeps the words-after-the-figure label.
    fact_card_labels: str = "transcript"
    # Sep 22 2026 — the same cards on the Shorts (clip-relative, ≤2 per
    # Short, never under the hook band or the end card). EN path only;
    # the RU/FR dubs stay the control arm. Experiment shorts-fact-cards.
    shorts_fact_cards: bool = False
    # Sep 22 2026 — the thumbnail's 2-4 word ALL-CAPS punch text opens the
    # hook Short as a full-frame title (0-1.4 s) before the hook slides
    # in. Hook Short, EN path only. Experiment shorts-punch-frame.
    shorts_punch_frame: bool = False

    # Oct 25 2026 — a persistent "Subscribe · <cadence> episodes" pill on
    # the EN Shorts from ~3 s to the end card (YouTube/X review item 4:
    # half of a Short's viewers leave before the end card asks). EN path
    # only — the RU/FR dubs render their own Shorts and are the control.
    shorts_subscribe_pill: bool = False
    # Dec 1 2026 — the pill as an every-other-episode A/B: with this on,
    # only the episodes engine.long_form_cards.shorts_pill_arm picks carry
    # it (a hash of show and episode, so it never lines up with the motion
    # Shorts' date parity or the map cut's episode parity). The Oct 25
    # readout could only compare weeks, and subscribers fell for other
    # reasons. Experiment shorts-subscribe-pill-ab-2026-12-01.
    shorts_subscribe_pill_ab: bool = False
    # Nov 8 2026 — the long-form's "Coming up" card (the spoken map's
    # stories on screen while the map is spoken) and a subscribe pill at
    # 45 s and the midpoint (engine/long_form_cards.py). Render-only; the
    # dubbed long-forms never pass either and are the control.
    long_form_rundown_card: bool = False
    long_form_subscribe_pill: bool = False
    # Nov 8 2026 — the hook Short posted to X is re-rendered without the
    # YouTube subscribe pill and SUBSCRIBE end card (X has no such button;
    # open since the Oct 24 review). Any failure posts the YouTube copy.
    x_clip_without_youtube_asks: bool = False
    # Dec 20 2026 — keep the network's own copy of each Short on R2
    # (engine/short_copy.py) so the Nerra app can play it. Best-effort.
    app_short_copy: bool = True
    # The same for a long-form on a show with no video podcast feed. OFF by
    # default: a long-form is far larger than a Short and storage grows with
    # every episode, so turning it on is the operator's call per show.
    app_long_copy: bool = False
    # Oct 30 2026 — the hook Short skips the episode's map (the sentence
    # after the identity line listing the stories that follow; every
    # English opening since Oct 20). The Short is cut from a spliced copy
    # of the mix; the episode is untouched (engine/short_furniture.py).
    shorts_skip_map: bool = False
    # Dec 1 2026 — the hook Short also skips the identity line ("This is
    # <Show>, episode N."): off | ab | on (engine.short_furniture
    # shorts_identity_arm / identity_cut). Experiment
    # shorts-skip-identity-2026-12-01.
    shorts_skip_identity: str = "off"
    # Dec 28 2026 — a Short is told in pictures of its own story
    # (engine/short_storyboard.py): one picture per beat of its narration,
    # written from that narration, in two framings each. The hook Short on
    # every channel, and the dub channels' window Shorts. False = the
    # episode's one-picture-per-story set, as before. Register
    # shorts-storyboard-2026-12-28.
    shorts_storyboard: bool = False
    # The dub channels' part of it (engine/dub_shorts.py): their hook Shorts
    # reuse the English storyboard at no cost; every other dub Short gets four
    # pictures of its own story, about $0.08. False = the episode's pictures.
    shorts_storyboard_dubs: bool = True
    # Dec 28 2026 — whether the English hook Short buys its five pictures.
    # False = it is shown in upright windows of the long video's picture of the
    # same story, at no cost (engine/short_from_long.py), and so are the dub
    # hook Shorts that would have reused its pictures. Register
    # shorts-from-long-pictures-2026-12-28.
    shorts_own_pictures: bool = True
    # Dec 30 2026 — a Short that buys none also shows older pictures of the
    # network whose own words are being said (engine/short_library.py), so it
    # does not stand on one picture for 35 seconds. Nothing is bought.
    shorts_library_pictures: bool = False
    # Dec 28 2026 — a dub's long video shows the English one's pictures at the
    # same moments (engine/dub_long.py), at no cost. False = the episode's
    # pictures on a timer, from the first again when they run out.
    long_form_pictures_dubs: bool = True
    # Dec 28 2026 — a story that names a spacecraft, a world or a launch site
    # somebody has photographed shows that photograph among its drawn pictures,
    # captioned and credited on screen (engine/real_photos.py; the library is
    # data/real_photos.json). The English long-form and every Short. No
    # model cost. Register real-photos-2026-12-28.
    real_photos: bool = False
    # Nov 24 2026 — the EN long-form opens on the story: the map sentence is
    # spliced out of the YouTube long-form's source (and its captions,
    # chapters and cards move with it) the same way as the hook Short.
    # "off" | "ab" (odd episode numbers cut, even keep: the A/B) | "on".
    # The episode, its feed audio and the podcast chapters keep the map.
    # Experiment long-form-skip-map-2026-11-24.
    long_form_skip_map: str = "off"
    #: Dec 15 2026: an operator test hold. While the run's date is before this
    #: ISO date the show publishes NO long-form on YouTube, the weekly probe
    #: included; Shorts, the Apple video feed and the podcast are untouched.
    #: "" is no hold. It expires by itself (engine.youtube_policy.long_form_hold_active).
    long_form_hold_until: str = ""
    # Dec 1 2026 — a motion opening on the EN long-form (engine/long_form_motion.py):
    # the first seconds animate the long-form's own first scene (image to
    # video). "off" | "ab" (a hash of show and episode, independent of the
    # map A/B's parity) | "on". Held until the map-cut readout (Dec 15).
    long_form_motion_open: str = "off"
    long_form_motion_seconds: int = 6
    long_form_motion_model: str = "grok-imagine-video-1.5-lite"
    long_form_motion_resolution: str = "720p"
    long_form_motion_max_cost_usd: float = 0.30
    long_form_motion_budget_seconds: float = 180.0
    # Dec 1 2026 — the long-form's body follows its stories
    # (engine/story_body.py): pictures in proportion to each story's
    # airtime, only its own inside its chapter, and its title on screen for
    # the whole story. "off" | "ab" (hash of show and episode, own salt) |
    # "on". Experiment long-form-story-body-2026-12-01.
    long_form_story_body: str = "off"
    # Dec 28 2026: a picture for every 15 s of a story (it was 30, and each
    # picture came back once or twice): about ten more a video, $0.20.
    long_form_story_seconds_per_shot: float = 15.0
    long_form_story_max_shots_per_story: int = 6
    long_form_story_max_shots: int = 36
    # Dec 29 2026 (engine/story_library.py): on a day that draws only four
    # pictures (the story body is off, or it is one of its test's other days)
    # the long video is cut by what is being said, from those and the older
    # ones the show already has. Nothing is bought.
    long_form_library_body: bool = False

    # End-screen CTA card on Shorts (May 2026). When enabled, the last
    # ``shorts_end_card_duration_seconds`` of the Shorts MP4 overlay a
    # translucent black panel with a "WATCH FULL EPISODE / Tap Subscribe ↗"
    # CTA — pointing the viewer at YouTube's own Subscribe button on
    # the Shorts player's right rail. Per-show texts let an operator
    # localise (Russian shows, etc.) or A/B different copy without
    # touching engine/video.py.
    shorts_end_card_enabled: bool = True
    # Sep 9 2026: the card asks for the SUBSCRIBE, not the full episode.
    # "WATCH FULL EPISODE" pointed at a surface the card cannot link
    # (the long-form URL lives in the comment/description) and the
    # measured funnel from 246k views/28d was 8 attributed site sessions;
    # subscribers are the operator's goal and are measured per video.
    shorts_end_card_main_text: str = "SUBSCRIBE"
    shorts_end_card_sub_text: str = "Never miss an episode ↓"
    shorts_end_card_duration_seconds: float = 3.0

    # Multiple Shorts per episode (May 2026). When > 1, the
    # smart-selector picks the top-N non-overlapping engaging windows
    # from the episode transcript and publishes each as its own
    # Short, with distinct title (taken from each window's opening
    # text) and distinct thumbnail. Default 1 preserves legacy
    # single-Short behaviour. Quota caveat: each Short upload costs
    # 1 600 quota units on the YouTube Data API; the @NerraNetwork
    # channel has 10 000/day total. With Tesla + MAB long+short
    # already at 6 400 (4 uploads × 1 600), only 2 extra Shorts fit
    # before hitting the cap. ``smart`` shorts_start_mode is
    # required: voice / first_chapter modes only know about one
    # offset so they ignore this knob and always produce 1 Short.
    shorts_per_episode: int = 1

    # ---- Staggered Shorts publishing (Aug 2026) ----
    # Short #1 publishes with the episode; later Shorts upload PRIVATE with
    # ``status.publishAt`` set to the channel's next optimal slots
    # (engine/shorts_stagger.py), so one episode's Shorts spread through the
    # day instead of competing with each other at publish time. Applies to
    # scheduled AND manual runs. Dataclass default False for backwards
    # compat (the x_cross_promo pattern); the network default lives in
    # shows/_defaults.yaml. Slots map channel → list of UTC hours; empty
    # falls back to engine.shorts_stagger.DEFAULT_SLOT_HOURS_UTC.
    shorts_stagger_enabled: bool = False
    shorts_stagger_slots_utc: Dict[str, list] = field(default_factory=dict)

    # ---- East-coast release schedule (Oct 17 2026, operator-directed) ----
    # The long-form and the hook Short upload private with ``publishAt`` at
    # the show's slot in engine/release_schedule.py (hook Short 7:00 ET +
    # 15 min x rank; long-form in the same slot since Oct 25) instead of going
    # public the minute the run ends (~4-6 AM ET). A passed slot publishes
    # now. Dataclass default False so legacy callers are byte-identical;
    # the network default lives in shows/_defaults.yaml.
    release_schedule_enabled: bool = False
    # Dec 1 2026 (engine.release_schedule.youtube_release_for): ``slot`` waits
    # for the slot above; ``upload`` goes public on upload (before Oct 17);
    # ``ab`` splits episodes by a hash. Off (``slot``) until the operator's go.
    youtube_release_mode: str = "slot"

    # ---- Dub long-form override (Aug 2026, operator-directed) ----
    # Channels whose dub publishes the LONG-FORM video regardless of the
    # adaptive policy's tier (the Shorts count still follows the policy —
    # this pins long on, it never touches the shorts ladder). The RU
    # long-form demotion (~9% retention, July 2026) is the evidence this
    # overrides; registered as the dub-long-form-probe experiment with a
    # readout date in docs/experiments.yaml. e.g. ``[ru, fr]``.
    dub_force_long_channels: List[str] = field(default_factory=list)

    # ---- Shorts progress bar (Aug 2026 render pass) ----
    # Thin animated Nerra-cyan bar across the top of every Short — the
    # standard short-video retention device (visible time remaining).
    # Render-only (no audio, outside landmine #17); opt out per show.
    shorts_progress_bar: bool = True

    # ---- Site-showcase video endings (Aug 2026, operator-directed) ----
    # The closing seconds of every long-form video overlay an outro card
    # rendered from DATA (engine/promo_card.py, Nov 3 2026): this show's
    # cover in its brand colour, a wall of the other free shows' covers,
    # the tagline from engine.brand, the URL in Nerra cyan and a QR to
    # the funnel-tagged show page (utm_content=outro). Shorts end cards
    # additionally paste a strip of show covers (``shorts_end_card_site_panel``).
    # The network value in _defaults.yaml is 3 s (the dataclass keeps the
    # Aug 2026 6 s for a caller that bypasses the YAML). Render/metadata
    # only — outside landmine #17. Best-effort everywhere: a failed
    # composite ships the legacy ending.
    outro_card_enabled: bool = True
    outro_card_duration_seconds: float = 6.0
    shorts_end_card_site_panel: bool = True

    # ---- Multi-platform distribution (Instagram Reels / TikTok / etc.) ----
    # When true, each published Short additionally gets (1) a "safe-zone"
    # variant MP4 with overlays lifted out of the bottom/right bands that IG
    # Reels and TikTok draw their own UI (caption + action rail) over, and
    # (2) a "<short>.social.json" sidecar carrying per-platform caption +
    # hashtags. Actual posting is handled by engine.social_publisher, which is
    # a clean no-op until the platform API credentials are configured. Default
    # false → YouTube-only behaviour is byte-for-byte unchanged.
    multi_platform_enabled: bool = False
    instagram_enabled: bool = False
    tiktok_enabled: bool = False
    # Safe-zone overlay tuning for the social variant (1080×1920). IG/TikTok
    # cover the bottom ~16% (caption + CTA) and right ~12% (like/share rail).
    # Captions are bottom-centre, so only the vertical margin needs lifting;
    # the URL pill + end-card are dropped (the caption text carries the link).
    social_caption_margin_v: int = 480     # ASS MarginV (px from bottom)
    social_drop_url_pill: bool = True
    social_drop_end_card: bool = True
    # R2 bucket key prefix for ready-to-post social assets (video + sidecar).
    # Empty = keep assets local only (no upload).
    social_r2_prefix: str = ""


@dataclass
class ShowConfig:
    name: str = ""
    slug: str = ""
    description: str = ""
    sources: List[SourceConfig] = field(default_factory=list)
    x_accounts: List[XAccountConfig] = field(default_factory=list)
    # X *sourcing* toggle, independent of X *posting* (publishing.x_enabled).
    # None = inherit x_enabled (back-compat); True/False = explicit override.
    # Lets a non-posting show (e.g. MAB) still read its curated X accounts
    # for content. See engine.fetcher.x_fetch_allowed.
    x_fetch_enabled: Optional[bool] = None
    keywords: List[str] = field(default_factory=list)
    # Case-insensitive regex patterns; articles whose TITLE matches any are
    # dropped at fetch time. For suppressing recurring almanac/evergreen
    # content (moon calendars, planet-visibility roundups, "this day in
    # history") — see engine.utils.drop_excluded_titles.
    exclude_title_patterns: List[str] = field(default_factory=list)
    # Nov 11 2026: publishers a show never cites. Each entry is a domain
    # (matched on the article URL's host, subdomains included) or a
    # publisher name (matched whole, case-insensitive, on ``source_name`` —
    # the only signal on an unresolved Google News link). See
    # engine.utils.drop_excluded_titles.
    exclude_sources: List[str] = field(default_factory=list)
    # Oct 17 2026: a local news show never reads sports betting lines
    # (Vancouver Ep025 aired a sportsbook moneyline). True adds
    # engine.utils.BETTING_LINE_TITLE_PATTERNS to the title filter and strips
    # betting-line sentences from article text before the prompt.
    exclude_betting_lines: bool = False
    # Words that are never a story's "primary entity" for the entity dedup
    # (engine.utils.deduplicate_by_entity, max two articles per entity).
    # Sep 23 2026: on a local show the first capitalised phrase of almost
    # every headline is the TOWN, so Collingwood Weekly Ep1 lost 29 of 73
    # articles as "duplicates" of "Collingwood" / "Wasaga Beach" and the
    # week read thin. An entity made only of these words is ignored and
    # the next candidate is used. Empty (default) = byte-identical.
    entity_dedup_ignore: List[str] = field(default_factory=list)
    # Digest lints (Sep 23 2026, engine/digest_lint.py): structural checks a
    # show opts into by name; a finding rides the existing one-shot
    # structural regeneration. Empty (default) = byte-identical.
    digest_lints: List[str] = field(default_factory=list)
    # Sections whose contract is to cite an earlier story (Sep 24 2026):
    # MAG 7's Counterpoint rebuts the lead, a calendar dates a covered
    # story's next step. engine.digest_overlap skips these sections, so
    # a shared Source URL there is never a "duplicate" — MAG 7 Ep2 lost
    # both sections, headers included, to the same-URL rule. Empty = every
    # section is compared (legacy).
    digest_overlap_exempt_sections: List[str] = field(default_factory=list)
    # Nov 24 2026: one-item sections that KEEP their story when it repeats an
    # earlier item; the earlier item is removed instead (never the lead).
    # Tesla's Short Spot shipped empty on 19 of 30 digests without it.
    digest_overlap_claiming_sections: List[str] = field(default_factory=list)
    # Dec 1 2026: ask once for a short podcast-app title when the hook will
    # not fit the feed title whole (engine.app_title). Display surfaces only.
    # Tesla and SpaceX get the same call through their prompt's TITLE line.
    app_title_followup: bool = False
    # Lints that BLOCK when they still fire after the one-shot structural
    # regeneration (Sep 24 2026): the episode is skipped with a marker, never
    # stripped. Opt-in per show; Peptides Ep2 shipped "Doses of 7 mg and
    # 14 mg" past a dose_terms finding that had fired twice.
    digest_lints_blocking: List[str] = field(default_factory=list)
    # How X posts may serve as sources (Sep 23 2026). "any" = legacy: every
    # post becomes an article under its x.com URL. "linked_only" = a post is
    # kept only when it links an article, and that article URL becomes the
    # source (the post is context). "secondary" = posts are kept but ranked
    # after every RSS/hook article (they cannot lead). Omni View Africa &
    # Middle East Ep1 credited 6 of 6 sources to x.com — BBC Africa's and
    # Al Jazeera's own posts about their own articles.
    x_posts_as_sources: str = "any"
    # Local shows (Sep 23 2026): an article must name one of these places
    # in its title or opening text or it is dropped before the digest
    # (metric articles_dropped_off_region). Empty = no guard.
    region_allowlist: List[str] = field(default_factory=list)
    # Launch-cohort follow-up (Sep 23 2026): primary publishers a show
    # wants the digest to lean on for its lead claims (regulators, courts,
    # journals, the city's own newsroom). An article from one of these
    # hosts gets a relevance bonus so it survives the prompt cap and its
    # listing carries a "[preferred primary source]" tag. Empty = no-op.
    preferred_domains: List[str] = field(default_factory=list)
    # Story-recurrence memory (Aug 2026): annotate fetched articles that
    # match the ContentTracker's recent-headline window with an inline
    # "already covered — update, don't re-tell" note in the digest
    # prompt's article listing. Data-side, deterministic, no LLM calls
    # (engine/story_recurrence.py). Built after the Fort Bend story ran
    # in 5 of 10 Tesla episodes past three existing dedup layers.
    # Default False; the daily news shows opt in per-YAML.
    story_recurrence: bool = False
    # Dec 1 2026: the recurrence note carries the sentence the show aired
    # (engine.story_recurrence.ToldLookup, from the content lake). Default on
    # wherever story_recurrence is on; false gives the headline-only note.
    story_recurrence_told: bool = True
    # Nov 14 2026: beat names the podcast prompt requires (SpaceX's "name
    # the stage" rule) that the script's phrase-loop detector must not
    # read as a loop (engine.validation.detect_phrase_repetition). An
    # n-gram containing one of these whole-word terms never fires the
    # anti-repetition script retry. Empty = byte-identical.
    repetition_exempt_terms: List[str] = field(default_factory=list)
    # Same-story clustering (Oct 2026, engine/story_clusters.py): articles
    # that tell ONE story from several outlets carry an inline "write one
    # item, fold this angle in" note in the digest prompt. Tesla Ep622
    # carried the Model 3 refresh as eight items and spoke it five times.
    # Default False; the news shows opt in per-YAML.
    story_clusters: bool = False
    # Dec 4 2026 (engine/story_breadth.py): a story at least three outlets
    # carry keeps its two best articles through the prompt cap, and its
    # listing says how many outlets carry it. False = byte-identical.
    story_breadth: bool = True
    # A cluster the digest still told as several items is a STRUCTURAL
    # defect (Oct 17 2026 readout of story-clusters-2026-10-01: Tesla
    # retold a clustered story on 12 of its first 14 post-merge episodes —
    # the inline annotation is read past). Opt-in: it spends the one-shot
    # structural regeneration, so it is on only where the annotation
    # missed on a majority of episodes.
    story_clusters_regen: bool = False
    # The hook's story is item one (Oct 14 2026, engine/hook_item.py): the
    # numbered item that shares the most salient words with the hook moves
    # to the top of its section after the overlap dedupe, so the script's
    # body opens on the story the cold open sold. Data-side, opt-in on the
    # shows whose hook is written from a numbered list.
    hook_item_first: bool = False
    # Dec 8 2026: the deep dive keeps the story it re-tells and the body item
    # goes, in the digest and the script (engine/deep_dive_claim.py). Off is
    # byte-identical. AUDIO.
    deep_dive_claims_item: bool = False
    web_search_queries: List[str] = field(default_factory=list)
    # Run web_search_queries on EVERY episode, not only when the on-topic
    # article count falls below min_articles. For shows whose key sources
    # publish no RSS (offshore_north: imoca.org, theoceanrace.com), web
    # search is load-bearing — a healthy RSS count from aggregators must
    # not silence the only route to the primary sources. Default False:
    # every other show keeps the count-gated behavior.
    web_search_always: bool = False
    # Open the articles, don't just list them (Sep 14 2026 Offshore North
    # review; engine/article_text.py). N = how many of the prompt's
    # articles get their FULL TEXT rendered under the headline — the
    # campaign's own channels first, then newest-first. Feed bodies
    # (``content:encoded``) are used with no HTTP; the rest are fetched.
    # 0 (default) = every other show is byte-identical: headline +
    # description only, exactly as before.
    fetch_full_text: int = 0
    fetch_full_text_chars: int = 2500
    # Dec 28 2026 (flagship depth review, engine/lead_story.py): the story
    # the most outlets carry in today's listing is found with a looser,
    # seed-centred match; its members carry its real outlet count, the
    # digest prompt gets a one-line fact block naming it, and up to N of its
    # outlets are read in full at ``lead_story_chars`` (failed or paywalled
    # pages are replaced by the next outlet). On a show that opts in, a HOOK
    # whose story at least LIVE_MIN_OUTLETS outlets carry today is never
    # sent back by the repeat-hook gate (the running-story note already
    # tells the model it may lead). 0 (default) = byte-identical.
    lead_story_outlets: int = 0
    lead_story_chars: int = 4000
    # Dec 28 2026 (same review, engine/lead_writer.py): the digest's item 1
    # is written again on its own from the articles on that story (one call
    # finds the facts, one tells them, one reads each sentence against its
    # article), checked in code sentence by sentence, and kept only when it
    # tells no less than the old item, its headline and what the hook
    # promises. A show whose script is written with its digest
    # (``llm.combined_generation``) never runs it. False = byte-identical.
    lead_writer: bool = False
    # Dec 28 2026 (same review, engine/item_writer.py): then up to this many
    # of the other numbered items under sixty words are written again the
    # same way, each from its own article, in about a hundred words.
    # 0 = byte-identical.
    item_writer: int = 0
    # Jan 1 2027 (non-flagship review): an item with fewer words than this was
    # not told by the digest call and is written from its page. Planetterrian's
    # items ran 45-65 words with no lab, sample size or method in them, just
    # over the sixty-word line. 0 = ``engine.item_writer.TOLD_WORDS``.
    item_writer_told_words: int = 0
    #: Jan 2 2027: the item writer is told its listener has no training in the
    #: field, an item from a preprint's page (or in more lab names than
    #: ``reading_copy_codes_max``) is written again at any length, and the
    #: plainer telling is kept (engine.item_writer.PLAIN). False = as before.
    item_writer_plain_words: bool = False
    #: Jan 2 2027 (Models & Agents): an item that rests on a preprint's page is
    #: written again at any length, for a listener who builds with these
    #: systems (engine.item_writer.PAPER).
    item_writer_papers: bool = False
    # Dec 28 2026 (same review, engine/essay_writer.py): last the closing
    # analysis (a DEEP_DIVE_DISTINCT_SECTIONS section), written from pages one
    # web search finds to explain a question the day's stories leave open. The
    # digest's own essay stays when that does not work out. False =
    # byte-identical.
    essay_writer: bool = False
    #: Jan 2 2027: the section the essay writer writes, on a show whose digest
    #: has two essay sections (Planetterrian's Spotlight comes before its
    #: Science Deep Dive and is a story). "" = the first one.
    essay_writer_section: str = ""
    #: Jan 2 2027: on a show whose digest builds its essay from a page of its
    #: own, the essay writer writes only the essay the host could not read: one
    #: that tells a story the episode has told, or one a checker left under
    #: forty words (engine.reading_copy.essay_to_write). False = every day.
    essay_writer_when_retold: bool = False
    # Dec 28 2026 (same review, engine/missed_stories.py): before those steps a
    # second reader compares the finished digest with the day's list and adds
    # up to this many stories it left out: a numbered item when a page of the
    # story opens (``item_writer`` then tells it), else a sentence in Also
    # Today. 0 = byte-identical.
    missed_stories: int = 0
    # Dec 30 2026 (same review, engine/reading_copy.py): what the script call is
    # handed when those steps have finished the stories. True = every section and
    # story by its name, its sentences, and who reported it said once in them,
    # for a prompt that reads them (``_shared/finished_stories.txt``). False =
    # the cleaned digest, byte-identical.
    reading_copy: bool = False
    # Jan 1 2027 (non-flagship review): on a show whose essay comes from the
    # digest call (no ``essay_writer``), an essay that rests only on the page of
    # a story the copy has already told is left out of the copy, because the
    # host reads an essay whole (Planetterrian's Science Deep Dive cited an
    # item's own page on 3 of 16 days and told that item again). The page
    # keeps it. False = byte-identical.
    reading_copy_essay_once: bool = False
    #: A story that carries more lab codes than this (a gene, a variant, a
    #: compound number) stays on the page and is not read aloud. 0 = off.
    reading_copy_codes_max: int = 0
    # Dec 30 2026 (same review, engine/second_reading.py): every line of the
    # finished digest that none of those steps wrote (a short item they left,
    # a post, the Short Spot, a headline) is read beside the page it cites, and
    # one the page contradicts is put right from it or left out. False =
    # byte-identical.
    second_reading: bool = False
    # Oct 19 2026: how many fetched articles the digest prompt lists after
    # the relevance sort (run_show's MAX_ARTICLES_FOR_LLM — a literal 40
    # since May 2026). The operator asked that sourced news be REPORTED
    # rather than discarded: the prompt now carries an Also Today run for
    # every remaining qualifying story, so the list it chooses from grew to
    # DEFAULT_MAX_PROMPT_ARTICLES. 0 = the default; hook articles keep their
    # own bounded slot (MAX_HOOK_ARTICLES_FOR_LLM).
    max_prompt_articles: int = 0
    # Remove "No X was disclosed" sentences from the digest and the script
    # (engine/absence_sentences.py, Sep 22 2026 new-show Ep1s). Opt-in;
    # False = every other show byte-identical.
    absence_sentence_filter: bool = False
    # Remove host-experience lines ("the same pressure systems I read from
    # the flight deck", the brief's "Dan's lens") from the digest and the
    # script (engine/host_experience.py, Oct 30 2026, Offshore North).
    # Opt-in; False = every other show byte-identical.
    host_experience_filter: bool = False
    # Which shapes that filter removes (Nov 3 2026, Env Intel): ``frames``
    # (default — Dan's flying / foiling / sailing frames and the "Dan's lens"
    # label, the Offshore North path, byte-identical) or ``experience``
    # (first-person professional-experience claims — "the mistake I see most
    # often", "in my experience", "I've seen", "my clients" — the invented
    # consulting career Env Intel's prompt used to ask for). Validated
    # against ``engine.host_experience.HOST_EXPERIENCE_MODES`` at load.
    host_experience_mode: str = "frames"
    # How far back the X account fetch looks. 24 (default) = the prompt
    # every show has always sent; the weekly shows read their whole week.
    x_lookback_hours: int = 24
    # Nothing older than this many days is news (Sep 18 2026, Offshore
    # North round-1 fix 8): an article whose PAGE publish date (meta /
    # JSON-LD, read during the full-text fetch) or feed date is older is
    # dropped before the prompt sees it — Google News re-surfaces old
    # items under fresh index dates (Ep005 reported the 1 Sep race start
    # on 14 Sep). Sources with their own ``window_hours`` are exempt (the
    # campaign's own channels are read on a 30-day window by design).
    # 0 (default) = off, every other show byte-identical.
    stale_article_days: int = 0
    # Sep 30 2026 (network review): pages the run may open to date the
    # articles nothing trustworthy dated — undated feed entries, Google
    # News items (an index date, not the article's), web-search results,
    # X-linked articles. The page's own date then feeds the stale gate
    # and the prompt's newest-first order. 0 = off. A clean-feed day
    # opens nothing; see engine/article_dates.py.
    date_probe_max: int = 40
    # Sep 30 2026 (network review): opt-in rotation memory for sentence
    # FRAMES — the show's last scripts are mined for openers that recur
    # with different tails and the podcast prompt gets a do-not-open-with
    # list for today (engine/frame_memory.py, rendered through the shared
    # snippets' {recent_frames_block}). Prompt context changes: A/B-listen.
    frame_memory: bool = False
    # Dec 1 2026: regexes for openers the show's prompt REQUIRES (a
    # disclosure, a mandated label) — never banned by frame memory. Runtime
    # wording (closing, network plug, hook blocks) is exempted automatically.
    frame_memory_exempt: List[str] = field(default_factory=list)
    # Nov 1 2026 (operator decision on the Models & Agents review): opt-in
    # data-side name list — the two-pass script prompt gets the names the
    # digest carries ({names_to_keep_block}, engine/names_to_keep.py). ""
    # on a show that has not opted in and on the combined path. Prompt
    # context changes: A/B-listen.
    names_to_keep: bool = False
    min_articles: int = 3  # Minimum articles before expanding search
    min_articles_skip: int = 3  # Hard cutoff — skip episode if fewer articles
    # Progressive fetch-window ladder, in hours, widest last. Empty = use
    # the network default (24 → 48 → 72), which is tuned for DAILY shows.
    #
    # A show whose publication interval exceeds the widest stage can never
    # see its own period: Offshore North publishes Monday covering seven
    # days, and on the 2026-08-04 run the 72h ceiling starved it to 6
    # on-topic articles from 2 of 17 feeds. The pipeline only reached 46
    # articles by switching keyword filtering OFF, i.e. by going
    # off-topic, and the resulting digest came out at 596 words against a
    # 1300 target. Set this to cover the show's own cadence.
    fetch_expansion_hours: List[int] = field(default_factory=list)
    min_audio_duration: int = 0  # Minimum audio seconds — skip if shorter (0 = disabled)
    max_weekly_cost_usd: float = 0.0  # 0 = no limit; >0 skips episode if 7-day spend exceeds
    # Item 4 stronger breakers (May 2026 review)
    max_weekly_tts_chars: int = 0          # 0 = off; summed from recent metrics_ep*.json
    max_weekly_grok_images: int = 0        # 0 = off
    max_tts_chars_per_episode: int = 0     # hard stop before synthesis (0 = off)
    max_grok_images_per_episode: int = 0   # hard stop before image gen (0 = off)
    llm: LLMConfig = field(default_factory=LLMConfig)
    tts: TTSConfig = field(default_factory=TTSConfig)
    audio: AudioConfig = field(default_factory=AudioConfig)
    publishing: PublishingConfig = field(default_factory=PublishingConfig)
    episode: EpisodeConfig = field(default_factory=EpisodeConfig)
    storage: StorageConfig = field(default_factory=StorageConfig)
    analytics: AnalyticsConfig = field(default_factory=AnalyticsConfig)
    newsletter: NewsletterConfig = field(default_factory=NewsletterConfig)
    chapters: ChaptersConfig = field(default_factory=ChaptersConfig)
    content_tracking: ContentTrackingConfig = field(default_factory=ContentTrackingConfig)
    source_integrity: SourceIntegrityConfig = field(default_factory=SourceIntegrityConfig)
    slow_news: SlowNewsConfig = field(default_factory=SlowNewsConfig)
    content_freshness: ContentFreshnessConfig = field(default_factory=ContentFreshnessConfig)
    youtube: YouTubeConfig = field(default_factory=YouTubeConfig)
    multilingual: MultilingualConfig = field(default_factory=MultilingualConfig)
    grok_leads: GrokLeadsConfig = field(default_factory=GrokLeadsConfig)
    video_podcast: VideoPodcastConfig = field(default_factory=VideoPodcastConfig)
    funnel: FunnelConfig = field(default_factory=FunnelConfig)
    access: AccessConfig = field(default_factory=AccessConfig)
    # Weekly-summary segment (July 2026). When ``true`` and the runner
    # ticks on a Sunday, the show runs a NORMAL daily episode AND weaves
    # in one short "week in review" segment synthesised from the past 7
    # days of episodes in the content lake. (This replaced the retired
    # full weekly-recap mode, which turned the whole Sunday episode into a
    # look-back.) The daily-cadence news shows (OV, PT, FF, M&A, MAB, MIT,
    # TST, SpaceX) opt in.
    weekly_summary_segment: bool = False
    # Narrative mode (May 2026 — Unintended Consequences). When
    # ``true``, the runner skips the RSS/X fetch and the slow-news
    # fallback and pulls the next unproduced topic from
    # ``topic_queue_file`` into the episode-brief prompt. Used for
    # evergreen story-driven shows that don't depend on daily news
    # cycles. Since Oct 9 2026 ``narrative_research`` can add one web
    # search's worth of sources to that prompt.
    narrative_mode: bool = False
    topic_queue_file: str = ""
    # Oct 9 2026: a narrative run retrieves up to this many sources for
    # its topic with one web search (engine.fetcher.
    # fetch_topic_research_articles) and feeds them to the episode prompt
    # as {research_sources}; the claims gate verifies against the pages.
    # 0 = off (the pre-Oct-9 brief-only run).
    narrative_research: int = 0
    # Oct 11 2026: the fewest research sources a narrative topic needs to be
    # written at all. 0 = legacy (an empty search wrote from the brief). UC
    # Ep139 aired an invented premise — "the Argentine government issued
    # licences off South Georgia", a British territory — from a restock
    # brief with 0 research sources and 0 claims, and the gate passed. A
    # topic under the floor is skipped for today (recorded as a gate block,
    # so it defers after two) and the next one is tried.
    narrative_research_min: int = 0
    # Dec 1 2026: one extra line for the topic-research search's rules
    # (e.g. First Principles asks for the raw inputs' prices, which its
    # magic-wand floor needs and the general search seldom returned).
    # Empty = the search prompt is byte-identical. Still ONE search call.
    narrative_research_focus: str = ""
    # Oct 9 2026: read at most this many of ``x_accounts`` per run, on a
    # date-seeded rotation so the whole list is still read over the week.
    # Every X account is ONE xAI search call (~$0.02 + tokens); the
    # launch-cohort shows listed 7–9 accounts for 4–23 downloads a week,
    # so the X fetch was the largest line in their credit files. 0 = all
    # (every established show is unchanged).
    x_accounts_per_run: int = 0
    # Per-episode deep-dive override (see DeepDiveConfig). Distinct from
    # narrative_mode: the show stays news-driven by default and only a
    # scheduled / forced episode runs as a standalone deep dive.
    deep_dive: DeepDiveConfig = field(default_factory=DeepDiveConfig)
    # Recursive narrative-memory (Phase 3). When true, the show's pre_fetch
    # hook injects a {narrative_memory_section} block (programs + open
    # questions + mined themes) into the digest/podcast prompts, and its
    # post_generate hook mines themes from each episode. Per-show config lives
    # in engine.show_memory.SHOW_MEMORY_CONFIGS. Default false = no-op.
    memory_enabled: bool = False


# ---------------------------------------------------------------------------
# Loader
# ---------------------------------------------------------------------------

def _build_sources(raw: list) -> List[SourceConfig]:
    """Convert a list of dicts or strings into SourceConfig objects."""
    sources = []
    for item in raw or []:
        if isinstance(item, str):
            sources.append(SourceConfig(url=item))
        elif isinstance(item, dict):
            sources.append(SourceConfig(
                url=item.get("url", ""),
                label=item.get("label", ""),
                freshness_report=bool(item.get("freshness_report", False)),
                window_hours=int(item.get("window_hours", 0) or 0),
                max_articles=int(item.get("max_articles", 0) or 0),
            ))
    return sources


def _build_x_accounts(raw: list) -> List[XAccountConfig]:
    """Convert a list of dicts into XAccountConfig objects."""
    accounts = []
    for item in raw or []:
        if isinstance(item, dict):
            handle = item.get("handle", "").lstrip("@")
            if handle:
                accounts.append(XAccountConfig(
                    handle=handle,
                    label=item.get("label", f"@{handle}"),
                    max_posts=item.get("max_posts", 5),
                    on_topic_only=bool(item.get("on_topic_only", False)),
                    topic_keywords=[str(k) for k in (item.get("topic_keywords") or []) if str(k).strip()],
                ))
    return accounts


def _build_section_markers(raw: list) -> List[SectionMarker]:
    """Convert a list of dicts into SectionMarker objects."""
    markers = []
    for item in raw or []:
        if isinstance(item, dict):
            markers.append(SectionMarker(
                pattern=item.get("pattern", ""),
                title=item.get("title", ""),
                where=item.get("where", ""),
                digest_section=item.get("digest_section", "") or "",
            ))
    return markers


def _build_chapters(raw: dict) -> ChaptersConfig:
    """Build a ChaptersConfig from a dict, handling nested section_markers."""
    if not raw or not isinstance(raw, dict):
        return ChaptersConfig()
    markers = _build_section_markers(raw.get("section_markers"))
    enabled = raw.get("enabled", True)
    known_sections_only = bool(raw.get("known_sections_only", False))
    return ChaptersConfig(
        enabled=enabled,
        section_markers=markers,
        known_sections_only=known_sections_only,
    )


def _build_nested(cls, raw: dict):
    """Instantiate a dataclass from a dict, ignoring unknown keys.

    Unknown keys are dropped for forward/backward compat, but LOUDLY —
    a silently-ignored knob cost the Tesla smart-Shorts selector a month
    of running at the wrong threshold (the YAML set a field the
    dataclass didn't declare; see YouTubeConfig.shorts_min_score_threshold).
    """
    if not raw or not isinstance(raw, dict):
        return cls()
    known = {f.name for f in cls.__dataclass_fields__.values()}
    unknown = set(raw) - known
    if unknown:
        logger.warning(
            "%s: ignoring unknown config key(s) %s — add the field to the "
            "dataclass in engine/config.py if it's meant to do something",
            cls.__name__, sorted(unknown),
        )
    return cls(**{k: v for k, v in raw.items() if k in known})


def _deep_merge(base: dict, override: dict) -> dict:
    """Deep-merge *override* into *base* (fully recursive).

    This was upgraded from one-level to recursive as part of the
    May 2026 maintainability improvements (item 1 in the review plan).
    """
    merged = dict(base)
    for key, value in override.items():
        if key in merged and isinstance(merged[key], dict) and isinstance(value, dict):
            merged[key] = _deep_merge(merged[key], value)
        else:
            merged[key] = value
    return merged


def discover_show_slugs(shows_dir: Path | None = None) -> list[str]:
    """Centralized discovery of all active show slugs.

    This is the single source of truth for "which shows exist" to eliminate
    the duplication currently spread across run_show.py, generate_dashboard.py,
    archive scripts, scaffold, etc. (part of the larger pipeline extraction
    and maintainability work from the May 2026 review).
    """
    if shows_dir is None:
        shows_dir = Path(__file__).resolve().parent.parent / "shows"

    NON_SHOW = {"pronunciation_map", "network_meta", "scaffold_pending",
                "translation_overrides"}
    slugs: list[str] = []
    for p in sorted(shows_dir.glob("*.yaml")):
        stem = p.stem
        if stem.endswith("_template"):
            continue
        if stem.startswith("_"):
            continue
        if stem in NON_SHOW:
            continue
        slugs.append(stem)
    return slugs


def _host_experience_mode(value) -> str:
    """``host_experience_mode`` as written, defaulting to ``frames``; an
    unknown mode RAISES at load (the access.mode rule) rather than letting
    run_show's non-fatal wrapper turn it into a filter that removes nothing."""
    from engine.host_experience import HOST_EXPERIENCE_MODES

    mode = str(value or "frames").strip().lower()
    if mode not in HOST_EXPERIENCE_MODES:
        raise ValueError(
            f"host_experience_mode must be one of {HOST_EXPERIENCE_MODES}, got {value!r}")
    return mode


def _audio_config(raw) -> AudioConfig:
    """The ``audio:`` block as an :class:`AudioConfig`; ``voice_dynamics``
    (Nov 3 2026) must name an ``engine.audio.VOICE_DYNAMICS`` stage or be
    empty, and an unknown name RAISES at load (the access.mode rule): a
    misspelt trial value that quietly shipped the legacy chain would make
    the trial's readout measure nothing."""
    from engine.audio import VOICE_DYNAMICS

    audio = _build_nested(AudioConfig, raw)
    name = str(audio.voice_dynamics or "").strip().lower()
    if name and name not in VOICE_DYNAMICS:
        raise ValueError(
            f"audio.voice_dynamics must be one of {sorted(VOICE_DYNAMICS)} or empty, "
            f"got {audio.voice_dynamics!r}")
    audio.voice_dynamics = name
    return audio


def load_config(yaml_path: str | Path) -> ShowConfig:
    """Load a show configuration from a YAML file.

    If ``shows/_defaults.yaml`` exists alongside the show config, it is
    loaded first and the show-specific values are deep-merged on top.
    This allows network-wide defaults (storage, TTS tuning, analytics)
    to be defined once instead of repeated in every show YAML.

    Parameters
    ----------
    yaml_path:
        Path to a YAML file (absolute or relative to cwd).

    Returns
    -------
    ShowConfig
        Fully populated config with defaults for any missing fields.
    """
    path = Path(yaml_path)
    if not path.exists():
        raise FileNotFoundError(f"Config file not found: {path}")

    # Load network defaults if available
    defaults_path = path.parent / "_defaults.yaml"
    defaults: dict = {}
    if defaults_path.exists():
        with open(defaults_path, "r", encoding="utf-8") as f:
            defaults = yaml.safe_load(f) or {}

    with open(path, "r", encoding="utf-8") as f:
        show_data = yaml.safe_load(f) or {}

    data = _deep_merge(defaults, show_data)

    config = ShowConfig(
        name=data.get("name", ""),
        slug=data.get("slug", ""),
        description=data.get("description", ""),
        sources=_build_sources(data.get("sources")),
        x_accounts=_build_x_accounts(data.get("x_accounts")),
        x_fetch_enabled=data.get("x_fetch_enabled"),
        keywords=data.get("keywords", []),
        exclude_title_patterns=data.get("exclude_title_patterns", []),
        exclude_sources=[str(x) for x in (data.get("exclude_sources") or [])],
        exclude_betting_lines=bool(data.get("exclude_betting_lines", False)),
        entity_dedup_ignore=[str(w) for w in (data.get("entity_dedup_ignore") or [])],
        story_recurrence=bool(data.get("story_recurrence", False)),
        story_recurrence_told=bool(data.get("story_recurrence_told", True)),
        repetition_exempt_terms=[str(x) for x in (data.get("repetition_exempt_terms") or [])],
        story_clusters=bool(data.get("story_clusters", False)),
        story_breadth=bool(data.get("story_breadth", True)),
        story_clusters_regen=bool(data.get("story_clusters_regen", False)),
        hook_item_first=bool(data.get("hook_item_first", False)),
        deep_dive_claims_item=bool(data.get("deep_dive_claims_item", False)),
        web_search_queries=data.get("web_search_queries", []),
        web_search_always=bool(data.get("web_search_always", False)),
        fetch_full_text=int(data.get("fetch_full_text", 0) or 0),
        fetch_full_text_chars=int(data.get("fetch_full_text_chars", 2500) or 2500),
        lead_story_outlets=int(data.get("lead_story_outlets", 0) or 0),
        lead_story_chars=int(data.get("lead_story_chars", 4000) or 4000),
        lead_writer=bool(data.get("lead_writer", False)),
        item_writer=int(data.get("item_writer", 0) or 0),
        item_writer_told_words=int(data.get("item_writer_told_words", 0) or 0),
        item_writer_plain_words=bool(data.get("item_writer_plain_words", False)),
        item_writer_papers=bool(data.get("item_writer_papers", False)),
        essay_writer=bool(data.get("essay_writer", False)),
        essay_writer_section=str(data.get("essay_writer_section", "") or ""),
        essay_writer_when_retold=bool(data.get("essay_writer_when_retold", False)),
        missed_stories=int(data.get("missed_stories", 0) or 0),
        reading_copy=bool(data.get("reading_copy", False)),
        reading_copy_essay_once=bool(data.get("reading_copy_essay_once", False)),
        reading_copy_codes_max=int(data.get("reading_copy_codes_max", 0) or 0),
        second_reading=bool(data.get("second_reading", False)),
        max_prompt_articles=int(data.get("max_prompt_articles", 0) or 0),
        absence_sentence_filter=bool(data.get("absence_sentence_filter", False)),
        host_experience_filter=bool(data.get("host_experience_filter", False)),
        host_experience_mode=_host_experience_mode(data.get("host_experience_mode")),
        digest_lints=[str(x) for x in (data.get("digest_lints") or [])],
        digest_overlap_exempt_sections=[str(x) for x in (data.get("digest_overlap_exempt_sections") or [])],
        digest_overlap_claiming_sections=[str(x) for x in (data.get("digest_overlap_claiming_sections") or [])],
        app_title_followup=bool(data.get("app_title_followup", False)),
        digest_lints_blocking=[str(x) for x in (data.get("digest_lints_blocking") or [])],
        x_posts_as_sources=str(data.get("x_posts_as_sources", "any") or "any"),
        region_allowlist=[str(x) for x in (data.get("region_allowlist") or [])],
        preferred_domains=[str(x).strip().lower() for x in (data.get("preferred_domains") or []) if str(x).strip()],
        x_lookback_hours=int(data.get("x_lookback_hours", 24) or 24),
        stale_article_days=int(data.get("stale_article_days", 0) or 0),
        date_probe_max=int(data.get("date_probe_max", 40) if data.get("date_probe_max") is not None else 40),
        frame_memory=bool(data.get("frame_memory", False)),
        frame_memory_exempt=[str(x) for x in (data.get("frame_memory_exempt") or []) if str(x).strip()],
        names_to_keep=bool(data.get("names_to_keep", False)),
        min_articles=data.get("min_articles", 3),
        min_articles_skip=data.get("min_articles_skip", 3),
        fetch_expansion_hours=[
            int(h) for h in (data.get("fetch_expansion_hours") or [])
        ],
        min_audio_duration=int(
            data.get("min_audio_duration")
            or (data.get("audio") or {}).get("min_audio_duration")
            or 0
        ),
        max_weekly_cost_usd=float(data.get("max_weekly_cost_usd", 0.0)),
        max_weekly_tts_chars=int(data.get("max_weekly_tts_chars", 0) or 0),
        max_weekly_grok_images=int(data.get("max_weekly_grok_images", 0) or 0),
        max_tts_chars_per_episode=int(data.get("max_tts_chars_per_episode", 0) or 0),
        max_grok_images_per_episode=int(data.get("max_grok_images_per_episode", 0) or 0),
        llm=_build_nested(LLMConfig, data.get("llm")),
        tts=_build_nested(TTSConfig, data.get("tts")),
        audio=_audio_config(data.get("audio")),
        publishing=_build_nested(PublishingConfig, data.get("publishing")),
        episode=_build_nested(EpisodeConfig, data.get("episode")),
        storage=_build_nested(StorageConfig, data.get("storage")),
        analytics=_build_nested(AnalyticsConfig, data.get("analytics")),
        newsletter=_build_nested(NewsletterConfig, data.get("newsletter")),
        chapters=_build_chapters(data.get("chapters")),
        content_tracking=_build_nested(ContentTrackingConfig, data.get("content_tracking")),
        source_integrity=_build_nested(SourceIntegrityConfig, data.get("source_integrity")),
        slow_news=_build_nested(SlowNewsConfig, data.get("slow_news")),
        content_freshness=_build_nested(ContentFreshnessConfig, data.get("content_freshness")),
        youtube=_build_nested(YouTubeConfig, data.get("youtube")),
        multilingual=_build_nested(MultilingualConfig, data.get("multilingual")),
        grok_leads=_build_nested(GrokLeadsConfig, data.get("grok_leads")),
        video_podcast=_build_nested(VideoPodcastConfig, data.get("video_podcast")),
        funnel=_build_nested(FunnelConfig, data.get("funnel")),
        access=_build_nested(AccessConfig, data.get("access")),
        # Accept the legacy ``weekly_recap_on_sunday`` key as a fallback so any
        # unmigrated YAML keeps working (the field was renamed July 2026 when
        # the full Sunday-recap mode became a small in-episode segment).
        weekly_summary_segment=bool(
            data.get("weekly_summary_segment",
                     data.get("weekly_recap_on_sunday", False))
        ),
        narrative_mode=bool(data.get("narrative_mode", False)),
        topic_queue_file=str(data.get("topic_queue_file", "") or ""),
        narrative_research=int(data.get("narrative_research", 0) or 0),
        narrative_research_min=int(data.get("narrative_research_min", 0) or 0),
        narrative_research_focus=str(data.get("narrative_research_focus", "") or "").strip(),
        x_accounts_per_run=int(data.get("x_accounts_per_run", 0) or 0),
        deep_dive=_build_nested(DeepDiveConfig, data.get("deep_dive")),
        memory_enabled=bool(data.get("memory_enabled", False)),
    )
    logger.info("Loaded config for '%s' from %s", config.name, path)
    return config
