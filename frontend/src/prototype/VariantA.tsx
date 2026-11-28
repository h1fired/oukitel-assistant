// PROTOTYPE — Variant A "Power flow": animated energy-flow diagram is the hero; ports as cards below.
import { useState } from "react";
import type { Port, StationState } from "./fakeStation";
import {
  FREQ_OPTS, HistoryChart, LED_OPTS, Segmented, Toggle, VOLTAGE_OPTS, fmtAgo, fmtKWh, fmtW, statusOf, useGuard, useMedia, useNow,
  usePortSwitch, useSettingsChange, type Status, type VariantProps,
} from "./ui";

export const name = "Power flow";

function flowDur(w: number) {
  return `${Math.max(0.35, 2.6 - w / 160).toFixed(2)}s`;
}

function Bolt() {
  return <path d="M2 -11 L-7 2 L-1 2 L-3 11 L7 -2 L1 -2 Z" fill="currentColor" />;
}
function Sun() {
  return (
    <g fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round">
      <circle r="5" fill="currentColor" stroke="none" />
      {[0, 45, 90, 135, 180, 225, 270, 315].map((a) => (
        <line key={a} x1="0" y1="-8.5" x2="0" y2="-11.5" transform={`rotate(${a})`} />
      ))}
    </g>
  );
}

interface Node {
  key: string;
  label: string;
  watts: number;
  x: number;
  y: number;
  icon?: "bolt" | "sun";
  text?: string;
  off?: boolean;
}

function FlowDiagram({ st, status, narrow }: { st: StationState; status: Status; narrow: boolean }) {
  const portW = (ids: string[]) => st.ports.filter((p) => ids.includes(p.id)).reduce((a, p) => a + (p.on ? p.watts : 0), 0);
  const ac = st.ports.find((p) => p.id === "ac")!;
  const car = st.ports.find((p) => p.id === "car")!;
  const stale = st.connection === "stale";

  const W = narrow ? 360 : 900;
  const H = narrow ? 600 : 380;
  const cx = W / 2;
  const cy = H / 2;
  const R = narrow ? 92 : 112;

  const srcPos = narrow ? [{ x: 110, y: 58 }, { x: 250, y: 58 }] : [{ x: 100, y: 120 }, { x: 100, y: 260 }];
  const outPos = narrow
    ? [55, 138, 222, 305].map((x) => ({ x, y: 540 }))
    : [65, 148, 231, 314].map((y) => ({ x: 760, y }));

  const sources: Node[] = [
    { key: "grid", label: "Grid", watts: st.acInputW, icon: "bolt", ...srcPos[0] },
    { key: "solar", label: "Solar / DC", watts: st.dcInputW, icon: "sun", ...srcPos[1] },
  ];
  const outputs: Node[] = [
    { key: "ac", label: "AC", watts: portW(["ac"]), text: "AC", off: !ac.on, ...outPos[0] },
    { key: "usb", label: "USB-A", watts: portW(["usb1", "usb2"]), text: "USB", ...outPos[1] },
    { key: "typec", label: "Type-C", watts: portW(["c1", "c2"]), text: "C", ...outPos[2] },
    { key: "car", label: "Car DC", watts: portW(["car"]), text: "12V", off: !car.on, ...outPos[3] },
  ];

  const edge = (from: { x: number; y: number }, to: { x: number; y: number }) => {
    if (narrow) {
      const my = (from.y + to.y) / 2;
      return `M${from.x},${from.y} C${from.x},${my} ${to.x},${my} ${to.x},${to.y}`;
    }
    const mx = (from.x + to.x) / 2;
    return `M${from.x},${from.y} C${mx},${from.y} ${mx},${to.y} ${to.x},${to.y}`;
  };
  const inAnchor = narrow ? { x: cx, y: cy - R } : { x: cx - R, y: cy };
  const outAnchor = narrow ? { x: cx, y: cy + R } : { x: cx + R, y: cy };
  const nodeR = narrow ? 24 : 28;
  const offset = (n: Node, dir: 1 | -1) => (narrow ? { x: n.x, y: n.y + dir * nodeR } : { x: n.x + dir * nodeR, y: n.y });

  const circ = 2 * Math.PI * (R - 10);
  const pct = st.battery / 100;

  return (
    <svg className={`va-flow tone-${status.tone}`} viewBox={`0 0 ${W} ${H}`} role="img" aria-label="Energy flow">
      {sources.map((n) => (
        <path key={`e-${n.key}`} d={edge(offset(n, 1), inAnchor)} className={`va-edge in ${n.watts > 0 && !stale ? "live" : ""}`} style={{ animationDuration: flowDur(n.watts) }} />
      ))}
      {outputs.map((n) => (
        <path key={`e-${n.key}`} d={edge(outAnchor, offset(n, -1))} className={`va-edge out ${n.watts > 0 && !stale ? "live" : ""}`} style={{ animationDuration: flowDur(n.watts) }} />
      ))}

      {[...sources, ...outputs].map((n) => {
        const isSrc = sources.includes(n);
        const active = n.watts > 0 && !stale;
        return (
          <g key={n.key} transform={`translate(${n.x},${n.y})`} className={`va-node ${isSrc ? "in" : "out"} ${active ? "active" : ""} ${n.off ? "off" : ""}`}>
            <circle r={nodeR} />
            <g className="va-node-icon">
              {n.icon === "bolt" && <Bolt />}
              {n.icon === "sun" && <Sun />}
              {n.text && (
                <text textAnchor="middle" dy="4.5">
                  {n.text}
                </text>
              )}
            </g>
            {!narrow && !isSrc ? (
              <>
                <text className="va-node-w" x={nodeR + 12} y={-2}>
                  {n.off ? "Off" : stale ? "–" : fmtW(n.watts)}
                </text>
                <text className="va-node-label" x={nodeR + 12} y={14}>
                  {n.label}
                </text>
              </>
            ) : (
              <>
                <text className="va-node-w" textAnchor="middle" y={narrow ? (isSrc ? -nodeR - 10 : nodeR + 20) : nodeR + 20}>
                  {n.off ? "Off" : stale ? "–" : fmtW(n.watts)}
                </text>
                <text className="va-node-label" textAnchor="middle" y={narrow ? (isSrc ? -nodeR - 26 : nodeR + 36) : nodeR + 36}>
                  {n.label}
                </text>
              </>
            )}
          </g>
        );
      })}

      <g transform={`translate(${cx},${cy})`} className="va-ring">
        <circle r={R} className="va-ring-bg" />
        <circle r={R - 10} className="va-ring-track" />
        <circle
          r={R - 10}
          className="va-ring-fill"
          strokeDasharray={`${circ * pct} ${circ}`}
          transform="rotate(-90)"
        />
        <text className="va-ring-pct" textAnchor="middle" dy={narrow ? 8 : 10}>
          {Math.round(st.battery)}
          <tspan className="va-ring-unit">%</tspan>
        </text>
        <text className="va-ring-sub" textAnchor="middle" dy={narrow ? 34 : 40}>
          {status.timeLabel}
        </text>
        <text className="va-ring-sub2" textAnchor="middle" dy={narrow ? -34 : -42}>
          {st.chargeW > 0 && !stale ? `+${fmtW(st.chargeW)}` : st.chargeW < 0 && !stale ? `−${fmtW(-st.chargeW)}` : "Battery"}
        </text>
      </g>
    </svg>
  );
}

function PortCard({ p, onSwitch }: { p: Port; onSwitch: (p: Port, on: boolean) => void }) {
  return (
    <div className={`va-port ${p.on ? "" : "off"} ${p.watts > 0 && p.on ? "active" : ""}`}>
      <div className="va-port-head">
        <span className="va-port-label">{p.label}</span>
        {p.switchable ? <Toggle checked={p.on} label={`${p.label} output`} onChange={(v) => onSwitch(p, v)} /> : <span className="va-port-always">Always on</span>}
      </div>
      <div className="va-port-w">{p.on ? fmtW(p.watts) : "Off"}</div>
      <div className="va-port-meta">{p.volts && p.on ? `${p.volts} V` : p.kind === "typec" ? "PD" : p.kind === "usb" ? "QC" : ""}</div>
    </div>
  );
}

export function VariantA({ st, act, theme }: VariantProps) {
  useNow();
  const narrow = useMedia("(max-width: 720px)");
  const status = statusOf(st);
  const { guard, dialog } = useGuard();
  const switchPort = usePortSwitch(act, guard);
  const changeSettings = useSettingsChange(act, guard);
  const [range, setRange] = useState<"24h" | "7d">("24h");
  const banner = st.alerts.find((a) => a.active);

  return (
    <div className="va">
      <header className="va-header">
        <div>
          <div className="va-title">{st.name}</div>
          <div className="va-sub">
            {st.model} · {st.tempC}°C
          </div>
        </div>
        <div className={`pill tone-${status.tone}`}>
          <span className="dot" />
          {status.label}
          <span className="pill-muted">· {fmtAgo(st.lastUpdate)}</span>
        </div>
      </header>

      {banner && (
        <div className={`va-banner lvl-${banner.level}`}>
          <strong>{banner.title}</strong>
          <span>{fmtAgo(banner.at)}</span>
        </div>
      )}

      <section className="card va-hero">
        <FlowDiagram st={st} status={status} narrow={narrow} />
      </section>

      <section className="va-stats">
        <div className="va-stat">
          <span>Input</span>
          <strong className="c-in">{fmtW(st.inputW)}</strong>
        </div>
        <div className="va-stat">
          <span>Output</span>
          <strong className="c-out">{fmtW(st.outputW)}</strong>
        </div>
        <div className="va-stat">
          <span>In today</span>
          <strong>{fmtKWh(st.energyToday.inKWh)}</strong>
        </div>
        <div className="va-stat">
          <span>Out today</span>
          <strong>{fmtKWh(st.energyToday.outKWh)}</strong>
        </div>
      </section>

      <h2 className="va-h2">Ports</h2>
      <section className="va-ports">
        {st.ports.map((p) => (
          <PortCard key={p.id} p={p} onSwitch={switchPort} />
        ))}
      </section>

      <section className="card">
        <div className="card-head">
          <h2>History</h2>
          <Segmented label="Range" value={range} onChange={setRange} options={[{ value: "24h", label: "24 h" }, { value: "7d", label: "7 days" }]} />
        </div>
        {range === "24h" ? (
          <HistoryChart history={st.history} theme={theme} height={240} />
        ) : (
          <div className="va-week">
            {st.week.map((d) => {
              const max = Math.max(...st.week.flatMap((x) => [x.inKWh, x.outKWh]));
              return (
                <div key={d.day} className="va-week-col">
                  <div className="va-week-bars">
                    <div className="bar in" style={{ height: `${(d.inKWh / max) * 100}%` }} title={fmtKWh(d.inKWh)} />
                    <div className="bar out" style={{ height: `${(d.outKWh / max) * 100}%` }} title={fmtKWh(d.outKWh)} />
                  </div>
                  <span>{d.day}</span>
                </div>
              );
            })}
          </div>
        )}
      </section>

      <section className="card va-settings">
        <h2>Station settings</h2>
        <div className="va-setting">
          <label>AC charge limit</label>
          <div className="va-slider">
            <input type="range" min={10} max={100} step={5} value={st.settings.chargeLimit} onChange={(e) => changeSettings({ chargeLimit: Number(e.target.value) })} />
            <span>{st.settings.chargeLimit}%</span>
          </div>
        </div>
        <div className="va-setting">
          <label>Output frequency</label>
          <Segmented label="Output frequency" value={st.settings.frequency} options={FREQ_OPTS} onChange={(v) => changeSettings({ frequency: v })} />
        </div>
        <div className="va-setting">
          <label>Output voltage</label>
          <select value={st.settings.voltage} onChange={(e) => changeSettings({ voltage: Number(e.target.value) })}>
            {VOLTAGE_OPTS.map((v) => (
              <option key={v} value={v}>
                {v} V
              </option>
            ))}
          </select>
        </div>
        <div className="va-setting">
          <label>LED light</label>
          <Segmented label="LED light" value={st.settings.led} options={LED_OPTS} onChange={(v) => changeSettings({ led: v })} />
        </div>
      </section>
      {dialog}
    </div>
  );
}
