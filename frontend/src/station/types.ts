// Wire contract with the backend (`backend/oukitel_assistant/snapshot.py`, `app.py`).
// The full StationSnapshot in the spec (Ports, runtime, status inputs, Controls, ...) grows
// here as the backend starts sending those fields.

export type Connection = "online" | "stale" | "offline";

export interface StationSnapshot {
  id: string;
  name: string;
  model: string;
  connection: Connection;
  /** ms since epoch of the last Telemetry; 0 = never. */
  lastUpdate: number;
  /** % */
  battery: number;
  inputW: number;
  outputW: number;
}

/** Messages the server pushes over `/ws`. Alerts join this union later. */
export type ServerMessage = { type: "snapshot"; station: StationSnapshot };
