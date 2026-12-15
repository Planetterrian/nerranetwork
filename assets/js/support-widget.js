/*
 * Support chat panel for the Planetterrian products.
 *
 * One file, no dependencies, no cookies. Each product keeps its own copy
 * (copied, never hot-linked) and loads it with:
 *
 *   <script src="/support/widget.js" defer
 *           data-brand="superpools" data-email="hello@superpoolsai.com"></script>
 *
 * Attributes on the script tag:
 *   data-brand   the brand id in Mission Control's answer sheets. "auto" reads ?brand= from the address.
 *   data-email   the support address shown if the desk cannot be reached.
 *   data-mode    "launcher" (default: a Help button, bottom right) or "inline" (drawn inside data-mount).
 *   data-mount   CSS selector of the element to draw into, for inline mode.
 *   data-accent  a colour for the button and the visitor's bubbles (default #2b5fd9).
 *   data-label   the launcher's word (default "Help").
 *   data-launcher "off" draws no floating button: the page opens the panel from its own links (data-support-open).
 *   data-open    "1" opens the panel as soon as the script loads.
 *   data-api     the desk's address (default https://mc.planetterrian.com).
 *
 * The page's Content-Security-Policy must allow connect-src to the desk's
 * address. Styles live in a shadow root as a constructed stylesheet, so no
 * inline style and no 'unsafe-inline' is needed. Every string from the
 * network is written with textContent.
 *
 * Source of truth: planetterrian.com/support/widget.js. Version below.
 */
(function () {
  "use strict";
  var VERSION = "1.1.0";
  var script = document.currentScript;
  if (!script || window.__ptSupportLoaded) return;
  window.__ptSupportLoaded = true;

  var ds = script.dataset;
  var API = (ds.api || "https://mc.planetterrian.com").replace(/\/+$/, "");
  var brand = ds.brand || "planetterrian";
  if (brand === "auto") {
    var qb = new URLSearchParams(location.search).get("brand") || "";
    brand = /^[a-z_]{2,40}$/.test(qb) ? qb : "planetterrian";
  }
  var fallbackEmail = ds.email || "";
  var mode = ds.mode === "inline" ? "inline" : "launcher";
  var accent = /^#[0-9a-fA-F]{3,8}$/.test(ds.accent || "") ? ds.accent : "#2b5fd9";
  var KEY = "pt-support:" + brand;
  var noLauncher = ds.launcher === "off";
  var opener = null;

  var CSS =
    ":host{all:initial;font:15px/1.45 system-ui,-apple-system,'Segoe UI',Roboto,sans-serif;color:#16181d;--a:#2b5fd9}" +
    "*{box-sizing:border-box}" +
    ".launch{position:fixed;right:16px;bottom:16px;z-index:2147483000;border:0;border-radius:999px;padding:12px 18px;background:var(--a);color:#fff;font:inherit;font-weight:600;cursor:pointer;box-shadow:0 6px 20px rgba(0,0,0,.25)}" +
    ".launch:focus-visible,.send:focus-visible,.chip:focus-visible,.x:focus-visible,textarea:focus-visible,input:focus-visible{outline:3px solid #ffbf47;outline-offset:2px}" +
    ".panel{display:flex;flex-direction:column;background:#fff;color:#16181d;border:1px solid #d9dee7;border-radius:14px;overflow:hidden}" +
    ".panel.float{position:fixed;right:16px;bottom:16px;z-index:2147483001;width:min(380px,calc(100vw - 24px));height:min(560px,calc(100vh - 32px));height:min(560px,calc(100dvh - 32px));box-shadow:0 12px 40px rgba(0,0,0,.3)}" +
    ".panel.inline{width:100%;min-height:440px;max-height:640px}" +
    "[hidden]{display:none!important}" +
    ".head{display:flex;align-items:center;justify-content:space-between;gap:8px;padding:12px 14px;background:var(--a);color:#fff}" +
    ".head b{font-size:16px}.head small{display:block;opacity:.9;font-size:12px}" +
    ".x{border:0;background:transparent;color:#fff;font-size:22px;line-height:1;cursor:pointer;padding:4px 8px;border-radius:6px}" +
    ".log{flex:1;overflow-y:auto;padding:12px;display:flex;flex-direction:column;gap:8px;background:#f5f6f8}" +
    ".m{max-width:88%;padding:9px 12px;border-radius:12px;white-space:pre-wrap;overflow-wrap:anywhere}" +
    ".m.desk{align-self:flex-start;background:#fff;border:1px solid #e1e5ec}" +
    ".m.me{align-self:flex-end;background:var(--a);color:#fff}" +
    ".m a{color:inherit;font-weight:600}" +
    ".row{display:flex;flex-wrap:wrap;gap:6px;align-self:flex-start}" +
    ".chip{border:1px solid #c9d0dc;background:#fff;color:#16181d;border-radius:999px;padding:6px 11px;font:inherit;font-size:13.5px;cursor:pointer;text-align:left}" +
    ".chip:hover{border-color:var(--a)}" +
    ".note{align-self:center;color:#5e6673;font-size:12.5px;text-align:center}" +
    "form{display:flex;gap:8px;padding:10px;border-top:1px solid #e1e5ec;background:#fff}" +
    "textarea,input{flex:1;font:inherit;padding:9px 10px;border:1px solid #c9d0dc;border-radius:10px;resize:none;min-width:0;background:#fff;color:#16181d}" +
    ".send{border:0;border-radius:10px;padding:0 14px;background:var(--a);color:#fff;font:inherit;font-weight:600;cursor:pointer;min-height:40px}" +
    ".send[disabled]{opacity:.55;cursor:default}" +
    ".foot{padding:6px 12px 10px;color:#5e6673;font-size:12px;background:#fff}.foot a{color:inherit}" +
    ".sr{position:absolute;width:1px;height:1px;overflow:hidden;clip:rect(0 0 0 0);white-space:nowrap}" +
    "@media (prefers-reduced-motion:no-preference){.panel.float{animation:up .16s ease-out}@keyframes up{from{transform:translateY(8px);opacity:0}to{transform:none;opacity:1}}}";

  function el(tag, cls, text) {
    var n = document.createElement(tag);
    if (cls) n.className = cls;
    if (text != null) n.textContent = text;
    return n;
  }

  var host = el("div");
  host.setAttribute("data-pt-support", VERSION);
  var root = host.attachShadow({ mode: "open" });
  try {
    var sheet = new CSSStyleSheet();
    sheet.replaceSync(CSS);
    root.adoptedStyleSheets = [sheet];
  } catch (e) {
    // Very old browsers: fall back to the plain email link below.
    root = null;
  }

  var mount = mode === "inline" && ds.mount ? document.querySelector(ds.mount) : null;
  if (mode === "inline" && !mount) mode = "launcher";
  if (!root) {
    if (mount && fallbackEmail) {
      var a0 = el("a", null, fallbackEmail);
      a0.href = "mailto:" + fallbackEmail;
      mount.appendChild(a0);
    }
    return;
  }
  host.style.setProperty("--a", accent);

  var state = { open: false, loaded: false, busy: false, conversation: null, email: fallbackEmail, privacy: null, name: "" };
  try {
    state.conversation = sessionStorage.getItem(KEY) || null;
  } catch (e) {}

  var launch = el("button", "launch", ds.label || "Help");
  launch.type = "button";
  launch.setAttribute("aria-haspopup", "dialog");

  var panel = el("section", "panel " + (mode === "inline" ? "inline" : "float"));
  panel.setAttribute("role", mode === "inline" ? "region" : "dialog");
  panel.setAttribute("aria-label", "Support chat");
  var head = el("div", "head");
  var title = el("div");
  var titleB = el("b", null, "Support");
  var titleS = el("small", null, "Answers right away. A person follows up when needed.");
  title.appendChild(titleB);
  title.appendChild(titleS);
  head.appendChild(title);
  var close = el("button", "x", "×");
  close.type = "button";
  close.setAttribute("aria-label", "Close support chat");
  if (mode !== "inline") head.appendChild(close);

  var log = el("div", "log");
  log.setAttribute("role", "log");
  log.setAttribute("aria-live", "polite");

  var form = el("form");
  var label = el("label", "sr", "Your message");
  var input = el("textarea");
  input.rows = 2;
  input.maxLength = 2000;
  input.placeholder = "Type your question";
  input.id = "pt-support-input";
  label.htmlFor = input.id;
  var send = el("button", "send", "Send");
  send.type = "submit";
  form.appendChild(label);
  form.appendChild(input);
  form.appendChild(send);

  var foot = el("div", "foot");

  panel.appendChild(head);
  panel.appendChild(log);
  panel.appendChild(form);
  panel.appendChild(foot);

  function scrollDown() {
    log.scrollTop = log.scrollHeight;
  }
  function say(who, text, link) {
    var m = el("div", "m " + who, text);
    if (link && /^https:\/\//.test(link)) {
      m.appendChild(document.createTextNode("\n"));
      var a = el("a", null, link.replace(/^https:\/\/(www\.)?/, ""));
      a.href = link;
      a.target = "_blank";
      a.rel = "noopener";
      m.appendChild(a);
    }
    log.appendChild(m);
    scrollDown();
    return m;
  }
  function note(text) {
    log.appendChild(el("div", "note", text));
    scrollDown();
  }
  function chips(items, onPick) {
    if (!items || !items.length) return null;
    var row = el("div", "row");
    items.slice(0, 5).forEach(function (t) {
      var c = el("button", "chip", typeof t === "string" ? t : t.label);
      c.type = "button";
      c.addEventListener("click", function () {
        row.remove();
        onPick(t);
      });
      row.appendChild(c);
    });
    log.appendChild(row);
    scrollDown();
    return row;
  }
  function setFoot() {
    foot.textContent = "";
    foot.appendChild(document.createTextNode("Automatic answers from our help pages. Please do not share passwords or card numbers. "));
    if (state.email) {
      var a = el("a", null, state.email);
      a.href = "mailto:" + state.email;
      foot.appendChild(a);
    }
    if (state.privacy) {
      foot.appendChild(document.createTextNode(" · "));
      var p = el("a", null, "Privacy");
      p.href = state.privacy;
      p.target = "_blank";
      p.rel = "noopener";
      foot.appendChild(p);
    }
  }
  function unavailable() {
    say("desk", state.email ? "The chat cannot be reached right now. Please write to " + state.email + " and a person will reply." : "The chat cannot be reached right now. Please try again in a little while.");
  }

  function call(path, body) {
    var ctl = "AbortController" in window ? new AbortController() : null;
    var timer = ctl ? setTimeout(function () { ctl.abort(); }, 20000) : null;
    return fetch(API + path, {
      method: body ? "POST" : "GET",
      headers: body ? { "content-type": "application/json" } : undefined,
      body: body ? JSON.stringify(body) : undefined,
      signal: ctl ? ctl.signal : undefined,
      credentials: "omit",
    })
      .then(function (r) {
        return r.json().catch(function () { return { ok: false }; });
      })
      .finally(function () {
        if (timer) clearTimeout(timer);
      });
  }

  function askEmail() {
    var row = el("form");
    var lab = el("label", "sr", "Your email address");
    var em = el("input");
    em.type = "email";
    em.required = true;
    em.autocomplete = "email";
    em.placeholder = "you@example.com";
    em.id = "pt-support-email";
    lab.htmlFor = em.id;
    var ok = el("button", "send", "Send");
    ok.type = "submit";
    row.appendChild(lab);
    row.appendChild(em);
    row.appendChild(ok);
    var wrap = el("div", "m desk");
    wrap.appendChild(row);
    log.appendChild(wrap);
    scrollDown();
    row.addEventListener("submit", function (ev) {
      ev.preventDefault();
      var v = em.value.trim();
      if (!v || !state.conversation) return;
      ok.disabled = true;
      call("/api/support/message", { brand: brand, conversation: state.conversation, email: v })
        .then(function (d) {
          if (d && d.ok) {
            wrap.remove();
            say("desk", d.reply.text);
          } else {
            ok.disabled = false;
            note((d && d.detail) || "That did not go through.");
          }
        })
        .catch(function () {
          ok.disabled = false;
          unavailable();
        });
    });
  }

  function helpfulRow() {
    chips([{ label: "Yes, thanks", v: true }, { label: "No, I need more help", v: false }], function (t) {
      call("/api/support/helpful", { brand: brand, conversation: state.conversation, helpful: t.v })
        .then(function (d) {
          if (d && d.ok) {
            say("desk", d.reply.text);
            if (d.ask_email) askEmail();
          }
        })
        .catch(function () {});
    });
  }

  function ask(text) {
    text = (text || "").trim();
    if (!text || state.busy) return;
    state.busy = true;
    send.disabled = true;
    say("me", text);
    var waiting = el("div", "note", "One moment");
    log.appendChild(waiting);
    scrollDown();
    call("/api/support/message", {
      brand: brand,
      conversation: state.conversation,
      text: text,
      page: location.pathname + (location.hash.indexOf("#/") === 0 ? location.hash : ""),
      lang: (document.documentElement.lang || navigator.language || "").slice(0, 8),
    })
      .then(function (d) {
        waiting.remove();
        if (!d || !d.ok) {
          if (d && d.email) state.email = d.email;
          if (d && d.code === "rate_limited") say("desk", d.detail);
          else if (d && (d.code === "too_long" || d.code === "empty")) note(d.detail);
          else unavailable();
          return;
        }
        state.conversation = d.conversation;
        try {
          sessionStorage.setItem(KEY, d.conversation);
        } catch (e) {}
        say("desk", d.reply.text, d.reply.link);
        if (d.reply.suggestions && d.reply.suggestions.length) chips(d.reply.suggestions, function (q) { ask(q); });
        if (d.ask_email) askEmail();
        else if (d.reply.kind === "faq" || d.reply.kind === "ai") {
          note("Did that answer it?");
          helpfulRow();
        }
      })
      .catch(function () {
        waiting.remove();
        unavailable();
      })
      .finally(function () {
        state.busy = false;
        send.disabled = false;
      });
  }

  function load() {
    if (state.loaded) return;
    state.loaded = true;
    setFoot();
    call("/api/support/config?brand=" + encodeURIComponent(brand))
      .then(function (c) {
        if (!c || !c.ok) throw new Error("config");
        state.email = c.email || state.email;
        state.privacy = c.privacy_url || null;
        titleB.textContent = c.name + " support";
        setFoot();
        say("desk", c.greeting);
        chips(c.chips, function (q) { ask(q); });
      })
      .catch(function () {
        say("desk", "Hi. Ask a question and we will do our best to answer it here.");
      });
  }

  form.addEventListener("submit", function (ev) {
    ev.preventDefault();
    var v = input.value;
    input.value = "";
    ask(v);
  });
  input.addEventListener("keydown", function (ev) {
    if (ev.key === "Enter" && !ev.shiftKey && !ev.isComposing) {
      ev.preventDefault();
      form.requestSubmit ? form.requestSubmit() : send.click();
    }
  });

  function open() {
    state.open = true;
    panel.hidden = false;
    launch.hidden = true;
    load();
    input.focus();
  }
  function shut() {
    state.open = false;
    panel.hidden = true;
    launch.hidden = false;
    if (noLauncher) {
      if (opener && opener.focus) opener.focus();
    } else launch.focus();
  }
  launch.addEventListener("click", open);
  close.addEventListener("click", shut);
  panel.addEventListener("keydown", function (ev) {
    if (ev.key === "Escape" && mode !== "inline") shut();
  });

  if (mode === "inline") {
    root.appendChild(panel);
    mount.textContent = "";
    mount.appendChild(host);
    load();
  } else {
    panel.hidden = true;
    if (!noLauncher) root.appendChild(launch);
    root.appendChild(panel);
    (document.body || document.documentElement).appendChild(host);
    // Any link or button on the page marked data-support-open opens the chat.
    document.addEventListener("click", function (ev) {
      var t = ev.target && ev.target.closest ? ev.target.closest("[data-support-open]") : null;
      if (t) {
        ev.preventDefault();
        opener = t;
        open();
      }
    });
    if (ds.open === "1" || /[?&]support=1(&|$)/.test(location.search) || location.hash === "#support") open();
  }
})();
