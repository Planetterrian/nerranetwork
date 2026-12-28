/**
 * Sitewide Worker subscribe forms (footer / homepage / join / show /
 * Soft Personal / blog).
 *
 * Posts JSON to the gallery Worker (/api/subscribe). Bound via
 * data-nn-subscribe on the form — never an inline onsubmit — because
 * Jinja ``| tojson`` inside a double-quoted HTML attribute was truncating
 * the handler (2026-09-27 audit): submit fell through to a GET of the
 * current page and put the email in the URL.
 *
 * Forms must carry method="post" so a no-JS submit cannot leak the
 * address into the query string either.
 *
 * Source attribution (Sep 2026 Soft Personal capture pass): when the
 * landing URL carries utm_source (youtube / youtube_ru / youtube_fr /
 * …), map it to the Worker's SOURCE_TAGS allow-list (src-youtube, …)
 * instead of always sending the page default (src-nerranetwork). Mirror
 * of engine.funnel.source_tag() + workers/gallery SOURCE_TAGS.
 */
(function () {
  'use strict';

  var API_URL = 'https://api.nerranetwork.com/api/subscribe';

  // Closed map: utm_source value → Worker source tag. Anything not listed
  // falls through to the form's data-source (server default). Keep in sync
  // with workers/gallery/src/handlers.ts SOURCE_TAGS.
  var UTM_SOURCE_TAGS = {
    youtube: 'src-youtube',
    youtube_ru: 'src-youtube-ru',
    youtube_fr: 'src-youtube-fr',
    podcast: 'src-podcast',
    newsletter: 'src-newsletter',
    x: 'src-x',
    nerranetwork: 'src-nerranetwork',
    facebook: 'src-facebook',
    linkedin: 'src-linkedin',
    whatsapp: 'src-whatsapp',
    telegram: 'src-telegram',
    email_share: 'src-email-share',
    // Nov 3 2026 — a paid click, tagged by engine.funnel.ad_link.
    google_ads: 'src-google-ads',
    // Dec 15 2026 — the social pack's networks (engine.social_pack).
    bluesky: 'src-bluesky',
    threads: 'src-threads',
    mastodon: 'src-mastodon',
  };

  // ---------------------------------------------------------------------
  // First touch (Dec 1 2026): Planetterrian attribution convention v1
  // (planetterrian.com docs/attribution-convention.md, snippets/
  // first-touch.js; keep this copy identical in behaviour). On a visitor's
  // FIRST visit, keep where they came from in localStorage under
  // "pv_first_touch" for 90 days, never overwritten: the utm_* values, the
  // referrer HOST, the landing PATH and a time. No cookie, no identifier, no
  // full URL. Sent only with a signup, so a listener who arrives from a
  // YouTube description, reads two episode pages and signs up on
  // nerra-daily.html is still credited to that video. Before this the
  // source came from the CURRENT page's query string only, and any click
  // inside the site turned the signup into src-nerranetwork.
  // ---------------------------------------------------------------------
  var FT_KEY = 'pv_first_touch';
  var FT_TTL_MS = 90 * 24 * 3600 * 1000;
  var FT_SLUG = /[^a-z0-9_.-]+/g;

  function ftClean(v, max) {
    if (!v) return null;
    var s = String(v).trim().toLowerCase().replace(FT_SLUG, '_').slice(0, max || 100);
    return s || null;
  }

  function ftSiteOf(host) {
    return String(host || '').toLowerCase().split('.').slice(-2).join('.');
  }

  function firstTouchGet() {
    try {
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

  function firstTouchCapture() {
    if (window.pvFirstTouch && typeof window.pvFirstTouch.get === 'function' &&
        window.pvFirstTouch.get()) return;
    if (firstTouchGet()) return;
    var q;
    try {
      q = new URLSearchParams(window.location.search);
    } catch (e) {
      return;
    }
    var refHost = null;
    try {
      if (document.referrer) {
        var h = new URL(document.referrer).hostname.toLowerCase();
        if (ftSiteOf(h) !== ftSiteOf(window.location.hostname)) refHost = h;
      }
    } catch (e) {
      refHost = null;
    }
    var source = ftClean(q.get('utm_source'));
    var medium = ftClean(q.get('utm_medium'));
    var record = {
      first_touch_source: source || refHost || '(direct)',
      first_touch_medium: medium || (source ? null : refHost ? '(referral)' : '(none)'),
      first_touch_campaign: ftClean(q.get('utm_campaign')),
      first_touch_content: ftClean(q.get('utm_content')),
      first_touch_referrer: refHost,
      first_touch_landing: (window.location.pathname || '/').slice(0, 200),
      first_touch_at: new Date().toISOString(),
    };
    try {
      window.localStorage.setItem(FT_KEY, JSON.stringify(record));
    } catch (e) {
      /* private mode or storage blocked: nothing kept, nothing breaks */
    }
  }

  firstTouchCapture();

  // ---------------------------------------------------------------------
  // Landing count (Dec 8 2026). GA4 runs in Consent Mode, so a first visit
  // from a YouTube description or a podcast note (the visitor the email ask
  // is for) never becomes a GA4 session until they press Accept: a week of
  // the Nerra Daily ask read as 0 clicks, which could not be told from
  // "unmeasured". One beacon per tab (on the first tap, click, key press
  // or turn of the wheel: see below) when this page was opened from one of
  // our own tagged links, or from an address a show says on air typed in by
  // hand (links on the site always end in .html). It carries the campaign
  // id and its placement, or the spoken path: no cookie, no identifier, no
  // URL, no referrer. The Worker keeps a day count per key
  // (workers/gallery/src/landings.ts). Keep SPOKEN_PATHS in step with it.
  // ---------------------------------------------------------------------
  var LAND_URL = 'https://api.nerranetwork.com/api/land';
  var SPOKEN_PATHS = ['/nerra-daily', '/join', '/gallery', '/topics', '/mira',
    '/start-here', '/data', '/thedppod', '/age-of-ai-apply'];
  var OUR_CAMPAIGN = /^(nn-[a-z0-9_]+-[a-z0-9_]+-[a-z0-9_]+-ep\d{1,5}(-[a-z0-9_]+)?|[a-z0-9]+_x_[a-z0-9]+(_[a-z0-9_]+)?)$/;

  // Counted on the visitor's first tap, click, key press or turn of the
  // wheel, never on load and never on a scroll alone. Dec 16 2026: on the
  // counter's first live day something that runs JavaScript opened all 69
  // links published that day once or twice each (125 "landings" against
  // about four real visits a day), so a landing became a touch (Dec 17).
  // Dec 23 2026: the same visitor still counted, 33 to 46 a day, because
  // our own links end in "#show-nerra_daily-hero-newsletter": the browser
  // scrolls to that anchor as the page loads and fires a scroll event with
  // nobody there (four in five beacons left within half a second of the
  // page's first request). A scroll is what a page does to itself; these
  // events need a hand. A phone that scrolls sends touchstart first, a
  // mouse sends wheel. The Worker ignores a beacon without hand: 1, so a
  // cached copy of the old script counts nothing.
  var LAND_TOUCH_EVENTS = ['pointerdown', 'touchstart', 'mousedown', 'keydown', 'wheel'];

  function landingAutomated() {
    try {
      if (navigator.webdriver === true) return true;
      return /bot|crawl|spider|headless|lighthouse|pagespeed|preview|monitor/i
        .test(String(navigator.userAgent || ''));
    } catch (e) {
      return false;
    }
  }

  function onFirstTouch(send) {
    var done = false;
    function once() {
      if (done) return;
      done = true;
      for (var i = 0; i < LAND_TOUCH_EVENTS.length; i++) {
        window.removeEventListener(LAND_TOUCH_EVENTS[i], once, true);
      }
      send();
    }
    for (var i = 0; i < LAND_TOUCH_EVENTS.length; i++) {
      window.addEventListener(LAND_TOUCH_EVENTS[i], once, { capture: true, passive: true });
    }
  }

  function landingCount() {
    try {
      if (navigator.globalPrivacyControl === true) return;
      if (!navigator.sendBeacon) return;
      if (landingAutomated()) return;
      var q = new URLSearchParams(window.location.search);
      var camp = String(q.get('utm_campaign') || '').trim().toLowerCase();
      var payload = null;
      if (camp && OUR_CAMPAIGN.test(camp)) {
        payload = { campaign: camp,
                    content: String(q.get('utm_content') || '').trim().toLowerCase().slice(0, 32) };
      } else if (!camp && !document.referrer) {
        var path = String(window.location.pathname || '').replace(/\/+$/, '').toLowerCase();
        if (SPOKEN_PATHS.indexOf(path) >= 0) payload = { spoken: path };
      }
      if (!payload) return;
      var seen = 'nn_land:' + (payload.campaign || payload.spoken) + ':' + (payload.content || '');
      try {
        if (window.sessionStorage.getItem(seen)) return;
      } catch (e) { /* storage blocked: may count a reload twice */ }
      payload.hand = 1;
      onFirstTouch(function () {
        try {
          try {
            window.sessionStorage.setItem(seen, '1');
          } catch (e) { /* storage blocked */ }
          // text/plain keeps the beacon a simple request (no preflight).
          navigator.sendBeacon(LAND_URL, new Blob([JSON.stringify(payload)],
            { type: 'text/plain;charset=UTF-8' }));
        } catch (e) {
          /* a count must never break the page */
        }
      });
    } catch (e) {
      /* a count must never break the page */
    }
  }

  landingCount();
  if (!window.pvFirstTouch) window.pvFirstTouch = { get: firstTouchGet };

  function queryParams() {
    try {
      return new URLSearchParams(window.location.search);
    } catch (e) {
      return new URLSearchParams('');
    }
  }

  /**
   * Resolve the capture source tag for a form.
   * Prefer utm_source from the URL when it maps to a Worker-allowed tag;
   * otherwise use data-source (usually capture_source_site = src-nerranetwork).
   */
  function resolveSource(form) {
    var qs = queryParams();
    var utm = (qs.get('utm_source') || '').trim().toLowerCase();
    if (utm && UTM_SOURCE_TAGS[utm]) {
      return UTM_SOURCE_TAGS[utm];
    }
    // Already-tagged value (?utm_source=src-youtube) — accept only if it is
    // on the allow-list shape.
    if (utm.indexOf('src-') === 0) {
      var bare = utm.slice(4).replace(/-/g, '_');
      if (UTM_SOURCE_TAGS[bare]) return UTM_SOURCE_TAGS[bare];
    }
    // No utm on this page: the visit's first touch (a click from a video
    // description that then browsed two pages before signing up).
    var ft = firstTouchGet();
    var ftSrc = ft && ft.first_touch_source;
    if (ftSrc && UTM_SOURCE_TAGS[ftSrc]) {
      return UTM_SOURCE_TAGS[ftSrc];
    }
    var fallback = (form && form.getAttribute('data-source')) || '';
    return fallback || 'src-nerranetwork';
  }

  function labels(form) {
    return {
      loading: form.getAttribute('data-label-loading') || 'Subscribing…',
      done: form.getAttribute('data-label-done') || 'You\u2019re in \u2014 Nerra Daily arrives at 7 AM ET \u2713',
      idle: form.getAttribute('data-label-idle') || 'Subscribe',
      error: form.getAttribute('data-label-error') || 'Something went wrong — try again',
      needTags: form.getAttribute('data-label-need-tags') || 'Please pick at least one show to subscribe to.',
      invalidEmail: form.getAttribute('data-label-invalid-email') ||
        'That email doesn’t look right. Try again, or start Personal now at nerranetwork.com/join.',
      softDone: form.getAttribute('data-label-soft-done') ||
        'You’re on the list. Shows stay free either way.',
    };
  }

  function statusEl(form) {
    var sel = '[data-nn-subscribe-status], .nn-subscribe-status, .spi-status';
    // Nov 24 2026: the hero and post bands put the status line AFTER the
    // form, as its sibling, so a look inside the form alone found nothing
    // and every message meant for it (the confirmation sentence, "that
    // email doesn't look right", the error) was never shown.
    return form.querySelector(sel) ||
      (form.parentNode && form.parentNode.querySelector ? form.parentNode.querySelector(sel) : null);
  }

  function say(form, text, state) {
    var el = statusEl(form);
    if (!el) return;
    el.textContent = text || '';
    if (state) el.setAttribute('data-state', state);
    else el.removeAttribute('data-state');
  }

  function isSoftPersonal(form) {
    var list = (form.getAttribute('data-list') || '').trim();
    var kind = (form.getAttribute('data-nn-subscribe') || '').trim();
    return list === 'personal-interest' || kind === 'soft-personal';
  }

  function fireGa(eventName, payload) {
    if (typeof window.gtag !== 'function') return;
    window.gtag('event', eventName, payload || {});
  }

  /** Trim + lowercase — Google Ads enhanced-conversions email normalize. */
  function normalizeEmailForHash(email) {
    return String(email || '').trim().toLowerCase();
  }

  /**
   * SHA-256 hex via crypto.subtle. Resolves null when SubtleCrypto is
   * unavailable. Never logs the input.
   */
  function sha256Hex(value) {
    if (!window.crypto || !window.crypto.subtle || typeof TextEncoder === 'undefined') {
      return Promise.resolve(null);
    }
    try {
      var bytes = new TextEncoder().encode(value);
      return window.crypto.subtle.digest('SHA-256', bytes).then(function (buf) {
        var arr = new Uint8Array(buf);
        var hex = '';
        for (var i = 0; i < arr.length; i++) {
          var h = arr[i].toString(16);
          hex += h.length === 1 ? '0' + h : h;
        }
        return hex;
      }).catch(function () { return null; });
    } catch (e) {
      return Promise.resolve(null);
    }
  }

  function adsUserDataConsentGranted() {
    if (window.NNConsent && typeof window.NNConsent.isAdUserDataGranted === 'function') {
      return !!window.NNConsent.isAdUserDataGranted();
    }
    // Fallback if consent.js has not attached yet: Ad measurement only
    // (v2 Advanced shape), with legacy `{state:'accepted'}` migration.
    try {
      var raw = localStorage.getItem('nn_consent_v1');
      if (!raw) return false;
      var parsed = JSON.parse(raw);
      if (parsed && parsed.state === 'accepted') return true;
      return !!(parsed && parsed.ads === 'granted');
    } catch (e) {
      return false;
    }
  }

  /**
   * Google Ads enhanced conversions (via the Google tag): set hashed
   * email on gtag user_data immediately before soft_personal_interest_submit.
   *
   * Only when: typed email present, honeypot (company) empty, and
   * ad_user_data / ads consent granted. Skip silently otherwise. Never
   * blocks the subscribe POST — callers chain this only around the GA
   * event after a successful save. Never logs or stores the email.
   *
   * @returns {Promise<boolean>} true when user_data was set
   */
  function maybeSetEnhancedConversionUserData(email, company) {
    var normalized = normalizeEmailForHash(email);
    if (!normalized) return Promise.resolve(false);
    if ((company || '').trim()) return Promise.resolve(false);
    if (!adsUserDataConsentGranted()) return Promise.resolve(false);
    if (typeof window.gtag !== 'function') return Promise.resolve(false);

    return sha256Hex(normalized).then(function (hash) {
      if (!hash) return false;
      window.gtag('set', 'user_data', { sha256_email_address: hash });
      return true;
    }).catch(function () {
      return false;
    });
  }

  /**
   * Fire soft_personal_interest_submit, setting enhanced-conversion
   * user_data first when allowed. Always fires the event (hash/consent
   * failures are silent). Does not touch the subscribe request.
   */
  function fireSoftPersonalInterestSubmit(email, company, payload) {
    var eventPayload = payload || {};
    function emit() {
      fireGa('soft_personal_interest_submit', eventPayload);
    }
    maybeSetEnhancedConversionUserData(email, company).then(emit, emit);
  }

  // ---------------------------------------------------------------------
  // After the signup: something to read now (Dec 16 2026). A new subscriber
  // was told "your first Nerra Daily arrives at 7:00 AM Eastern" and given
  // nothing else to do; the welcome email is setup notes, so the first
  // edition they could read was up to a day away. The newest send's public archive copy is now offered in the same
  // status line. It is found at the moment of the signup from the committed
  // send records the site already serves (digests/nerra_daily/email/
  // <date>.json, written by scripts/send_nerra_daily_email.py), so no page
  // has to be rebuilt each morning and the link is only ever to an email
  // that was really sent. English Nerra Daily signups only: the Russian
  // lists have their own email, and a join-page signup moves on by itself.
  // Any failure leaves the confirmation sentence as it was.
  // ---------------------------------------------------------------------
  var LATEST_EMAIL_DIR = '/digests/nerra_daily/email/';
  var LATEST_EMAIL_LISTS = { member: 1, 'personal-interest': 1 };

  function isoDay(d) {
    return d.getUTCFullYear() + '-' +
      ('0' + (d.getUTCMonth() + 1)).slice(-2) + '-' + ('0' + d.getUTCDate()).slice(-2);
  }

  /** Today's date in Eastern time (the email's clock), then the two days
   *  before it: the email goes out at 7:00 AM Eastern, so before that the
   *  newest send is yesterday's. */
  function latestEmailDays(now) {
    var today;
    try {
      today = new Intl.DateTimeFormat('en-CA', {
        timeZone: 'America/New_York', year: 'numeric', month: '2-digit', day: '2-digit',
      }).format(now || new Date());
    } catch (e) {
      today = '';
    }
    if (!/^\d{4}-\d{2}-\d{2}$/.test(today)) today = isoDay(now || new Date());
    var base = Date.parse(today + 'T12:00:00Z');
    return [today, isoDay(new Date(base - 86400000)), isoDay(new Date(base - 2 * 86400000))];
  }

  function pageIsEnglish() {
    var lang = (document.documentElement.getAttribute('lang') || 'en').toLowerCase();
    return lang.indexOf('en') === 0;
  }

  function offersLatestEmail(form, list, soft) {
    if (!LATEST_EMAIL_LISTS[list]) return false;
    // A Personal-interest band is a Nerra Daily signup only when it says so.
    if (soft && form.getAttribute('data-newsletter') !== '1') return false;
    return pageIsEnglish();
  }

  /** The status line, made after the form when a form has none (the footer). */
  function statusElOrMake(form) {
    var el = statusEl(form);
    if (el || !form.parentNode || !document.createElement) return el;
    el = document.createElement('p');
    el.className = 'nn-subscribe-status';
    el.setAttribute('data-nn-subscribe-status', '');
    el.setAttribute('role', 'status');
    el.setAttribute('aria-live', 'polite');
    el.style.cssText = 'margin:0.6rem 0 0;font-family:var(--font-ui, inherit);font-size:0.9rem;line-height:1.45;';
    form.parentNode.insertBefore(el, form.nextSibling);
    return el;
  }

  function offerLatestEmail(form, list, soft) {
    try {
      if (typeof window.fetch !== 'function' || !offersLatestEmail(form, list, soft)) {
        return Promise.resolve(false);
      }
      var days = latestEmailDays();
      var tryDay = function (i) {
        if (i >= days.length) return Promise.resolve(null);
        return window.fetch(LATEST_EMAIL_DIR + days[i] + '.json', { credentials: 'omit' })
          .then(function (r) { return r.ok ? r.json() : null; })
          .then(function (rec) {
            var url = rec && typeof rec.archive_url === 'string' ? rec.archive_url : '';
            if (url.indexOf('https://buttondown.com/') === 0) return { url: url, day: days[i] };
            return tryDay(i + 1);
          }, function () { return tryDay(i + 1); });
      };
      return tryDay(0).then(function (found) {
        if (!found) return false;
        var el = statusElOrMake(form);
        if (!el || el.querySelector('[data-nn-first-read]')) return false;
        var a = document.createElement('a');
        a.href = found.url;
        a.target = '_blank';
        a.rel = 'noopener';
        a.setAttribute('data-nn-first-read', '');
        a.style.fontWeight = '700';
        a.style.color = 'inherit';
        a.style.textDecoration = 'underline';
        a.style.whiteSpace = 'nowrap';
        a.textContent = found.day === days[0]
          ? 'Read today’s email now →' : 'Read the latest email now →';
        a.addEventListener('click', function () {
          fireGa('newsletter_first_read', {
            form_id: form.getAttribute('data-form-id') ||
              form.getAttribute('data-nn-subscribe') || '',
            page_path: window.location.pathname || '',
            transport_type: 'beacon',
          });
        });
        el.appendChild(document.createTextNode(' '));
        el.appendChild(a);
        return true;
      }).catch(function () { return false; });
    } catch (e) {
      return Promise.resolve(false);
    }
  }

  /**
   * What to say to an address that is on file and gets no email (Dec 28
   * 2026), or null. The Worker names it in `standing`: "confirm", it had
   * unsubscribed and has been sent a link that starts its email again;
   * "stopped", we cannot send to it. Both read "You're on the list" until
   * then, and nothing ever came.
   */
  function heldUp(data) {
    var standing = data && data.standing;
    if (standing === 'confirm') {
      return { state: 'ok', button: 'Check your email',
        text: 'One more step: open the link in the email we’ve sent you, and your emails start.' };
    }
    if (standing === 'stopped') {
      return { state: 'error', button: 'Try again',
        text: 'We can’t send email to that address. Try another one, or write to hello@nerranetwork.com.' };
    }
    return null;
  }

  function bind(form) {
    if (form.getAttribute('data-nn-subscribe-bound') === '1') return;
    form.setAttribute('data-nn-subscribe-bound', '1');

    form.addEventListener('submit', function (e) {
      e.preventDefault();

      var L = labels(form);
      var soft = isSoftPersonal(form);
      var boxes = form.querySelectorAll('input[name=tag]:checked');
      if (form.getAttribute('data-require-tags') === '1' && boxes.length === 0) {
        window.alert(L.needTags);
        return;
      }

      var btn = form.querySelector('button[type=submit], button:not([type])');
      if (!btn) return;
      var emailInput = form.querySelector('input[name=email], input[type=email]');
      if (!emailInput) return;
      var email = (emailInput.value || '').trim();
      if (!email || email.indexOf('@') < 1 || email.indexOf('.') < 0) {
        // Dec 16 2026: the newsletter forms returned here in silence, so an
        // address the browser lets through ("name@gmail") made the button
        // do nothing at all. Every form now says what is wrong.
        if (soft) {
          say(form, L.invalidEmail, 'error');
        } else {
          // The default sentence is English; a page in another language
          // shows one only when its form carries its own.
          var badEmail = form.getAttribute('data-label-invalid-email') ||
            (pageIsEnglish() ? 'That email doesn\u2019t look right. Check it and try again.' : '');
          if (badEmail) {
            statusElOrMake(form);
            say(form, badEmail, 'error');
          }
        }
        emailInput.focus();
        return;
      }

      var tags = Array.prototype.map.call(boxes, function (c) { return c.value; });
      // Hidden show-tag inputs (newsletter forms that pin one show).
      form.querySelectorAll('input[type=hidden][name=tag]').forEach(function (h) {
        if (h.value && tags.indexOf(h.value) < 0) tags.push(h.value);
      });

      var source = resolveSource(form);
      var redirect = form.getAttribute('data-success-redirect') || '';
      var list = (form.getAttribute('data-list') || (soft ? 'personal-interest' : 'member')).trim();
      var companyInput = form.querySelector('input[name=company]');
      var company = companyInput ? (companyInput.value || '').trim() : '';
      var firstNameInput = form.querySelector('input[name=first_name]');
      var firstName = firstNameInput ? (firstNameInput.value || '').trim() : '';

      btn.disabled = true;
      btn.textContent = L.loading;
      say(form, soft ? 'Saving…' : '', '');

      var body = {
        email: email,
        list: list,
        tags: tags,
        source: source,
      };
      // First touch rides with the signup (convention v1's seven fields);
      // the Worker keeps them on the subscriber only when it is NEW.
      var firstTouch = firstTouchGet();
      if (firstTouch) body.first_touch = firstTouch;
      if (soft) {
        body.company = company;
        if (firstName) body.first_name = firstName;
      }
      // Nov 9 2026: a Personal band that offers Nerra Daily says so with
      // data-newsletter="1"; the Worker then adds nerra-member, the tag the
      // one email goes to (a personal-interest tag alone received nothing).
      if (form.getAttribute('data-newsletter') === '1') {
        body.newsletter = true;
      }

      fetch(API_URL, {
        method: 'POST',
        credentials: 'include',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(body),
      }).then(function (r) {
        return r.json().catch(function () { return {}; }).then(function (data) {
          return { ok: r.ok, status: r.status, data: data };
        });
      }).then(function (r) {
        // Soft Personal (and honest newsletter UX): require HTTP 200 +
        // {ok:true}. Never celebrate on a 4xx/5xx or a non-ok body.
        var success = r.ok && r.data && r.data.ok === true;
        if (!success) {
          throw new Error('fail');
        }
        // Oct 11 2026: a real signup is a GA4 conversion. Until now no
        // first-party form fired one, so the funnel's "0 signups" meant
        // unmeasured. Sent as a beacon so the join page's redirect cannot
        // drop it. Read by scripts/fetch_ga4_stats.py CONVERSION_EVENTS.
        if (!soft) {
          fireGa('newsletter_signup', {
            list: list,
            source: source || 'direct',
            first_touch_campaign: (firstTouch && firstTouch.first_touch_campaign) || '',
            show_tags: tags.join(','),
            page_path: window.location.pathname || '',
            already_subscribed: !!(r.data && r.data.alreadySubscribed),
            transport_type: 'beacon',
          });
        }
        if (redirect) {
          window.location = redirect;
          return;
        }
        var held = heldUp(r.data);
        if (held) {
          // In another language the form's own labels say it ("check your
          // mail", "try again"): a new sentence needs a native reader first.
          var english = pageIsEnglish();
          var sent = held.state === 'ok';
          btn.disabled = sent;
          btn.textContent = english ? held.button : sent ? L.done : L.error;
          if (english) {
            statusElOrMake(form);
            say(form, held.text, held.state);
          }
          return;
        }
        if (soft) {
          btn.textContent = form.getAttribute('data-label-done') || 'Saved ✓';
          say(form, L.softDone, 'ok');
          var confirmSel = form.getAttribute('data-confirm-selector');
          if (confirmSel) {
            var confirmEl = document.querySelector(confirmSel);
            if (confirmEl) confirmEl.classList.add('is-visible');
          }
          // Hide the form fields when a confirm panel is present (Soft
          // Personal page). One-field hero forms keep the button label.
          if (form.getAttribute('data-hide-on-success') === '1') {
            form.hidden = true;
          }
          offerLatestEmail(form, list, soft);
          // Enhanced conversions: consent-gated SHA-256 email on gtag
          // user_data immediately before the north-star event. Skip
          // silently when consent denied / honeypot filled / no email.
          fireSoftPersonalInterestSubmit(email, company, {
            form_id: form.getAttribute('data-form-id') || 'personal-interest',
            page_path: window.location.pathname || '',
            list: list,
            source: source || 'direct',
            show: form.getAttribute('data-show') || undefined,
          });
        } else {
          btn.textContent = L.done;
          var a = form.querySelector('.nn-account-link');
          if (a) a.style.display = 'inline';
          // Nov 24 2026: a form with a status line says what happens next
          // in a sentence (the button alone clipped it on a phone).
          var doneText = form.getAttribute('data-label-status-done');
          if (doneText) say(form, doneText, 'ok');
          offerLatestEmail(form, list, soft);
        }
      }).catch(function () {
        // A Personal band's data-label-error is a whole sentence, said below.
        btn.textContent = soft ? 'Try again' : L.error;
        btn.disabled = false;
        var errText = form.getAttribute('data-label-status-error');
        if (errText && !soft) say(form, errText, 'error');
        if (soft) {
          say(
            form,
            form.getAttribute('data-label-error') ||
              'Couldn’t save that just now. Try again in a moment — or start Personal whenever you’re ready at nerranetwork.com/join.',
            'error'
          );
        }
      });
    });
  }

  function init() {
    document.querySelectorAll('form[data-nn-subscribe]').forEach(bind);
  }

  // Public: Soft Personal page (and any inline handler) reuses the same map
  // + enhanced-conversion helpers (hashed email only; never the raw address).
  window.NNSubscribe = window.NNSubscribe || {};
  window.NNSubscribe.resolveSource = resolveSource;
  window.NNSubscribe.firstTouch = firstTouchGet;
  window.NNSubscribe.UTM_SOURCE_TAGS = UTM_SOURCE_TAGS;
  window.NNSubscribe.normalizeEmailForHash = normalizeEmailForHash;
  window.NNSubscribe.sha256Hex = sha256Hex;
  window.NNSubscribe.maybeSetEnhancedConversionUserData =
    maybeSetEnhancedConversionUserData;
  window.NNSubscribe.fireSoftPersonalInterestSubmit =
    fireSoftPersonalInterestSubmit;
  window.NNSubscribe.latestEmailDays = latestEmailDays;
  window.NNSubscribe.offerLatestEmail = offerLatestEmail;
  window.NNSubscribe.heldUp = heldUp;

  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', init);
  } else {
    init();
  }
})();
