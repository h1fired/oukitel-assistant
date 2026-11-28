import { copy } from "../copy";
import { fmtAgo, fmtClock } from "../format";
import type { Alert, AutomationRun } from "../station/types";

const SHOWN = 10;

type Event = { kind: "alert"; at: number; alert: Alert } | { kind: "run"; at: number; run: AutomationRun };

/** Recent events: Alerts (what happened to the Station) and Automation runs (what the dashboard
 * did), newest first. */
export function AlertFeed({ alerts, runs, now }: { alerts: Alert[]; runs: AutomationRun[]; now: number }) {
  const events: Event[] = [
    ...alerts.map((alert): Event => ({ kind: "alert", at: alert.at, alert })),
    ...runs.map((run): Event => ({ kind: "run", at: run.at, run })),
  ].sort((a, b) => b.at - a.at);

  return (
    <section className="card feed">
      <h2 className="section-title">{copy.events.title}</h2>
      {events.length === 0 ? (
        <p className="feed-none">{copy.events.none}</p>
      ) : (
        <ul className="feed-list">
          {events.slice(0, SHOWN).map((e) =>
            e.kind === "alert" ? (
              <li key={`a${e.alert.id}`} className={`sev-${e.alert.severity}${e.alert.active ? " active" : ""}`}>
                <span className="dot" />
                <span className="feed-title">{copy.alerts.kind[e.alert.kind]}</span>
                <Time at={e.at} now={now} meta={e.alert.endedAt != null ? copy.alerts.ended(fmtClock(e.alert.endedAt, now)) : fmtAgo(e.at, now)} />
              </li>
            ) : (
              <li key={`r${e.run.id}`} className={`run run-${e.run.outcome}`}>
                <span className="dot" />
                <span className="feed-title">
                  <span className="feed-tag">{copy.events.automation}</span>
                  {e.run.name} {copy.automations.run[e.run.outcome]}
                  {e.run.detail && <span className="feed-detail">{e.run.detail}</span>}
                </span>
                <Time at={e.at} now={now} meta={fmtAgo(e.at, now)} />
              </li>
            ),
          )}
        </ul>
      )}
    </section>
  );
}

function Time({ at, now, meta }: { at: number; now: number; meta: string }) {
  return (
    <span className="feed-time">
      <time dateTime={new Date(at).toISOString()} title={new Date(at).toLocaleString()}>
        {fmtClock(at, now)}
      </time>
      <span className="feed-meta">{meta}</span>
    </span>
  );
}
