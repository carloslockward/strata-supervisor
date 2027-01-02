// The Hardware page: the start checks, the system and CPU, the graphics cards, the memory and the chosen disks.
import { state } from "../state.js";
import { api } from "../api.js";
import { el, icon, badge, banner, card, facts, meter, tile, patch } from "../dom.js";
import { diskName, diskSize, loadText, speedPct, speedText } from "../disks.js";
import { GIB, fmtGiB } from "../units.js";
import { foldedIn, setFolded } from "../page-views.js";
import { setCrumb, showView } from "../shell.js";

export function hardwarePage() {
  setCrumb({ text: "Hardware" });
  const box = el("div", { class: "stack" });
  showView(box);
  // System, CPU and card details (GET /api/hardware, host/system_info.py): read once when the page opens; what the
  // container cannot read is "unknown" and changes nothing else on the page
  let hw = null;
  function update() {
    const s = state.status;
    if (!s) return;
    patch(box, checksCard(s), el("div", { class: "grid-two" }, systemCard(s, hw), cpuCard(s, hw)), cardsCard(s, hw, update), memoryCard(s), disksCard(s));
  }
  api("/api/hardware").then((r) => { hw = r; update(); }).catch(() => { hw = {}; update(); });
  update();
  return { update };
}

function checksCard(s) {
  const checks = [
    ...s.checks.errors.map((t) => banner("error", t)),
    ...s.checks.warnings.map((t) => banner("warn", t)),
    ...s.checks.notes.map((t) => banner("note", t)),
  ];
  const checkBadge = s.checks.errors.length ? badge(`${s.checks.errors.length} failed`, "bad")
    : s.checks.warnings.length ? badge("passed with warnings", "warn") : badge("all passed", "ok");
  return card({ title: "Start checks", extra: [checkBadge] },
    checks.length ? el("div", { class: "col-8" }, ...checks) : null,
    facts([
      ["Engine backend", el("span", { class: "mono" }, s.checks.backend || "unknown")],
      ["Ports in the container", el("span", { class: "mono" }, `web UI and API (/v1) ${s.ports.ui} · Strata ${s.ports.api}`)],
      [`Port ${s.ports.api} now`, s.placeholder.held ? "placeholder (no model)" : s.model.active ? "Strata" : "free"],
    ]));
}

const UNKNOWN = el("span", { class: "muted" }, "unknown");
const known = (v, fmt = (x) => x) => (v === null || v === undefined || v === "" ? UNKNOWN.cloneNode(true) : String(fmt(v)));

// The machine as the container sees it (after llama-swap's overview, user 2026-12-15). On Unraid the kernel is the
// host's ("-Unraid"), the OS line is the image's, so both are named.
function systemCard(s, hw) {
  const sys = (hw && hw.system) || {};
  return card({ title: "System" }, hw ? facts([
    ["Host kernel", known(sys.host_kernel)],
    ["Container OS", known(sys.container_os)],
    ["Board", known(sys.board)],
    ["Architecture", known(sys.architecture)],
    ["Environment", known(sys.environment)],
    ["System memory", known(sys.memory_bytes, fmtGiB)],
  ]) : el("div", { class: "muted" }, "Reading…"));
}

// A labelled bar as on the dashboard's Load and Memory lines (user, 2026-12-15): the label, the figure, the bar.
function bar(label, text, pct, key) {
  return el("div", { class: "mem-item" },
    el("div", { class: "mem-h" }, el("span", { class: "mem-label" }, label), el("span", { class: "mono" }, text)),
    meter(pct || 0, key));
}

function cpuCard(s, hw) {
  const c = (hw && hw.cpu) || {};
  const load = s.cpu_load || {};
  // the package temperature (host/cpu.py), right in the head; "unknown" without a coretemp/k10temp driver on the host.
  // No power bar: Docker hides the CPU's energy counters (powercap) in every container.
  const temp = s.cpu_temp_c;
  return card({ title: "CPU", hint: el("span", { class: "mono" + (typeof temp === "number" ? "" : " muted") }, typeof temp === "number" ? `${temp} °C` : "unknown") }, hw ? facts([
    ["Model", known(c.model)],
    ["Vendor", known(c.vendor)],
    ["Sockets", known(c.sockets)],
    ["Physical cores", known(c.cores)],
    ["Logical threads", known(c.threads)],
  ]) : el("div", { class: "muted" }, "Reading…"),
  // the server's CPU load, all cores (host/cpu.py), as on the dashboard
  el("div", { class: "hw-bars" }, bar("Load", typeof load.pct === "number" ? `${Math.round(load.pct)} %` : "…", load.pct, "hw:cpu-load")));
}

// Folded card tiles show only their bars; kept by PCI address (user, 2026-12-15).
const foldedCards = () => foldedIn("hardware");
function toggleCard(key, redraw) {
  const folded = foldedCards();
  if (folded.has(key)) folded.delete(key); else folded.add(key);
  setFolded("hardware", folded);
  redraw();
}

// One tile per card: a click on its title folds it down to its bars (user, 2026-12-15). Unfolded: vendor, architecture,
// memory, driver, power limit, the PCI address; always: the load (as on the dashboard) and the VRAM in use.
function cardsCard(s, hw, redraw) {
  const folded = foldedCards();
  const cards = s.gpus.map((g) => {
    const key = g.pci_bus_id || String(g.index);
    const isFolded = folded.has(key);
    const d = hw && hw.gpu_details ? hw.gpu_details[String(g.index)] : null;
    const vram = g.vram_total_mib
      ? bar("VRAM", `${((g.vram_used_mib || 0) / 1024).toFixed(1)} / ${(g.vram_total_mib / 1024).toFixed(1)} GiB`, (100 * (g.vram_used_mib || 0)) / g.vram_total_mib, `hw:vram:${key}`)
      : bar("VRAM", "unknown", 0);
    const load = typeof g.load_pct === "number" ? bar("Load", `${g.load_pct} %`, g.load_pct, `hw:load:${key}`) : bar("Load", "unknown", 0);
    // power now against the power limit (user, 2026-12-15); the limit also comes with the details
    const limit = typeof g.power_limit_w === "number" ? g.power_limit_w : d && d.power_limit_w;
    const power = typeof g.power_w === "number"
      ? bar("Power", limit ? `${g.power_w} / ${limit} W` : `${g.power_w} W`, limit ? (100 * g.power_w) / limit : 0, `hw:power:${key}`)
      : bar("Power", "unknown", 0);
    return el("div", { class: "tile" + (isFolded ? "" : " open") },
      el("div", { class: "h fold-head", role: "button", tabindex: "0", title: isFolded ? "Show the details" : "Show only the bars",
        onclick: () => toggleCard(key, redraw), onkeydown: (e) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); toggleCard(key, redraw); } } },
        el("span", { class: "caret" }, icon("caret")),
        el("span", { class: "idx" }, String(g.index)), el("span", { class: "gpu-name", title: g.name }, g.name), el("span", { class: "grow" }),
        // the chip's temperature left of the VRAM badge (user, 2026-12-15), "unknown" when the driver does not say
        el("span", { class: "temp mono" + (typeof g.temp_c === "number" ? "" : " muted") }, typeof g.temp_c === "number" ? `${g.temp_c} °C` : "unknown"),
        badge(g.vram_total_mib ? `${(g.vram_total_mib / 1024).toFixed(0)} GiB` : "VRAM unknown", "plain")),
      !isFolded && hw ? el("div", { class: "gpu-facts" },
        d && d.vendor ? el("p", {}, `${d.vendor} · GPU`) : null,
        facts([
          ["Architecture", known(d && d.architecture)],
          ["Memory", known(g.vram_total_mib, (m) => `${(m / 1024).toFixed(1)} GiB`)],
          ["Driver", known(d && d.driver)],
          ["Power limit", known(d && d.power_limit_w, (w) => `${w} W`)],
          ["PCI address", g.pci_bus_id ? el("span", { class: "mono" }, g.pci_bus_id) : known(null)],
        ])) : null,
      el("div", { class: "hw-bars" }, load, vram, power));
  });
  return card({ title: "Graphics cards", extra: [badge(`${s.gpus.length} found`, s.gpus.length ? "acc" : "")] },
    cards.length ? el("div", { class: "tiles gpu-tiles" }, ...cards) : el("div", { class: "muted" }, "No cards found."));
}

function memoryCard(s) {
  const mem = s.memory;
  const lim = s.limits || {};
  const usage = (used, total) => (total ? meter((100 * used) / total) : null);
  const limitText = lim.ram_bytes
    ? `Usable: ${Math.floor(lim.ram_bytes / GIB)} GiB RAM (${lim.ram_from}), ${Math.floor((lim.swap_bytes || 0) / GIB)} GiB swap (${lim.swap_from}).`
    : "unknown";
  return card({ title: "Memory" }, el("div", { class: "tiles" },
    tile("RAM", [badge(mem.total ? fmtGiB(mem.total) : "unknown", "plain")],
      mem.total ? `${fmtGiB(mem.total - mem.available)} used` : "unknown", usage(mem.total - mem.available, mem.total)),
    tile("Swap", [badge(mem.swap_total ? fmtGiB(mem.swap_total) : "none", "plain")],
      mem.swap_total ? `${fmtGiB(mem.swap_total - mem.swap_free)} used` : "No swap on the host.", usage(mem.swap_total - mem.swap_free, mem.swap_total)),
    tile("Container limit", [s.checks.memory_limit_bytes ? badge(fmtGiB(s.checks.memory_limit_bytes), "plain") : badge("none")], limitText, null)));
}

// The disks chosen on the Settings page (user, 2027-01-02); no card while none is chosen.
function disksCard(s) {
  const list = s.disks;
  if (!list.length) return null;
  const speed = (d, label, bps) => bar(label, speedText(bps), speedPct(bps, d), `hw:disk-${label}:${d.id}`);
  return card({ title: "Disks" }, el("div", { class: "tiles gpu-tiles" }, ...list.map((d) => el("div", { class: "tile", "data-key": d.id },
    el("div", { class: "h" }, el("span", {}, diskName(d)), el("span", { class: "grow" }), d.found ? badge(diskSize(d.size_bytes), "plain") : badge("not found", "warn")),
    d.found ? el("div", { class: "gpu-facts" }, facts([["Type", d.kind], ["Device", el("span", { class: "mono" }, `/dev/${d.device}`)]]))
      : el("p", {}, "This disk is not in the server any more. ", el("a", { href: "#/settings/disks" }, "Choose another one")),
    d.found ? el("div", { class: "hw-bars", title: `Full bar for Read and Write: ${speedText(d.peak_bps)}, the highest speed seen since the container started (at least 100 MB/s)` },
      bar("Load", loadText(d), d.busy_pct, `hw:disk:${d.id}`), speed(d, "Read", d.read_bps), speed(d, "Write", d.write_bps)) : null))));
}
