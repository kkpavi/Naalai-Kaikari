/* Shopkeeper screens: setup, buying list + billing, orders, my shop (items). */
(function () {
  const NK = window.NK;
  const h = NK.h;
  const t = (k, v) => NK.t(k, v);
  NK.v = NK.v || {};

  let buyDay = null; // "today" | "tomorrow" (remembered while the app is open)
  let orderDay = "today";

  const num = (v) => { const n = Number(v); return Number.isFinite(n) ? n : 0; };

  // ------------------------------------------------------------------ subscription (shop is shown to customers only while paid)
  NK.subCard = function (always) {
    const box = h("div", { class: "subbox" });
    async function draw() {
      let sub;
      try { sub = await NK.api("GET", "/my-shop/subscription"); } catch (e) { return; }
      if (!sub.required) { NK.fill(box, null); return; }
      const soon = sub.active && sub.paid_until && (new Date(sub.paid_until) - new Date()) / 86400000 <= 3;
      if (sub.active && !soon && !always) { NK.fill(box, null); return; }
      const inp = h("input", { type: "text", inputmode: "numeric", maxlength: "12", placeholder: "123456789012", "aria-label": t("sub_step2") });
      const link = sub.platform_upi
        ? "upi://pay?" + new URLSearchParams({ pa: sub.platform_upi, pn: t("app_name"), am: Number(sub.price).toFixed(2), cu: "INR", tn: "Subscription" }).toString()
        : null;
      const payBlock = sub.pending
        ? h("p", { class: "note" }, "⏳ " + t("sub_pending"))
        : (link ? h("div", {},
            h("p", { class: "small" }, t("sub_step1") + " ", h("b", {}, sub.platform_upi)),
            h("a", { class: "btn block", href: link }, t("sub_pay_btn", { a: sub.price })),
            h("label", { class: "field mt" }, h("span", { class: "lbl" }, t("sub_step2")), inp, h("span", { class: "hint" }, t("ref_hint"))),
            h("button", { class: "btn block", type: "button", onclick: async () => {
              try { await NK.api("POST", "/my-shop/subscription", { ref: inp.value.trim() }); draw(); }
              catch (e) { NK.toast(NK.errMsg(e), "err"); }
            } }, t("sub_send")))
          : h("p", { class: "err-text" }, t("sub_noupi")));
      NK.fill(box, h("div", { class: "card" },
        h("h3", {}, "💳 " + t("sub_title") + " — " + t("sub_price", { p: sub.price, n: sub.days })),
        sub.active
          ? h("p", { class: "muted small" }, "✓ " + t(soon ? "sub_expiring" : "sub_until", { d: NK.fmtDate(sub.paid_until) }))
          : h("p", { class: "err-text" }, t("sub_hidden")),
        (!sub.active || soon) ? payBlock : null));
    }
    draw();
    return box;
  };

  // ------------------------------------------------------------------ shop setup / settings
  NK.v.setup = async function () {
    let existing = null;
    try { existing = await NK.api("GET", "/my-shop"); }
    catch (e) { if (e.code !== "no_shop") throw e; }
    const u = NK.state.user;
    const f = existing ? Object.assign({}, existing) : {
      name: "", owner_name: u.name, phone: u.phone, address: "", lat: null, lng: null,
      open_time: "06:00", close_time: "20:00", cutoff_time: "21:00", is_open: true,
      offers_pickup: true, offers_delivery: true, base_fee: 20, base_km: 2, per_km_fee: 6,
      max_radius_km: 5, free_above: 0, min_order: 100, upi_id: "",
      max_orders: 0, pickup_slots: "", slot_cap: 0, buffer_pct: 25, answer_hours: 0
    };
    const slotSet = new Set(String(f.pickup_slots || "").split(",").filter(Boolean).map((x) => x.padStart(2, "0")));

    const msg = h("p", { class: "err-text" });
    const example = h("span", {});
    const refreshExample = () => {
      const fee = NK.calcFee({ base_fee: num(f.base_fee), base_km: num(f.base_km), per_km_fee: num(f.per_km_fee), free_above: 0 }, 3.4, 0);
      example.textContent = t("fee_example", { f: NK.money(fee) });
    };

    const text = (key, label, opts) => NK.field(label, h("input", Object.assign({
      type: "text", value: f[key] == null ? "" : f[key], maxlength: "200",
      oninput: (e) => { f[key] = e.target.value; }
    }, opts || {})));
    const time = (key, label) => NK.field(label, h("input", { type: "time", value: f[key], onchange: (e) => { f[key] = e.target.value; } }));
    const number = (key, label) => NK.field(label, h("input", {
      type: "number", inputmode: "decimal", step: "any", min: "0", value: f[key],
      oninput: (e) => { f[key] = e.target.value; refreshExample(); }
    }));
    const check = (key, label) => h("label", { class: "check" },
      h("input", { type: "checkbox", checked: f[key], onchange: (e) => { f[key] = e.target.checked; } }), h("span", {}, label));

    const locBtn = h("button", { class: "btn ghost block", type: "button" });
    const paintLoc = () => { locBtn.textContent = f.lat != null ? "✓ " + t("location_saved") + " (" + f.lat.toFixed(4) + ", " + f.lng.toFixed(4) + ")" : "📍 " + t("pin_location"); };
    locBtn.onclick = async () => {
      locBtn.disabled = true; locBtn.textContent = t("locating");
      try { const p = await NK.getPosition(); f.lat = p.lat; f.lng = p.lng; }
      catch (e) { msg.textContent = t("location_failed"); }
      locBtn.disabled = false; paintLoc();
    };
    paintLoc();

    const form = h("form", { novalidate: "novalidate" },
      text("name", t("shop_name")),
      text("owner_name", t("owner_name")),
      NK.field(t("shop_phone"), h("input", { type: "tel", inputmode: "numeric", maxlength: "10", value: f.phone, oninput: (e) => { f.phone = e.target.value; } })),
      text("address", t("shop_address"), { autocomplete: "street-address" }),
      h("div", { class: "mb" }, locBtn,
        NK.isLocalhost() ? h("button", { class: "link-btn", type: "button", onclick: () => { f.lat = NK.DEMO_LOC.lat; f.lng = NK.DEMO_LOC.lng; paintLoc(); } }, t("demo_location")) : null),
      h("div", { class: "row gap" }, h("div", { class: "grow" }, time("open_time", t("opening"))), h("div", { class: "grow" }, time("close_time", t("closing")))),
      time("cutoff_time", t("cutoff")),
      check("is_open", t("shop_is_open")),
      h("div", { class: "divider" }),
      check("offers_pickup", t("offers_pickup")),
      check("offers_delivery", t("offers_delivery")),
      h("h3", { class: "mt" }, t("delivery_settings")),
      h("div", { class: "row gap" }, h("div", { class: "grow" }, number("base_fee", t("base_fee"))), h("div", { class: "grow" }, number("base_km", t("base_km")))),
      h("div", { class: "row gap" }, h("div", { class: "grow" }, number("per_km_fee", t("per_km_fee"))), h("div", { class: "grow" }, number("max_radius_km", t("max_radius")))),
      number("free_above", t("free_above")),
      h("p", { class: "muted small" }, example),
      number("min_order", t("min_order_setting")),
      h("h3", { class: "mt" }, t("limits_title")),
      number("max_orders", t("max_orders_label")),
      h("div", { class: "field" },
        h("span", { class: "lbl" }, t("pickup_slots_label")),
        h("div", { class: "row wrap gap" }, [5, 6, 7, 8, 9, 10, 11, 12, 16, 17, 18, 19, 20].map((hr) => {
          const key = String(hr).padStart(2, "0");
          const chip = h("button", {
            type: "button", class: "chip" + (slotSet.has(key) ? " on" : ""),
            "aria-pressed": slotSet.has(key) ? "true" : "false",
            onclick: () => { if (slotSet.has(key)) slotSet.delete(key); else slotSet.add(key); chip.classList.toggle("on", slotSet.has(key)); chip.setAttribute("aria-pressed", slotSet.has(key)); }
          }, NK.slotLabel(key));
          return chip;
        })),
        h("p", { class: "muted small" }, t("slots_help"))),
      number("slot_cap", t("slot_cap_label")),
      number("buffer_pct", t("buffer_label")),
      number("answer_hours", t("answer_hours_label")),
      text("upi_id", t("upi_id"), { autocapitalize: "none", autocomplete: "off" }),
      msg,
      h("button", { class: "btn block", type: "submit" }, t("save_shop")));
    refreshExample();

    form.addEventListener("submit", async (ev) => {
      ev.preventDefault(); msg.textContent = "";
      if (f.lat == null || f.lng == null) { msg.textContent = t("err_no_location"); return; }
      const body = {
        name: String(f.name).trim(), owner_name: String(f.owner_name).trim(), phone: String(f.phone).trim(),
        address: String(f.address).trim(), lat: f.lat, lng: f.lng,
        open_time: f.open_time, close_time: f.close_time, cutoff_time: f.cutoff_time,
        is_open: !!f.is_open, offers_pickup: !!f.offers_pickup, offers_delivery: !!f.offers_delivery,
        base_fee: num(f.base_fee), base_km: Math.round(num(f.base_km)), per_km_fee: num(f.per_km_fee),
        max_radius_km: num(f.max_radius_km), free_above: num(f.free_above), min_order: num(f.min_order),
        upi_id: String(f.upi_id || "").trim(),
        max_orders: Math.round(num(f.max_orders)), slot_cap: Math.round(num(f.slot_cap)),
        buffer_pct: Math.min(100, Math.round(num(f.buffer_pct))),
        answer_hours: Math.min(24, Math.round(num(f.answer_hours))),
        pickup_slots: [...slotSet].sort().join(",")
      };
      try {
        await NK.api(existing ? "PUT" : "POST", "/my-shop", body);
        NK.state.shopReady = true;
        NK.toast(t("saved"), "ok");
        location.hash = existing ? "#/myshop" : "#/buy";
      } catch (e) { msg.textContent = NK.errMsg(e); }
    });

    return h("div", {},
      existing ? h("a", { class: "link-btn", href: "#/myshop" }, "← " + t("back")) : null,
      h("h2", {}, existing ? t("edit_shop") : t("setup_title")), form);
  };

  // ------------------------------------------------------------------ buying list + billing
  function countsRow(c) {
    return h("div", { class: "row wrap gap mb" },
      h("span", { class: "tag st-placed" }, c.placed + " " + t("cnt_placed")),
      h("span", { class: "tag st-billed" }, c.billed + " " + t("cnt_billed")),
      h("span", { class: "tag st-completed" }, c.completed + " " + t("cnt_completed")),
      c.cancelled ? h("span", { class: "tag st-cancelled" }, c.cancelled + " " + t("cnt_cancelled")) : null);
  }

  function dayTabs(current, onPick) {
    return h("div", { class: "sub-tabs" },
      ["today", "tomorrow"].map((d) => h("button", {
        class: "chip" + (current === d ? " on" : ""), type: "button", onclick: () => onPick(d)
      }, t("tab_" + d))));
  }

  NK.v.buy = async function () {
    const meta = await NK.getMeta();
    const days = { today: meta.today, tomorrow: meta.tomorrow };
    if (!buyDay) {
      const s = await NK.api("GET", "/my-shop/summary?date=" + days.today);
      buyDay = s.counts.placed + s.counts.billed > 0 ? "today" : "tomorrow";
    }
    const root = h("div");
    const shop = await NK.api("GET", "/my-shop");

    async function load() {
      const s = await NK.api("GET", "/my-shop/summary?date=" + days[buyDay]);
      const priceState = {}; // item_id -> { price, na }
      s.items.forEach((i) => { priceState[i.item_id] = { price: i.price, na: i.unavailable }; });
      const entering = (buyDay === "today" || s.can_bill) && s.counts.placed > 0;

      const list = h("div", { class: "card" });
      if (!s.items.length) list.append(h("div", { class: "empty" }, t("no_orders_day")));
      s.items.forEach((i) => {
        const st = priceState[i.item_id];
        const row = h("div", { class: "buy-row" },
          h("div", { class: "buy-top" },
            h("div", { class: "grow" },
              h("div", { class: "strong" }, NK.itemName(i)),
              h("div", { class: "muted small" }, i.orders === 1 ? t("order_count_1") : t("orders_count", { n: i.orders }))),
            h("div", { class: "buy-qty" }, t("total_buy") + " " + NK.qty(i.qty, i.unit))));
        if (i.suggest_pct > 0 && s.ordering_closed) {  // totals are final only after the cut-off
          const sq = NK.suggestQty(i.qty, i.unit, i.suggest_pct);
          if (sq > i.qty) row.append(h("div", { class: "small suggest" }, "💡 " + (i.learned_days
            ? t("suggest_buy_learned", { q: NK.qty(sq, i.unit), p: i.suggest_pct, n: i.learned_days })
            : t("suggest_buy", { q: NK.qty(sq, i.unit), p: i.suggest_pct }))));
        }
        if (entering) {
          const priceIn = h("input", {
            class: "price-in", type: "number", inputmode: "decimal", step: "any", min: "0", value: st.price || "",
            "aria-label": t("price_per", { u: NK.unitLabel(i.unit) }),
            oninput: (e) => { st.price = num(e.target.value); }
          });
          const naBtn = h("button", {
            class: "chip", type: "button", "aria-label": t("not_available"),
            onclick: () => { st.na = !st.na; naBtn.classList.toggle("on", st.na); priceIn.disabled = st.na; }
          }, "✕ " + t("not_available"));
          priceIn.disabled = st.na; naBtn.classList.toggle("on", st.na);
          row.append(h("div", { class: "price-line" },
            h("span", { class: "grow muted small" }, t("price_per", { u: NK.unitLabel(i.unit) })), priceIn, naBtn));
        }
        list.append(row);
      });

      let action = null;
      if (entering) {
        const msg = h("p", { class: "err-text" });
        const sendBtn = h("button", {
          class: "btn block", type: "button", disabled: !s.can_bill,
          onclick: async () => {
            msg.textContent = "";
            const prices = s.items.map((i) => ({ item_id: i.item_id, price: priceState[i.item_id].na ? 0 : num(priceState[i.item_id].price), unavailable: !!priceState[i.item_id].na }));
            if (prices.some((p) => !p.unavailable && p.price <= 0)) { msg.textContent = t("err_price_missing"); return; }
            if (!(await NK.confirm(t("confirm_bills")))) return;
            sendBtn.disabled = true;
            try {
              const r = await NK.api("POST", "/my-shop/bill", { date: days[buyDay], prices });
              NK.toast(t("bills_sent", { n: r.billed }), "ok");
              await load();
            } catch (e) { msg.textContent = NK.errMsg(e); sendBtn.disabled = false; }
          }
        }, t("send_bills"));
        action = h("div", {},
          h("h3", {}, t("enter_prices")),
          !s.can_bill ? h("div", { class: "note warn" }, t("bills_after", { time: NK.fmtTime(s.cutoff_time) })) : null,
          msg, sendBtn);
      }

      const reqs = await NK.api("GET", "/my-shop/requests");
      const reqCard = !reqs.length ? null : h("div", { class: "card" },
        h("h3", {}, "🙋 " + t("req_inbox") + " (" + reqs.length + ")"),
        h("p", { class: "muted small" }, t("req_inbox_help")),
        reqs.map((r) => {
          const price = h("input", { class: "price-in", type: "number", inputmode: "decimal", step: "any", min: "0", placeholder: "₹", "aria-label": t("price_per", { u: NK.unitLabel(r.unit) }) });
          const doit = async (fn) => { try { await fn(); await load(); } catch (e) { NK.toast(NK.errMsg(e), "err"); } };
          return h("div", { class: "buy-row" },
            h("div", { class: "strong" }, r.name + " · " + NK.qty(r.qty, r.unit)),
            h("div", { class: "muted small" }, t("req_from", { n: r.customer_name })),
            h("div", { class: "price-line" },
              h("span", { class: "grow muted small" }, t("price_per", { u: NK.unitLabel(r.unit) })), price),
            h("div", { class: "row gap mt" },
              h("button", { class: "btn sm", type: "button", onclick: () => {
                const p = num(price.value);
                if (p <= 0) { NK.toast(t("err_price_missing"), "err"); return; }
                const m = NK.lookupVeg(r.name);
                doit(() => NK.api("POST", "/my-shop/requests/" + r.id + "/accept", Object.assign({ price: p }, m ? { name_en: m.en, name_ta: m.ta, name_hi: m.hi } : {})));
              } }, t("req_yes")),
              h("button", { class: "btn ghost sm", type: "button", onclick: () => doit(() => NK.api("POST", "/my-shop/requests/" + r.id + "/decline")) }, t("req_no"))));
        }));

      // ---- optional end-of-day notes: what was bought, what is left (the app learns the extra from these)
      let stockCard = null;
      if (buyDay === "today" && s.items.length) {
        const saved = {};
        (await NK.api("GET", "/my-shop/stock?date=" + days.today)).forEach((r) => { saved[r.item_id] = r; });
        const ins = {};
        const numIn = (v, label) => h("input", { class: "price-in", type: "number", inputmode: "decimal", step: "any", min: "0", value: v == null ? "" : v, "aria-label": label });
        const stockMsg = h("p", { class: "muted small" });
        stockCard = h("div", { class: "card" },
          h("h3", {}, "📝 " + t("stock_title")),
          h("p", { class: "muted small" }, t("stock_help")),
          s.items.filter((i) => !i.unavailable).map((i) => {
            const sv = saved[i.item_id] || {};
            ins[i.item_id] = { bought: numIn(sv.bought, t("stock_bought")), left: numIn(sv.leftover, t("stock_left")) };
            return h("div", { class: "buy-row" },
              h("div", { class: "strong" }, NK.itemName(i) + " (" + NK.unitLabel(i.unit) + ")"),
              h("div", { class: "price-line" }, h("span", { class: "grow muted small" }, t("stock_bought")), ins[i.item_id].bought),
              h("div", { class: "price-line" }, h("span", { class: "grow muted small" }, t("stock_left")), ins[i.item_id].left));
          }),
          stockMsg,
          h("button", { class: "btn block", type: "button", onclick: async () => {
            const val = (el) => (el.value.trim() === "" ? null : num(el.value));
            const rows = Object.keys(ins).map((id) => ({ item_id: Number(id), bought: val(ins[id].bought), leftover: val(ins[id].left) }));
            try { await NK.api("POST", "/my-shop/stock", { date: days.today, rows }); NK.toast(t("stock_saved"), "ok"); }
            catch (e) { stockMsg.textContent = NK.errMsg(e); }
          } }, t("stock_save")));
      }

      NK.fill(root, 
        !shop.approved ? h("div", { class: "note warn" }, t("shop_pending_msg")) : null,
        reqCard,
        h("h2", {}, t("buying_list")),
        dayTabs(buyDay, (d) => { buyDay = d; load().catch((e) => NK.toast(NK.errMsg(e), "err")); }),
        h("p", { class: "muted small" }, buyDay === "today" ? t("buying_help_today") : t("buying_help_tomorrow")),
        h("div", { class: "strong mb" }, NK.fmtDate(days[buyDay])),
        countsRow(s.counts), list, action, stockCard);
    }
    await load();
    return root;
  };

  // ------------------------------------------------------------------ orders list (delivery first)
  NK.v.sorders = async function () {
    const meta = await NK.getMeta();
    const days = { today: meta.today, tomorrow: meta.tomorrow };
    const root = h("div");

    async function load() {
      const orders = (await NK.api("GET", "/my-shop/orders?date=" + days[orderDay])).filter((o) => o.status !== "cancelled");
      const deliveries = orders.filter((o) => o.fulfillment === "delivery");
      const pickups = orders.filter((o) => o.fulfillment === "pickup");
      const act = async (fn) => { try { await fn(); await load(); } catch (e) { NK.toast(NK.errMsg(e), "err"); } };

      function orderCard(o) {
        const qtyInputs = {};
        const adjust = o.status === "billed" && !o.paid;
        const body = [
          h("div", { class: "row between" },
            h("div", {}, h("div", { class: "strong" }, o.customer_name), h("a", { class: "small", href: "tel:" + o.customer_phone }, "📞 " + o.customer_phone)),
            h("div", { class: "right" }, NK.statusChip(o.status), h("div", { class: "strong mt" }, (o.billed ? "" : "≈ ") + NK.money(o.total)))),
          o.fulfillment === "delivery"
            ? h("div", { class: "small muted mt" }, "📍 " + o.address + " · " + t("km_away", { d: o.distance_km }) + " ",
                o.lat != null ? h("a", { href: "https://www.google.com/maps?q=" + o.lat + "," + o.lng, target: "_blank", rel: "noopener noreferrer" }, t("open_map")) : null)
            : null,
          o.pickup_slot ? h("div", { class: "small strong mt" }, "🕐 " + t("pickup_time") + ": " + NK.slotLabel(o.pickup_slot)) : null,
          o.note ? h("div", { class: "note mt" }, "“" + o.note + "”") : null
        ];
        o.items.forEach((i) => {
          const gone = i.unavailable || i.rejected;
          const label = NK.itemName(i) + " × " + NK.qty(o.billed ? i.qty_final : i.qty_ordered, i.unit);
          if (adjust && !gone) {
            qtyInputs[i.id] = h("input", { class: "price-in", type: "number", inputmode: "decimal", step: "any", min: "0", value: i.qty_final, "aria-label": t("actual_qty") });
            body.push(h("div", { class: "bill-line" }, h("span", {}, NK.itemName(i) + " (" + NK.unitLabel(i.unit) + ")"), qtyInputs[i.id]));
          } else {
            body.push(h("div", { class: "bill-line" + (gone ? " gone" : "") },
              h("span", {}, label),
              h("span", {}, gone ? (i.unavailable ? t("unavailable") : t("removed")) : (o.billed ? NK.money(i.line_total) : ""))));
          }
        });
        if (o.billed) {
          if (o.fulfillment === "delivery") body.push(h("div", { class: "bill-line" }, h("span", {}, t("delivery_fee")), h("span", {}, o.delivery_fee ? NK.money(o.delivery_fee) : t("fee_free"))));
          body.push(h("div", { class: "small muted" },
            o.payment_mode ? t("chosen") + ": " + (o.payment_mode === "upi" ? t("upi") : t("cod")) : t("waiting_payment")));
          if (o.pay_ref && !o.paid) body.push(h("div", { class: "note small" }, "📱 " + t("shop_ref", { r: o.pay_ref })));
        }
        const actions = [];
        if (adjust) {
          actions.push(h("button", {
            class: "btn sm ghost", type: "button",
            onclick: () => act(() => NK.api("POST", "/my-shop/orders/" + o.id + "/adjust", {
              items: Object.entries(qtyInputs).map(([id, el]) => ({ order_item_id: Number(id), qty_final: num(el.value) }))
            }))
          }, t("update_bill")));
        }
        if (o.status === "billed" || o.status === "completed") {
          actions.push(h("button", {
            class: "btn sm ghost", type: "button",
            onclick: () => act(() => NK.api("POST", "/my-shop/orders/" + o.id + "/mark", { paid: !o.paid }))
          }, o.paid ? "✓ " + t("mark_unpaid") : t("mark_paid")));
        }
        if (o.status === "billed") {
          actions.push(h("button", {
            class: "btn sm" + (o.ready ? " ghost" : ""), type: "button",
            onclick: () => act(() => NK.api("POST", "/my-shop/orders/" + o.id + "/ready", { ready: !o.ready }))
          }, o.ready ? "↩ " + t("unmark_ready") : "📦 " + t("mark_ready")));
          actions.push(h("button", {
            class: "btn sm", type: "button",
            onclick: () => act(() => NK.api("POST", "/my-shop/orders/" + o.id + "/mark", { completed: true }))
          }, o.fulfillment === "delivery" ? t("mark_done_delivery") : t("mark_done_pickup")));
        }
        if (actions.length) body.push(h("div", { class: "actions mt" }, actions));
        return h("div", { class: "card" }, body);
      }

      NK.fill(root, 
        h("h2", {}, t("nav_sorders")),
        dayTabs(orderDay, (d) => { orderDay = d; load().catch((e) => NK.toast(NK.errMsg(e), "err")); }),
        h("div", { class: "strong mb" }, NK.fmtDate(days[orderDay])),
        !orders.length ? h("div", { class: "empty" }, t("no_orders_day")) : null,
        deliveries.length ? h("h3", {}, "🛵 " + t("deliver_list")) : null,
        deliveries.map(orderCard),
        pickups.length ? h("h3", { class: "mt" }, "🏪 " + t("pickup_list")) : null,
        pickups.map(orderCard));
    }
    await load();
    NK.every(30000, load);
    return root;
  };


  // Name editor: shopkeeper types the name ONCE in any language; the other two are filled in automatically.
  function nameEditor(init) {
    const vals = { en: init.name_en || "", ta: init.name_ta || "", hi: init.name_hi || "" };
    const scriptOf = (x) => (/[஀-௿]/.test(x) ? "ta" : /[ऀ-ॿ]/.test(x) ? "hi" : "en");
    const hint = h("p", { class: "muted small" });
    const inputs = {};
    ["en", "ta", "hi"].forEach((k) => {
      inputs[k] = h("input", { type: "text", maxlength: "60", value: vals[k], oninput: (e) => { vals[k] = e.target.value; } });
    });
    function fillFrom(text) {
      text = text.trim();
      hint.textContent = "";
      if (!text) return;
      const m = NK.lookupVeg(text);
      if (m) {
        ["en", "ta", "hi"].forEach((k) => { vals[k] = m[k]; inputs[k].value = m[k]; });
        hint.textContent = t("autofill_done");
      } else {
        const k = scriptOf(text);
        vals[k] = text; inputs[k].value = text;
        hint.textContent = t("autofill_none");
      }
    }
    const main = h("input", {
      type: "text", maxlength: "60", placeholder: t("name_any_lang"), value: init.name_en || "",
      onchange: (e) => fillFrom(e.target.value),
      onblur: (e) => fillFrom(e.target.value)
    });
    const el = h("div", {},
      NK.field(t("name_any_lang"), main),
      h("div", { class: "card inner" },
        NK.field(t("item_name_en"), inputs.en),
        NK.field(t("item_name_ta"), inputs.ta),
        NK.field(t("item_name_hi"), inputs.hi),
        hint));
    return {
      el, fill: fillFrom, main,
      get() {
        const en = (vals.en || vals.ta || vals.hi || main.value).trim();
        return { name_en: en, name_ta: vals.ta.trim(), name_hi: vals.hi.trim() };
      }
    };
  }

  // ------------------------------------------------------------------ my shop: items
  NK.v.myshop = async function () {
    const shop = await NK.api("GET", "/my-shop");
    let items = await NK.api("GET", "/my-shop/items");
    const root = h("div");
    const fail = (e) => NK.toast(NK.errMsg(e), "err");
    const nf = { unit: "kg", est_price: "" };
    let editing = null; let adder = null;

    function draw() {
      const rows = items.map((it) => {
        const priceIn = h("input", {
          class: "price-in", type: "number", inputmode: "decimal", step: "any", min: "0", value: it.est_price,
          "aria-label": t("price_est"),
          onchange: async (e) => {
            try { Object.assign(it, await NK.api("PATCH", "/my-shop/items/" + it.id, { est_price: num(e.target.value) })); NK.toast(t("saved"), "ok"); }
            catch (err) { fail(err); }
          }
        });
        if (editing === it.id) {
          const ed = nameEditor(it);
          return h("div", { class: "card inner" }, ed.el,
            h("div", { class: "row gap" },
              h("button", { class: "btn sm", type: "button", onclick: async () => {
                try { Object.assign(it, await NK.api("PATCH", "/my-shop/items/" + it.id, ed.get())); editing = null; NK.toast(t("saved"), "ok"); draw(); }
                catch (err) { fail(err); }
              } }, t("save")),
              h("button", { class: "btn ghost sm", type: "button", onclick: () => { editing = null; draw(); } }, t("cancel")),
              h("button", { class: "btn danger sm", type: "button", onclick: async () => {
                if (!(await NK.confirm(t("confirm_remove_item", { n: NK.itemName(it) })))) return;
                try { await NK.api("DELETE", "/my-shop/items/" + it.id); items = items.filter((x) => x.id !== it.id); editing = null; NK.toast(t("saved"), "ok"); draw(); }
                catch (err) { fail(err); }
              } }, "🗑 " + t("remove_veg"))));
        }
        return h("div", { class: "item-row" + (it.in_stock ? "" : " off") },
          h("div", { class: "nm" }, NK.itemName(it), h("small", {}, "₹ / " + NK.unitLabel(it.unit))),
          h("button", { class: "icon-btn", type: "button", title: t("edit_names"), "aria-label": t("edit_names"), onclick: () => { editing = it.id; draw(); } }, "✎"),
          priceIn,
          h("button", {
            class: "chip" + (it.in_stock ? " on" : ""), type: "button",
            "aria-pressed": it.in_stock ? "true" : "false",
            title: it.in_stock ? t("in_stock") : t("out_of_stock"),
            onclick: async () => {
              try { Object.assign(it, await NK.api("PATCH", "/my-shop/items/" + it.id, { in_stock: !it.in_stock })); draw(); }
              catch (err) { fail(err); }
            }
          }, it.in_stock ? "✓" : "✕"));
      });

      const addMsg = h("p", { class: "err-text" });
      adder = nameEditor({});
      const addForm = h("form", { novalidate: "novalidate" },
        h("h3", {}, t("add_item")),
        adder.el,
        h("div", { class: "row gap" },
          h("div", { class: "grow" }, NK.field(t("unit"), h("select", { onchange: (e) => { nf.unit = e.target.value; } },
            ["kg", "bunch", "piece"].map((u) => h("option", { value: u, selected: nf.unit === u }, NK.unitLabel(u)))))),
          h("div", { class: "grow" }, NK.field(t("price_est"), h("input", { type: "number", inputmode: "decimal", step: "any", min: "0", value: nf.est_price, oninput: (e) => { nf.est_price = e.target.value; } })))),
        addMsg,
        h("button", { class: "btn block", type: "submit" }, t("add")));
      addForm.addEventListener("submit", async (ev) => {
        ev.preventDefault(); addMsg.textContent = "";
        const nm = adder.get();
        if (!nm.name_en) { addMsg.textContent = t("err_check_fields"); return; }
        try {
          const it = await NK.api("POST", "/my-shop/items", { ...nm, unit: nf.unit, est_price: num(nf.est_price) });
          items.push(it);
          nf.est_price = "";
          NK.toast(t("saved"), "ok"); draw();
        } catch (e) { addMsg.textContent = NK.errMsg(e); }
      });

      NK.fill(root, 
        !shop.approved ? h("div", { class: "note warn" }, t("shop_pending_msg")) : null,
        h("div", { class: "card" },
          h("div", { class: "row between" }, h("h2", {}, shop.name), h("span", { class: "tag" + (shop.is_open ? "" : " bad") }, shop.is_open ? t("open_now") : t("closed"))),
          h("div", { class: "muted small" }, shop.address),
          h("div", { class: "muted small mt" }, t("order_by", { time: NK.fmtTime(shop.cutoff_time) }) + " · " + t("min_order_note", { m: shop.min_order })),
          h("a", { class: "btn ghost sm mt", href: "#/setup" }, "⚙ " + t("edit_shop"))),
        h("h3", {}, t("my_items")),
        h("div", { class: "card" }, rows),
        h("div", { class: "card" }, addForm));
    }
    draw();
    return root;
  };
})();
