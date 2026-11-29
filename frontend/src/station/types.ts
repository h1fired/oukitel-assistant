// Wire contract with the backend (`backend/oukitel_assistant/snapshot.py`, `app.py`).

/** online: Telemetry flows. stale: the link is up but the Station is silent. offline: no link. */
export type Connection = "online" | "stale" | "offline";

/**
 * While offline, how getting the link back is going. connecting: an attempt is under way.
 * waiting: the next attempt is at `retryAt`. needs-login: the Station rejects its key and the
 * saved Cloud Account couldn't get a working one; the owner has to sign in again.
 */
export type ReconnectPhase = "connecting" | "waiting" | "needs-login";

export interface Reconnect {
  phase: ReconnectPhase;
  /** ms since epoch of the next attempt; null while one is under way. */
  retryAt: number | null;
}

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

/** Which changes need confirmation, from the server's Guarded Control rule: every change (true),
 * none (false), or only changing to one of the listed values (e.g. `[false]`: turning it off). */
export type Guard = boolean | (boolean | number | string)[];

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
  /** null unless offline. */
  reconnect: Reconnect | null;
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
export type ServerMessage =
  | { type: "snapshot"; station: StationSnapshot }
  | { type: "alert"; alert: Alert }
  | { type: "automation-run"; run: AutomationRun };

/** What fires an Automation (`backend/oukitel_assistant/automations.py`). Days: 0 = Monday … 6 = Sunday. */
export type Trigger =
  | { type: "time"; at: string; days?: number[] }
  | { type: "battery"; direction: "below" | "above"; pct: number }
  | { type: "mains"; event: "lost" | "restored" }
  | { type: "idle"; control: string; watts: number; minutes: number };

/** Optional; all must hold for the Automation to act. */
export interface Conditions {
  source?: "battery" | "mains";
  batteryBelow?: number;
  batteryAbove?: number;
  window?: { from: string; to: string };
  days?: number[];
}

export interface AutomationAction {
  control: string;
  value: boolean | number | string;
}

/** An owner-defined rule: one trigger, optional conditions, one or more Control changes. */
export interface Automation {
  id: number;
  name: string;
  enabled: boolean;
  trigger: Trigger;
  conditions: Conditions;
  actions: AutomationAction[];
  /** It can turn a Port off on its own (needed confirmation when enabled). */
  guarded: boolean;
}

export type AutomationInput = Omit<Automation, "id" | "guarded">;

export type RunOutcome = "done" | "failed" | "skipped";

/** One firing of an Automation and its outcome. */
export interface AutomationRun {
  id: number;
  stationId: string;
  automationId: number | null;
  name: string;
  /** ms since epoch of the trigger. */
  at: number;
  outcome: RunOutcome;
  detail: string;
}

/** `GET /api/demo` (demo mode only; 404 otherwise). */
export interface DemoState {
  situation: string | null;
  situations: string[];
}

/**
 * `GET /api/stations/{id}/history?range=24h`: aligned series, one entry per sample.
 * Times are seconds since epoch (sample start); `null` marks a gap where the Station was not online.
 */
export interface History {
  /** Seconds per sample: 10 (raw samples) or 60 (1-minute means). */
  step: number;
  from: number;
  to: number;
  t: number[];
  /** W */
  input: (number | null)[];
  /** W */
  output: (number | null)[];
  /** % */
  battery: (number | null)[];
}

/** Energy of one local calendar day; `null` when nothing was recorded that day. */
export interface EnergyDay {
  /** YYYY-MM-DD, local */
  day: string;
  inKWh: number | null;
  outKWh: number | null;
  /** kWh per Port id. */
  ports: Record<string, number>;
}

/** `GET /api/stations/{id}/energy?days=7`: oldest first, ending today. */
export interface EnergyDays {
  days: EnergyDay[];
}
