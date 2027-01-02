// The theme: System (follows the device, also while the page is open), Light or Dark (user, 2027-01-02). Chosen in a small
// menu over the sidebar's "Theme" entry; kept in this browser, because "System" belongs to the device.
import { $, el } from "./dom.js";

const CHOICES = [["system", "System"], ["light", "Light"], ["dark", "Dark"]];
const device = matchMedia("(prefers-color-scheme: dark)");

function saved() {
  let v = null;
  try { v = localStorage.getItem("theme"); } catch (e) { /* private mode */ }
  return v === "light" || v === "dark" ? v : "system";
}

export function setupTheme() {
  let choice = saved();
  const entry = $("theme"), now = $("theme-now");
  const menu = el("div", { class: "menu hidden", role: "menu", "aria-label": "Theme" }, ...CHOICES.map(([id, label]) =>
    el("button", { type: "button", role: "menuitemradio", "data-theme-choice": id, onclick: () => { choose(id); close(true); } }, label)));
  document.body.append(menu);

  function apply() {
    document.documentElement.dataset.theme = choice === "system" ? (device.matches ? "dark" : "light") : choice;
    now.textContent = CHOICES.find(([id]) => id === choice)[1];
    for (const b of menu.children) b.setAttribute("aria-checked", String(b.dataset.themeChoice === choice));
  }
  function choose(id) {
    choice = id;
    try { localStorage.setItem("theme", id); } catch (e) { /* private mode */ }
    apply();
  }

  const isOpen = () => !menu.classList.contains("hidden");
  function open() {
    menu.classList.remove("hidden");
    const r = entry.getBoundingClientRect();
    menu.style.left = `${Math.round(r.left)}px`;
    menu.style.bottom = `${Math.round(window.innerHeight - r.top + 4)}px`;
    entry.setAttribute("aria-expanded", "true");
    menu.querySelector('[aria-checked="true"]').focus();
  }
  function close(back) {
    if (!isOpen()) return;
    menu.classList.add("hidden");
    entry.setAttribute("aria-expanded", "false");
    if (back) entry.focus();
  }

  entry.addEventListener("click", (e) => { e.preventDefault(); if (isOpen()) close(); else open(); });
  menu.addEventListener("keydown", (e) => {
    const step = { ArrowDown: 1, ArrowUp: -1 }[e.key];
    if (!step) return;
    e.preventDefault();
    const list = [...menu.children];
    list[(list.indexOf(document.activeElement) + step + list.length) % list.length].focus();
  });
  document.addEventListener("click", (e) => { if (!menu.contains(e.target) && !entry.contains(e.target)) close(); });
  document.addEventListener("keydown", (e) => { if (e.key === "Escape") close(true); });
  window.addEventListener("resize", () => close());
  device.addEventListener("change", apply);
  apply();
}
