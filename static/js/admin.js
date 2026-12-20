/* Owner-only page: approve or reject shopkeepers' subscription payments.
   Check the UPI reference in your own bank/UPI app BEFORE approving. */
(function () {
  const $ = (id) => document.getElementById(id);
  const call = async (method, path) => {
    const r = await fetch("/api/admin" + path, { method, headers: { "X-Admin-Key": $("key").value } });
    if (!r.ok) throw new Error(r.status === 403 ? "Wrong admin key." : "Could not load (" + r.status + ").");
    return r.json();
  };
  function el(tag, attrs, ...kids) {
    const e = document.createElement(tag);
    Object.entries(attrs || {}).forEach(([k, v]) => { if (k === "onclick") e.onclick = v; else e.setAttribute(k, v); });
    kids.forEach((k) => e.append(k));
    return e;
  }
  async function load() {
    $("msg").textContent = "";
    try {
      const rows = await call("GET", "/subscriptions");
      const box = $("list");
      box.replaceChildren();
      if (!rows.length) box.append(el("p", { class: "muted" }, "Nothing waiting."));
      rows.forEach((r) => {
        const act = (verb) => async () => {
          try { await call("POST", "/subscriptions/" + r.id + "/" + verb); load(); }
          catch (e) { $("msg").textContent = e.message; }
        };
        box.append(el("div", { class: "card" },
          el("h3", {}, r.shop_name + " (" + r.phone + ")"),
          el("p", {}, "Amount: ₹" + r.amount + "  ·  UPI reference: " + r.ref),
          el("p", { class: "muted small" }, "Sent: " + r.created_at.slice(0, 16).replace("T", " ") + " UTC" + (r.paid_until ? "  ·  paid until " + r.paid_until : "")),
          el("div", { class: "actions" },
            el("button", { class: "btn sm", type: "button", onclick: act("approve") }, "Approve (money received)"),
            el("button", { class: "btn danger sm", type: "button", onclick: act("reject") }, "Reject"))));
      });
    } catch (e) { $("msg").textContent = e.message; }
  }
  $("load").onclick = load;
})();
