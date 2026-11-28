import { useState } from "react";
import { copy } from "../copy";
import { fmtKWh } from "../format";
import type { EnergyDay } from "../station/types";

/** "YYYY-MM-DD" (local) to a local Date at midnight. */
const localDate = (day: string) => new Date(`${day}T00:00:00`);
const weekday = (day: string) => localDate(day).toLocaleDateString("en-GB", { weekday: "short" });
const longDay = (day: string) => localDate(day).toLocaleDateString("en-GB", { weekday: "long", day: "numeric", month: "short" });

/**
 * Daily Energy in and out as paired bars, oldest day first, today last. Hovering or focusing a
 * day shows its values in the readout above; otherwise the readout shows today.
 */
export function EnergyBars({ days }: { days: EnergyDay[] }) {
  const [picked, setPicked] = useState<number | null>(null);
  if (days.length === 0) return null;
  const max = Math.max(0.01, ...days.flatMap((d) => [d.inKWh ?? 0, d.outKWh ?? 0]));
  const shownIdx = picked ?? days.length - 1;
  const shown = days[shownIdx];
  const isToday = (i: number) => i === days.length - 1;
  const height = (kwh: number | null) => (kwh ? `max(2px, ${(kwh / max) * 100}%)` : "0");

  return (
    <div className="week">
      <div className="week-readout" aria-live="polite">
        <span className="week-day">{isToday(shownIdx) ? copy.history.today : longDay(shown.day)}</span>
        {shown.inKWh == null ? (
          <span className="week-muted">{copy.history.noData}</span>
        ) : (
          <>
            <span>
              <i className="swatch in" /> {copy.history.input} <strong>{fmtKWh(shown.inKWh)}</strong>
            </span>
            <span>
              <i className="swatch out" /> {copy.history.output} <strong>{fmtKWh(shown.outKWh)}</strong>
            </span>
          </>
        )}
      </div>
      <div className="week-cols" role="list" aria-label={copy.history.weekLabel} onMouseLeave={() => setPicked(null)}>
        {days.map((d, i) => (
          <div
            key={d.day}
            role="listitem"
            tabIndex={0}
            className={`week-col${i === shownIdx ? " picked" : ""}`}
            aria-label={`${longDay(d.day)}: ${d.inKWh == null ? copy.history.noData : `${copy.history.input} ${fmtKWh(d.inKWh)}, ${copy.history.output} ${fmtKWh(d.outKWh)}`}`}
            onMouseEnter={() => setPicked(i)}
            onFocus={() => setPicked(i)}
            onBlur={() => setPicked(null)}
          >
            <div className="week-bars">
              <div className="bar in" style={{ height: height(d.inKWh) }} />
              <div className="bar out" style={{ height: height(d.outKWh) }} />
            </div>
            <span className="week-label">{isToday(i) ? copy.history.today : weekday(d.day)}</span>
          </div>
        ))}
      </div>
    </div>
  );
}
