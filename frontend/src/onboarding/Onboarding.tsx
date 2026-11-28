import { useState, type FormEvent, type ReactNode } from "react";
import { api, ApiError, type CloudStation, type Region, type RegisteredStation } from "../api";
import { copy } from "../copy";

const t = copy.onboarding;
const REGIONS: Region[] = ["EU", "US", "CN"];

type Step = "account" | "station" | "find" | "name";

function errorText(e: unknown): string {
  if (e instanceof ApiError) return t.errors[e.code] ?? (e.message || t.errors.generic);
  return t.errors.generic;
}

/**
 * First-run wizard: Cloud Account → Station (skipped when there is only one) → find it on the
 * LAN (automatic, or a manual IP address) → friendly name. Calls `onDone` once registered.
 */
export function Onboarding({ demo, onDone }: { demo: boolean; onDone: () => void }) {
  const [step, setStep] = useState<Step>("account");
  const [stations, setStations] = useState<CloudStation[]>([]);
  const [chosen, setChosen] = useState<CloudStation | null>(null);
  const [found, setFound] = useState<RegisteredStation | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const steps: Step[] = stations.length > 1 ? ["account", "station", "find", "name"] : ["account", "find", "name"];

  /** Run one server call, showing progress and any error. Resolves to whether it succeeded. */
  const run = async (work: () => Promise<void>): Promise<boolean> => {
    setBusy(true);
    setError(null);
    try {
      await work();
      return true;
    } catch (e) {
      if (e instanceof ApiError && e.code === "not-logged-in") setStep("account");
      setError(errorText(e));
      return false;
    } finally {
      setBusy(false);
    }
  };

  /** Find `station` on the LAN (or at `host`) and connect; on success ask for its name. */
  const connect = (station: CloudStation, host?: string) => {
    setChosen(station);
    setStep("find");
    return run(async () => {
      const { station: registered } = await api.addStation({ stationId: station.id, host });
      setFound(registered);
      setStep("name");
    });
  };

  const login = async (region: Region, email: string, password: string) => {
    let list: CloudStation[] = [];
    const ok = await run(async () => {
      list = (await api.cloudLogin({ region, email, password })).stations;
    });
    if (!ok) return;
    setStations(list);
    if (list.length === 0) setError(t.noStations);
    else if (list.length > 1) setStep("station");
    else await connect(list[0]);
  };

  const finish = (name: string) =>
    run(async () => {
      if (found && chosen && name.trim() && name.trim() !== found.name) {
        await api.addStation({ stationId: chosen.id, host: found.host, name: name.trim() });
      }
      onDone();
    });

  return (
    <main className="wz-screen">
      <div className="wz-card">
        <div className="wz-brand">{copy.appName}</div>
        <div className="wz-progress" aria-label={t.stepOf(steps.indexOf(step) + 1, steps.length)}>
          {steps.map((s, i) => (
            <span key={s} className={i <= steps.indexOf(step) ? "wz-dot on" : "wz-dot"} />
          ))}
        </div>

        {step === "account" && (
          <AccountStep demo={demo} busy={busy} error={error} onSubmit={login} />
        )}
        {step === "station" && (
          <StationStep
            stations={stations}
            error={error}
            onBack={() => setStep("account")}
            onSubmit={(s) => connect(s)}
          />
        )}
        {step === "find" && chosen && (
          <FindStep
            station={chosen}
            busy={busy}
            error={error}
            onSearch={() => connect(chosen)}
            onManual={(host) => connect(chosen, host)}
            onBack={() => {
              setError(null);
              setStep(stations.length > 1 ? "station" : "account");
            }}
          />
        )}
        {step === "name" && found && <NameStep station={found} busy={busy} error={error} onSubmit={finish} />}
      </div>
    </main>
  );
}

function AccountStep({
  demo,
  busy,
  error,
  onSubmit,
}: {
  demo: boolean;
  busy: boolean;
  error: string | null;
  onSubmit: (region: Region, email: string, password: string) => void;
}) {
  const [region, setRegion] = useState<Region>("EU");
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const submit = (e: FormEvent) => {
    e.preventDefault();
    if (!busy) onSubmit(region, email.trim(), password);
  };
  return (
    <form className="wz-form" onSubmit={submit}>
      <h1 className="wz-title">{t.account.title}</h1>
      <p className="wz-muted">{t.account.intro}</p>
      {demo && <p className="wz-note">{t.account.demoHint}</p>}
      <div className="wz-field">
        <span className="wz-label">{t.account.region}</span>
        <div className="wz-segmented" role="radiogroup" aria-label={t.account.region}>
          {REGIONS.map((r) => (
            <button
              key={r}
              type="button"
              role="radio"
              aria-checked={region === r}
              className={region === r ? "active" : undefined}
              onClick={() => setRegion(r)}
            >
              {t.account.regions[r]}
            </button>
          ))}
        </div>
      </div>
      <Field label={t.account.email}>
        <input className="wz-input" type="email" autoComplete="username" required value={email} onChange={(e) => setEmail(e.target.value)} />
      </Field>
      <Field label={t.account.password}>
        <input
          className="wz-input"
          type="password"
          autoComplete="current-password"
          required
          value={password}
          onChange={(e) => setPassword(e.target.value)}
        />
      </Field>
      <ErrorText error={error} />
      <button type="submit" className="wz-btn wz-primary" disabled={busy}>
        {busy ? t.account.busy : t.account.submit}
      </button>
    </form>
  );
}

function StationStep({
  stations,
  error,
  onBack,
  onSubmit,
}: {
  stations: CloudStation[];
  error: string | null;
  onBack: () => void;
  onSubmit: (station: CloudStation) => void;
}) {
  const [picked, setPicked] = useState<string>(stations[0]?.id ?? "");
  const station = stations.find((s) => s.id === picked);
  return (
    <form
      className="wz-form"
      onSubmit={(e) => {
        e.preventDefault();
        if (station) onSubmit(station);
      }}
    >
      <h1 className="wz-title">{t.station.title}</h1>
      <p className="wz-muted">{t.station.intro}</p>
      <div className="wz-choices" role="radiogroup">
        {stations.map((s) => (
          <label key={s.id} className={s.id === picked ? "wz-choice active" : "wz-choice"}>
            <input type="radio" name="station" value={s.id} checked={s.id === picked} onChange={() => setPicked(s.id)} />
            <span>
              <strong>{s.name}</strong>
              <span className="wz-muted">{s.model}</span>
            </span>
          </label>
        ))}
      </div>
      <ErrorText error={error} />
      <div className="wz-actions">
        <button type="button" className="wz-btn" onClick={onBack}>
          {t.back}
        </button>
        <button type="submit" className="wz-btn wz-primary" disabled={!station}>
          {t.station.submit}
        </button>
      </div>
    </form>
  );
}

function FindStep({
  station,
  busy,
  error,
  onSearch,
  onManual,
  onBack,
}: {
  station: CloudStation;
  busy: boolean;
  error: string | null;
  onSearch: () => void;
  onManual: (host: string) => void;
  onBack: () => void;
}) {
  const [host, setHost] = useState("");
  if (busy && !host) {
    return (
      <div className="wz-form">
        <h1 className="wz-title">{t.find.title}</h1>
        <div className="wz-searching" role="status">
          <span className="wz-spinner" aria-hidden="true" />
          {t.find.searching(station.name)}
        </div>
      </div>
    );
  }
  return (
    <form
      className="wz-form"
      onSubmit={(e) => {
        e.preventDefault();
        if (!busy && host.trim()) onManual(host.trim());
      }}
    >
      <h1 className="wz-title">{t.find.title}</h1>
      <ErrorText error={error} />
      <button
        type="button"
        className="wz-btn"
        onClick={() => {
          setHost("");
          onSearch();
        }}
        disabled={busy}
      >
        {t.find.searchAgain}
      </button>
      <p className="wz-muted">{t.find.manualIntro}</p>
      <Field label={t.find.host}>
        <input
          className="wz-input"
          inputMode="decimal"
          placeholder={t.find.hostPlaceholder}
          required
          value={host}
          onChange={(e) => setHost(e.target.value)}
        />
      </Field>
      <div className="wz-actions">
        <button type="button" className="wz-btn" onClick={onBack} disabled={busy}>
          {t.back}
        </button>
        <button type="submit" className="wz-btn wz-primary" disabled={busy}>
          {busy ? t.find.connecting : t.find.connect}
        </button>
      </div>
    </form>
  );
}

function NameStep({
  station,
  busy,
  error,
  onSubmit,
}: {
  station: RegisteredStation;
  busy: boolean;
  error: string | null;
  onSubmit: (name: string) => void;
}) {
  const [name, setName] = useState(station.name);
  return (
    <form
      className="wz-form"
      onSubmit={(e) => {
        e.preventDefault();
        if (!busy) onSubmit(name);
      }}
    >
      <h1 className="wz-title">{t.name.title}</h1>
      <p className="wz-muted">{t.name.intro(station.host)}</p>
      <Field label={t.name.label}>
        <input className="wz-input" placeholder={t.name.placeholder} maxLength={40} value={name} onChange={(e) => setName(e.target.value)} />
      </Field>
      <ErrorText error={error} />
      <button type="submit" className="wz-btn wz-primary" disabled={busy}>
        {busy ? t.name.busy : t.name.submit}
      </button>
    </form>
  );
}

function Field({ label, children }: { label: string; children: ReactNode }) {
  return (
    <label className="wz-field">
      <span className="wz-label">{label}</span>
      {children}
    </label>
  );
}

function ErrorText({ error }: { error: string | null }) {
  if (!error) return null;
  return (
    <p className="wz-error" role="alert">
      {error}
    </p>
  );
}
