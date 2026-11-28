// The settings form's draft for one Station: validation (mirroring the server's) and the change
// to send. The server checks again (`backend/oukitel_assistant/settings_api.py`); keep the limits
// in step with it.
import type { StationSettings, StationSettingsChange } from "../api";
import { copy } from "../copy";

export const NAME_MAX_LEN = 40;
export const CAPACITY_WH = { min: 50, max: 20000 };
export const LOW_BATTERY_PCT = { min: 5, max: 50 };

/** Number inputs are kept as typed, so a half-typed value can be shown and corrected. */
export interface Draft {
  name: string;
  capacityWh: string;
  lowBatteryPct: string;
  cloudReadings: boolean;
}

export type Field = "name" | "capacityWh" | "lowBatteryPct";
export type FieldErrors = Partial<Record<Field, string>>;

export function draftOf(saved: StationSettings): Draft {
  return {
    name: saved.name,
    capacityWh: String(saved.capacityWh),
    lowBatteryPct: String(saved.lowBatteryPct),
    cloudReadings: saved.cloudReadings,
  };
}

const t = copy.settings.invalid;

export function validate(draft: Draft): FieldErrors {
  const errors: FieldErrors = {};
  const name = draft.name.trim();
  if (!name) errors.name = t.nameEmpty;
  else if (name.length > NAME_MAX_LEN) errors.name = t.nameLong(NAME_MAX_LEN);
  if (!within(draft.capacityWh, CAPACITY_WH)) errors.capacityWh = t.range(CAPACITY_WH.min, CAPACITY_WH.max, "Wh");
  if (!within(draft.lowBatteryPct, LOW_BATTERY_PCT)) errors.lowBatteryPct = t.range(LOW_BATTERY_PCT.min, LOW_BATTERY_PCT.max, "%");
  return errors;
}

/** Only what differs from `saved`; null when nothing does. Assumes the draft is valid. A capacity
 * equal to the Model's goes back to following the Model. */
export function changeOf(saved: StationSettings, draft: Draft): StationSettingsChange | null {
  const change: StationSettingsChange = { id: saved.id };
  const name = draft.name.trim();
  if (name !== saved.name) change.name = name;
  const capacity = Number(draft.capacityWh);
  if (capacity !== saved.capacityWh) change.capacityWh = capacity === saved.modelCapacityWh ? null : capacity;
  const pct = Number(draft.lowBatteryPct);
  if (pct !== saved.lowBatteryPct) change.lowBatteryPct = pct;
  if (draft.cloudReadings !== saved.cloudReadings) change.cloudReadings = draft.cloudReadings;
  return Object.keys(change).length > 1 ? change : null;
}

function within(text: string, range: { min: number; max: number }): boolean {
  if (text.trim() === "") return false;
  const n = Number(text);
  return Number.isFinite(n) && n >= range.min && n <= range.max;
}
