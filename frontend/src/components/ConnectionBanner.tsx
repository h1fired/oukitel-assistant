import { useState, type FormEvent } from "react";
import { api, ApiError, type Region } from "../api";
import { copy } from "../copy";
import { fmtAgo } from "../format";
import type { StationSnapshot } from "../station/types";
import type { LiveLink } from "../station/useStation";
import { needsLogin, retryLabel } from "../station/view";

const t = copy.connection;

/**
 * Why the numbers on screen are not live, while the Station's link is not healthy: connecting,
 * offline (with the retry countdown), stale (connected but silent), or sign-in needed (with the
 * sign-in form). Renders nothing while the Station is online, so it goes away by itself.
 */
export function ConnectionBanner({ link, station, now }: { link: LiveLink; station: StationSnapshot | null; now: number }) {
  if (link !== "live" || !station || station.connection === "online") return null;

  if (needsLogin(station)) {
    return (
      <section className="conn-banner tone-low" role="alert">
        <strong>{t.reloginTitle}</strong>
        <p>{t.reloginBody}</p>
        <ReloginForm />
      </section>
    );
  }
  if (station.connection === "stale") {
    const ago = station.lastUpdate > 0 ? fmtAgo(station.lastUpdate, now) : "";
    return (
      <section className="conn-banner tone-stale" role="status">
        <strong>{t.staleTitle}</strong>
        {ago && <p>{t.staleBody(ago)}</p>}
      </section>
    );
  }
  const connecting = station.reconnect?.phase === "connecting";
  return (
    <section className="conn-banner tone-stale" role="status">
      <strong>{connecting ? t.connectingTitle : t.offlineTitle}</strong>
      {!connecting && (
        <>
          <p className="conn-retry">{retryLabel(station, now)}</p>
          <p>{t.offlineBody}</p>
        </>
      )}
    </section>
  );
}

const REGIONS: Region[] = ["EU", "US", "CN"];

/** Re-enter the Cloud Account credentials; the server checks them and the Station reconnects. */
function ReloginForm() {
  const [region, setRegion] = useState<Region>("EU");
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [done, setDone] = useState(false);
  const errors = copy.onboarding.errors;

  const submit = async (e: FormEvent) => {
    e.preventDefault();
    if (busy) return;
    setBusy(true);
    setError(null);
    try {
      await api.updateCloudAccount({ region, email: email.trim(), password });
      setDone(true);
    } catch (err) {
      setError(err instanceof ApiError ? (errors[err.code] ?? (err.message || errors.generic)) : errors.generic);
    } finally {
      setBusy(false);
    }
  };

  if (done) return <p className="conn-done">{t.reloginDone}</p>;

  const a = copy.onboarding.account;
  return (
    <form className="conn-form" onSubmit={submit}>
      <div className="wz-segmented" role="radiogroup" aria-label={a.region}>
        {REGIONS.map((r) => (
          <button key={r} type="button" role="radio" aria-checked={region === r} className={region === r ? "active" : undefined} onClick={() => setRegion(r)}>
            {a.regions[r]}
          </button>
        ))}
      </div>
      <input
        className="wz-input"
        type="email"
        autoComplete="username"
        placeholder={a.email}
        aria-label={a.email}
        required
        value={email}
        onChange={(e) => setEmail(e.target.value)}
      />
      <input
        className="wz-input"
        type="password"
        autoComplete="current-password"
        placeholder={a.password}
        aria-label={a.password}
        required
        value={password}
        onChange={(e) => setPassword(e.target.value)}
      />
      {error && (
        <p className="wz-error" role="alert">
          {error}
        </p>
      )}
      <button type="submit" className="wz-btn wz-primary" disabled={busy}>
        {busy ? t.reloginBusy : t.reloginSubmit}
      </button>
    </form>
  );
}
