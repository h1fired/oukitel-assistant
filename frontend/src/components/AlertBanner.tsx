import { copy } from "../copy";
import { fmtAgo, fmtClock } from "../format";
import type { Alert, Severity } from "../station/types";

const RANK: Record<Severity, number> = { critical: 0, warning: 1, info: 2 };

/** The Alerts whose situation is still going on, most severe first, severity-coloured. */
export function AlertBanner({ alerts, now }: { alerts: Alert[]; now: number }) {
  const active = alerts.filter((a) => a.active).sort((a, b) => RANK[a.severity] - RANK[b.severity] || b.at - a.at);
  if (active.length === 0) return null;
  return (
    <section className="banners" role="alert">
      {active.map((a) => (
        <div key={a.id} className={`banner sev-${a.severity}`}>
          <strong>{copy.alerts.kind[a.kind]}</strong>
          <span>
            {copy.alerts.since(fmtClock(a.at, now))} · {fmtAgo(a.at, now)}
          </span>
        </div>
      ))}
    </section>
  );
}
