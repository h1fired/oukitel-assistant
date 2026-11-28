// PROTOTYPE — Variant C "Status first": phone-shaped, narrative. A plain-language headline + a big
// liquid battery tank on a background that changes colour with the state; everything else lives in
// a bottom sheet as a settings-style list.
import {
  FREQ_OPTS, HistoryChart, LED_OPTS, Segmented, Toggle, VOLTAGE_OPTS, fmtAgo, fmtKWh, fmtW, statusOf, useGuard, useNow,
  usePortSwitch, useSettingsChange, type VariantProps,
} from "./ui";

export const name = "Status first";

function Tank({ pct, flowing }: { pct: number; flowing: "up" | "down" | "none" }) {
  return (
    <div className="vc-tank" aria-label={`Battery ${Math.round(pct)}%`}>
      <div className="vc-tank-cap" />
      <div className="vc-tank-body">
        <div className="vc-tank-fill" style={{ height: `${pct}%` }}>
          <div className="vc-wave" />
          <div className="vc-wave vc-wave-2" />
        </div>
        <div className="vc-tank-pct">
          {Math.round(pct)}
          <small>%</small>
        </div>
        {flowing !== "none" && <div className={`vc-tank-arrow ${flowing}`}>{flowing === "up" ? "▲" : "▼"}</div>}
      </div>
    </div>
  );
}

export function VariantC({ st, act, theme }: VariantProps) {
  const now = useNow();
  const status = statusOf(st);
  const { guard, dialog } = useGuard();
  const switchPort = usePortSwitch(act, guard);
  const changeSettings = useSettingsChange(act, guard);
  const stale = st.connection === "stale";
  const flowing = stale ? "none" : st.chargeW > 1 ? "up" : st.chargeW < -1 ? "down" : "none";
  const big = status.timeLabel.replace(/^Full in /, "").replace(/ left$/, "");

  return (
    <div className={`vc tone-${status.tone}`}>
      <div className="vc-phone">
        <section className="vc-hero">
          <div className="vc-top">
            <span>{st.name}</span>
            <span className="vc-ago">
              <span className="dot" /> {fmtAgo(st.lastUpdate, now)}
            </span>
          </div>
          <h1 className="vc-sentence">{status.sentence}</h1>
          {st.onBattery || st.chargeW > 0 ? (
            <div className="vc-big">
              {big}
              <span>{st.onBattery ? "left" : "to full"}</span>
            </div>
          ) : (
            <div className="vc-big vc-big-sm">{status.timeLabel}</div>
          )}
          <Tank pct={st.battery} flowing={flowing} />
          <div className="vc-chips">
            <span>
              <i className="c-in">↓</i> In {stale ? "–" : fmtW(st.inputW)}
            </span>
            <span>
              <i className="c-out">↑</i> Out {stale ? "–" : fmtW(st.outputW)}
            </span>
            <span>{st.tempC}°C</span>
          </div>
        </section>

        <section className="vc-sheet">
          <div className="vc-grab" />
          {st.alerts.filter((a) => a.active).map((a) => (
            <div key={a.id} className={`vc-alert lvl-${a.level}`}>
              <strong>{a.title}</strong>
              <span>{fmtAgo(a.at, now)}</span>
            </div>
          ))}

          <h3>Outputs</h3>
          <ul className="vc-list">
            {st.ports.map((p) => (
              <li key={p.id} className={p.on ? "" : "off"}>
                <span className={`vc-port-dot ${p.on && p.watts > 0 ? "live" : ""}`} />
                <span className="vc-list-label">{p.label}</span>
                <span className="vc-list-value">{p.on ? (stale ? "–" : fmtW(p.watts)) : "Off"}</span>
                {p.switchable ? <Toggle checked={p.on} label={`${p.label} output`} onChange={(v) => switchPort(p, v)} /> : <span className="vc-list-fixed" />}
              </li>
            ))}
          </ul>

          <h3>Today</h3>
          <div className="vc-today">
            <div>
              <span>Charged</span>
              <strong className="c-in">{fmtKWh(st.energyToday.inKWh)}</strong>
            </div>
            <div>
              <span>Used</span>
              <strong className="c-out">{fmtKWh(st.energyToday.outKWh)}</strong>
            </div>
          </div>
          <HistoryChart history={st.history} theme={theme} height={150} compact />

          <details className="vc-details">
            <summary>Station settings</summary>
            <ul className="vc-list">
              <li>
                <span className="vc-list-label">AC charge limit</span>
                <input type="range" min={10} max={100} step={5} value={st.settings.chargeLimit} onChange={(e) => changeSettings({ chargeLimit: Number(e.target.value) })} />
                <span className="vc-list-value">{st.settings.chargeLimit}%</span>
              </li>
              <li>
                <span className="vc-list-label">Frequency</span>
                <Segmented label="Output frequency" value={st.settings.frequency} options={FREQ_OPTS} onChange={(v) => changeSettings({ frequency: v })} />
              </li>
              <li>
                <span className="vc-list-label">Voltage</span>
                <select value={st.settings.voltage} onChange={(e) => changeSettings({ voltage: Number(e.target.value) })}>
                  {VOLTAGE_OPTS.map((v) => (
                    <option key={v} value={v}>
                      {v} V
                    </option>
                  ))}
                </select>
              </li>
              <li>
                <span className="vc-list-label">LED</span>
                <Segmented label="LED light" value={st.settings.led} options={LED_OPTS} onChange={(v) => changeSettings({ led: v })} />
              </li>
            </ul>
          </details>

          <h3>Recent</h3>
          <ul className="vc-list vc-events">
            {st.alerts.map((a) => (
              <li key={a.id}>
                <span className={`vc-ev lvl-${a.level}`} />
                <span className="vc-list-label">{a.title}</span>
                <span className="vc-list-value">{fmtAgo(a.at, now)}</span>
              </li>
            ))}
          </ul>
        </section>
      </div>
      {dialog}
    </div>
  );
}
