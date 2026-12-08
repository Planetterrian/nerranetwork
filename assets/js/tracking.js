/**
 * Nerra Network — Marketing Event Tracking
 *
 * Wraps gtag() and Plausible event calls so they're safe no-ops when
 * analytics aren't configured. Tracks key conversions:
 *   - Newsletter signup (Buttondown form submit)
 *   - Podcast directory click (Apple, Spotify, RSS)
 *   - Episode play (audio element play event)
 *   - Real-user vitals (one web_vital event per metric per page)
 *
 * Cookie consent is managed via Google Consent Mode v2 — gtag is
 * loaded but ad/analytics storage is denied until the user accepts.
 */
(function () {
    'use strict';

    // Safe wrapper — does nothing if gtag isn't loaded
    function track(eventName, params) {
        try {
            if (typeof window.gtag === 'function') {
                window.gtag('event', eventName, params || {});
            }
            // Plausible custom events (alias if loaded)
            if (typeof window.plausible === 'function') {
                window.plausible(eventName, { props: params || {} });
            }
        } catch (e) {
            // Never let tracking break the page
            if (window.console) console.warn('Tracking failed:', e);
        }
    }

    // ----- Landing counts (Planetterrian attribution convention v1 §4) -----
    // A visit that arrives on a tagged link (a Super Pools or Lil Words house
    // ad, a sibling's footer, our own show notes) adds one to that day's total
    // for its utm_* tags and landing page in nerra-voices
    // private.landing_daily (supabase/migrations/20261208_landing_daily.sql),
    // so the weekly campaign review can read clicks without GA4. Independent
    // of consent: a day's count, no cookie, no identifier, no referrer. Once
    // per campaign per tab; untagged visits send nothing.
    var LANDING_URL = 'https://mosbymmshvagdgcajkwr.supabase.co/rest/v1/rpc/landing_hit';
    var LANDING_KEY = 'sb_publishable_enWcAPPXjhM2wNXlHELUmg_P3C0L2LR';
    function countLanding() {
        try {
            if (!window.fetch || !window.URLSearchParams) return;
            var q = new URLSearchParams(window.location.search);
            var clean = function (v, n) {
                return String(v || '').trim().toLowerCase().replace(/[^a-z0-9_.-]+/g, '_').slice(0, n);
            };
            var campaign = clean(q.get('utm_campaign'), 64);
            if (!campaign) return;
            var seen = 'pv_landed_' + campaign;
            try {
                if (window.sessionStorage.getItem(seen)) return;
                window.sessionStorage.setItem(seen, '1');
            } catch (e) { /* count it anyway */ }
            var page = String(window.location.pathname || '/').toLowerCase()
                .replace(/\.html$/, '').replace(/\/+$/, '')
                .replace(/[^a-z0-9/_.-]+/g, '_').slice(0, 80) || '/';
            window.fetch(LANDING_URL, {
                method: 'POST',
                keepalive: true,
                headers: { apikey: LANDING_KEY, 'Content-Type': 'application/json' },
                body: JSON.stringify({
                    p_source: clean(q.get('utm_source'), 40),
                    p_medium: clean(q.get('utm_medium'), 24),
                    p_campaign: campaign,
                    p_content: clean(q.get('utm_content'), 64),
                    p_page: page,
                }),
            }).catch(function () { /* a count missed */ });
        } catch (e) { /* never break the page */ }
    }


    // ----- Outbound podcast directory tracking -----
    // Detects clicks on Apple Podcasts, Spotify, and RSS subscribe
    // buttons so we can attribute subscriber acquisition channels.
    function attachOutboundTracking() {
        document.addEventListener('click', function (e) {
            var link = e.target.closest('a[href]');
            if (!link) return;
            var href = link.getAttribute('href') || '';
            var lower = href.toLowerCase();
            // A site visitor sent to the episode's video (Oct 28 2026): the
            // blog's Watch button and every other YouTube link. Its own
            // event — a watch is not a subscribe.
            if (lower.indexOf('youtube.com/watch') !== -1 || lower.indexOf('youtube.com/shorts/') !== -1) {
                track('watch_on_youtube', {
                    transport_type: 'beacon',
                    kind: link.getAttribute('data-nn-watch') || 'link',
                    location: window.location.pathname,
                });
                return;
            }
            var directory = null;
            if (lower.indexOf('podcasts.apple.com') !== -1) directory = 'apple_podcasts';
            else if (lower.indexOf('open.spotify.com') !== -1) directory = 'spotify';
            else if (lower.endsWith('.rss') || lower.indexOf('/podcast.rss') !== -1) directory = 'rss';
            if (!directory) return;
            // Outbound click — beacon survives the navigation.
            track('subscribe_click', {
                transport_type: 'beacon',
                directory: directory,
                show: link.getAttribute('data-show') || 'unknown',
                location: window.location.pathname,
            });
        });
    }

    // ----- Checkout starts (Oct 28 2026) -----
    // A click on a Nerra Personal Payment Link (data-nn-tier on the join
    // and account pages). Until now neither page's Stripe buttons sent
    // anything, so "how many visitors started paying" was unmeasured.
    function attachCheckoutTracking() {
        document.addEventListener('click', function (e) {
            var link = e.target.closest('a[data-nn-tier]');
            if (!link) return;
            track('begin_checkout', {
                transport_type: 'beacon',
                tier: link.getAttribute('data-nn-tier') || 'unknown',
                location: window.location.pathname,
            });
        });
    }

    // ----- Episode play tracking -----
    function attachAudioTracking() {
        document.querySelectorAll('audio').forEach(function (audio) {
            var played = false;
            audio.addEventListener('play', function () {
                if (played) return;  // Only track first play per session
                played = true;
                // The Nerra Personal sample edition is the paid product's
                // demo, not an episode: its own event, so the funnel can
                // tell "heard the sample" from "played a show" (Oct 28 2026).
                if (audio.hasAttribute('data-nn-sample')) {
                    track('play_personal_sample', {
                        placement: audio.getAttribute('data-nn-sample') || 'unknown',
                        location: window.location.pathname,
                    });
                    return;
                }
                track('episode_play', {
                    src: (audio.currentSrc || audio.src || '').split('?')[0],
                    location: window.location.pathname,
                });
            });
        });
    }

    // ----- Real-user vitals (Nov 3 2026) -----
    // LCP, CLS and INP from the browser's own PerformanceObserver — no
    // library — sent once per page when it is hidden, as GA4 `web_vital`
    // events with name / rating / page_type. Every speed number the network
    // had was a lab number; this is what a visitor's device saw. Vitals are
    // not PII and ride the same cookieless ping as episode_play under
    // denied consent. scripts/fetch_ga4_stats.py reads them back
    // (ENGAGEMENT_EVENTS + the web_vitals report) — an event nobody asks for
    // is not a metric.
    function attachWebVitals() {
        if (typeof PerformanceObserver !== 'function') return;
        var vitals = {};
        function observe(type, onEntry, extra) {
            try {
                var po = new PerformanceObserver(function (list) {
                    list.getEntries().forEach(onEntry);
                });
                var opts = { type: type, buffered: true };
                if (extra) for (var k in extra) opts[k] = extra[k];
                po.observe(opts);
            } catch (e) { /* entry type unsupported here */ }
        }
        observe('largest-contentful-paint', function (e) { vitals.LCP = e.startTime; });
        observe('layout-shift', function (e) {
            if (!e.hadRecentInput) vitals.CLS = (vitals.CLS || 0) + e.value;
        });
        observe('event', function (e) {
            if (e.interactionId && e.duration > (vitals.INP || 0)) vitals.INP = e.duration;
        }, { durationThreshold: 40 });
        // web.dev thresholds: [good upper bound, needs-improvement upper bound].
        var LIMITS = { LCP: [2500, 4000], CLS: [0.1, 0.25], INP: [200, 500] };
        function pageType() {
            var p = window.location.pathname;
            if (p === '/' || p === '/index.html') return 'home';
            if (p.indexOf('/blog/') === 0) return 'post';
            if (p.indexOf('/topics/') === 0) return 'topic';
            if (/^\/(ru|fr)\/index\.html$/.test(p)) return 'hub';
            return 'page';
        }
        var sent = false;
        function send() {
            if (sent) return;
            sent = true;
            Object.keys(LIMITS).forEach(function (name) {
                var v = vitals[name];
                if (typeof v !== 'number') return;
                var lim = LIMITS[name];
                track('web_vital', {
                    transport_type: 'beacon',
                    non_interaction: true,
                    name: name,
                    rating: v <= lim[0] ? 'good' : (v <= lim[1] ? 'needs-improvement' : 'poor'),
                    metric_value: name === 'CLS' ? Math.round(v * 1000) / 1000 : Math.round(v),
                    page_type: pageType(),
                });
            });
        }
        document.addEventListener('visibilitychange', function () {
            if (document.visibilityState === 'hidden') send();
        });
        window.addEventListener('pagehide', send);
    }

    // ----- Init on DOM ready -----
    function init() {
        attachOutboundTracking();
        attachCheckoutTracking();
        attachAudioTracking();
        attachWebVitals();
        countLanding();
    }

    if (document.readyState === 'loading') {
        document.addEventListener('DOMContentLoaded', init);
    } else {
        init();
    }
})();
