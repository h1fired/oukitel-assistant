import { useEffect, useState } from "react";
import { api } from "../api";
import type { EnergyDay, History } from "../station/types";

const HISTORY_REFRESH_MS = 60_000;
const ENERGY_REFRESH_MS = 30_000;

export interface HistoryData {
  /** The last 24 h; null until the first load. */
  history: History | null;
  /** The last 7 local days, oldest first, ending today; null until the first load. */
  week: EnergyDay[] | null;
  /** The last refresh failed (the previous data, if any, stays). */
  failed: boolean;
}

/**
 * History and daily Energy of a Station over REST, refreshed periodically and whenever the page
 * becomes visible again, so the chart and today's Energy keep up as the day progresses.
 */
export function useHistory(stationId: string | undefined): HistoryData {
  const [history, setHistory] = useState<History | null>(null);
  const [week, setWeek] = useState<EnergyDay[] | null>(null);
  const [failed, setFailed] = useState(false);

  useEffect(() => {
    if (!stationId) return;
    let disposed = false;
    const loadHistory = () =>
      api.history(stationId).then(
        (h) => {
          if (disposed) return;
          setHistory(h);
          setFailed(false);
        },
        () => !disposed && setFailed(true),
      );
    const loadEnergy = () =>
      api.energy(stationId).then(
        (e) => !disposed && setWeek(e.days),
        () => !disposed && setFailed(true),
      );
    const loadAll = () => {
      if (document.visibilityState === "hidden") return;
      loadHistory();
      loadEnergy();
    };

    loadAll();
    const historyTimer = window.setInterval(() => document.visibilityState !== "hidden" && loadHistory(), HISTORY_REFRESH_MS);
    const energyTimer = window.setInterval(() => document.visibilityState !== "hidden" && loadEnergy(), ENERGY_REFRESH_MS);
    document.addEventListener("visibilitychange", loadAll);
    return () => {
      disposed = true;
      window.clearInterval(historyTimer);
      window.clearInterval(energyTimer);
      document.removeEventListener("visibilitychange", loadAll);
    };
  }, [stationId]);

  return { history, week, failed };
}
