// Wire contract with the backend (`backend/oukitel_assistant/snapshot.py`, `app.py`).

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
  /** Id of the Control (in `controls`) that switches this Port; only on switchable Ports. */
  control?: string;
}

/** When a change needs confirmation: always, never, or only when turning something off. */
export type Guard = boolean | "off-only";

/**
 * A Control the Station's Model has. Port switches take booleans; a Control with `options`
 * takes one of them; one with `min`/`max`/`step` takes a whole number in that range.
 */
export interface Control {
  /** null: not known yet (e.g. a cloud-only setting while the cloud has not reported it). */
  value: boolean | number | string | null;
  options?: (number | string)[];
  min?: number;
  max?: number;
  step?: number;
  guarded: Guard;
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
  /** Keyed by Control id, e.g. "acPort", "outputFrequency"; only what the Model supports. */
  controls: Record<string, Control>;
}

export type AlertKind = "mains-lost" | "mains-restored" | "low-battery" | "station-offline" | "battery-full";

export type Severity = "info" | "warning" | "critical";

/** A noteworthy change in a Station's situation (`backend/oukitel_assistant/alerts.py`). */
export interface Alert {
  id: number;
  stationId: string;
  kind: AlertKind;
  severity: Severity;
  /** ms since epoch when it was raised. */
  at: number;
  /** The situation it reports is still going on (shown in the banner). */
  active: boolean;
  /** ms since epoch when an active Alert's situation ended. */
  endedAt: number | null;
}

/** Messages the server pushes over `/ws`. An Alert is sent when raised and again when it ends. */
export type ServerMessage = { type: "snapshot"; station: StationSnapshot } | { type: "alert"; alert: Alert };

/** `GET /api/demo` (demo mode only; 404 otherwise). */
export interface DemoState {
  situation: string | null;
  situations: string[];
}
