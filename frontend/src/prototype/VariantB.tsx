// PROTOTYPE — Variant B "Cockpit": dense, desktop-first instrument panel. KPI tiles with sparklines,
// a big chart, a ports table and a controls form side by side, event log at the bottom. No flow diagram.
import { useState } from "react";
import {
  FREQ_OPTS, HistoryChart, LED_OPTS, Segmented, Sparkline, Toggle, VOLTAGE_OPTS, fmtAgo, fmtKWh, fmtTime, fmtW, statusOf,
  useGuard, useNow, usePortSwitch, useSettingsChange, type VariantProps,
} from "./ui";

export const name = "Cockpit";

export function VariantB({ st, act, theme }: VariantProps) {
  const now = useNow();
  const status = statusOf(st);
  const { guard, dialog } = useGuard();
  const switchPort = usePortSwitch(act, guard);
  const changeSettings = useSettingsChange(act, guard);
  const [range, setRange] = useState<"24h" | "7d">("24h");
  const stale = st.connection === "stale";
  const dash = (s: string) => (stale ? "–" : s);
  const maxWeek = Math.max(...st.week.flatMap((d) => [d.inKWh, d.outKWh]));

  return (
    <div className="vb">
      <header className="vb-top">
        <div className="vb-brand">
          <span className="vb-logo">◆</span>
          <span>{st.name}</span>
          <span className="vb-dim">/ {st.model}</span>
        </div>
        <div className="vb-top-right">
          <span className={`vb-led tone-${status.tone}`} />
          <span>{status.label}</span>
          <span className="vb-dim">upd {fmtAgo(st.lastUpdate, now)}</span>
          <span className="vb-dim">{st.tempC}°C</span>
          <span className="vb-clock">{fmtTime(now)}</span>
        </div>
      </header>

      <div className="vb-kpis">
        <div className={`vb-kpi tone-${status.tone}`}>
          <div className="vb-kpi-label">Battery</div>
          <div className="vb-kpi-value">
            {Math.round(st.battery)}
            <small>%</small>
          </div>
          <div className="vb-meter">
            <div style={{ width: `${st.battery}%` }} />
          </div>
          <div className="vb-kpi-foot">{st.chargeW > 0 ? `charging +${fmtW(st.chargeW)}` : st.chargeW < 0 ? `discharging −${fmtW(-st.chargeW)}` : "holding"}</div>
        </div>
        <div className="vb-kpi">
          <div className="vb-kpi-label">Input</div>
          <div className="vb-kpi-value c-in">
            {dash(String(Math.round(st.inputW)))}
            <small>W</small>
          </div>
          <Sparkline values={st.history.input} color="var(--in)" />
          <div className="vb-kpi-foot">
            AC {fmtW(st.acInputW)} · DC {fmtW(st.dcInputW)}
          </div>
        </div>
        <div className="vb-kpi">
          <div className="vb-kpi-label">Output</div>
          <div className="vb-kpi-value c-out">
            {dash(String(Math.round(st.outputW)))}
            <small>W</small>
          </div>
          <Sparkline values={st.history.output} color="var(--out)" />
          <div className="vb-kpi-foot">today {fmtKWh(st.energyToday.outKWh)}</div>
        </div>
        <div className="vb-kpi">
          <div className="vb-kpi-label">{st.onBattery ? "Runtime left" : st.chargeW > 0 ? "Time to full" : "Runtime"}</div>
          <div className="vb-kpi-value vb-kpi-time">{status.timeLabel.replace(/^Full in /, "").replace(/ left$/, "") || "–"}</div>
          <Sparkline values={st.history.battery} color="var(--bat)" />
          <div className="vb-kpi-foot">{st.runtimeIsEstimate ? "estimated · 1024 Wh" : "reported by station"}</div>
        </div>
      </div>

      <div className="vb-main">
        <section className="vb-panel vb-chart">
          <div className="vb-panel-head">
            <span>Power</span>
            <Segmented label="Range" value={range} onChange={setRange} options={[{ value: "24h", label: "24H" }, { value: "7d", label: "7D" }]} />
          </div>
          {range === "24h" ? (
            <HistoryChart history={st.history} theme={theme} height={300} />
          ) : (
            <table className="vb-table vb-week">
              <thead>
                <tr>
                  <th>Day</th>
                  <th>In</th>
                  <th />
                  <th>Out</th>
                  <th />
                </tr>
              </thead>
              <tbody>
                {st.week.map((d) => (
                  <tr key={d.day}>
                    <td>{d.day}</td>
                    <td className="num">{d.inKWh.toFixed(2)}</td>
                    <td className="vb-hbar">
                      <div className="in" style={{ width: `${(d.inKWh / maxWeek) * 100}%` }} />
                    </td>
                    <td className="num">{d.outKWh.toFixed(2)}</td>
                    <td className="vb-hbar">
                      <div className="out" style={{ width: `${(d.outKWh / maxWeek) * 100}%` }} />
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
        </section>

        <div className="vb-side">
          <section className="vb-panel">
            <div className="vb-panel-head">
              <span>Ports</span>
            </div>
            <table className="vb-table">
              <tbody>
                {st.ports.map((p) => (
                  <tr key={p.id} className={p.on ? "" : "off"}>
                    <td>{p.label}</td>
                    <td className="num">{p.on ? dash(fmtW(p.watts)) : "off"}</td>
                    <td className="num vb-dim">{p.volts && p.on ? `${p.volts}V` : ""}</td>
                    <td className="vb-switch">{p.switchable ? <Toggle checked={p.on} label={`${p.label} output`} onChange={(v) => switchPort(p, v)} /> : <span className="vb-dim">fixed</span>}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </section>

          <section className="vb-panel">
            <div className="vb-panel-head">
              <span>Controls</span>
            </div>
            <div className="vb-form">
              <label>Freq</label>
              <Segmented label="Output frequency" value={st.settings.frequency} options={FREQ_OPTS} onChange={(v) => changeSettings({ frequency: v })} />
              <label>Voltage</label>
              <select value={st.settings.voltage} onChange={(e) => changeSettings({ voltage: Number(e.target.value) })}>
                {VOLTAGE_OPTS.map((v) => (
                  <option key={v} value={v}>
                    {v} V
                  </option>
                ))}
              </select>
              <label>Charge limit</label>
              <div className="vb-stepper">
                <button type="button" onClick={() => changeSettings({ chargeLimit: Math.max(10, st.settings.chargeLimit - 5) })}>
                  −
                </button>
                <span>{st.settings.chargeLimit}%</span>
                <button type="button" onClick={() => changeSettings({ chargeLimit: Math.min(100, st.settings.chargeLimit + 5) })}>
                  +
                </button>
              </div>
              <label>LED</label>
              <Segmented label="LED light" value={st.settings.led} options={LED_OPTS} onChange={(v) => changeSettings({ led: v })} />
            </div>
          </section>
        </div>
      </div>

      <section className="vb-panel">
        <div className="vb-panel-head">
          <span>Events</span>
        </div>
        <table className="vb-table vb-log">
          <tbody>
            {st.alerts.map((a) => (
              <tr key={a.id} className={`lvl-${a.level} ${a.active ? "active" : ""}`}>
                <td className="num vb-dim">{fmtTime(a.at)}</td>
                <td>
                  <span className="vb-lvl">{a.level}</span>
                </td>
                <td>{a.title}</td>
                <td className="vb-dim">{a.active ? "active" : fmtAgo(a.at, now)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </section>
      {dialog}
    </div>
  );
}
