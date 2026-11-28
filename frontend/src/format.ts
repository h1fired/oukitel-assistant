export const fmtW = (w: number) => `${Math.round(w)} W`;

/** "2h 05m", "45m"; "–" when unknown. */
export function fmtDuration(min: number | null): string {
  if (min == null || !Number.isFinite(min)) return "–";
  if (min > 99 * 60) return "99h+";
  const total = Math.round(min);
  const h = Math.floor(total / 60);
  const m = total % 60;
  return h > 0 ? `${h}h ${String(m).padStart(2, "0")}m` : `${m}m`;
}

export function fmtAgo(ms: number, now = Date.now()): string {
  const s = Math.max(0, Math.round((now - ms) / 1000));
  if (s < 60) return `${s}s ago`;
  const m = Math.round(s / 60);
  if (m < 60) return `${m} min ago`;
  return `${Math.round(m / 60)}h ago`;
}

/** "1.24 kWh"; "–" when unknown. */
export const fmtKWh = (kwh: number | null | undefined) => (kwh == null ? "–" : `${kwh.toFixed(2)} kWh`);
