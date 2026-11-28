// How a Station snapshot reads on screen: tones, the status pill, the ring's time label, Port groups.
import { copy } from "../copy";
import { fmtAgo, fmtDuration } from "../format";
import type { LiveLink } from "./useStation";
import type { Port, PortKind, StationSnapshot, Status } from "./types";

/** Colour family; `.tone-*` classes in tokens.css map it to a colour. */
export type Tone = "charging" | "full" | "battery" | "low" | "stale" | "idle";

const STATUS_TONE: Record<Status, Tone> = {
  "no-data": "stale",
  "low-battery": "low",
  "on-battery": "battery",
  full: "full",
  charging: "charging",
  idle: "idle",
};

/** True when what is on screen is current: the browser is linked to the server and the Station reports. */
export function isLive(link: LiveLink, station: StationSnapshot | null): station is StationSnapshot {
  return link === "live" && station?.connection === "online";
}

export function toneOf(link: LiveLink, station: StationSnapshot | null): Tone {
  return isLive(link, station) ? STATUS_TONE[station.status] : "stale";
}

/** The status pill's label: the browser's link first, then the Station's link, then its status. */
export function pillLabel(link: LiveLink, station: StationSnapshot | null): string {
  if (link !== "live") return copy.link[link];
  if (!station) return copy.link.connecting;
  if (station.connection === "offline") {
    return station.reconnect ? copy.connection.pill[station.reconnect.phase] : copy.stationOffline;
  }
  return copy.status[station.status];
}

export function needsLogin(station: StationSnapshot | null): boolean {
  return station?.connection === "offline" && station.reconnect?.phase === "needs-login";
}

/** "Retrying in 8s" while waiting for the next attempt; "Connecting…" during one; "" otherwise. */
export function retryLabel(station: StationSnapshot, now: number): string {
  const reconnect = station.reconnect;
  if (!reconnect) return "";
  if (reconnect.retryAt == null) return copy.connection.connecting;
  const s = Math.max(0, Math.ceil((reconnect.retryAt - now) / 1000));
  return s > 0 ? copy.connection.retryingIn(s < 60 ? `${s}s` : fmtDuration(s / 60)) : copy.connection.connecting;
}

/** Under the battery percentage: "Full in ≈ 2h 05m", "≈ 1h 10m left", ... */
export function timeLabel(station: StationSnapshot, now: number): string {
  const approx = station.runtimeIsEstimate ? copy.approx : "";
  switch (station.status) {
    case "no-data":
      if (needsLogin(station)) return copy.connection.signInAgain;
      if (station.connection === "offline") return retryLabel(station, now) || copy.stationOffline;
      return station.lastUpdate > 0 ? copy.lastUpdate(fmtAgo(station.lastUpdate, now)) : "";
    case "low-battery":
    case "on-battery":
      return station.runtimeMin == null ? "" : copy.timeLeft(approx, fmtDuration(station.runtimeMin));
    case "full":
      return station.outputW > 0 ? copy.passthrough : "";
    case "charging":
      return station.fullInMin == null ? "" : copy.fullIn(approx, fmtDuration(station.fullInMin));
    case "idle":
      return "";
  }
}

export interface PortGroup {
  kind: PortKind;
  watts: number;
  /** Every Port in the group is switched off. */
  off: boolean;
}

/** Ports grouped by kind (AC, USB-A, Type-C, Car DC) in the Model's order, for the flow diagram. */
export function portGroups(ports: Port[]): PortGroup[] {
  const groups = new Map<PortKind, Port[]>();
  for (const p of ports) groups.set(p.kind, [...(groups.get(p.kind) ?? []), p]);
  return [...groups].map(([kind, members]) => ({
    kind,
    watts: members.reduce((sum, p) => sum + (p.on ? p.watts : 0), 0),
    off: members.every((p) => !p.on),
  }));
}
