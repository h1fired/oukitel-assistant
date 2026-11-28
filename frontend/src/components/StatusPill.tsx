import { copy } from "../copy";
import { fmtAgo } from "../format";
import type { StationSnapshot } from "../station/types";
import type { LiveLink } from "../station/useStation";
import { pillLabel, toneOf } from "../station/view";

/** The Station's status and how fresh it is: "Charging · updated 3s ago". */
export function StatusPill({ link, station, now }: { link: LiveLink; station: StationSnapshot | null; now: number }) {
  const ago = link === "live" && station && station.lastUpdate > 0 ? copy.updatedAgo(fmtAgo(station.lastUpdate, now)) : null;
  return (
    <div className={`pill tone-${toneOf(link, station)}`} role="status">
      <span className="dot" />
      {pillLabel(link, station)}
      {ago && <span className="pill-muted">· {ago}</span>}
    </div>
  );
}
