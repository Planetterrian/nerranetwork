/* The launch schedule, live.
 *
 * Dec 20 2026: api/spacex_launches.json is a CACHE the pipeline commits a few
 * times a day, and a launch slips in minutes. That day Launch Library moved
 * Starlink 15-21 from Dec 20 to Dec 23 five minutes after the cache was
 * written, and every page counted down to a launch that was not happening for
 * the rest of the day, ahead of the Starship flight that was.
 *
 * So the cache is only the first paint. Every page that shows a "next launch"
 * then asks Launch Library 2 itself (CORS-enabled, free, 15 requests an hour
 * per visitor address) and re-renders from the answer:
 *
 *   NNLaunchLive.pickNext(data)        the first launch in a cached payload
 *                                      whose time is still ahead (a cached
 *                                      "next" that has flown is never shown)
 *   NNLaunchLive.refresh(cb, opts)     cb({next, upcoming, previous,
 *                                      fetched_at}) with the live schedule;
 *                                      never called when the read fails, so a
 *                                      page keeps what it has.
 *
 * One answer is kept in sessionStorage for TTL_MS so a visitor moving between
 * pages, or a page that re-polls, stays far under the rate limit. Launch
 * names are network data: callers write them with textContent only.
 */
(function () {
  'use strict';
  var API = 'https://ll.thespacedevs.com/2.3.0/launches';
  var LSP = 121;                 // SpaceX
  var TTL_MS = 10 * 60 * 1000;   // 2 requests per refresh => at most 12 an hour
  var KEY = 'nn-launch-live-v1';

  function slim(r) {
    r = r || {};
    var pad = r.pad || {}, loc = pad.location || {};
    var rocket = (r.rocket || {}).configuration || {};
    var mission = r.mission || {}, status = r.status || {};
    var stages = (r.rocket || {}).launcher_stage || [];
    var booster = null;
    if (stages.length) {
      var launcher = stages[0].launcher || {};
      if (launcher.serial_number) {
        booster = { serial: launcher.serial_number,
                    flight_number: stages[0].launcher_flight_number || launcher.flights || null };
      }
    }
    var vids = (r.vidURLs || []).filter(function (v) { return v && v.url; });
    var infos = (r.infoURLs || []).filter(function (v) { return v && v.url; });
    return {
      id: r.id, booster: booster, name: r.name, net: r.net,
      window_start: r.window_start, window_end: r.window_end,
      status: status.abbrev, status_name: status.name,
      rocket: rocket.name, pad: pad.name, location: loc.name,
      mission: mission.name, mission_type: mission.type,
      mission_description: mission.description,
      orbit: mission.orbit && mission.orbit.name ? mission.orbit.name : null,
      webcast: vids.length ? vids[0].url : null,
      info_url: infos.length ? infos[0].url : null
    };
  }

  function ahead(l, now) {
    var t = l && l.net ? new Date(l.net).getTime() : NaN;
    return !isNaN(t) && t > now;
  }

  function isSpacex(r) {
    return ((r || {}).launch_service_provider || {}).id === LSP;
  }

  // The first launch still ahead in a payload's next + upcoming, soonest first.
  function pickNext(data, now) {
    now = now || Date.now();
    var pool = [].concat(data && data.next ? [data.next] : [], (data && data.upcoming) || []);
    var seen = {}, list = [];
    pool.forEach(function (l) {
      if (!l || !ahead(l, now)) return;
      var k = l.id || (l.name + '|' + l.net);
      if (seen[k]) return;
      seen[k] = true; list.push(l);
    });
    list.sort(function (a, b) { return new Date(a.net) - new Date(b.net); });
    return list[0] || null;
  }

  function upcomingAhead(list, now) {
    now = now || Date.now();
    return (list || []).filter(function (l) { return ahead(l, now); })
      .sort(function (a, b) { return new Date(a.net) - new Date(b.net); });
  }

  function readCache() {
    try {
      var c = JSON.parse(sessionStorage.getItem(KEY) || 'null');
      if (c && c.fetched_at && (Date.now() - c.fetched_at) < TTL_MS) return c;
    } catch (e) { /* private mode: no cache, still works */ }
    return null;
  }

  function getJson(url) {
    var opts = { mode: 'cors', credentials: 'omit' };
    try { if (window.AbortSignal && AbortSignal.timeout) opts.signal = AbortSignal.timeout(8000); } catch (e) {}
    return fetch(url, opts).then(function (r) { return r.ok ? r.json() : Promise.reject(new Error('http ' + r.status)); });
  }

  function refresh(cb, opts) {
    opts = opts || {};
    var cached = opts.force ? null : readCache();
    if (cached) { cb(cached); return; }
    var q = '?lsp__id=' + LSP + '&mode=detailed';
    var up = getJson(API + '/upcoming/' + q + '&limit=6&ordering=net');
    // The last flown launch too, so "time since last launch" is not a day old
    // on launch day. Optional: its failure never blocks the schedule.
    var prev = opts.previous === false ? Promise.resolve(null)
      : getJson(API + '/previous/' + q + '&limit=1&ordering=-net').catch(function () { return null; });
    Promise.all([up, prev]).then(function (res) {
      var now = Date.now();
      var list = upcomingAhead(((res[0] || {}).results || []).filter(isSpacex).map(slim), now);
      if (!list.length) return;   // nothing usable: the page keeps what it has
      var p = res[1] && (res[1].results || []).filter(isSpacex)[0];
      var out = { next: list[0], upcoming: list.slice(0, 5),
                  previous: p ? slim(p) : null, fetched_at: now };
      try { sessionStorage.setItem(KEY, JSON.stringify(out)); } catch (e) {}
      cb(out);
    }).catch(function () { /* the cache stays on screen */ });
  }

  window.NNLaunchLive = { pickNext: pickNext, upcomingAhead: upcomingAhead,
                          refresh: refresh, TTL_MS: TTL_MS, _slim: slim };
})();
