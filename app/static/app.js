"use strict";

// The token lives in sessionStorage (cleared when the tab closes). All rendering uses
// textContent / DOM nodes (no HTML string parsing), so product and order data cannot inject markup.
const TOKEN_KEY = "shop.token";
const state = { token: sessionStorage.getItem(TOKEN_KEY), email: null };

const $ = (id) => document.getElementById(id);
const money = (cents) => (cents / 100).toLocaleString(undefined, { style: "currency", currency: "USD" });

function el(tag, props = {}, ...children) {
  const node = document.createElement(tag);
  for (const [key, value] of Object.entries(props)) {
    if (key === "class") node.className = value;
    else if (key.startsWith("on")) node.addEventListener(key.slice(2), value);
    else node[key] = value;
  }
  for (const child of children) node.append(child instanceof Node ? child : String(child));
  return node;
}

function notify(message, kind = "info") {
  const box = $("notice");
  box.textContent = message;
  box.className = `notice ${kind}`;
  box.hidden = false;
  clearTimeout(notify.timer);
  notify.timer = setTimeout(() => { box.hidden = true; }, 4000);
}

async function api(path, options = {}) {
  const headers = { "Content-Type": "application/json" };
  if (state.token) headers.Authorization = `Bearer ${state.token}`;
  const response = await fetch(`/api${path}`, { ...options, headers });
  if (response.status === 401 && state.token) {
    setToken(null);
    location.hash = "#account";
  }
  if (response.status === 204) return null;
  const body = await response.json().catch(() => null);
  if (!response.ok) {
    const detail = body && body.detail;
    throw new Error(typeof detail === "string" ? detail : `Request failed (${response.status})`);
  }
  return body;
}

function setToken(token) {
  state.token = token;
  if (token) sessionStorage.setItem(TOKEN_KEY, token);
  else sessionStorage.removeItem(TOKEN_KEY);
  refreshSession();
}

async function refreshSession() {
  state.email = null;
  if (state.token) {
    try { state.email = (await api("/auth/me")).email; } catch { /* handled by api() */ }
  }
  $("session-email").textContent = state.email || "";
  $("logout").hidden = !state.email;
  $("login-link").hidden = Boolean(state.email);
  refreshCartCount();
}

async function refreshCartCount() {
  let count = 0;
  if (state.email) {
    try { count = (await api("/cart")).items.reduce((n, i) => n + i.quantity, 0); } catch { count = 0; }
  }
  $("cart-count").textContent = count;
}

function requireLogin() {
  if (state.token) return true;
  notify("Sign in first.", "warn");
  location.hash = "#account";
  return false;
}

async function renderCatalog() {
  const category = $("category-filter").value;
  const products = await api(`/products${category ? `?category=${encodeURIComponent(category)}` : ""}`);
  const grid = $("products");
  grid.replaceChildren();
  for (const p of products) {
    const soldOut = p.stock <= 0;
    grid.append(el("article", { class: "card product" },
      el("span", { class: "tag" }, p.category),
      el("h2", {}, p.name),
      el("p", { class: "muted" }, p.description),
      el("div", { class: "row spread" },
        el("strong", {}, money(p.price_cents)),
        el("span", { class: soldOut ? "stock out" : "stock" }, soldOut ? "Sold out" : `${p.stock} in stock`)),
      el("button", {
        class: "primary", disabled: soldOut, onclick: async () => {
          if (!requireLogin()) return;
          try { await api("/cart", { method: "POST", body: JSON.stringify({ product_id: p.id, quantity: 1 }) }); }
          catch (e) { return notify(e.message, "error"); }
          notify(`Added ${p.name} to your cart.`, "ok");
          refreshCartCount();
        },
      }, "Add to cart")));
  }
  if (!products.length) grid.append(el("p", { class: "muted" }, "No products yet. Run `python -m app.seed`."));
}

async function renderCategories() {
  const select = $("category-filter");
  for (const c of await api("/categories")) select.append(el("option", { value: c }, c));
}

async function renderCart() {
  if (!requireLogin()) return;
  const cart = await api("/cart");
  const body = $("cart-items");
  body.replaceChildren();
  for (const item of cart.items) {
    const qty = el("input", { type: "number", min: 0, max: 100, value: item.quantity, class: "qty" });
    qty.addEventListener("change", async () => {
      try { await api(`/cart/${item.product_id}`, { method: "PUT", body: JSON.stringify({ quantity: Number(qty.value) }) }); }
      catch (e) { notify(e.message, "error"); }
      renderCart();
      refreshCartCount();
    });
    const remove = el("button", { class: "link", onclick: async () => {
      await api(`/cart/${item.product_id}`, { method: "PUT", body: JSON.stringify({ quantity: 0 }) });
      renderCart();
      refreshCartCount();
    } }, "Remove");
    body.append(el("tr", {}, el("td", {}, item.name), el("td", {}, money(item.price_cents)), el("td", {}, qty),
      el("td", { class: "num" }, money(item.line_total_cents)), el("td", {}, remove)));
  }
  $("cart-total").textContent = money(cart.total_cents);
  $("cart-empty").hidden = cart.items.length > 0;
  $("checkout").disabled = cart.items.length === 0;
}

async function renderOrders() {
  if (!requireLogin()) return;
  const list = $("orders-list");
  list.replaceChildren();
  const orders = await api("/orders");
  if (!orders.length) list.append(el("p", { class: "muted" }, "No orders yet."));
  for (const order of orders) {
    const items = el("ul", { class: "items" },
      ...order.items.map((i) => el("li", {}, `${i.quantity} × ${i.name} @ ${money(i.unit_price_cents)}`)));
    const actions = el("div", { class: "row" });
    if (order.status !== "paid") {
      actions.append(el("button", { class: "primary", onclick: async () => {
        try {
          const result = await api(`/orders/${order.id}/pay`, { method: "POST" });
          notify(result.status === "succeeded" ? "Payment succeeded." : `Payment failed: ${result.error}`,
            result.status === "succeeded" ? "ok" : "error");
        } catch (e) { notify(e.message, "error"); }
        renderOrders();
      } }, "Pay now"));
    }
    list.append(el("article", { class: "card order" },
      el("div", { class: "row spread" },
        el("h2", {}, `Order #${order.id}`),
        el("span", { class: `status ${order.status}` }, order.status.replace("_", " "))),
      el("p", { class: "muted" }, new Date(order.created_at).toLocaleString()),
      items,
      el("div", { class: "row spread" }, el("strong", {}, money(order.total_cents)), actions)));
  }
}

const views = { catalog: renderCatalog, cart: renderCart, orders: renderOrders, account: async () => {} };

async function route() {
  const name = (location.hash || "#catalog").slice(1);
  const view = views[name] ? name : "catalog";
  for (const key of Object.keys(views)) $(`view-${key}`).hidden = key !== view;
  try { await views[view](); } catch (e) { notify(e.message, "error"); }
}

document.addEventListener("DOMContentLoaded", async () => {
  $("category-filter").addEventListener("change", renderCatalog);
  $("logout").addEventListener("click", () => { setToken(null); location.hash = "#catalog"; });
  $("checkout").addEventListener("click", async () => {
    try {
      const order = await api("/orders", { method: "POST" });
      notify(`Order #${order.id} placed.`, "ok");
      refreshCartCount();
      location.hash = "#orders";
    } catch (e) { notify(e.message, "error"); }
  });
  $("auth-form").addEventListener("submit", async (event) => {
    event.preventDefault();
    const mode = event.submitter ? event.submitter.dataset.mode : "login";
    const credentials = JSON.stringify({ email: $("email").value, password: $("password").value });
    try {
      if (mode === "register") await api("/auth/register", { method: "POST", body: credentials });
      const { access_token: token } = await api("/auth/login", { method: "POST", body: credentials });
      setToken(token);
      $("password").value = "";
      notify(mode === "register" ? "Account created." : "Signed in.", "ok");
      location.hash = "#catalog";
    } catch (e) { notify(e.message, "error"); }
  });
  window.addEventListener("hashchange", route);
  await Promise.all([refreshSession(), renderCategories().catch(() => {})]);
  route();
});
