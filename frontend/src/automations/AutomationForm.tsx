import { useState, type FormEvent } from "react";
import { Segmented, Toggle } from "../components/inputs";
import { copy } from "../copy";
import type { AutomationAction, AutomationInput, Conditions, StationSnapshot, Trigger } from "../station/types";
import { actionControls, defaultAction, switchControls, type ActionControl } from "./model";

const t = copy.automations;
const f = t.form;

/** A field the server refused, e.g. `{field: "trigger.at", message}`. */
export interface FieldError {
  field: string;
  message: string;
}

type TriggerType = Trigger["type"];

function defaultTrigger(type: TriggerType, station: StationSnapshot): Trigger {
  switch (type) {
    case "time":
      return { type, at: "23:00" };
    case "battery":
      return { type, direction: "below", pct: 30 };
    case "mains":
      return { type, event: "lost" };
    case "idle":
      return { type, control: switchControls(station)[0]?.id ?? "acPort", watts: 2, minutes: 20 };
  }
}

/** Editor for one Automation: trigger → conditions → actions. The server validates on save and
 * names the offending field, which is shown next to its section. */
export function AutomationForm({
  station,
  initial,
  busy,
  fieldError,
  onSave,
  onCancel,
}: {
  station: StationSnapshot;
  initial: AutomationInput;
  busy: boolean;
  fieldError: FieldError | null;
  onSave: (draft: AutomationInput) => void;
  onCancel: () => void;
}) {
  const [draft, setDraft] = useState<AutomationInput>(initial);
  const controls = actionControls(station);
  const switches = switchControls(station);
  const errorFor = (prefix: string) => (fieldError && (fieldError.field === prefix || fieldError.field.startsWith(`${prefix}.`)) ? fieldError.message : null);

  const setTrigger = (trigger: Trigger) => setDraft((d) => ({ ...d, trigger }));
  const setConditions = (patch: Partial<Conditions>) =>
    setDraft((d) => {
      const next: Conditions = { ...d.conditions, ...patch };
      for (const key of Object.keys(next) as (keyof Conditions)[]) if (next[key] === undefined) delete next[key];
      return { ...d, conditions: next };
    });
  const setAction = (i: number, action: AutomationAction) =>
    setDraft((d) => ({ ...d, actions: d.actions.map((a, j) => (j === i ? action : a)) }));

  const submit = (e: FormEvent) => {
    e.preventDefault();
    if (!busy) onSave({ ...draft, name: draft.name.trim() });
  };

  const tr = draft.trigger;
  const c = draft.conditions;

  return (
    <form className="sheet-section auto-form" onSubmit={submit} noValidate>
      <div className="wz-field">
        <label className="wz-label" htmlFor="auto-name">
          {f.name}
        </label>
        <input id="auto-name" className="wz-input" value={draft.name} maxLength={60} onChange={(e) => setDraft({ ...draft, name: e.target.value })} />
        <FieldMessage message={errorFor("name")} />
      </div>

      <fieldset className="auto-group">
        <legend className="wz-label">{f.when}</legend>
        <Segmented<TriggerType>
          label={f.when}
          value={tr.type}
          options={(Object.keys(f.triggerTypes) as TriggerType[])
            .filter((type) => type !== "idle" || switches.length > 0)
            .map((type) => ({ value: type, label: f.triggerTypes[type] }))}
          onChange={(type) => setTrigger(defaultTrigger(type, station))}
        />
        {tr.type === "time" && (
          <div className="auto-line">
            <span>{f.at}</span>
            <input type="time" className="wz-input auto-time" value={tr.at} required onChange={(e) => setTrigger({ ...tr, at: e.target.value })} />
            <Days value={tr.days ?? []} onChange={(days) => setTrigger({ ...tr, days })} />
          </div>
        )}
        {tr.type === "battery" && (
          <div className="auto-line">
            <span>{copy.history.battery}</span>
            <select className="wz-input auto-select" value={tr.direction} onChange={(e) => setTrigger({ ...tr, direction: e.target.value as "below" | "above" })}>
              <option value="below">{f.direction.below}</option>
              <option value="above">{f.direction.above}</option>
            </select>
            <NumberField value={tr.pct} unit="%" min={0} max={100} onChange={(pct) => setTrigger({ ...tr, pct: pct ?? 0 })} />
          </div>
        )}
        {tr.type === "mains" && (
          <div className="auto-line">
            <span>{copy.flow.grid}</span>
            <select className="wz-input auto-select" value={tr.event} onChange={(e) => setTrigger({ ...tr, event: e.target.value as "lost" | "restored" })}>
              <option value="lost">{f.mainsEvent.lost}</option>
              <option value="restored">{f.mainsEvent.restored}</option>
            </select>
          </div>
        )}
        {tr.type === "idle" && (
          <div className="auto-line">
            <select className="wz-input auto-select" aria-label={f.idlePort} value={tr.control} onChange={(e) => setTrigger({ ...tr, control: e.target.value })}>
              {switches.map((s) => (
                <option key={s.id} value={s.id}>
                  {s.label}
                </option>
              ))}
            </select>
            <span>{f.idleUnder}</span>
            <NumberField value={tr.watts} unit="W" min={0} max={100} onChange={(watts) => setTrigger({ ...tr, watts: watts ?? 0 })} />
            <span>{f.idleFor}</span>
            <NumberField value={tr.minutes} unit={f.minutes} min={1} max={1440} onChange={(minutes) => setTrigger({ ...tr, minutes: minutes ?? 0 })} />
          </div>
        )}
        <FieldMessage message={errorFor("trigger")} />
      </fieldset>

      <fieldset className="auto-group">
        <legend className="wz-label">{f.onlyIf}</legend>
        <div className="auto-line">
          <select
            className="wz-input auto-select"
            aria-label={f.onlyIf}
            value={c.source ?? "any"}
            onChange={(e) => setConditions({ source: e.target.value === "any" ? undefined : (e.target.value as "battery" | "mains") })}
          >
            <option value="any">{f.source.any}</option>
            <option value="battery">{f.source.battery}</option>
            <option value="mains">{f.source.mains}</option>
          </select>
        </div>
        <div className="auto-line">
          <span>{f.batteryBelow}</span>
          <NumberField value={c.batteryBelow} unit="%" min={0} max={100} optional onChange={(batteryBelow) => setConditions({ batteryBelow })} />
          <span>{f.batteryAbove}</span>
          <NumberField value={c.batteryAbove} unit="%" min={0} max={100} optional onChange={(batteryAbove) => setConditions({ batteryAbove })} />
        </div>
        <div className="auto-line">
          <span>{f.window}</span>
          <input
            type="time"
            className="wz-input auto-time"
            aria-label={f.window}
            value={c.window?.from ?? ""}
            onChange={(e) => setConditions({ window: e.target.value ? { from: e.target.value, to: c.window?.to ?? "07:00" } : undefined })}
          />
          <span>{f.windowTo}</span>
          <input
            type="time"
            className="wz-input auto-time"
            aria-label={f.windowTo}
            value={c.window?.to ?? ""}
            disabled={!c.window}
            onChange={(e) => c.window && setConditions({ window: { from: c.window.from, to: e.target.value || c.window.to } })}
          />
        </div>
        <div className="auto-line">
          <span>{f.days}</span>
          <Days value={c.days ?? []} onChange={(days) => setConditions({ days: days.length ? days : undefined })} />
        </div>
        <FieldMessage message={errorFor("conditions")} />
      </fieldset>

      <fieldset className="auto-group">
        <legend className="wz-label">{f.then}</legend>
        {draft.actions.map((action, i) => (
          <div className="auto-line" key={i}>
            <select
              className="wz-input auto-select"
              aria-label={f.then}
              value={action.control}
              onChange={(e) => {
                const next = controls.find((x) => x.id === e.target.value);
                if (next) setAction(i, defaultAction(next));
              }}
            >
              {controls.map((x) => (
                <option key={x.id} value={x.id}>
                  {x.label}
                </option>
              ))}
            </select>
            <ValueField control={controls.find((x) => x.id === action.control)} action={action} onChange={(a) => setAction(i, a)} />
            {draft.actions.length > 1 && (
              <button type="button" className="link-btn danger" onClick={() => setDraft({ ...draft, actions: draft.actions.filter((_, j) => j !== i) })}>
                {f.removeAction}
              </button>
            )}
          </div>
        ))}
        {draft.actions.length < 5 && controls.length > 0 && (
          <button type="button" className="link-btn" onClick={() => setDraft({ ...draft, actions: [...draft.actions, defaultAction(controls[0])] })}>
            {f.addAction}
          </button>
        )}
        <FieldMessage message={errorFor("actions")} />
      </fieldset>

      <div className="set-switch">
        <span className="wz-label">{f.enabled}</span>
        <Toggle checked={draft.enabled} label={f.enabled} onChange={(enabled) => setDraft({ ...draft, enabled })} />
      </div>

      <div className="set-actions">
        <button type="button" className="wz-btn" onClick={onCancel}>
          {f.cancel}
        </button>
        <button type="submit" className="wz-btn wz-primary" disabled={busy}>
          {busy ? f.saving : f.save}
        </button>
      </div>
    </form>
  );
}

function FieldMessage({ message }: { message: string | null }) {
  return message ? (
    <p className="set-error" role="alert">
      {message}
    </p>
  ) : null;
}

function Days({ value, onChange }: { value: number[]; onChange: (days: number[]) => void }) {
  return (
    <span className="auto-days" role="group" aria-label={f.days}>
      {t.days.map((label, d) => {
        const on = value.includes(d);
        return (
          <button
            key={label}
            type="button"
            className={on ? "active" : ""}
            aria-pressed={on}
            onClick={() => onChange(on ? value.filter((x) => x !== d) : [...value, d].sort())}
          >
            {label}
          </button>
        );
      })}
    </span>
  );
}

function NumberField({
  value,
  unit,
  min,
  max,
  optional,
  onChange,
}: {
  value: number | undefined;
  unit: string;
  min: number;
  max: number;
  optional?: boolean;
  onChange: (value: number | undefined) => void;
}) {
  return (
    <span className="set-number auto-number">
      <input
        className="wz-input"
        type="number"
        inputMode="decimal"
        min={min}
        max={max}
        value={value ?? ""}
        placeholder={optional ? "–" : undefined}
        onChange={(e) => onChange(e.target.value === "" ? undefined : Number(e.target.value))}
      />
      <span className="set-unit">{unit}</span>
    </span>
  );
}

function ValueField({ control, action, onChange }: { control: ActionControl | undefined; action: AutomationAction; onChange: (a: AutomationAction) => void }) {
  if (!control) return null;
  if (control.isSwitch) {
    return (
      <Segmented<string>
        label={control.label}
        value={action.value === true ? "on" : "off"}
        options={[
          { value: "on", label: f.on },
          { value: "off", label: f.off },
        ]}
        onChange={(v) => onChange({ ...action, value: v === "on" })}
      />
    );
  }
  if (control.control.options?.length) {
    const labels = copy.controls.optionLabels[control.id] ?? {};
    return (
      <select className="wz-input auto-select" aria-label={control.label} value={String(action.value)} onChange={(e) => {
        const option = control.control.options?.find((o) => String(o) === e.target.value);
        if (option !== undefined) onChange({ ...action, value: option });
      }}>
        {control.control.options.map((o) => (
          <option key={String(o)} value={String(o)}>
            {labels[String(o)] ?? String(o)}
          </option>
        ))}
      </select>
    );
  }
  return (
    <NumberField
      value={typeof action.value === "number" ? action.value : undefined}
      unit={copy.controls.units[control.id] ?? ""}
      min={control.control.min ?? 0}
      max={control.control.max ?? 100}
      onChange={(v) => onChange({ ...action, value: v ?? control.control.min ?? 0 })}
    />
  );
}
