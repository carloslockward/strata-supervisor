// What a page says about saving (Settings page, TOML View): a green line under the top bar after a save, wherever the
// page is scrolled to (user, 2027-01-02), and a refused save in red at the same place until the next good one.
import { $, el, banner, patch } from "./dom.js";

const SAVED_MS = 4000;   // how long the green line stays

/** `errorBox` goes into the page where its room should be; the green line puts itself on top of the page's content.
 * Call it after showView(), which empties the page. */
export function saveNotes() {
  const line = el("div", { class: "banner ok hidden", role: "status" });
  const errorBox = el("div", { class: "save-error hidden" });
  $("view").prepend(el("div", { class: "save-line" }, line));
  let timer = null;
  const hide = () => { clearTimeout(timer); line.classList.add("hidden"); };
  function error(text) {
    if (text) hide();
    errorBox.classList.toggle("hidden", !text);
    patch(errorBox, text ? banner("error", text) : null);
  }
  function saved(text) {
    error(null);
    hide();
    line.textContent = text;
    line.classList.remove("hidden");
    timer = setTimeout(hide, SAVED_MS);
  }
  return { errorBox, error, saved };
}
