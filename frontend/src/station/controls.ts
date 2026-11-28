// How Controls read on screen: labels, confirmation and feedback text. The Guarded Control rule is
// the server's: the snapshot says which changes need confirmation, and the server refuses them
// without `confirmed` (409). The UI asks first so it never has to.
import { ApiError } from "../api";
import { copy } from "../copy";
import { fmtW } from "../format";
import type { Control, Port, StationSnapshot } from "./types";

export type ControlValue = boolean | number | string;

export interface Confirmation {
  title: string;
  body: string;
  confirmLabel: string;
}

/** The Ports a switch Control powers (several when one switch covers a group). */
export function portsSwitchedBy(station: StationSnapshot, id: string): Port[] {
  return station.ports.filter((p) => p.control === id);
}

/** The Station settings, i.e. every Control that is not a Port switch, in the server's order. */
export function settingControls(station: StationSnapshot): [string, Control][] {
  const switches = new Set(station.ports.map((p) => p.control));
  return Object.entries(station.controls).filter(([id]) => !switches.has(id));
}

function controlName(station: StationSnapshot, id: string): string {
  const ports = portsSwitchedBy(station, id);
  if (ports.length > 0) return ports.map((p) => p.label).join(" and ");
  return copy.controls.labels[id] ?? id;
}

/** "60 Hz", "230 V", "80%", "Flash". */
export function valueLabel(id: string, value: ControlValue): string {
  const named = copy.controls.optionLabels[id]?.[String(value)];
  if (named) return named;
  const unit = copy.controls.units[id];
  if (!unit) return String(value);
  return unit === "%" ? `${value}%` : `${value} ${unit}`;
}

/** Whether changing to `value` needs confirmation, as the snapshot states it. */
export function needsConfirmation(control: Control, value: ControlValue): boolean {
  const { guarded } = control;
  return guarded === true || (Array.isArray(guarded) && guarded.includes(value));
}

/** What the confirmation modal says: what loses power and how much it draws, or what may be harmed. */
export function confirmation(station: StationSnapshot, id: string, value: ControlValue): Confirmation {
  const ports = portsSwitchedBy(station, id);
  if (ports.length > 0) {
    const names = controlName(station, id);
    const drawing = ports.reduce((sum, p) => sum + (p.on ? p.watts : 0), 0);
    const live = station.connection === "online";
    return {
      title: copy.controls.portOff.title(names),
      body: copy.controls.portOff.body(names, live && drawing > 0 ? fmtW(drawing) : null),
      confirmLabel: copy.controls.portOff.confirm,
    };
  }
  const current = station.controls[id]?.value;
  return {
    title: copy.controls.acOutput.title,
    body: copy.controls.acOutput.body(
      controlName(station, id).toLowerCase(),
      valueLabel(id, value),
      current == null ? null : valueLabel(id, current),
    ),
    confirmLabel: copy.controls.acOutput.confirm,
  };
}

export function successText(station: StationSnapshot, id: string, value: ControlValue, confirmed: boolean): string {
  const name = controlName(station, id);
  if (typeof value === "boolean") return value ? copy.controls.turnedOn(name) : copy.controls.turnedOff(name);
  if (!confirmed) return copy.controls.sentUnconfirmed(name, valueLabel(id, value));
  return copy.controls.set(name, valueLabel(id, value));
}

export function errorText(error: unknown): string {
  const e = error instanceof ApiError ? error : null;
  const reason = (e && copy.controls.errors[e.code]) || e?.message || copy.controls.errors.generic;
  return copy.controls.failed(reason);
}
