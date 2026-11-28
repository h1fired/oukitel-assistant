import { useEffect, useState } from "react";
import { copy } from "../copy";
import { settingControls, valueLabel, type ControlValue } from "../station/controls";
import type { Control, StationSnapshot } from "../station/types";
import { Segmented } from "./inputs";

// Up to this many options show as a segmented control; more as a select.
const MAX_SEGMENTS = 4;

/** The Station settings card: every Control of the Model that is not a Port switch. */
export function StationSettings({
  station,
  enabled,
  busy,
  onChange,
}: {
  station: StationSnapshot;
  enabled: boolean;
  busy: Record<string, boolean>;
  onChange: (control: string, value: ControlValue) => void;
}) {
  const settings = settingControls(station);
  if (settings.length === 0) return null;
  return (
    <section className="card settings">
      <h2 className="card-title">{copy.controls.settings}</h2>
      {settings.map(([id, control]) => (
        <div key={id} className={`setting${busy[id] ? " busy" : ""}`}>
          <span className="setting-label" id={`setting-${id}`}>
            {copy.controls.labels[id] ?? id}
          </span>
          <SettingInput id={id} control={control} disabled={!enabled || !!busy[id]} onChange={(v) => onChange(id, v)} />
        </div>
      ))}
    </section>
  );
}

function SettingInput({
  id,
  control,
  disabled,
  onChange,
}: {
  id: string;
  control: Control;
  disabled: boolean;
  onChange: (value: ControlValue) => void;
}) {
  const label = copy.controls.labels[id] ?? id;
  if (control.options) {
    const value = control.value as number | string | null;
    const options = control.options.map((o) => ({ value: o, label: valueLabel(id, o) }));
    if (options.length <= MAX_SEGMENTS) {
      return <Segmented label={label} value={value} options={options} onChange={onChange} disabled={disabled} />;
    }
    return (
      <select
        className="setting-select"
        aria-labelledby={`setting-${id}`}
        value={value == null ? "" : String(value)}
        disabled={disabled}
        onChange={(e) => {
          const picked = options.find((o) => String(o.value) === e.target.value);
          if (picked) onChange(picked.value);
        }}
      >
        {value == null && <option value="">{copy.controls.unknown}</option>}
        {options.map((o) => (
          <option key={String(o.value)} value={String(o.value)}>
            {o.label}
          </option>
        ))}
      </select>
    );
  }
  if (control.min != null && control.max != null) {
    return <RangeInput id={id} control={control} disabled={disabled} onChange={onChange} />;
  }
  return null;
}

/** A slider that sends its value once it is let go, not on every step. While the change is on its
 * way it keeps showing the value sent; afterwards it shows what the Station reports. */
function RangeInput({
  id,
  control,
  disabled,
  onChange,
}: {
  id: string;
  control: Control;
  disabled: boolean;
  onChange: (value: number) => void;
}) {
  const [draft, setDraft] = useState<number | null>(null);
  const [sent, setSent] = useState<number | null>(null);
  useEffect(() => {
    if (!disabled) setSent(null);
  }, [disabled]);
  const current = typeof control.value === "number" ? control.value : null;
  const shown = draft ?? sent ?? current;
  const commit = () => {
    if (draft != null && draft !== current) {
      setSent(draft);
      onChange(draft);
    }
    setDraft(null);
  };
  return (
    <div className="setting-range">
      <input
        type="range"
        aria-labelledby={`setting-${id}`}
        min={control.min}
        max={control.max}
        step={control.step ?? 1}
        value={shown ?? control.max}
        disabled={disabled}
        onChange={(e) => setDraft(Number(e.target.value))}
        onPointerUp={commit}
        onKeyUp={commit}
        onBlur={commit}
      />
      <span className="setting-value">{shown == null ? copy.controls.unknown : valueLabel(id, shown)}</span>
    </div>
  );
}
