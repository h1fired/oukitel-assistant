import { useEffect, useState } from "react";
import type { ServerMessage, StationSnapshot } from "./types";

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
 */
export function useStation(): { station: StationSnapshot | null; link: LiveLink } {
  const [stations, setStations] = useState<Record<string, StationSnapshot>>({});
  const [link, setLink] = useState<LiveLink>("connecting");

  useEffect(() => {
    let ws: WebSocket | null = null;
    let retryTimer: number | undefined;
    let attempt = 0;
    let disposed = false;

    const connect = () => {
      window.clearTimeout(retryTimer);
      ws = new WebSocket(liveUrl());
      ws.onopen = () => {
        attempt = 0;
        setLink("live");
      };
      ws.onmessage = (event) => {
        const msg = JSON.parse(event.data as string) as ServerMessage;
        if (msg.type === "snapshot") setStations((prev) => ({ ...prev, [msg.station.id]: msg.station }));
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
  return { station, link };
}
