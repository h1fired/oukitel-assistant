import { useCallback, useRef, useState } from "react";
import { api, ApiError } from "../api";
import { confirmation, errorText, needsConfirmation, successText, type Confirmation, type ControlValue } from "./controls";
import type { StationSnapshot } from "./types";

export interface Feedback {
  /** Changes with every message, so a repeated text still restarts its timer. */
  id: number;
  tone: "ok" | "error";
  text: string;
}

export interface PendingConfirmation extends Confirmation {
  control: string;
  value: ControlValue;
}

/**
 * Changing Controls from the main screen.
 *
 * `change` sends unguarded changes right away and asks for confirmation (`asking`) before a
 * Guarded Control; `confirm` then sends it with `confirmed: true`. While a change is on its way
 * (the server waits for the Station to report it) its Control is `busy`. Every outcome ends up in
 * `feedback`. The snapshot itself only changes when the Station reports the new value.
 */
export function useControls(station: StationSnapshot | null) {
  const [busy, setBusy] = useState<Record<string, boolean>>({});
  const [asking, setAsking] = useState<PendingConfirmation | null>(null);
  const [feedback, setFeedback] = useState<Feedback | null>(null);
  const seq = useRef(0);
  const current = useRef(station);
  current.current = station;

  const say = useCallback((tone: Feedback["tone"], text: string) => setFeedback({ id: ++seq.current, tone, text }), []);

  const send = useCallback(
    async (control: string, value: ControlValue, confirmed: boolean) => {
      const st = current.current;
      if (!st) return;
      setBusy((b) => ({ ...b, [control]: true }));
      try {
        const res = await api.control(st.id, { control, value, confirmed });
        say("ok", successText(st, control, value, res.confirmed));
      } catch (e) {
        if (e instanceof ApiError && e.code === "confirmation-required" && !confirmed) {
          // The server knows a guard the snapshot did not state; ask with its words.
          setAsking({ ...confirmation(st, control, value), body: e.message || confirmation(st, control, value).body, control, value });
        } else {
          say("error", errorText(e));
        }
      } finally {
        setBusy(({ [control]: _, ...rest }) => rest);
      }
    },
    [say],
  );

  const change = useCallback(
    (control: string, value: ControlValue) => {
      const st = current.current;
      const spec = st?.controls[control];
      if (!st || !spec) return;
      if (needsConfirmation(spec, value)) setAsking({ ...confirmation(st, control, value), control, value });
      else void send(control, value, false);
    },
    [send],
  );

  const confirm = useCallback(() => {
    if (!asking) return;
    setAsking(null);
    void send(asking.control, asking.value, true);
  }, [asking, send]);

  const cancel = useCallback(() => setAsking(null), []);
  const dismiss = useCallback(() => setFeedback(null), []);

  return { change, busy, asking, confirm, cancel, feedback, dismiss };
}
