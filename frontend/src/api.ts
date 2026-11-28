// REST calls to the backend (`backend/oukitel_assistant/app.py`). Live data goes over /ws instead.
import type { Alert, DemoState, EnergyDays, History } from "./station/types";

export type Region = "EU" | "US" | "CN";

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
  /** The stored Cloud Account; its password never leaves the server. */
  cloudAccount: { region: Region; email: string } | null;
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

/** A failed call. `code` is stable (e.g. "wrong-credentials"); `message` is the server's English text;
 * `field` names the offending input of an "invalid-setting". */
export class ApiError extends Error {
  constructor(
    readonly code: string,
    message: string,
    readonly field?: string,
  ) {
    super(message);
  }
}

async function call<T>(path: string, init?: { method?: "POST" | "PUT"; body: unknown }): Promise<T> {
  let res: Response;
  try {
    res = await fetch(
      path,
      init && { method: init.method ?? "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(init.body) },
    );
  } catch {
    throw new ApiError("network", "The dashboard server can't be reached.");
  }
  const data = await res.json().catch(() => null);
  if (!res.ok) {
    const detail = data?.detail;
    if (detail && typeof detail.code === "string") {
      throw new ApiError(detail.code, String(detail.message ?? ""), typeof detail.field === "string" ? detail.field : undefined);
    }
    throw new ApiError(`http-${res.status}`, "");
  }
  return data as T;
}

export const api = {
  app: () => call<AppState>("/api/app"),
  cloudLogin: (body: { region: Region; email: string; password: string }) =>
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
  updateCloudAccount: (body: { region: Region; email: string; password: string }) =>
    call<{ cloudAccount: { region: Region; email: string } }>("/api/settings/cloud-account", { method: "PUT", body }),
  /** Fails with ApiError "confirmation-required" (409) for an unconfirmed Guarded Control. */
  control: (stationId: string, body: { control: string; value: unknown; confirmed?: boolean }) =>
    call<ControlResult>(`/api/stations/${encodeURIComponent(stationId)}/controls`, { body }),
  /** Demo mode only. */
  demo: () => call<DemoState>("/api/demo"),
  pickSituation: (situation: string) => call<DemoState>("/api/demo/situation", { method: "PUT", body: { situation } }),
};
