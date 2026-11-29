// What the Automations UI needs to know about a Station, and how it words an Automation.
import { copy } from "../copy";
import type { AutomationAction, AutomationInput, Conditions, Control, StationSnapshot, Trigger } from "../station/types";

const t = copy.automations;

/** A Control an Automation may change: every one except those where every change is guarded
 * (output frequency and voltage — the server refuses them too). */
export interface ActionControl {
  id: string;
  label: string;
  control: Control;
  /** A Port switch (On/Off). */
  isSwitch: boolean;
}

export function actionControls(station: StationSnapshot): ActionControl[] {
  return Object.entries(station.controls)
    .filter(([, c]) => c.guarded !== true)
    .map(([id, control]) => ({ id, label: controlLabel(station, id), control, isSwitch: typeof control.value === "boolean" || isSwitchId(station, id) }));
}

/** Port switches, for the idle trigger. */
export function switchControls(station: StationSnapshot): ActionControl[] {
  return actionControls(station).filter((c) => c.isSwitch);
}

function isSwitchId(station: StationSnapshot, id: string): boolean {
  return station.ports.some((p) => p.control === id);
}

export function controlLabel(station: StationSnapshot, id: string): string {
  const port = station.ports.find((p) => p.control === id);
  if (port) return copy.portGroup[port.kind];
  return copy.controls.labels[id] ?? id;
}

export function valueLabel(action: AutomationAction): string {
  if (typeof action.value === "boolean") return action.value ? t.form.on : t.form.off;
  const options = copy.controls.optionLabels[action.control];
  if (options && typeof action.value === "string") return options[action.value] ?? action.value;
  const unit = copy.controls.units[action.control] ?? "";
  return unit === "%" ? `${action.value}%` : `${action.value}${unit ? ` ${unit}` : ""}`;
}

export function describeTrigger(station: StationSnapshot, trigger: Trigger): string {
  switch (trigger.type) {
    case "time":
      return t.describe.time(trigger.at, daysLabel(trigger.days));
    case "battery":
      return t.describe.battery(trigger.direction, trigger.pct);
    case "mains":
      return t.describe.mains(trigger.event);
    case "idle":
      return t.describe.idle(controlLabel(station, trigger.control), trigger.watts, trigger.minutes);
  }
}

export function describeConditions(c: Conditions): string {
  const parts: string[] = [];
  if (c.source === "battery") parts.push(t.describe.onBattery);
  if (c.source === "mains") parts.push(t.describe.onMains);
  if (c.batteryBelow != null) parts.push(t.describe.below(c.batteryBelow));
  if (c.batteryAbove != null) parts.push(t.describe.above(c.batteryAbove));
  if (c.window) parts.push(t.describe.between(c.window.from, c.window.to));
  if (c.days?.length) parts.push(daysLabel(c.days));
  return parts.join(", ");
}

export function describeActions(station: StationSnapshot, actions: AutomationAction[]): string {
  return actions.map((a) => `${controlLabel(station, a.control)} ${valueLabel(a)}`).join(", ");
}

export function daysLabel(days: number[] | undefined): string {
  if (!days || days.length === 0 || days.length === 7) return t.describe.everyDay;
  return days.map((d) => t.days[d]).join(", ");
}

/** A ready-made Automation (or pair) the owner can start from. */
export interface Template {
  key: string;
  title: string;
  hint: string;
  /** Opens the editor with this prefilled. */
  draft?: AutomationInput;
  /** Created straight away (no Port is turned off, so nothing to confirm). */
  pair?: AutomationInput[];
}

export function templates(station: StationSnapshot): Template[] {
  const has = (id: string) => id in station.controls;
  const list: Template[] = [];
  if (has("acChargingSpeed")) {
    list.push({
      key: "night-charging",
      title: t.template.nightCharging,
      hint: t.template.nightChargingHint,
      pair: [
        rule(t.template.nightFast, { type: "time", at: "23:00" }, [{ control: "acChargingSpeed", value: 100 }]),
        rule(t.template.daySlow, { type: "time", at: "07:00" }, [{ control: "acChargingSpeed", value: 30 }]),
      ],
    });
  }
  const sacrificial = has("dcPort") ? "dcPort" : switchControls(station)[0]?.id;
  if (sacrificial) {
    list.push({
      key: "save-on-outage",
      title: t.template.saveOnOutage,
      hint: t.template.saveOnOutageHint,
      draft: rule(t.template.saveOnOutage, { type: "battery", direction: "below", pct: 30 }, [{ control: sacrificial, value: false }], {
        source: "battery",
      }),
    });
    list.push({
      key: "output-schedule",
      title: t.template.outputSchedule,
      hint: t.template.outputScheduleHint,
      draft: rule(t.template.outputSchedule, { type: "time", at: "23:00" }, [{ control: sacrificial, value: false }]),
    });
  }
  for (const sw of switchControls(station)) {
    const title = t.template.idleOff(sw.label);
    list.push({
      key: `idle-${sw.id}`,
      title,
      hint: t.template.idleOffHint,
      draft: { ...rule(title, { type: "idle", control: sw.id, watts: 2, minutes: 20 }, [{ control: sw.id, value: false }]), enabled: false },
    });
  }
  return list;
}

export function blankDraft(station: StationSnapshot): AutomationInput {
  const first = actionControls(station)[0];
  return rule("", { type: "time", at: "23:00" }, first ? [defaultAction(first)] : []);
}

export function defaultAction(c: ActionControl): AutomationAction {
  if (c.isSwitch) return { control: c.id, value: false };
  if (c.control.options?.length) return { control: c.id, value: c.control.options[0] };
  return { control: c.id, value: c.control.max ?? 100 };
}

function rule(name: string, trigger: Trigger, actions: AutomationAction[], conditions: Conditions = {}): AutomationInput {
  return { name, enabled: true, trigger, conditions, actions };
}
