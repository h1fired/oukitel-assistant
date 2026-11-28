import { useEffect, useRef, useState } from "react";
import uPlot from "uplot";
import "uplot/dist/uPlot.min.css";
import { copy } from "../copy";
import { fmtW } from "../format";
import type { History } from "../station/types";
import type { Theme } from "../theme";

const POWER_HEIGHT = 200;
const BATTERY_HEIGHT = 110;
const SYNC_KEY = "history-24h";

function cssVar(name: string): string {
  return getComputedStyle(document.documentElement).getPropertyValue(name).trim();
}

const showW = (v: number | null | undefined) => (v == null ? "–" : fmtW(v));
const showPct = (v: number | null | undefined) => (v == null ? "–" : `${Math.round(v)}%`);
const showTime = (t: number | undefined) =>
  t == null ? "–" : new Date(t * 1000).toLocaleString("en-GB", { weekday: "short", hour: "2-digit", minute: "2-digit" });

/**
 * The 24 h History chart: Input and Output Power on top, battery % in a strip below, sharing
 * the time axis and one readout above them (two charts rather than one chart with two y-axes).
 * The readout shows the hovered sample, or the latest one.
 * Gaps (null samples) are drawn as gaps. Colours come from the theme tokens, so the charts are
 * rebuilt when the theme changes.
 */
export function HistoryChart({ history, theme }: { history: History; theme: Theme }) {
  const powerEl = useRef<HTMLDivElement>(null);
  const batteryEl = useRef<HTMLDivElement>(null);
  const plots = useRef<uPlot[]>([]);
  const xRange = useRef<[number, number]>([history.from, history.to]);
  xRange.current = [history.from, history.to];
  const latest = useRef(history);
  latest.current = history;
  const [hovered, setHovered] = useState<number | null>(null);

  useEffect(() => {
    const top = powerEl.current;
    const bottom = batteryEl.current;
    if (!top || !bottom) return;
    const grid = { stroke: cssVar("--grid"), width: 1 };
    const axis: uPlot.Axis = { stroke: cssVar("--muted"), grid, ticks: { show: false }, font: "11px system-ui" };
    const x: uPlot.Scale = { time: true, range: () => xRange.current };
    const cursor: uPlot.Cursor = { y: false, points: { size: 8 }, sync: { key: SYNC_KEY, setSeries: false } };
    const timeSeries: uPlot.Series = {};
    const common = {
      cursor,
      legend: { show: false },
      hooks: { setCursor: [(u: uPlot) => setHovered(u.cursor.idx ?? null)] },
    };
    const yAxisSize = 52;

    const power = new uPlot(
      {
        width: top.clientWidth,
        height: POWER_HEIGHT,
        ...common,
        scales: { x, w: { range: (_u, _min, max) => [0, Math.max(100, Math.ceil((max * 1.15) / 50) * 50)] } },
        axes: [
          { ...axis, size: 8, values: (_u, splits) => splits.map(() => "") },
          { ...axis, scale: "w", size: yAxisSize, values: (_u, splits) => splits.map((v) => `${v} W`) },
        ],
        series: [
          timeSeries,
          { label: copy.history.input, scale: "w", stroke: cssVar("--in"), fill: cssVar("--in-fill"), width: 2 },
          { label: copy.history.output, scale: "w", stroke: cssVar("--out"), fill: cssVar("--out-fill"), width: 2 },
        ],
      },
      powerData(latest.current),
      top,
    );
    const battery = new uPlot(
      {
        width: bottom.clientWidth,
        height: BATTERY_HEIGHT,
        ...common,
        scales: { x, pct: { range: [0, 100] } },
        axes: [
          { ...axis, space: 60 },
          { ...axis, scale: "pct", size: yAxisSize, splits: () => [0, 50, 100], values: (_u, splits) => splits.map((v) => `${v}%`) },
        ],
        series: [timeSeries, { label: copy.history.battery, scale: "pct", stroke: cssVar("--bat"), width: 2 }],
      },
      batteryData(latest.current),
      bottom,
    );
    plots.current = [power, battery];

    const resize = new ResizeObserver(() => {
      power.setSize({ width: top.clientWidth, height: POWER_HEIGHT });
      battery.setSize({ width: bottom.clientWidth, height: BATTERY_HEIGHT });
    });
    resize.observe(top);
    return () => {
      resize.disconnect();
      power.destroy();
      battery.destroy();
      plots.current = [];
    };
  }, [theme]);

  useEffect(() => {
    const [power, battery] = plots.current;
    power?.setData(powerData(history));
    battery?.setData(batteryData(history));
  }, [history]);

  const i = hovered != null && hovered < history.t.length ? hovered : lastSample(history);
  return (
    <div className="history-chart">
      <div className="chart-readout" aria-live="off">
        <span className="readout-time">{showTime(history.t[i])}</span>
        <span>
          <i className="swatch in" /> {copy.history.input} <strong>{showW(history.input[i])}</strong>
        </span>
        <span>
          <i className="swatch out" /> {copy.history.output} <strong>{showW(history.output[i])}</strong>
        </span>
        <span>
          <i className="swatch bat" /> {copy.history.battery} <strong>{showPct(history.battery[i])}</strong>
        </span>
      </div>
      <div ref={powerEl} className="chart" />
      <div ref={batteryEl} className="chart chart-battery" />
    </div>
  );
}

/** The index of the latest sample with data (the series end with a gap marker when stale). */
function lastSample(h: History): number {
  for (let i = h.t.length - 1; i >= 0; i--) if (h.output[i] != null) return i;
  return h.t.length - 1;
}

function powerData(h: History): uPlot.AlignedData {
  return [h.t, h.input, h.output];
}

function batteryData(h: History): uPlot.AlignedData {
  return [h.t, h.battery];
}
