// PROTOTYPE — throwaway shared bits for the main-screen variants.
import { useEffect, useRef, useState, type ReactNode } from "react";
import uPlot from "uplot";
import "uplot/dist/uPlot.min.css";
import type { History, StationState, Port, Settings, StationActions } from "./fakeStation";

export type Theme = "dark" | "light";

export interface VariantProps {
  st: StationState;
  act: StationActions;
  theme: Theme;
}

// ---------- formatting ----------
export const fmtW = (w: number) => `${Math.round(w)} W`;
export const fmtKWh = (k: number) => `${k.toFixed(2)} kWh`;
export function fmtDuration(min: number | null): string {
  if (min == null || !Number.isFinite(min)) return "–";
  if (min > 99 * 60) return "99h+";
  const h = Math.floor(min / 60);
  const m = Math.round(min % 60);
  return h > 0 ? `${h}h ${String(m).padStart(2, "0")}m` : `${m}m`;
}
export function fmtAgo(ms: number, now = Date.now()): string {
  const s = Math.max(0, Math.round((now - ms) / 1000));
  if (s < 60) return `${s}s ago`;
  const m = Math.round(s / 60);
  if (m < 60) return `${m} min ago`;
  const h = Math.round(m / 60);
  return `${h}h ago`;
}
export const fmtTime = (ms: number) => new Date(ms).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });

// ---------- derived status ----------
export type Tone = "charging" | "full" | "battery" | "low" | "stale" | "idle";
export interface Status {
  tone: Tone;
  label: string; // short pill text
  sentence: string; // human headline
  timeLabel: string; // "≈ 3h 12m left" / "Full in ≈ 1h 05m"
}
export function statusOf(st: StationState): Status {
  const est = st.runtimeIsEstimate ? "≈ " : "";
  if (st.connection === "stale")
    return { tone: "stale", label: "No data", sentence: "Station not reporting", timeLabel: `Last update ${fmtAgo(st.lastUpdate)}` };
  if (st.onBattery && st.battery < 20)
    return { tone: "low", label: "Low battery", sentence: "Running on battery", timeLabel: `${est}${fmtDuration(st.runtimeMin)} left` };
  if (st.onBattery)
    return { tone: "battery", label: "On battery", sentence: "Running on battery", timeLabel: `${est}${fmtDuration(st.runtimeMin)} left` };
  if (st.battery >= 100)
    return { tone: "full", label: "Full", sentence: st.dcInputW > 0 ? "Full, powered by solar" : "Full, powered by the grid", timeLabel: "Passing power through" };
  if (st.chargeW > 0)
    return {
      tone: "charging",
      label: "Charging",
      sentence: st.dcInputW > 0 && st.acInputW === 0 ? "Charging from solar" : "Charging from the grid",
      timeLabel: `Full in ${est}${fmtDuration(st.fullInMin)}`,
    };
  return { tone: "idle", label: "Idle", sentence: "Idle", timeLabel: "" };
}

// ---------- controls ----------
export function Toggle({ checked, onChange, label, disabled }: { checked: boolean; onChange: (v: boolean) => void; label: string; disabled?: boolean }) {
  return (
    <button
      type="button"
      role="switch"
      aria-checked={checked}
      aria-label={label}
      disabled={disabled}
      className={`toggle ${checked ? "on" : ""}`}
      onClick={() => onChange(!checked)}
    >
      <span className="toggle-knob" />
    </button>
  );
}

export function Segmented<T extends string | number>({ value, options, onChange, label }: { value: T; options: { value: T; label: string }[]; onChange: (v: T) => void; label: string }) {
  return (
    <div className="segmented" role="radiogroup" aria-label={label}>
      {options.map((o) => (
        <button key={String(o.value)} type="button" role="radio" aria-checked={o.value === value} className={o.value === value ? "active" : ""} onClick={() => onChange(o.value)}>
          {o.label}
        </button>
      ))}
    </div>
  );
}

// ---------- guarded controls ----------
interface GuardRequest {
  title: string;
  body: string;
  confirmLabel: string;
  run: () => void;
}
export function useGuard(): { guard: (r: GuardRequest) => void; dialog: ReactNode } {
  const [req, setReq] = useState<GuardRequest | null>(null);
  const dialog = req ? (
    <div className="modal-backdrop" onClick={() => setReq(null)}>
      <div className="modal" role="alertdialog" aria-modal="true" onClick={(e) => e.stopPropagation()}>
        <div className="modal-icon">!</div>
        <h3>{req.title}</h3>
        <p>{req.body}</p>
        <div className="modal-actions">
          <button type="button" className="btn" onClick={() => setReq(null)}>
            Cancel
          </button>
          <button
            type="button"
            className="btn btn-danger"
            autoFocus
            onClick={() => {
              req.run();
              setReq(null);
            }}
          >
            {req.confirmLabel}
          </button>
        </div>
      </div>
    </div>
  ) : null;
  return { guard: setReq, dialog };
}

/** Port switch with the Guarded Control rule: turning off needs confirmation, turning on doesn't. */
export function usePortSwitch(act: StationActions, guard: (r: GuardRequest) => void) {
  return (p: Port, on: boolean) => {
    if (on) return act.setPort(p.id, true);
    guard({
      title: `Turn off ${p.label} output?`,
      body: `Anything plugged into ${p.label} loses power immediately${p.watts > 0 ? ` (drawing ${fmtW(p.watts)} now)` : ""}.`,
      confirmLabel: "Turn off",
      run: () => act.setPort(p.id, false),
    });
  };
}

export function useSettingsChange(act: StationActions, guard: (r: GuardRequest) => void) {
  return (patch: Partial<Settings>) => {
    if (patch.frequency !== undefined || patch.voltage !== undefined) {
      const what = patch.frequency !== undefined ? `output frequency to ${patch.frequency} Hz` : `output voltage to ${patch.voltage} V`;
      guard({
        title: "Change AC output?",
        body: `Setting ${what} can damage devices that expect the current value. AC output may restart.`,
        confirmLabel: "Change",
        run: () => act.setSettings(patch),
      });
      return;
    }
    act.setSettings(patch);
  };
}

export const FREQ_OPTS = [
  { value: 50 as const, label: "50 Hz" },
  { value: 60 as const, label: "60 Hz" },
];
export const VOLTAGE_OPTS = [100, 110, 120, 220, 230, 240];
export const LED_OPTS = [
  { value: "off" as const, label: "Off" },
  { value: "high" as const, label: "On" },
  { value: "flash" as const, label: "Flash" },
  { value: "sos" as const, label: "SOS" },
];

// ---------- charts ----------
function cssVar(name: string) {
  return getComputedStyle(document.documentElement).getPropertyValue(name).trim();
}

export function HistoryChart({ history, height = 220, theme, compact = false }: { history: History; height?: number; theme: Theme; compact?: boolean }) {
  const ref = useRef<HTMLDivElement>(null);
  const plot = useRef<uPlot | null>(null);

  useEffect(() => {
    const el = ref.current;
    if (!el) return;
    const axis = { stroke: cssVar("--muted"), grid: { stroke: cssVar("--grid"), width: 1 }, ticks: { show: false }, font: "11px system-ui" };
    const opts: uPlot.Options = {
      width: el.clientWidth,
      height,
      legend: { show: !compact },
      cursor: { y: false, points: { size: 6 } },
      scales: { x: { time: true }, w: { range: (_u, _min, max) => [0, Math.max(100, max * 1.15)] }, pct: { range: [0, 100] } },
      axes: [
        { ...axis, space: 60 },
        { ...axis, scale: "w", size: 48, values: (_u, v) => v.map((x) => `${x} W`) },
        { ...axis, scale: "pct", side: 1, size: 40, grid: { show: false }, values: (_u, v) => v.map((x) => `${x}%`), show: !compact },
      ],
      series: [
        {},
        { label: "Input", scale: "w", stroke: cssVar("--in"), fill: cssVar("--in-fill"), width: 2, value: (_u, v) => (v == null ? "–" : fmtW(v)) },
        { label: "Output", scale: "w", stroke: cssVar("--out"), fill: cssVar("--out-fill"), width: 2, value: (_u, v) => (v == null ? "–" : fmtW(v)) },
        { label: "Battery", scale: "pct", stroke: cssVar("--bat"), width: 1.5, dash: [4, 4], value: (_u, v) => (v == null ? "–" : `${Math.round(v)}%`) },
      ],
    };
    plot.current = new uPlot(opts, [history.t, history.input, history.output, history.battery], el);
    const ro = new ResizeObserver(() => plot.current?.setSize({ width: el.clientWidth, height }));
    ro.observe(el);
    return () => {
      ro.disconnect();
      plot.current?.destroy();
      plot.current = null;
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [theme, height, compact]);

  useEffect(() => {
    plot.current?.setData([history.t, history.input, history.output, history.battery], false);
    plot.current?.redraw(false);
  }, [history]);

  return <div ref={ref} className="chart" />;
}

export function Sparkline({ values, color, height = 28 }: { values: number[]; color: string; height?: number }) {
  const v = values.filter((x) => Number.isFinite(x)).slice(-72);
  if (v.length < 2) return null;
  const max = Math.max(...v, 1);
  const min = Math.min(...v, 0);
  const w = 100;
  const pts = v.map((x, i) => `${(i / (v.length - 1)) * w},${height - ((x - min) / (max - min || 1)) * (height - 2) - 1}`).join(" ");
  return (
    <svg className="sparkline" viewBox={`0 0 ${w} ${height}`} preserveAspectRatio="none" height={height}>
      <polyline points={pts} fill="none" stroke={color} strokeWidth="1.5" vectorEffect="non-scaling-stroke" />
    </svg>
  );
}

export function useMedia(query: string): boolean {
  const [m, setM] = useState(() => window.matchMedia(query).matches);
  useEffect(() => {
    const mq = window.matchMedia(query);
    const on = () => setM(mq.matches);
    mq.addEventListener("change", on);
    return () => mq.removeEventListener("change", on);
  }, [query]);
  return m;
}

/** Re-render every second so "updated Ns ago" stays fresh even when the station is stale. */
export function useNow(): number {
  const [now, setNow] = useState(Date.now());
  useEffect(() => {
    const id = setInterval(() => setNow(Date.now()), 1000);
    return () => clearInterval(id);
  }, []);
  return now;
}
