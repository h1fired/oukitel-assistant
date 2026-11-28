import { copy } from "../copy";
import { fmtAgo } from "../format";
import type { StationSnapshot } from "../station/types";
import type { LiveLink } from "../station/useStation";

/** Freshness of what is on screen: the browser's link to the server, then the Station's own. */
export function LivePill({ link, station, now }: { link: LiveLink; station: StationSnapshot | null; now: number }) {
  let tone: "live" | "stale" = "stale";
  let label: string = copy.link[link === "live" ? "connecting" : link];
  if (link === "live" && station) {
    label = copy.connection[station.connection];
    if (station.connection === "online") tone = "live";
  }
  const ago = link === "live" && station && station.lastUpdate > 0 ? copy.updatedAgo(fmtAgo(station.lastUpdate, now)) : null;
  return (
    <div className={`pill tone-${tone}`} role="status">
      <span className="dot" />
      {label}
      {ago && <span className="pill-muted">· {ago}</span>}
    </div>
  );
}
