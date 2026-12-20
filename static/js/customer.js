/* Customer screens: shops near me, shop + cart, checkout, orders, order detail. */
(function () {
  const NK = window.NK;
  const h = NK.h;
  const t = (k, v) => NK.t(k, v);
  NK.v = NK.v || {};

  // ------------------------------------------------------------------ small utilities
  NK.addDays = function (iso, n) {
    const d = new Date(iso + "T00:00:00");
    d.setDate(d.getDate() + n);
    const p = (x) => String(x).padStart(2, "0");
    return d.getFullYear() + "-" + p(d.getMonth() + 1) + "-" + p(d.getDate());
  };

  function myLoc() {
    const u = NK.state.user;
    return u && u.lat != null && u.lng != null ? { lat: u.lat, lng: u.lng } : null;
  }
  function locQuery() {
    const l = myLoc();
    return l ? "?lat=" + l.lat + "&lng=" + l.lng : "";
  }
  async function saveLocation(lat, lng) {
    NK.state.user = await NK.api("PATCH", "/me", { lat, lng });
    NK.toast(t("location_saved"), "ok");
    NK.render();
  }

  function getCart(shopId) {
    let c = NK.state.cart;
    if (!c || c.shopId !== shopId) c = NK.state.cart = { shopId, lines: {} };
    return c;
  }
  function estTotal(lines, items) {
    let sum = 0;
    for (const [id, q] of Object.entries(lines)) {
      const it = items.find((i) => String(i.id) === String(id));
      if (it) sum += it.est_price * q;
    }
    return Math.round(sum * 100) / 100;
  }

  function locationCard() {
    const msg = h("p", { class: "err-text" });
    const btn = h("button", {
      class: "btn block", type: "button",
      onclick: async () => {
        btn.disabled = true; btn.textContent = t("locating"); msg.textContent = "";
        try {
          const p = await NK.getPosition();
          await saveLocation(p.lat, p.lng);
        } catch (e) {
          msg.textContent = t("location_failed");
          btn.disabled = false; btn.textContent = "📍 " + t("use_my_location");
        }
      }
    }, "📍 " + t("use_my_location"));
    return h("div", { class: "card" },
      h("h2", {}, t("set_location")),
      h("p", { class: "muted" }, t("set_location_help")),
      btn, msg,
      NK.isLocalhost()
        ? h("button", { class: "link-btn", type: "button", onclick: () => saveLocation(NK.DEMO_LOC.lat, NK.DEMO_LOC.lng) }, t("demo_location"))
        : null);
  }
  NK.locationCard = locationCard;

  // ------------------------------------------------------------------ shops near me
  function shopCard(s) {
    const tags = [
      h("span", { class: "tag" + (s.is_open ? "" : " bad") }, s.is_open ? t("open_now") : t("closed")),
      s.ordering_open
        ? h("span", { class: "tag info" }, t("order_by", { time: NK.fmtTime(s.cutoff_time) }))
        : h("span", { class: "tag warn" }, t("ordering_closed")),
      h("span", { class: "tag" + (!s.can_deliver && !s.offers_pickup ? " bad" : "") },
        s.can_deliver ? t("delivers") : (s.offers_pickup ? t("pickup_only") : t("shop_no_delivery"))),
      h("span", { class: "tag" }, s.rating_count ? "★ " + s.rating_avg + " (" + s.rating_count + ")" : t("no_rating")),
      s.spots_left === 0 ? h("span", { class: "tag warn" }, t("shop_full_tag")) : null
    ];
    return h("a", { class: "card shop-card" + (s.ordering_open ? "" : " dim"), href: "#/shop/" + s.id },
      h("div", { class: "row between" },
        h("h3", {}, s.name),
        s.distance_km != null ? h("span", { class: "muted small" }, t("km_away", { d: s.distance_km })) : null),
      h("div", { class: "muted small" }, s.address),
      h("div", { class: "tags" }, tags));
  }

  NK.v.shops = async function () {
    const wrap = h("div", {}, NK.noticeBox(), NK.notifBox());
    if (!myLoc()) { wrap.append(locationCard()); return wrap; }
    const shops = await NK.api("GET", "/shops" + locQuery());
    wrap.append(h("div", { class: "row between mb" },
      h("h2", {}, t("nearby_shops")),
      h("button", {
        class: "link-btn", type: "button",
        onclick: () => { NK.state.user.lat = null; NK.state.user.lng = null; NK.render(); }
      }, t("change_location"))));
    if (!shops.length) wrap.append(h("div", { class: "empty" }, t("no_shops")));
    shops.forEach((s) => wrap.append(shopCard(s)));
    return wrap;
  };

  // ------------------------------------------------------------------ answers to vegetable requests
  NK.noticeBox = function () {
    const box = h("div", { class: "notices" });
    async function draw() {
      let list = [];
      try { list = await NK.api("GET", "/requests/updates"); } catch (e) { /* ignore */ }
      NK.state.updates = list.length; NK.setDot();
      const done = async (fn) => { try { await fn(); } catch (e) { NK.toast(NK.errMsg(e), "err"); } await draw(); };
      NK.fill(box, list.map((u) => {
        const unit = NK.unitLabel(u.unit);
        if (u.state === "rejected") {
          return h("div", { class: "note notice" },
            h("div", {}, "🙁 " + t("notice_rejected", { shop: u.shop_name, name: u.name })),
            h("div", { class: "actions mt" }, h("button", { class: "btn ghost sm", type: "button",
              onclick: () => done(() => NK.api("POST", "/requests/" + u.id + "/seen")) }, t("notice_ok"))));
        }
        return h("div", { class: "note notice" },
          h("div", {}, "🙋 " + t("notice_quote", { shop: u.shop_name, name: u.name, p: NK.money(u.price), u: unit, q: NK.qty(u.qty, u.unit) })),
          h("div", { class: "actions mt" },
            h("button", { class: "btn sm", type: "button", onclick: () => done(async () => {
              const r = await NK.api("POST", "/requests/" + u.id + "/answer", { answer: "yes" });
              NK.toast(r.applied ? t("quote_added_order") : t("quote_added_cart"), "ok");
              const target = r.applied ? "#/order/" + r.order_id : "#/shop/" + r.shop_id;
              if (location.hash === target) NK.render(); else location.hash = target;
            }) }, t("quote_yes")),
            h("button", { class: "btn ghost sm", type: "button", onclick: () => done(async () => {
              await NK.api("POST", "/requests/" + u.id + "/answer", { answer: "no" });
              NK.toast(t("quote_declined"), "ok");
            }) }, t("quote_no"))));
      }));
    }
    box.redraw = draw;
    draw();
    return box;
  };

  // ------------------------------------------------------------------ one shop: pick vegetables
  NK.v.shop = async function (p) {
    const id = Number(p.id);
    const data = await NK.api("GET", "/shops/" + id + locQuery());
    const shop = data.shop, items = data.items;
    const cart = getCart(id);
    for (const k of Object.keys(cart.lines)) {            // drop items no longer available
      const it = items.find((i) => String(i.id) === k);
      if (!it || !it.in_stock) delete cart.lines[k];
    }
    // vegetables the customer asked for and said "yes" to, but has not ordered yet: already in the cart
    let myRequests = [];
    try { myRequests = await NK.api("GET", "/requests?shop_id=" + id); } catch (e) { /* ignore */ }
    myRequests.filter((r) => r.state === "yes" && !r.applied).forEach((r) => {
      const it = items.find((i) => i.id === r.item_id && i.in_stock);
      if (it && !cart.lines[it.id]) cart.lines[it.id] = r.qty;
    });
    const full = shop.spots_left === 0;
    const canOrder = shop.is_open && shop.ordering_open && !full;
    const slots = {};
    const bar = h("div", { class: "cartbar" });

    function renderBar() {
      const n = Object.keys(cart.lines).length;
      const total = estTotal(cart.lines, items);
      const short = total < shop.min_order;
      NK.fill(bar, 
        n && short ? h("div", { class: "small muted mb" }, t("min_order_note", { m: shop.min_order })) : null,
        h("button", {
          class: "btn block", type: "button", disabled: !n || short || !canOrder,
          onclick: () => { location.hash = "#/checkout"; }
        }, t("view_order") + (n ? " · " + t("items_n", { n }) + " · ≈ " + NK.money(total) : "")));
    }

    function setQty(it, q) {
      if (q <= 0) delete cart.lines[it.id]; else cart.lines[it.id] = q;
      NK.fill(slots[it.id], canOrder ? NK.stepper(q, it.unit, (nq) => setQty(it, nq)) : "");
      renderBar();
    }

    const list = h("div", { class: "card" });
    items.forEach((it) => {
      const q = cart.lines[it.id] || 0;
      const slot = h("div");
      slots[it.id] = slot;
      slot.append(it.in_stock
        ? (canOrder ? NK.stepper(q, it.unit, (nq) => setQty(it, nq)) : "")
        : h("span", { class: "tag bad" }, t("unavailable")));
      list.append(h("div", { class: "item-row" + (it.in_stock ? "" : " off") },
        h("div", { class: "nm" }, NK.itemName(it),
          h("small", {}, t("shop_price") + ": " + NK.money(it.est_price) + " / " + NK.unitLabel(it.unit))),
        slot));
    });

    const head = h("div", { class: "card" },
      h("h2", {}, shop.name),
      h("div", { class: "muted small" }, shop.address),
      h("div", { class: "row wrap gap mt" },
        shop.distance_km != null ? h("span", { class: "tag" }, t("km_away", { d: shop.distance_km })) : null,
        canOrder
          ? h("span", { class: "tag info" }, t("order_by", { time: NK.fmtTime(shop.cutoff_time) }))
          : h("span", { class: "tag warn" }, full ? t("shop_full_tag") : (shop.is_open ? t("ordering_closed") : t("closed"))),
        shop.spots_left != null && shop.spots_left > 0 ? h("span", { class: "tag" }, t("spots_left", { n: shop.spots_left })) : null,
        h("a", { class: "tag", href: "tel:" + shop.phone }, "📞 " + t("call_shop"))));

    // ---- ask the shop for a vegetable that is not on the list
    const reqBox = h("div", { class: "card" });
    let reqOpen = false;
    async function drawRequests() {
      let mine = myRequests;
      try { mine = await NK.api("GET", "/requests?shop_id=" + id); } catch (e) { /* ignore */ }
      const nm = h("input", { type: "text", maxlength: "60" });
      const qt = h("input", { type: "number", inputmode: "decimal", step: "any", min: "0", value: "1" });
      const un = h("select", {}, ["kg", "bunch", "piece"].map((u) => h("option", { value: u }, NK.unitLabel(u))));
      const msg = h("p", { class: "err-text" });
      const form = h("div", {},
        NK.field(t("req_name"), nm),
        h("div", { class: "row gap" }, h("div", { class: "grow" }, NK.field(t("req_qty"), qt)), h("div", { class: "grow" }, NK.field(t("unit"), un))),
        msg,
        h("button", { class: "btn block", type: "button", onclick: async () => {
          msg.textContent = "";
          if (!nm.value.trim()) { msg.textContent = t("err_check_fields"); return; }
          try {
            await NK.api("POST", "/requests", { shop_id: id, name: nm.value.trim(), qty: Number(qt.value) || 0, unit: un.value });
            NK.toast(t("req_sent"), "ok"); reqOpen = false; drawRequests();
          } catch (e) { msg.textContent = NK.errMsg(e); }
        } }, t("req_send")));
      NK.fill(reqBox,
        h("h3", {}, t("req_title")),
        reqOpen ? form : h("button", { class: "btn ghost block", type: "button", onclick: () => { reqOpen = true; drawRequests(); } }, "🙋 " + t("req_button")),
        mine.length ? h("div", { class: "mt" }, h("div", { class: "strong small" }, t("your_requests")), mine.slice(0, 5).map((r) => h("div", { class: "bill-line" },
          h("span", {}, r.name + " · " + NK.qty(r.qty, r.unit)),
          h("span", { class: "small " + (r.state === "rejected" || r.state === "no" || r.state === "expired" ? "muted" : "") },
            r.state === "waiting" ? t("req_pending")
              : r.state === "quoted" ? t("req_quoted_inline", { p: NK.money(r.price), u: NK.unitLabel(r.unit) })
              : r.state === "yes" ? (r.applied ? t("req_in_order") : t("req_in_cart"))
              : r.state === "no" ? t("req_you_said_no")
              : r.state === "expired" ? t("req_expired")
              : t("req_declined"))))) : null);
    }
    drawRequests();

    renderBar();
    return h("div", {},
      h("a", { class: "link-btn", href: "#/" }, "← " + t("back")),
      NK.noticeBox(), NK.notifBox(),
      head,
      h("h3", { class: "mt" }, t("tomorrows_order")),
      list, reqBox, bar);
  };

  // ------------------------------------------------------------------ checkout
  NK.v.checkout = async function () {
    const c = NK.state.cart;
    if (!c || !Object.keys(c.lines).length) { location.hash = "#/"; return h("div"); }
    const data = await NK.api("GET", "/shops/" + c.shopId + locQuery());
    const shop = data.shop, items = data.items;
    const lines = Object.entries(c.lines)
      .map(([id, q]) => ({ it: items.find((i) => String(i.id) === id), q }))
      .filter((x) => x.it && x.it.in_stock);
    const itemsTotal = estTotal(Object.fromEntries(lines.map((x) => [x.it.id, x.q])), items);
    const u = NK.state.user;
    let mode = shop.can_deliver ? "delivery" : "pickup";
    let address = u.address || "";
    let note = "";
    let slot = "";
    const slots = data.slots || [];
    const root = h("div");

    function draw() {
      const fee = mode === "delivery" ? NK.calcFee(shop, shop.distance_km, itemsTotal) : 0;
      const deliveryOk = shop.can_deliver;
      const pickupOk = shop.offers_pickup;
      const msg = h("p", { class: "err-text" });
      const placeBtn = h("button", {
        class: "btn block", type: "button",
        disabled: (mode === "delivery" && !deliveryOk) || (mode === "pickup" && !pickupOk) || itemsTotal < shop.min_order,
        onclick: async () => {
          if (mode === "delivery" && !address.trim()) { msg.textContent = t("err_no_address"); return; }
          if (mode === "pickup" && slots.length && !slot) { msg.textContent = t("err_bad_slot"); return; }
          placeBtn.disabled = true; msg.textContent = "";
          try {
            const l = myLoc();
            const r = await NK.api("POST", "/orders", {
              shop_id: shop.id, fulfillment: mode, note, pickup_slot: mode === "pickup" ? slot : "",
              address: mode === "delivery" ? address.trim() : "",
              lat: l ? l.lat : null, lng: l ? l.lng : null,
              items: lines.map((x) => ({ item_id: x.it.id, qty: x.q }))
            });
            if (mode === "delivery" && address.trim() !== (u.address || "")) {
              NK.api("PATCH", "/me", { address: address.trim() }).then((nu) => { NK.state.user = nu; }).catch(() => {});
            }
            NK.state.cart = null;
            NK.flash = t("order_placed", { date: NK.fmtDate(r.order_date) });
            location.hash = "#/order/" + r.id;
          } catch (e) {
            msg.textContent = NK.errMsg(e); placeBtn.disabled = false;
          }
        }
      }, t("place_order") + " · ≈ " + NK.money(itemsTotal + fee));

      const addrInput = h("input", {
        type: "text", value: address, placeholder: t("address_ph"), maxlength: "250", autocomplete: "street-address",
        oninput: (e) => { address = e.target.value; }
      });
      const noteInput = h("input", {
        type: "text", value: note, placeholder: t("note_ph"), maxlength: "200",
        oninput: (e) => { note = e.target.value; }
      });

      NK.fill(root, 
        h("a", { class: "link-btn", href: "#/shop/" + shop.id }, "← " + t("back")),
        h("h2", {}, t("checkout") + " · " + shop.name),
        h("div", { class: "card" },
          lines.map((x) => h("div", { class: "bill-line" },
            h("span", {}, NK.itemName(x.it) + " × " + NK.qty(x.q, x.it.unit)),
            h("span", {}, "≈ " + NK.money(x.it.est_price * x.q)))),
          h("div", { class: "bill-line" }, h("span", { class: "muted" }, t("items_estimate")), h("span", {}, NK.money(itemsTotal)))),
        h("h3", {}, t("how_get")),
        h("div", { class: "seg" },
          h("button", { type: "button", class: mode === "pickup" ? "on" : "", disabled: !pickupOk, onclick: () => { mode = "pickup"; draw(); } }, "🏪 " + t("pickup")),
          h("button", { type: "button", class: mode === "delivery" ? "on" : "", disabled: !deliveryOk, onclick: () => { mode = "delivery"; draw(); } }, "🛵 " + t("delivery"))),
        mode === "pickup"
          ? h("div", {},
              h("div", { class: "note" }, t("pickup_note")),
              slots.length ? h("div", { class: "mt" },
                h("div", { class: "strong mb" }, t("choose_slot")),
                h("div", { class: "row wrap gap mb" }, slots.map((s) => {
                  const fullSlot = s.left === 0;
                  return h("button", {
                    type: "button", class: "chip" + (slot === s.h ? " on" : ""), disabled: fullSlot,
                    onclick: () => { slot = s.h; draw(); }
                  }, NK.slotLabel(s.h) + (fullSlot ? " · " + t("slot_full_tag") : ""));
                }))) : null)
          : h("div", {},
              h("div", { class: "note" }, t("delivery_note")),
              NK.field(t("your_address"), addrInput)),
        !deliveryOk
          ? h("div", { class: "note warn" }, shop.offers_delivery ? t("out_of_range_note", { r: shop.max_radius_km }) : t("shop_no_delivery"))
          : null,
        h("div", { class: "card" },
          h("div", { class: "bill-line" }, h("span", {}, t("items_estimate")), h("span", {}, NK.money(itemsTotal))),
          mode === "delivery"
            ? h("div", { class: "bill-line" }, h("span", {}, t("delivery_fee") + " (" + t("km_away", { d: shop.distance_km }) + ")"), h("span", {}, fee ? NK.money(fee) : t("fee_free")))
            : null,
          h("div", { class: "bill-line total" }, h("span", {}, t("total_estimate")), h("span", {}, "≈ " + NK.money(itemsTotal + fee)))),
        NK.field(t("note_ph"), noteInput),
        h("div", { class: "note" }, t("price_note")),
        msg, placeBtn);
    }
    draw();
    return root;
  };

  // ------------------------------------------------------------------ my orders
  NK.v.orders = async function () {
    const orders = await NK.api("GET", "/orders");
    const wrap = h("div", {}, NK.noticeBox(), NK.notifBox(), h("h2", {}, t("my_orders")));
    if (!orders.length) wrap.append(h("div", { class: "empty" }, t("no_orders")));
    orders.forEach((o) => {
      wrap.append(h("a", { class: "card shop-card", href: "#/order/" + o.id },
        h("div", { class: "row between" },
          h("h3", {}, o.shop_name),
          h("span", { class: "strong" }, (o.billed ? "" : "≈ ") + NK.money(o.total))),
        h("div", { class: "muted small" }, t("order_for", { date: NK.fmtDate(o.order_date) }) + " · " + t("fulfil_" + o.fulfillment)),
        h("div", { class: "tags" }, NK.statusChip(o.status), o.ready && o.status === "billed" ? h("span", { class: "tag st-completed" }, "📦 " + t("tag_ready")) : null, o.paid ? h("span", { class: "tag" }, t("paid")) : null)));
    });
    return wrap;
  };

  // ------------------------------------------------------------------ order detail
  NK.v.order = async function (p) {
    const id = Number(p.id);
    let o = await NK.api("GET", "/orders/" + id);
    const root = h("div");
    let stars = 0;

    async function reload() { o = await NK.api("GET", "/orders/" + id); draw(); }
    async function act(fn, okMsg) {
      try { await fn(); if (okMsg) NK.toast(okMsg, "ok"); await reload(); }
      catch (e) { NK.toast(NK.errMsg(e), "err"); }
    }

    function itemRows() {
      return o.items.map((i) => {
        const name = NK.itemName(i);
        if (!o.billed) {
          return h("div", { class: "bill-line" },
            h("span", {}, name + " × " + NK.qty(i.qty_ordered, i.unit)),
            h("span", { class: "muted" }, "≈ " + NK.money(i.line_total)));
        }
        if (i.unavailable || i.rejected) {
          return h("div", { class: "bill-line gone" },
            h("span", {}, name + " × " + NK.qty(i.qty_ordered, i.unit)),
            h("span", {}, i.unavailable ? t("unavailable") : t("removed")));
        }
        const row = h("div", { class: "bill-line" },
          h("span", {}, name + " × " + NK.qty(i.qty_final, i.unit) + " @ " + NK.money(i.price_per_unit)),
          h("span", {}, NK.money(i.line_total)));
        if (i.price_flagged && o.status === "billed" && !o.paid) {
          const pct = Math.round((i.price_per_unit / i.est_price - 1) * 100);
          return h("div", {},
            row,
            h("div", { class: "note warn row between gap" },
              h("span", {}, t("price_high", { p: pct })),
              h("button", { class: "btn sm danger", type: "button", onclick: () => act(() => NK.api("POST", "/orders/" + id + "/reject", { order_item_ids: [i.id] })) }, t("remove_item"))));
        }
        return row;
      });
    }

    function refForm() {
      if (o.pay_ref) return h("p", { class: "note" }, "✓ " + t("pay_ref_sent", { r: o.pay_ref }));
      const inp = h("input", { type: "text", inputmode: "numeric", maxlength: "12", pattern: "[0-9]{12}", placeholder: "123456789012", "aria-label": t("pay_ref_label") });
      return h("div", { class: "mt" },
        h("label", { class: "field" }, h("span", { class: "lbl" }, t("pay_ref_label")), inp, h("span", { class: "hint" }, t("ref_hint"))),
        h("button", { class: "btn block", type: "button", onclick: () => act(() => NK.api("POST", "/orders/" + id + "/payref", { ref: inp.value.trim() })) }, t("pay_ref_send")));
    }

    function payCard() {
      if (o.status !== "billed" && !(o.status === "completed" && o.paid)) return null;
      if (o.paid) return h("div", { class: "card" }, h("span", { class: "tag" }, "✓ " + t("paid")));
      const upiOk = !!o.shop_upi;
      const setMode = (m) => act(() => NK.api("POST", "/orders/" + id + "/payment", { mode: m }), t("payment_chosen"));
      return h("div", { class: "card" },
        h("h3", {}, t("pay_how")),
        h("div", { class: "seg" },
          h("button", { type: "button", class: o.payment_mode === "cod" ? "on" : "", onclick: () => setMode("cod") }, "💵 " + t("cod")),
          h("button", { type: "button", class: o.payment_mode === "upi" ? "on" : "", disabled: !upiOk, onclick: () => setMode("upi") }, "📱 " + t("upi"))),
        o.payment_mode === "upi" && upiOk
          ? h("a", { class: "btn block", href: NK.upiLink(o) }, t("pay_upi_btn", { a: NK.money(o.total).replace("₹", "") }))
          : null,
        o.payment_mode === "upi" && upiOk ? refForm() : null,
        o.payment_mode === "cod" ? h("p", { class: "muted small" }, t("pay_later")) : null);
    }

    function cancelCard() {
      if (!o.can_cancel) return null;
      const when = NK.fmtDate(NK.addDays(o.order_date, -1));
      return h("div", { class: "card" },
        h("p", { class: "muted small" }, t("cancel_until", { time: NK.fmtTime(o.cutoff_time), when })),
        h("button", {
          class: "btn danger block", type: "button",
          onclick: async () => {
            if (await NK.confirm(t("cancel_confirm"))) act(() => NK.api("POST", "/orders/" + id + "/cancel"));
          }
        }, t("cancel_order")));
    }

    function rateCard() {
      if (o.status !== "completed" || o.rated) return null;
      const row = h("div", { class: "stars" });
      const paint = () => NK.fill(row, ...[1, 2, 3, 4, 5].map((n) =>
        h("button", { type: "button", class: n <= stars ? "on" : "", "aria-label": t("stars", { n }), onclick: () => { stars = n; paint(); sendBtn.disabled = false; } }, "★")));
      const sendBtn = h("button", {
        class: "btn block", type: "button", disabled: true,
        onclick: () => act(() => NK.api("POST", "/orders/" + id + "/rate", { stars }), t("thanks_rating"))
      }, t("send_rating"));
      paint();
      return h("div", { class: "card" }, h("h3", {}, t("rate_title")), row, sendBtn);
    }

    function repeatCard() {
      return h("button", {
        class: "btn ghost block", type: "button",
        onclick: () => {
          const lines = {};
          o.items.forEach((i) => { lines[i.item_id] = i.qty_ordered; });
          NK.state.cart = { shopId: o.shop_id, lines };
          location.hash = "#/shop/" + o.shop_id;
        }
      }, "↻ " + t("repeat_order"));
    }

    function draw() {
      const flash = NK.flash; NK.flash = null;
      NK.fill(root, 
        h("a", { class: "link-btn", href: "#/orders" }, "← " + t("back")),
        flash ? h("div", { class: "note" }, flash) : null,
        o.ready && o.status === "billed" ? h("div", { class: "note" }, "📦 " + (o.fulfillment === "delivery" ? t("ready_delivery") : t("ready_pickup"))) : null,
        o.status === "billed" && !o.paid ? h("div", { class: "note warn" }, t("bill_note")) : null,
        h("div", { class: "card" },
          h("div", { class: "row between" }, h("h2", {}, o.shop_name), NK.statusChip(o.status)),
          h("div", { class: "muted small" }, t("order_for", { date: NK.fmtDate(o.order_date) }) + " · " + t("fulfil_" + o.fulfillment)),
          o.fulfillment === "delivery" && o.address ? h("div", { class: "muted small" }, "📍 " + o.address) : null,
          o.pickup_slot ? h("div", { class: "small strong" }, "🕐 " + t("pickup_time") + ": " + NK.slotLabel(o.pickup_slot)) : null,
          h("a", { class: "tag mt", href: "tel:" + o.shop_phone }, "📞 " + t("call_shop"))),
        h("div", { class: "card" },
          itemRows(),
          o.fulfillment === "delivery" && o.status !== "cancelled"
            ? h("div", { class: "bill-line" }, h("span", {}, t("delivery_fee")), h("span", {}, o.delivery_fee ? NK.money(o.delivery_fee) : t("fee_free")))
            : null,
          o.status !== "cancelled"
            ? h("div", { class: "bill-line total" }, h("span", {}, o.billed ? t("bill_total") : t("total_estimate")), h("span", {}, (o.billed ? "" : "≈ ") + NK.money(o.total)))
            : null),
        o.status === "placed" ? h("div", { class: "note" }, t("price_note")) : null,
        payCard(), cancelCard(), rateCard(),
        o.status === "completed" || o.status === "cancelled" ? repeatCard() : null);
    }
    draw();

    // pick up the shop's bill without the customer having to refresh
    if (o.status === "placed" || o.status === "billed") {
      NK.every(30000, async () => {
        const n = await NK.api("GET", "/orders/" + id);
        if (n.status !== o.status || n.billed !== o.billed || n.ready !== o.ready) {
          o = n; draw(); NK.toast(n.ready ? t("tag_ready") : (n.billed ? t("bill_note") : t("status_" + n.status)), "ok");
        }
      });
    }
    return root;
  };
})();
