import { copy } from "../copy";
import { fmtW } from "../format";
import type { Port } from "../station/types";

/** One Port: its Power, and voltage where reported. Read-only; switches arrive with Controls.
 * `voltageSetting` is the AC output-voltage setting (a cloud-only Reading), shown on the AC Port. */
export function PortCard({ port, live, voltageSetting }: { port: Port; live: boolean; voltageSetting?: number | null }) {
  const active = live && port.on && port.watts > 0;
  const meta = [
    live && port.on && port.volts != null ? `${port.volts} V` : null,
    voltageSetting != null ? copy.port.voltageSetting(voltageSetting) : null,
  ];
  const state = !port.switchable ? copy.port.alwaysOn : port.on ? copy.port.on : copy.port.off;
  return (
    <div className={`port${port.on ? "" : " off"}${active ? " active" : ""}`}>
      <div className="port-head">
        <span className="port-label">{port.label}</span>
        <span className={`port-state${port.switchable && port.on ? " on" : ""}`}>{state}</span>
      </div>
      <div className="port-w">{!port.on ? copy.port.off : live ? fmtW(port.watts) : "–"}</div>
      <div className="port-meta">{meta.filter(Boolean).join(" · ")}</div>
    </div>
  );
}
