import { useCallback, useEffect, useState, type FormEvent, type ReactNode } from "react";
import { api, ApiError, type Region, type Settings, type StationSettings } from "../api";
import { Toggle } from "../components/inputs";
import { copy } from "../copy";
import { CAPACITY_WH, changeOf, draftOf, LOW_BATTERY_PCT, NAME_MAX_LEN, validate, type Draft, type Field, type FieldErrors } from "./draft";
import "./settings.css";

const t = copy.settings;
const REGIONS: Region[] = ["EU", "US", "CN"];

function errorText(e: unknown): string {
  if (!(e instanceof ApiError)) return copy.onboarding.errors.generic;
  return t.errors[e.code] ?? copy.onboarding.errors[e.code] ?? (e.message || copy.onboarding.errors.generic);
}

/**
 * The settings panel, over the main screen: the Station's name, battery capacity, low-battery
 * threshold and cloud fetching, and the Cloud Account. Changes apply as soon as they are saved;
 * the main screen shows them with the next snapshot.
 */
export function SettingsPanel({ stationId, onClose }: { stationId: string | undefined; onClose: () => void }) {
  const [settings, setSettings] = useState<Settings | null>(null);
  const [failed, setFailed] = useState(false);

  const load = useCallback(() => {
    setFailed(false);
    api.settings().then(setSettings, () => setFailed(true));
  }, []);
  useEffect(load, [load]);

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => e.key === "Escape" && onClose();
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [onClose]);

  const station = settings && (settings.stations.find((s) => s.id === stationId) ?? settings.stations[0]);

  return (
    <div className="modal-backdrop sheet-backdrop" onClick={onClose}>
      <div className="sheet" role="dialog" aria-modal="true" aria-labelledby="settings-title" onClick={(e) => e.stopPropagation()}>
        <header className="sheet-head">
          <h2 id="settings-title">{t.title}</h2>
          <button type="button" className="icon-btn" aria-label={t.close} title={t.close} onClick={onClose} autoFocus>
            ×
          </button>
        </header>
        {settings ? (
          <>
            {station && <StationForm key={station.id} saved={station} onSaved={setSettings} />}
            <CloudAccountForm account={settings.cloudAccount} onSaved={(cloudAccount) => setSettings({ ...settings, cloudAccount })} />
          </>
        ) : failed ? (
          <div className="sheet-section">
            <p className="wz-error" role="alert">
              {t.loadFailed}
            </p>
            <button type="button" className="btn" onClick={load}>
              {t.retry}
            </button>
          </div>
        ) : (
          <p className="wz-muted sheet-section">{t.loading}</p>
        )}
      </div>
    </div>
  );
}

function StationForm({ saved, onSaved }: { saved: StationSettings; onSaved: (settings: Settings) => void }) {
  const [draft, setDraft] = useState<Draft>(() => draftOf(saved));
  const [serverErrors, setServerErrors] = useState<FieldErrors>({});
  const [touched, setTouched] = useState<Partial<Record<Field, boolean>>>({});
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [done, setDone] = useState(false);

  const errors: FieldErrors = { ...validate(draft), ...serverErrors };
  const valid = Object.keys(validate(draft)).length === 0;
  const change = valid ? changeOf(saved, draft) : null;
  const shown = (field: Field) => (touched[field] || serverErrors[field] ? errors[field] : undefined);

  const edit = (patch: Partial<Draft>) => {
    setDraft((d) => ({ ...d, ...patch }));
    setServerErrors({});
    setError(null);
    setDone(false);
  };
  const touch = (field: Field) => setTouched((s) => ({ ...s, [field]: true }));

  const submit = async (e: FormEvent) => {
    e.preventDefault();
    setTouched({ name: true, capacityWh: true, lowBatteryPct: true });
    if (busy || !valid || !change) return;
    setBusy(true);
    setError(null);
    try {
      const settings = await api.saveSettings([change]);
      const now = settings.stations.find((s) => s.id === saved.id);
      if (now) setDraft(draftOf(now));
      onSaved(settings);
      setDone(true);
    } catch (err) {
      if (err instanceof ApiError && err.code === "invalid-setting" && isField(err.field)) {
        setServerErrors({ [err.field]: err.message });
      } else {
        setError(errorText(err));
      }
    } finally {
      setBusy(false);
    }
  };

  return (
    <form className="sheet-section" onSubmit={submit} noValidate>
      <h3>{t.station}</h3>
      <Row id="set-name" label={t.name} error={shown("name")}>
        <input
          id="set-name"
          className="wz-input"
          value={draft.name}
          maxLength={NAME_MAX_LEN + 10}
          placeholder={t.namePlaceholder}
          aria-invalid={!!shown("name")}
          aria-describedby={shown("name") ? "set-name-error" : undefined}
          onChange={(e) => edit({ name: e.target.value })}
          onBlur={() => touch("name")}
        />
      </Row>
      <Row
        id="set-capacity"
        label={t.capacity}
        hint={t.capacityHint(saved.model, saved.modelCapacityWh)}
        error={shown("capacityWh")}
      >
        <div className="set-inline">
          <NumberInput
            id="set-capacity"
            value={draft.capacityWh}
            unit="Wh"
            range={CAPACITY_WH}
            step={1}
            invalid={!!shown("capacityWh")}
            onChange={(capacityWh) => edit({ capacityWh })}
            onBlur={() => touch("capacityWh")}
          />
          {Number(draft.capacityWh) !== saved.modelCapacityWh && (
            <button type="button" className="link-btn" onClick={() => edit({ capacityWh: String(saved.modelCapacityWh) })}>
              {t.useModelCapacity}
            </button>
          )}
        </div>
      </Row>
      <Row id="set-low" label={t.lowBattery} hint={t.lowBatteryHint} error={shown("lowBatteryPct")}>
        <NumberInput
          id="set-low"
          value={draft.lowBatteryPct}
          unit="%"
          range={LOW_BATTERY_PCT}
          step={1}
          invalid={!!shown("lowBatteryPct")}
          onChange={(lowBatteryPct) => edit({ lowBatteryPct })}
          onBlur={() => touch("lowBatteryPct")}
        />
      </Row>
      <div className="set-switch">
        <div>
          <span className="wz-label" id="set-cloud">
            {t.cloudReadings}
          </span>
          <p className="set-hint">{t.cloudReadingsHint}</p>
        </div>
        <Toggle checked={draft.cloudReadings} label={t.cloudReadings} onChange={(cloudReadings) => edit({ cloudReadings })} />
      </div>
      {error && (
        <p className="wz-error" role="alert">
          {error}
        </p>
      )}
      <div className="set-actions">
        {done && !change && (
          <span className="set-done" role="status">
            {t.saved}
          </span>
        )}
        <button type="submit" className="wz-btn wz-primary" disabled={busy || !change}>
          {busy ? t.saving : t.save}
        </button>
      </div>
    </form>
  );
}

function CloudAccountForm({
  account,
  onSaved,
}: {
  account: Settings["cloudAccount"];
  onSaved: (account: NonNullable<Settings["cloudAccount"]>) => void;
}) {
  const [region, setRegion] = useState<Region>(account?.region ?? "EU");
  const [email, setEmail] = useState(account?.email ?? "");
  const [password, setPassword] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [done, setDone] = useState(false);
  const a = copy.onboarding.account;

  const submit = async (e: FormEvent) => {
    e.preventDefault();
    if (busy || !email.trim() || !password) return;
    setBusy(true);
    setError(null);
    setDone(false);
    try {
      const res = await api.updateCloudAccount({ region, email: email.trim(), password });
      setPassword("");
      setDone(true);
      onSaved(res.cloudAccount);
    } catch (err) {
      setError(errorText(err));
    } finally {
      setBusy(false);
    }
  };

  return (
    <form className="sheet-section" onSubmit={submit}>
      <h3>{t.cloudAccount}</h3>
      <p className="set-hint">
        {account ? t.signedInAs(account.email, a.regions[account.region] ?? account.region) : t.notSignedIn} {t.cloudAccountIntro}
      </p>
      <div className="wz-segmented" role="radiogroup" aria-label={a.region}>
        {REGIONS.map((r) => (
          <button key={r} type="button" role="radio" aria-checked={region === r} className={region === r ? "active" : undefined} onClick={() => setRegion(r)}>
            {a.regions[r]}
          </button>
        ))}
      </div>
      <Row id="set-email" label={a.email}>
        <input
          id="set-email"
          className="wz-input"
          type="email"
          autoComplete="username"
          required
          value={email}
          onChange={(e) => setEmail(e.target.value)}
        />
      </Row>
      <Row id="set-password" label={t.newPassword}>
        <input
          id="set-password"
          className="wz-input"
          type="password"
          autoComplete="current-password"
          required
          value={password}
          onChange={(e) => setPassword(e.target.value)}
        />
      </Row>
      {error && (
        <p className="wz-error" role="alert">
          {error}
        </p>
      )}
      <div className="set-actions">
        {done && (
          <span className="set-done" role="status">
            {t.accountUpdated}
          </span>
        )}
        <button type="submit" className="wz-btn" disabled={busy || !email.trim() || !password}>
          {busy ? t.updatingAccount : t.updateAccount}
        </button>
      </div>
    </form>
  );
}

function Row({ id, label, hint, error, children }: { id: string; label: string; hint?: string; error?: string; children: ReactNode }) {
  return (
    <div className="wz-field">
      <label className="wz-label" htmlFor={id}>
        {label}
      </label>
      {children}
      {error ? (
        <p className="set-error" id={`${id}-error`}>
          {error}
        </p>
      ) : (
        hint && <p className="set-hint">{hint}</p>
      )}
    </div>
  );
}

function NumberInput({
  id,
  value,
  unit,
  range,
  step,
  invalid,
  onChange,
  onBlur,
}: {
  id: string;
  value: string;
  unit: string;
  range: { min: number; max: number };
  step: number;
  invalid: boolean;
  onChange: (value: string) => void;
  onBlur: () => void;
}) {
  return (
    <span className="set-number">
      <input
        id={id}
        className="wz-input"
        type="number"
        inputMode="decimal"
        min={range.min}
        max={range.max}
        step={step}
        value={value}
        aria-invalid={invalid}
        aria-describedby={invalid ? `${id}-error` : undefined}
        onChange={(e) => onChange(e.target.value)}
        onBlur={onBlur}
      />
      <span className="set-unit">{unit}</span>
    </span>
  );
}

function isField(field: string | undefined): field is Field {
  return field === "name" || field === "capacityWh" || field === "lowBatteryPct";
}
