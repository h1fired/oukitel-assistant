import { useEffect } from "react";
import { copy } from "../copy";
import type { Feedback } from "../station/useControls";

const SHOW_MS = { ok: 4000, error: 12000 };

/** The outcome of the last Control change; errors stay longer and are announced assertively. */
export function FeedbackToast({ feedback, onDismiss }: { feedback: Feedback | null; onDismiss: () => void }) {
  useEffect(() => {
    if (!feedback) return;
    const timer = window.setTimeout(onDismiss, SHOW_MS[feedback.tone]);
    return () => window.clearTimeout(timer);
  }, [feedback, onDismiss]);

  if (!feedback) return null;
  return (
    <div className={`toast toast-${feedback.tone}`} role={feedback.tone === "error" ? "alert" : "status"}>
      <span>{feedback.text}</span>
      <button type="button" className="toast-close" aria-label={copy.controls.dismiss} onClick={onDismiss}>
        ×
      </button>
    </div>
  );
}
