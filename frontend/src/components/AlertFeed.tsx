import { copy } from "../copy";
import { fmtAgo, fmtClock } from "../format";
import type { Alert } from "../station/types";

const SHOWN = 10;

/** The recent-Alerts feed: what happened, and when. */
export function AlertFeed({ alerts, now }: { alerts: Alert[]; now: number }) {
  return (
    <section className="card feed">
      <h2 className="section-title">{copy.alerts.title}</h2>
      {alerts.length === 0 ? (
        <p className="feed-none">{copy.alerts.none}</p>
      ) : (
        <ul className="feed-list">
          {alerts.slice(0, SHOWN).map((a) => (
            <li key={a.id} className={`sev-${a.severity}${a.active ? " active" : ""}`}>
              <span className="dot" />
              <span className="feed-title">{copy.alerts.kind[a.kind]}</span>
              <span className="feed-time">
                <time dateTime={new Date(a.at).toISOString()} title={new Date(a.at).toLocaleString()}>
                  {fmtClock(a.at, now)}
                </time>
                <span className="feed-meta">
                  {a.endedAt != null ? copy.alerts.ended(fmtClock(a.endedAt, now)) : fmtAgo(a.at, now)}
                </span>
              </span>
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}
