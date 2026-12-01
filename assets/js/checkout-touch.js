/**
 * Checkout attribution for the Nerra Personal Payment Links (Dec 1 2026).
 *
 * Two paying members and no record of what brought either of them. This
 * asks the Worker for a one-hour checkout reference that carries:
 *
 *   - the visitor's FIRST touch, kept by footer-subscribe.js /
 *     planetterrian.com snippets/first-touch.js in localStorage
 *     "pv_first_touch" (Planetterrian attribution convention v1);
 *   - the LAST touch: the utm_* the checkout page itself was opened with
 *     (the Nerra Daily email's "See Personal", a welcome email, a show-notes
 *     line), kept for this tab in sessionStorage so an in-page anchor or a
 *     reload does not lose it;
 *   - the page whose button opened Stripe.
 *
 * The Worker cleans every value again (personal.ts sanitizeCheckoutTouch)
 * and keeps it on the member record at activation. No cookie is set, no
 * identifier is made, no email or full URL is sent. A signed-in visitor's
 * ref also attaches the purchase to their account (the wallet-email fix of
 * Sep 2026); an anonymous visitor gets a ref only when there is something
 * to credit.
 *
 * Usage: window.nnCheckoutRefs(links) appends ?client_reference_id=<ref>
 * to each link. Never throws; a failure leaves the plain Payment Link.
 */
(function () {
  'use strict';

  var API = 'https://api.nerranetwork.com/api/account/checkout-ref';
  var FT_KEY = 'pv_first_touch';
  var LT_KEY = 'nn_last_touch';
  var FT_TTL_MS = 90 * 24 * 3600 * 1000;
  var SLUG = /[^a-z0-9_.()-]+/g;

  function clean(v) {
    if (!v) return '';
    return String(v).trim().toLowerCase().replace(SLUG, '_').slice(0, 80);
  }

  function firstTouch() {
    try {
      if (window.pvFirstTouch && typeof window.pvFirstTouch.get === 'function') {
        var g = window.pvFirstTouch.get();
        if (g) return g;
      }
      var raw = window.localStorage.getItem(FT_KEY);
      if (!raw) return null;
      var v = JSON.parse(raw);
      if (!v || !v.first_touch_at) return null;
      if (Date.now() - Date.parse(v.first_touch_at) > FT_TTL_MS) return null;
      return v;
    } catch (e) {
      return null;
    }
  }

  function lastTouch() {
    var q;
    try { q = new URLSearchParams(window.location.search); } catch (e) { q = null; }
    var here = null;
    if (q && (q.get('utm_source') || q.get('utm_campaign'))) {
      here = {
        last_touch_source: clean(q.get('utm_source')),
        last_touch_medium: clean(q.get('utm_medium')),
        last_touch_campaign: clean(q.get('utm_campaign')),
        last_touch_content: clean(q.get('utm_content')),
      };
      try { window.sessionStorage.setItem(LT_KEY, JSON.stringify(here)); } catch (e) {}
      return here;
    }
    try {
      var raw = window.sessionStorage.getItem(LT_KEY);
      return raw ? JSON.parse(raw) : null;
    } catch (e) {
      return null;
    }
  }

  function touch() {
    var out = { checkout_page: window.location.pathname };
    var ft = firstTouch() || {};
    ['first_touch_source', 'first_touch_medium', 'first_touch_campaign',
     'first_touch_content', 'first_touch_referrer', 'first_touch_landing',
     'first_touch_at'].forEach(function (k) {
      if (ft[k]) out[k] = String(ft[k]);
    });
    var lt = lastTouch() || {};
    Object.keys(lt).forEach(function (k) { if (lt[k]) out[k] = lt[k]; });
    return out;
  }

  function hasSource(t) {
    return !!(t.first_touch_source || t.first_touch_campaign ||
      t.first_touch_referrer || t.last_touch_source || t.last_touch_campaign);
  }

  // Remember the arriving link at once, so a click on "#plans" or a sign-in
  // round trip in this tab still knows which email or line sent the visitor.
  lastTouch();

  window.nnCheckoutTouch = touch;

  /** Attach a checkout reference to every link. ``signedIn`` says whether
   *  the visitor has an account session; without one the request is made
   *  only when there is a source to credit. */
  window.nnCheckoutRefs = function (links, signedIn) {
    try {
      if (!links || !links.length) return;
      var t = touch();
      if (!signedIn && !hasSource(t)) return;
      fetch(API, {
        method: 'POST',
        credentials: 'include',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ touch: t }),
      })
        .then(function (r) { return r.ok ? r.json() : null; })
        .then(function (d) {
          if (!d || !d.ref) return;
          Array.prototype.forEach.call(links, function (a) {
            var base = (a.getAttribute('href') || '').split('?')[0];
            if (base.indexOf('https://') !== 0) return;
            a.href = base + '?client_reference_id=' + encodeURIComponent(d.ref);
          });
        })
        .catch(function () {});
    } catch (e) { /* the plain Payment Link still works */ }
  };
})();
