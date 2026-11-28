import { useEffect, useState } from "react";
import { api } from "../api";
import type { Alert, AutomationRun, ServerMessage, StationSnapshot } from "./types";

/** State of the browser's live link to the dashboard server (not the Station's own connection). */
export type LiveLink = "connecting" | "live" | "reconnecting";

const RETRY_MIN_MS = 500;
const RETRY_MAX_MS = 10_000;

function liveUrl(): string {
  const scheme = window.location.protocol === "https:" ? "wss" : "ws";
  return `${scheme}://${window.location.host}/ws`;
}

/**
 * Live Station snapshots over the server's WebSocket.
 *
 * Reconnects automatically with capped exponential backoff, and immediately when the page
 * becomes visible again or the network comes back (laptop wake, server restart). The server
 * sends the full current snapshot on every connect, so nothing needs to be replayed.
 *
 * Alerts and Automation runs arrive over the same socket; their recent feeds are fetched once
 * per Station after every connect to catch up on what happened meanwhile.
 */
export function useStation(): { station: StationSnapshot | null; link: LiveLink; alerts: Alert[]; runs: AutomationRun[] } {
  const [stations, setStations] = useState<Record<string, StationSnapshot>>({});
  const [alerts, setAlerts] = useState<Record<number, Alert>>({});
  const [runs, setRuns] = useState<Record<string, Record<number, AutomationRun>>>({});
  const [link, setLink] = useState<LiveLink>("connecting");

  useEffect(() => {
    let ws: WebSocket | null = null;
    let retryTimer: number | undefined;
    let attempt = 0;
    let disposed = false;
    let feedsFetched = new Set<string>();

    const fetchFeed = (stationId: string) => {
      feedsFetched.add(stationId);
      Promise.all([api.alerts(stationId), api.automationRuns(stationId)]).then(
        ([a, r]) => {
          if (disposed) return;
          setAlerts((prev) => mergeAlerts(prev, a.alerts));
          setRuns((prev) => addRuns(prev, stationId, r.runs));
        },
        () => feedsFetched.delete(stationId), // try again with the next snapshot
      );
    };

    const connect = () => {
      window.clearTimeout(retryTimer);
      ws = new WebSocket(liveUrl());
      ws.onopen = () => {
        attempt = 0;
        feedsFetched = new Set();
        setLink("live");
      };
      ws.onmessage = (event) => {
        const msg = JSON.parse(event.data as string) as ServerMessage;
        if (msg.type === "snapshot") {
          setStations((prev) => ({ ...prev, [msg.station.id]: msg.station }));
          if (!feedsFetched.has(msg.station.id)) fetchFeed(msg.station.id);
        } else if (msg.type === "alert") {
          setAlerts((prev) => mergeAlerts(prev, [msg.alert]));
        } else if (msg.type === "automation-run") {
          setRuns((prev) => addRuns(prev, msg.run.stationId, [msg.run]));
        }
      };
      ws.onclose = () => {
        if (disposed) return;
        setLink("reconnecting");
        const delay = Math.min(RETRY_MAX_MS, RETRY_MIN_MS * 2 ** attempt++);
        retryTimer = window.setTimeout(connect, delay);
      };
    };

    const reconnectNow = () => {
      if (disposed || document.visibilityState === "hidden") return;
      if (ws && (ws.readyState === WebSocket.OPEN || ws.readyState === WebSocket.CONNECTING)) return;
      attempt = 0;
      connect();
    };

    connect();
    window.addEventListener("online", reconnectNow);
    document.addEventListener("visibilitychange", reconnectNow);
    return () => {
      disposed = true;
      window.clearTimeout(retryTimer);
      window.removeEventListener("online", reconnectNow);
      document.removeEventListener("visibilitychange", reconnectNow);
      ws?.close();
    };
  }, []);

  // The UI shows one Station for now; the data is already keyed by Station id.
  const station = Object.values(stations)[0] ?? null;
  const stationAlerts = Object.values(alerts)
    .filter((a) => a.stationId === station?.id)
    .sort((a, b) => b.at - a.at || b.id - a.id);
  const stationRuns = Object.values((station && runs[station.id]) ?? {}).sort((a, b) => b.at - a.at || b.id - a.id);
  return { station, link, alerts: stationAlerts, runs: stationRuns };
}

function addRuns(
  prev: Record<string, Record<number, AutomationRun>>,
  stationId: string,
  incoming: AutomationRun[],
): Record<string, Record<number, AutomationRun>> {
  const mine = { ...prev[stationId] };
  for (const run of incoming) mine[run.id] = run;
  return { ...prev, [stationId]: mine };
}

/** Add or update Alerts by id. An Alert that has ended stays ended, whichever copy arrives last. */
function mergeAlerts(prev: Record<number, Alert>, incoming: Alert[]): Record<number, Alert> {
  const next = { ...prev };
  for (const alert of incoming) {
    const known = next[alert.id];
    next[alert.id] = known && known.endedAt != null && alert.endedAt == null ? known : alert;
  }
  return next;
}
