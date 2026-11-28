import { useState } from "react";
import { copy } from "../copy";
import type { Theme } from "../theme";
import { EnergyBars } from "./EnergyBars";
import { HistoryChart } from "./HistoryChart";
import type { HistoryData } from "./useHistory";
import "./history.css";

type Range = "24h" | "7d";

/** The History card: the 24 h Power/battery chart, or the last 7 days' Energy bars. */
export function HistoryCard({ data, theme }: { data: HistoryData; theme: Theme }) {
  const [range, setRange] = useState<Range>("24h");
  const { history, week, failed } = data;
  const ranges: { value: Range; label: string }[] = [
    { value: "24h", label: copy.history.day },
    { value: "7d", label: copy.history.week },
  ];

  let body;
  if (range === "24h") {
    if (history && history.t.length > 0) body = <HistoryChart history={history} theme={theme} />;
    else body = <p className="history-empty">{history ? copy.history.empty : failed ? copy.history.failed : copy.history.loading}</p>;
  } else {
    body = week ? <EnergyBars days={week} /> : <p className="history-empty">{failed ? copy.history.failed : copy.history.loading}</p>;
  }

  return (
    <section className="card history">
      <div className="card-head">
        <h2 className="section-title">{copy.history.title}</h2>
        <div className="segmented" role="radiogroup" aria-label={copy.history.range}>
          {ranges.map((r) => (
            <button
              key={r.value}
              type="button"
              role="radio"
              aria-checked={r.value === range}
              className={r.value === range ? "active" : ""}
              onClick={() => setRange(r.value)}
            >
              {r.label}
            </button>
          ))}
        </div>
      </div>
      {body}
    </section>
  );
}
