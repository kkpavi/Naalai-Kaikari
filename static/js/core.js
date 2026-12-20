/* Core helpers: DOM builder, API client, state, formatting, small UI widgets.
   Everything user-supplied is inserted with textContent / createTextNode, never innerHTML. */
(function () {
  const NK = (window.NK = window.NK || {});

  // ------------------------------------------------------------------ storage (may be blocked)
  const store = {
    get(k) { try { return localStorage.getItem(k); } catch (e) { return null; } },
    set(k, v) { try { localStorage.setItem(k, v); } catch (e) { /* ignore */ } },
    del(k) { try { localStorage.removeItem(k); } catch (e) { /* ignore */ } }
  };
  NK.store = store;

  // ------------------------------------------------------------------ state
  const savedLang = store.get("nk_lang");
  NK.state = {
    token: store.get("nk_token") || null,
    user: null,
    lang: NK.T[savedLang] ? savedLang : "en",
    cart: null,          // { shopId, lines: { itemId: qty } }
    meta: null
  };

  // ------------------------------------------------------------------ i18n
  NK.t = function (key, vars) {
    const dict = NK.T[NK.state.lang] || NK.T.en;
    let s = dict[key];
    if (s === undefined) s = NK.T.en[key];
    if (s === undefined) return key;
    if (vars) s = s.replace(/\{(\w+)\}/g, (m, k) => (vars[k] !== undefined ? vars[k] : m));
    return s;
  };

  NK.itemName = function (it) {
    const l = NK.state.lang;
    return (l === "ta" && it.name_ta) || (l === "hi" && it.name_hi) || it.name_en;
  };

  NK.unitLabel = function (unit) { return NK.t("unit_" + unit); };

  NK.money = function (n) {
    n = Number(n) || 0;
    const s = Number.isInteger(n) ? String(n) : n.toFixed(2).replace(/0+$/, "").replace(/\.$/, "");
    return "₹" + s;
  };

  NK.qty = function (q, unit) {
    q = Number(q) || 0;
    if (unit === "kg" && q < 1) return Math.round(q * 1000) + " g";
    const n = Number.isInteger(q) ? String(q) : String(Math.round(q * 100) / 100);
    return n + " " + NK.unitLabel(unit);
  };

  NK.fmtDate = function (iso) {
    const d = new Date(iso + "T00:00:00");
    return d.toLocaleDateString(NK.LOCALES[NK.state.lang] || "en-IN", { weekday: "short", day: "numeric", month: "short" });
  };

  NK.fmtTime = function (hhmm) {
    const [hh, mm] = hhmm.split(":").map(Number);
    const d = new Date(2000, 0, 1, hh, mm);
    return d.toLocaleTimeString(NK.LOCALES[NK.state.lang] || "en-IN", { hour: "numeric", minute: "2-digit" });
  };

  // Pickup slot "07" -> "7:00 am – 8:00 am"
  NK.slotLabel = function (hh) {
    const a = Number(hh), p = (n) => String(n).padStart(2, "0") + ":00";
    return NK.fmtTime(p(a)) + " – " + NK.fmtTime(p((a + 1) % 24));
  };
  // Quantity to buy with some extra for walk-in customers (kg in 250 g steps, others whole).
  NK.suggestQty = function (qty, unit, pct) {
    const raw = qty * (1 + pct / 100);
    return unit === "kg" ? Math.ceil(raw * 4 - 1e-9) / 4 : Math.ceil(raw - 1e-9);
  };

  NK.errMsg = function (e) {
    const code = e && e.code ? e.code : "generic";
    const key = "err_" + code;
    const msg = NK.t(key);
    return msg === key ? NK.t("err_generic") : msg;
  };

  // ------------------------------------------------------------------ DOM builder
  NK.h = function h(tag, props, ...kids) {
    const el = document.createElement(tag);
    for (const [k, v] of Object.entries(props || {})) {
      if (v === undefined || v === null || v === false) continue;
      if (k === "class") el.className = v;
      else if (k.startsWith("on") && typeof v === "function") el.addEventListener(k.slice(2), v);
      else if (k === "value") el.value = v;
      else if (k === "checked") el.checked = !!v;
      else if (k === "disabled") el.disabled = !!v;
      else el.setAttribute(k, v === true ? "" : v);
    }
    for (const kid of kids.flat(Infinity)) {
      if (kid === undefined || kid === null || kid === false) continue;
      el.append(kid.nodeType ? kid : document.createTextNode(String(kid)));
    }
    return el;
  };
  const h = NK.h;

  // Replace an element's children; skips null/false and flattens arrays (replaceChildren would print "null").
  NK.fill = function (el, ...kids) {
    const out = [];
    for (const kid of kids.flat(Infinity)) {
      if (kid === undefined || kid === null || kid === false) continue;
      out.push(kid.nodeType ? kid : document.createTextNode(String(kid)));
    }
    el.replaceChildren(...out);
    return el;
  };

  // ------------------------------------------------------------------ API
  NK.api = async function (method, path, body) {
    const headers = { Accept: "application/json" };
    if (body !== undefined) headers["Content-Type"] = "application/json";
    if (NK.state.token) headers.Authorization = "Bearer " + NK.state.token;
    let res;
    try {
      res = await fetch("/api" + path, { method, headers, body: body !== undefined ? JSON.stringify(body) : undefined });
    } catch (e) {
      const err = new Error("network"); err.code = "network"; throw err;
    }
    let data = null;
    try { data = await res.json(); } catch (e) { /* empty */ }
    if (!res.ok) {
      const err = new Error((data && data.error) || "generic");
      err.code = (data && data.error) || "generic";
      err.status = res.status;
      if (res.status === 401 && NK.state.token && err.code === "unauthorized") NK.logout(true);
      throw err;
    }
    return data;
  };

  // ------------------------------------------------------------------ session
  NK.setSession = function (token, user) {
    NK.state.token = token;
    NK.state.user = user;
    store.set("nk_token", token);
    if (user && user.lang && NK.T[user.lang]) { NK.state.lang = user.lang; store.set("nk_lang", user.lang); }
  };

  NK.logout = function (silent) {
    NK.state.token = null; NK.state.user = null; NK.state.cart = null;
    store.del("nk_token");
    location.hash = "#/";
    if (NK.render) NK.render();
    if (silent !== true) NK.toast(NK.t("logout"), "ok");
  };

  NK.setLang = async function (code) {
    if (!NK.T[code]) return;
    NK.state.lang = code;
    store.set("nk_lang", code);
    document.documentElement.lang = code;
    if (NK.state.token) { NK.api("PATCH", "/me", { lang: code }).catch(() => {}); }
    if (NK.render) NK.render();
  };

  // ------------------------------------------------------------------ widgets
  let toastTimer = null;
  NK.toast = function (msg, kind) {
    let box = document.getElementById("toast");
    if (!box) { box = h("div", { id: "toast", role: "status", "aria-live": "polite" }); document.body.append(box); }
    box.textContent = msg;
    box.className = "toast show " + (kind === "err" ? "err" : "ok");
    clearTimeout(toastTimer);
    toastTimer = setTimeout(() => { box.className = "toast"; }, 3800);
  };

  NK.confirm = function (message) {
    return new Promise((resolve) => {
      const done = (v) => { overlay.remove(); resolve(v); };
      const overlay = h("div", { class: "overlay", role: "dialog", "aria-modal": "true" },
        h("div", { class: "dialog" },
          h("p", {}, message),
          h("div", { class: "row gap" },
            h("button", { class: "btn ghost", onclick: () => done(false) }, NK.t("no")),
            h("button", { class: "btn", onclick: () => done(true) }, NK.t("yes")))));
      document.body.append(overlay);
    });
  };

  NK.spinner = () => h("div", { class: "center pad" }, h("div", { class: "spinner", "aria-label": NK.t("loading") }));

  NK.getPosition = function () {
    return new Promise((resolve, reject) => {
      if (!navigator.geolocation) return reject(new Error("nogeo"));
      navigator.geolocation.getCurrentPosition(
        (p) => resolve({ lat: Math.round(p.coords.latitude * 1e6) / 1e6, lng: Math.round(p.coords.longitude * 1e6) / 1e6 }),
        (e) => reject(e),
        { enableHighAccuracy: true, timeout: 15000, maximumAge: 60000 }
      );
    });
  };

  // polling timers (cleared on every screen change)
  NK.timers = [];
  NK.every = function (ms, fn) {
    const id = setInterval(() => { if (!document.hidden) fn().catch(() => {}); }, ms);
    NK.timers.push(id);
  };
  NK.clearTimers = function () { NK.timers.forEach(clearInterval); NK.timers = []; };

  // Answers from shops to the customer's vegetable requests that are waiting to be read.
  NK.fetchUpdates = async function () {
    if (!NK.state.user) return;
    try {
      NK.state.updates = NK.state.user.role === "customer" ? (await NK.api("GET", "/requests/updates")).length : 0;
      NK.state.noticeCount = (await NK.api("GET", "/notices")).length;
    } catch (e) { /* ignore */ }
  };
  NK.setDot = function () {
    const d = document.querySelector(".tabs .dot");
    if (d) d.hidden = !((NK.state.updates || 0) + (NK.state.noticeCount || 0) > 0);
  };

  // Order / payment / subscription messages for the signed-in person (both roles).
  NK.notifText = function (n) {
    const t = NK.t;
    switch (n.kind) {
      case "new_order": return "🛒 " + t("notif_new_order", { name: n.text });
      case "pay_ref": return "💸 " + t("notif_pay_ref", { name: n.text });
      case "billed": return "🧾 " + (Number(n.text) > 0 ? t("notif_billed_un", { shop: n.shop_name, n: n.text }) : t("notif_billed", { shop: n.shop_name }));
      case "ready": return "📦 " + (n.fulfillment === "delivery" ? t("notif_ready_delivery", { shop: n.shop_name }) : t("notif_ready_pickup", { shop: n.shop_name }));
      case "paid": return "✅ " + t("notif_paid", { shop: n.shop_name });
      case "sub_ok": return "✅ " + t("notif_sub_ok");
      case "sub_no": return "⚠️ " + t("notif_sub_no");
      default: return "";
    }
  };
  NK.notifBox = function () {
    const box = NK.h("div", { class: "notifs" });
    async function draw() {
      let list = [];
      try { list = await NK.api("GET", "/notices"); } catch (e) { /* ignore */ }
      NK.state.noticeCount = list.length; NK.setDot();
      NK.fill(box, list.length ? NK.h("div", { class: "note notice" },
        list.slice(0, 5).map((n) => NK.h("div", { class: "mb" }, NK.notifText(n))),
        NK.h("div", { class: "actions mt" }, NK.h("button", { class: "btn ghost sm", type: "button", onclick: async () => {
          try { await NK.api("POST", "/notices/seen"); } catch (e) { /* ignore */ }
          draw();
        } }, NK.t("notice_ok")))) : null);
    }
    box.redraw = draw;
    draw();
    return box;
  };

  NK.getMeta = async function () { NK.state.meta = await NK.api("GET", "/meta"); return NK.state.meta; };

  NK.isLocalhost = () => ["localhost", "127.0.0.1", "[::1]"].includes(location.hostname);
  NK.DEMO_LOC = { lat: 13.0430, lng: 80.2330 };

  // Same formula as the server: base + extra km x per-km, free above threshold.
  NK.calcFee = function (shop, distKm, itemsTotal) {
    if (shop.free_above > 0 && itemsTotal >= shop.free_above) return 0;
    const km = Math.ceil(distKm);
    return shop.base_fee + Math.max(0, km - shop.base_km) * shop.per_km_fee;
  };

  NK.upiLink = function (order) {
    const q = new URLSearchParams({
      pa: order.shop_upi, pn: order.shop_name, am: Number(order.total).toFixed(2),
      cu: "INR", tn: "Order " + order.id
    });
    return "upi://pay?" + q.toString();
  };

  NK.langPicker = function () {
    return h("div", { class: "chips", role: "group", "aria-label": NK.t("language") },
      NK.LANGS.map((l) => h("button", {
        class: "chip" + (NK.state.lang === l.code ? " on" : ""), type: "button",
        "aria-pressed": NK.state.lang === l.code ? "true" : "false",
        onclick: () => NK.setLang(l.code)
      }, l.label)));
  };

  NK.field = function (label, input, hint) {
    return h("label", { class: "field" }, h("span", { class: "lbl" }, label), input, hint ? h("span", { class: "hint" }, hint) : null);
  };

  NK.statusChip = function (status) {
    return h("span", { class: "tag st-" + status }, NK.t("status_" + status));
  };

  NK.stepper = function (value, unit, onChange) {
    // kilo items: the first tap gives 100 g, then every tap adds 50 g (0.1, 0.15, 0.2 ...)
    const r2 = (x) => Math.round(x * 100) / 100;
    const up = (v) => (unit === "kg" ? (v <= 0 ? 0.1 : r2(v + 0.05)) : v + 1);
    const down = (v) => (unit === "kg" ? (v <= 0.1 + 1e-9 ? 0 : r2(v - 0.05)) : Math.max(0, v - 1));
    const out = h("span", { class: "qty" }, value > 0 ? NK.qty(value, unit) : "0");
    const minus = h("button", { class: "round", type: "button", "aria-label": "−", disabled: value <= 0, onclick: () => onChange(down(value)) }, "−");
    const plus = h("button", { class: "round plus", type: "button", "aria-label": "+", disabled: value >= 50, onclick: () => onChange(Math.min(50, up(value))) }, "+");
    return h("div", { class: "stepper" }, minus, out, plus);
  };
})();
