// The disks chosen on the Settings page, as the dashboard and the Hardware page show them (/api/status, `disks`;
// host/disks.py). No DOM here, so the tests run it in Node.

/** A size as disks are sold (decimal): "1 TB", "2 TB", "500 GB". */
export function diskSize(bytes) {
  const tb = bytes / 1e12;
  return tb >= 0.995 ? `${Number(tb.toFixed(1))} TB` : `${Math.round(bytes / 1e9)} GB`;
}

/** Bytes per second in MB/s; one decimal below 10, "…" before the second reading. */
export function speedText(bps) {
  if (typeof bps !== "number") return "…";
  const mb = bps / 1e6;
  return `${mb > 0 && mb < 10 ? mb.toFixed(1) : Math.round(mb)} MB/s`;
}

export const diskName = (d) => (d.found === false ? d.id : d.model || d.device);

/** A disk in the list to choose from: "SanDisk SSD PLUS 1000GB · 1 TB · SSD (USB) · sda". */
export const diskLabel = (d) => [d.model, diskSize(d.size_bytes), d.kind, d.device].filter(Boolean).join(" · ");

/** A speed as a share of the bar's full length, the highest speed seen so far (host/disks.py, peak_bps). */
export const speedPct = (bps, d) => (typeof bps === "number" && d.peak_bps ? (100 * bps) / d.peak_bps : 0);

export const loadText = (d) => (typeof d.busy_pct === "number" ? `${Math.round(d.busy_pct)} %` : "…");
