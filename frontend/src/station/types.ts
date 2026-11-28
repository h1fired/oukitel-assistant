// Wire contract with the backend (`backend/oukitel_assistant/snapshot.py`, `app.py`).
// Controls join the snapshot with the Controls ticket.

export type Connection = "online" | "stale" | "offline";

/** Derived by the server, in priority order: no data, low battery, on battery, full, charging, idle. */
export type Status = "no-data" | "low-battery" | "on-battery" | "full" | "charging" | "idle";

export type PortKind = "ac" | "usb" | "typec" | "dc";

export interface Port {
  id: string;
  label: string;
  kind: PortKind;
  watts: number;
  /** Only where the Station reports it. */
  volts?: number;
  on: boolean;
  /** false: the Model cannot switch this Port ("Always on"). */
  switchable: boolean;
}

export interface StationSnapshot {
  id: string;
  name: string;
  model: string;
  connection: Connection;
  /** ms since epoch of the last Telemetry; 0 = never. */
  lastUpdate: number;
  /** % */
  battery: number;
  /** Grid input, including what passes straight through to the loads. */
  acInputW: number;
  /** Solar / DC input. */
  dcInputW: number;
  inputW: number;
  outputW: number;
  /** + into the battery, − out of it. */
  chargeW: number;
  /** Inferred: no input at all. */
  onBattery: boolean;
  /** Time left on battery, min. */
  runtimeMin: number | null;
  /** Time to full, min. */
  fullInMin: number | null;
  /** The time shown is the dashboard's own estimate; the UI marks it with "≈". */
  runtimeIsEstimate: boolean;
  status: Status;
  /** °C. Cloud-only Reading: null when cloud fetching is off, failing, or the value is too old. */
  tempC: number | null;
  /** AC output-voltage setting, V. Cloud-only Reading, null like `tempC`. */
  outputVoltage: number | null;
  ports: Port[];
}

/** Messages the server pushes over `/ws`. Alerts join this union later. */
export type ServerMessage = { type: "snapshot"; station: StationSnapshot };

/** `GET /api/demo` (demo mode only; 404 otherwise). */
export interface DemoState {
  situation: string | null;
  situations: string[];
}
