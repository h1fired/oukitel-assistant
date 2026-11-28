// REST calls to the backend (`backend/oukitel_assistant/app.py`). Live data goes over /ws instead.
import type { Alert, Automation, AutomationInput, AutomationRun, DemoState, EnergyDays, History } from "./station/types";

/** Where a Cloud Account lives: the vendor cloud has one server per region. */
export const REGIONS = ["EU", "US", "CN"] as const;
export type Region = (typeof REGIONS)[number];

/** Cloud Account credentials as the owner types them; the password goes only to the server. */
export interface CloudAccountInput {
  region: Region;
  email: string;
  password: string;
}

/** The stored Cloud Account as the server shows it: never its password. */
export type CloudAccount = Omit<CloudAccountInput, "password">;

export interface RegisteredStation {
  id: string;
  name: string;
  model: string;
  host: string;
}

export interface AppState {
  onboarded: boolean;
  /** The server runs against the Simulated Station; any Cloud Account login works. */
  demo: boolean;
  stations: RegisteredStation[];
}

/** A Station bound to the Cloud Account (its key stays on the server). */
export interface CloudStation {
  id: string;
  name: string;
  model: string;
}

/** `POST /api/stations/{id}/controls` succeeded: the Station took the change. `confirmed` is false
 * when its Telemetry cannot show it (a setting it reports only to the cloud). */
export interface ControlResult {
  control: string;
  value: unknown;
  confirmed: boolean;
}

/** The owner's settings for one Station (`GET /api/settings`). */
export interface StationSettings {
  id: string;
  name: string;
  model: string;
  /** Battery capacity used by runtime estimates: the owner's, or else the Model's. */
  capacityWh: number;
  modelCapacityWh: number;
  /** Below this % on battery: "Low battery" status and the low-battery Alert. */
  lowBatteryPct: number;
  /** Fetch the cloud-only Readings (temperature, output voltage) every 5 minutes. */
  cloudReadings: boolean;
}

export interface Settings {
  cloudAccount: CloudAccount | null;
  stations: StationSettings[];
}

/** What to change for one Station; fields left out stay. `capacityWh: null` = the Model's. */
export interface StationSettingsChange {
  id: string;
  name?: string;
  capacityWh?: number | null;
  lowBatteryPct?: number;
  cloudReadings?: boolean;
}

/** A failed call. `code` is stable (e.g. "wrong-credentials", "unknown-station"); `message` is the
 * server's English text; `field` names the offending input of an "invalid-setting". */
export class ApiError extends Error {
  constructor(
    readonly code: string,
    message: string,
    readonly field?: string,
  ) {
    super(message);
  }
}

/** How the server refuses a request, always: `{detail: {code, message, field?}}` with an error status. */
interface Refusal {
  detail: { code: string; message: string; field?: string };
}

function isRefusal(data: unknown): data is Refusal {
  const detail = (data as Refusal | null)?.detail;
  return typeof detail?.code === "string";
}

async function call<T>(path: string, init?: { method?: "POST" | "PUT" | "DELETE"; body?: unknown }): Promise<T> {
  let res: Response;
  try {
    res = await fetch(
      path,
      init && {
        method: init.method ?? "POST",
        headers: init.body === undefined ? undefined : { "Content-Type": "application/json" },
        body: init.body === undefined ? undefined : JSON.stringify(init.body),
      },
    );
  } catch {
    throw new ApiError("network", "The dashboard server can't be reached.");
  }
  const data = await res.json().catch(() => null);
  if (!res.ok) {
    if (!isRefusal(data)) throw new ApiError(`http-${res.status}`, ""); // e.g. a proxy error page
    const { code, message, field } = data.detail;
    throw new ApiError(code, message, field);
  }
  return data as T;
}

const stationPath = (stationId: string) => `/api/stations/${encodeURIComponent(stationId)}`;

export const api = {
  app: () => call<AppState>("/api/app"),
  cloudLogin: (body: CloudAccountInput) =>
    call<{ stations: CloudStation[] }>("/api/onboarding/cloud-login", { body }),
  addStation: (body: { stationId: string; name?: string; host?: string }) =>
    call<{ station: RegisteredStation }>("/api/onboarding/station", { body }),
  history: (stationId: string, range = "24h") =>
    call<History>(`/api/stations/${encodeURIComponent(stationId)}/history?range=${range}`),
  energy: (stationId: string, days = 7) => call<EnergyDays>(`/api/stations/${encodeURIComponent(stationId)}/energy?days=${days}`),
  /** Recent Alerts, newest first. */
  alerts: (stationId: string) => call<{ alerts: Alert[] }>(`/api/stations/${encodeURIComponent(stationId)}/alerts`),
  settings: () => call<Settings>("/api/settings"),
  /** All or nothing; an invalid value fails with ApiError "invalid-setting" naming its `field`. */
  saveSettings: (stations: StationSettingsChange[]) => call<Settings>("/api/settings", { method: "PUT", body: { stations } }),
  /** New Cloud Account credentials, checked by logging in; the Station retries with them at once.
   * Fails with "station-not-on-account" when the account doesn't hold the Station. */
  updateCloudAccount: (body: CloudAccountInput) =>
    call<{ cloudAccount: CloudAccount }>("/api/settings/cloud-account", { method: "PUT", body }),
  /** Fails with ApiError "confirmation-required" (409) for an unconfirmed Guarded Control. */
  control: (stationId: string, body: { control: string; value: unknown; confirmed?: boolean }) =>
    call<ControlResult>(`/api/stations/${encodeURIComponent(stationId)}/controls`, { body }),
  automations: (stationId: string) =>
    call<{ paused: boolean; automations: Automation[] }>(`${stationPath(stationId)}/automations`),
  /** Fails with "confirmation-required" (409) for an enabled Automation that can turn a Port off,
   * unless `confirmed`; with "invalid-automation" naming its `field` when something is wrong. */
  createAutomation: (stationId: string, body: AutomationInput & { confirmed?: boolean }) =>
    call<{ automation: Automation }>(`${stationPath(stationId)}/automations`, { body }),
  updateAutomation: (stationId: string, id: number, body: AutomationInput & { confirmed?: boolean }) =>
    call<{ automation: Automation }>(`${stationPath(stationId)}/automations/${id}`, { method: "PUT", body }),
  deleteAutomation: (stationId: string, id: number) =>
    call<null>(`${stationPath(stationId)}/automations/${id}`, { method: "DELETE" }),
  pauseAutomations: (stationId: string, paused: boolean) =>
    call<{ paused: boolean }>(`${stationPath(stationId)}/automations-paused`, { method: "PUT", body: { paused } }),
  /** Recent Automation runs, newest first. */
  automationRuns: (stationId: string) => call<{ runs: AutomationRun[] }>(`${stationPath(stationId)}/automation-runs`),
  /** Demo mode only. */
  demo: () => call<DemoState>("/api/demo"),
  pickSituation: (situation: string) => call<DemoState>("/api/demo/situation", { method: "PUT", body: { situation } }),
};
