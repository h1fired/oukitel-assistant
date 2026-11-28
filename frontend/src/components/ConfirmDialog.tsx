import { useEffect } from "react";
import { copy } from "../copy";
import type { Confirmation } from "../station/controls";

/** Confirmation for a Guarded Control. Cancel has the focus, so Enter never cuts power by accident. */
export function ConfirmDialog({ request, onConfirm, onCancel }: { request: Confirmation; onConfirm: () => void; onCancel: () => void }) {
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => e.key === "Escape" && onCancel();
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [onCancel]);

  return (
    <div className="modal-backdrop" onClick={onCancel}>
      <div
        className="modal"
        role="alertdialog"
        aria-modal="true"
        aria-labelledby="confirm-title"
        aria-describedby="confirm-body"
        onClick={(e) => e.stopPropagation()}
      >
        <div className="modal-icon" aria-hidden="true">
          !
        </div>
        <h3 id="confirm-title">{request.title}</h3>
        <p id="confirm-body">{request.body}</p>
        <div className="modal-actions">
          <button type="button" className="btn" autoFocus onClick={onCancel}>
            {copy.controls.cancel}
          </button>
          <button type="button" className="btn btn-danger" onClick={onConfirm}>
            {request.confirmLabel}
          </button>
        </div>
      </div>
    </div>
  );
}
