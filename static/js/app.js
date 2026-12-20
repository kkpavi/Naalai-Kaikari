/* App shell: login / register, hash router, tabs, profile, language switch. */
(function () {
  const NK = window.NK;
  const h = NK.h;
  const t = (k, v) => NK.t(k, v);
  NK.v = NK.v || {};

  // ------------------------------------------------------------------ auth screen
  let authTab = "login";

  NK.v.auth = function () {
    const msg = h("p", { class: "err-text", role: "alert" });
    const f = { name: "", phone: "", pin: "", role: "customer" };

    const phoneIn = h("input", { type: "tel", inputmode: "numeric", maxlength: "10", autocomplete: "tel", placeholder: "9XXXXXXXXX", value: f.phone, oninput: (e) => { f.phone = e.target.value.replace(/\D/g, ""); e.target.value = f.phone; } });
    const pinIn = h("input", { type: "password", inputmode: "numeric", maxlength: "4", autocomplete: authTab === "login" ? "current-password" : "new-password", value: f.pin, oninput: (e) => { f.pin = e.target.value.replace(/\D/g, ""); e.target.value = f.pin; } });
    const nameIn = h("input", { type: "text", maxlength: "60", autocomplete: "name", value: f.name, oninput: (e) => { f.name = e.target.value; } });

    const roleSeg = h("div", { class: "seg" },
      ["customer", "shopkeeper"].map((r) => h("button", {
        type: "button", class: f.role === r ? "on" : "",
        onclick: (e) => { f.role = r; roleSeg.querySelectorAll("button").forEach((b) => b.classList.remove("on")); e.currentTarget.classList.add("on"); }
      }, (r === "customer" ? "🧺 " : "🏪 ") + t("role_" + r))));

    const submit = h("button", { class: "btn block", type: "submit" }, authTab === "login" ? t("login") : t("register"));
    const form = h("form", { novalidate: "novalidate" },
      authTab === "register" ? NK.field(t("name"), nameIn) : null,
      NK.field(t("phone"), phoneIn),
      NK.field(t("pin"), pinIn),
      authTab === "register" ? h("div", {}, h("div", { class: "lbl" }, t("i_am")), roleSeg) : null,
      msg, submit);

    form.addEventListener("submit", async (ev) => {
      ev.preventDefault(); msg.textContent = "";
      if (!/^[6-9][0-9]{9}$/.test(f.phone) || !/^[0-9]{4}$/.test(f.pin) || (authTab === "register" && !f.name.trim())) {
        msg.textContent = t("err_check_fields"); return;
      }
      submit.disabled = true;
      try {
        const res = authTab === "login"
          ? await NK.api("POST", "/login", { phone: f.phone, pin: f.pin })
          : await NK.api("POST", "/register", { name: f.name.trim(), phone: f.phone, pin: f.pin, role: f.role, lang: NK.state.lang });
        NK.setSession(res.token, res.user);
        NK.state.shopReady = false;
        location.hash = "#/";
        NK.render();
      } catch (e) { msg.textContent = NK.errMsg(e); submit.disabled = false; }
    });

    const tabs = h("div", { class: "sub-tabs" },
      ["login", "register"].map((k) => h("button", { class: "chip" + (authTab === k ? " on" : ""), type: "button", onclick: () => { authTab = k; NK.render(); } }, t(k))));

    return h("div", { class: "auth" },
      h("div", { class: "hero" }, h("img", { src: "/icons/icon-192.png", alt: "", width: "84", height: "84" }), h("h1", {}, t("app_name")), h("p", {}, t("tagline"))),
      h("div", { class: "card" },
        h("div", { class: "lbl" }, t("language")), NK.langPicker(),
        h("div", { class: "divider" }), tabs, form),
      NK.isLocalhost() ? h("p", { class: "muted small center" }, t("demo_hint")) : null);
  };

  // ------------------------------------------------------------------ profile
  NK.v.me = function () {
    const u = NK.state.user;
    return h("div", {},
      h("h2", {}, t("hello", { name: u.name })),
      h("div", { class: "card" },
        h("div", { class: "muted small" }, t("phone")), h("div", { class: "strong mb" }, "+91 " + u.phone),
        h("div", { class: "muted small" }, t("i_am")), h("div", { class: "strong" }, t("role_" + u.role))),
      h("div", { class: "card" }, h("div", { class: "lbl" }, t("language")), NK.langPicker()),
      h("button", { class: "btn danger block", type: "button", onclick: () => NK.logout() }, t("logout")));
  };

  // ------------------------------------------------------------------ router
  const CUSTOMER_TABS = [
    { hash: "#/", ico: "🥬", label: "nav_shops", match: ["", "shop", "checkout"], dot: true },
    { hash: "#/orders", ico: "🧾", label: "nav_orders", match: ["orders", "order"] },
    { hash: "#/me", ico: "👤", label: "nav_me", match: ["me"] }
  ];
  const SHOP_TABS = [
    { hash: "#/buy", ico: "🛒", label: "nav_buy", match: ["", "buy"], dot: true },
    { hash: "#/sorders", ico: "🛵", label: "nav_sorders", match: ["sorders"] },
    { hash: "#/myshop", ico: "🏪", label: "nav_myshop", match: ["myshop", "setup"] },
    { hash: "#/me", ico: "👤", label: "nav_me", match: ["me"] }
  ];

  function parseHash() {
    const parts = location.hash.replace(/^#\/?/, "").split("/").filter(Boolean);
    return { name: parts[0] || "", id: parts[1] };
  }

  function langSelect() {
    const sel = h("select", { class: "lang-sel", "aria-label": t("language"), onchange: (e) => NK.setLang(e.target.value) },
      NK.LANGS.map((l) => h("option", { value: l.code, selected: l.code === NK.state.lang }, l.label)));
    return sel;
  }

  function shell(content, tabs, current) {
    return h("div", { class: "shell" },
      h("header", { class: "top" },
        h("div", { class: "brand" }, h("img", { src: "/icons/icon-192.png", alt: "", width: "30", height: "30" }), t("app_name")),
        NK.state.token ? langSelect() : null),
      NK.state.demo ? h("div", { class: "demo-bar" }, "🧪 " + t("demo_mode")) : null,
      h("main", { class: "page" + (NK.state.token ? "" : " auth"), id: "main" }, content),
      tabs ? h("nav", { class: "tabs", "aria-label": "Main" },
        tabs.map((tb) => h("a", { href: tb.hash, class: tb.match.includes(current) ? "on" : "", "aria-current": tb.match.includes(current) ? "page" : null },
          h("span", { class: "ico", "aria-hidden": "true" }, tb.ico), t(tb.label),
          tb.dot ? h("span", { class: "dot", hidden: !(NK.state.updates > 0), "aria-hidden": "true" }) : null))) : null);
  }

  let renderToken = 0;

  NK.render = async function () {
    const my = ++renderToken;
    NK.clearTimers();
    document.documentElement.lang = NK.state.lang;
    document.title = t("app_name");
    const root = document.getElementById("app");
    const stale = () => my !== renderToken;

    if (!NK.state.token) { NK.fill(root, shell(NK.v.auth(), null)); return; }

    const { name, id } = parseHash();
    const loading = shell(NK.spinner(), null, name);
    NK.fill(root, loading);

    try {
      if (!NK.state.user) NK.state.user = await NK.api("GET", "/me");
      if (NK.state.demo === undefined) { try { NK.state.demo = (await NK.getMeta()).demo_pay; } catch (e) { NK.state.demo = false; } }
      if (stale()) return;
      const role = NK.state.user.role;
      let route = name, tabs = role === "shopkeeper" ? SHOP_TABS : CUSTOMER_TABS;
      let view;

      if (role === "shopkeeper") {
        if (!NK.state.shopReady) {
          try { await NK.api("GET", "/my-shop"); NK.state.shopReady = true; }
          catch (e) { if (e.code === "no_shop") { route = "setup"; tabs = null; } else throw e; }
        }
        const known = { "": "buy", buy: "buy", sorders: "sorders", myshop: "myshop", setup: "setup", me: "me" };
        route = tabs === null ? "setup" : (known[route] || "buy");
        view = route === "setup" ? NK.v.setup : route === "buy" ? NK.v.buy : route === "sorders" ? NK.v.sorders : route === "myshop" ? NK.v.myshop : NK.v.me;
      } else {
        const known = { "": "shops", shop: "shop", checkout: "checkout", orders: "orders", order: "order", me: "me" };
        route = known[route] || "shops";
        view = { shops: NK.v.shops, shop: NK.v.shop, checkout: NK.v.checkout, orders: NK.v.orders, order: NK.v.order, me: NK.v.me }[route];
        if ((route === "shop" || route === "order") && !/^\d+$/.test(id || "")) { location.hash = "#/"; return; }
      }

      let node = await view({ id });
      if (stale()) return;
      if (role === "shopkeeper" && route !== "setup" && route !== "me") {
        node = h("div", {}, NK.notifBox(), NK.subCard(route === "myshop"), node);
      }
      const tabKey = route === "shops" ? "" : route === "buy" ? "" : route;
      NK.fill(root, shell(node, tabs, tabKey));
      window.scrollTo(0, 0);
      {   // red dot + notices: answers to requests, order status, payments, subscription
        NK.fetchUpdates().then(NK.setDot);
        NK.every(30000, async () => {
          await NK.fetchUpdates(); NK.setDot();
          document.querySelectorAll(".notices, .notifs").forEach((nb) => { if (nb.redraw) nb.redraw(); });
        });
      }
    } catch (e) {
      if (stale() || !NK.state.token) return;
      const box = h("div", { class: "card center" },
        h("p", { class: "err-text" }, NK.errMsg(e)),
        h("button", { class: "btn", type: "button", onclick: () => NK.render() }, t("retry")));
      NK.fill(root, shell(box, null, name));
    }
  };

  window.addEventListener("hashchange", () => NK.render());

  if ("serviceWorker" in navigator) {
    window.addEventListener("load", () => { navigator.serviceWorker.register("/sw.js").catch(() => {}); });
  }
  NK.render();
})();
