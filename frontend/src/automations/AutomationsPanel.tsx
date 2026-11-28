import { useCallback, useEffect, useState } from "react";
import { api, ApiError } from "../api";
import { ConfirmDialog } from "../components/ConfirmDialog";
import { Toggle } from "../components/inputs";
import { copy } from "../copy";
import type { Confirmation } from "../station/controls";
import type { Automation, AutomationInput, StationSnapshot } from "../station/types";
import { AutomationForm, type FieldError } from "./AutomationForm";
import { blankDraft, describeActions, describeConditions, describeTrigger, templates } from "./model";
import "../settings/settings.css";
import "./automations.css";

const t = copy.automations;

function errorText(e: unknown): string {
  if (!(e instanceof ApiError)) return copy.controls.errors.generic;
  return t.errors[e.code] ?? copy.controls.errors[e.code] ?? (e.message || copy.controls.errors.generic);
}

interface Editing {
  id: number | null;
  draft: AutomationInput;
}

interface Asking extends Confirmation {
  run: () => void;
}

/**
 * The Automations panel, over the main screen: the Station's Automations with an on/off switch
 * each, "Pause all", templates, and the editor. Saving one that can turn a Port off asks for
 * confirmation first (the server insists on it).
 */
export function AutomationsPanel({ station, onClose }: { station: StationSnapshot; onClose: () => void }) {
  const [paused, setPaused] = useState(false);
  const [automations, setAutomations] = useState<Automation[] | null>(null);
  const [failed, setFailed] = useState(false);
  const [editing, setEditing] = useState<Editing | null>(null);
  const [fieldError, setFieldError] = useState<FieldError | null>(null);
  const [asking, setAsking] = useState<Asking | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  const load = useCallback(() => {
    setFailed(false);
    api.automations(station.id).then(
      (res) => {
        setPaused(res.paused);
        setAutomations(res.automations);
      },
      () => setFailed(true),
    );
  }, [station.id]);
  useEffect(load, [load]);

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => e.key === "Escape" && !asking && (editing ? setEditing(null) : onClose());
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [onClose, editing, asking]);

  /** Create or update; a 409 asks the owner and, if they allow it, saves again confirmed. */
  const save = async (draft: AutomationInput, id: number | null, confirmed = false): Promise<boolean> => {
    setBusy(true);
    setError(null);
    setFieldError(null);
    try {
      const body = { ...draft, confirmed };
      const { automation } = id == null ? await api.createAutomation(station.id, body) : await api.updateAutomation(station.id, id, body);
      setAutomations((list) => {
        const rest = (list ?? []).filter((a) => a.id !== automation.id);
        return [...rest, automation].sort((a, b) => a.id - b.id);
      });
      setEditing(null);
      return true;
    } catch (e) {
      if (e instanceof ApiError && e.code === "confirmation-required") {
        setAsking({
          title: t.form.confirmTitle,
          body: e.message,
          confirmLabel: t.form.confirm,
          run: () => void save(draft, id, true),
        });
      } else if (e instanceof ApiError && e.code === "invalid-automation" && e.field) {
        setFieldError({ field: e.field, message: e.message });
        if (!editing) setError(e.message);
      } else {
        setError(errorText(e));
      }
      return false;
    } finally {
      setBusy(false);
    }
  };

  const remove = (a: Automation) =>
    setAsking({
      title: t.deleteConfirm(a.name),
      body: describeTrigger(station, a.trigger),
      confirmLabel: t.delete,
      run: () => {
        api.deleteAutomation(station.id, a.id).then(
          () => setAutomations((list) => (list ?? []).filter((x) => x.id !== a.id)),
          (e) => setError(errorText(e)),
        );
      },
    });

  const togglePause = (next: boolean) =>
    api.pauseAutomations(station.id, next).then(
      (res) => setPaused(res.paused),
      (e) => setError(errorText(e)),
    );

  const createPair = async (pair: AutomationInput[]) => {
    for (const draft of pair) if (!(await save(draft, null))) return;
  };

  return (
    <>
    <div className="modal-backdrop sheet-backdrop" onClick={onClose}>
      <div className="sheet" role="dialog" aria-modal="true" aria-labelledby="auto-title" onClick={(e) => e.stopPropagation()}>
        <header className="sheet-head">
          <h2 id="auto-title">{editing ? (editing.id == null ? t.form.newTitle : t.form.editTitle) : t.title}</h2>
          <button type="button" className="icon-btn" aria-label={t.close} title={t.close} onClick={onClose} autoFocus>
            ×
          </button>
        </header>

        {error && (
          <p className="wz-error auto-error" role="alert">
            {error}
          </p>
        )}

        {editing ? (
          <AutomationForm
            key={editing.id ?? "new"}
            station={station}
            initial={editing.draft}
            busy={busy}
            fieldError={fieldError}
            onCancel={() => setEditing(null)}
            onSave={(draft) => void save(draft, editing.id)}
          />
        ) : automations ? (
          <>
            <section className="sheet-section">
              <p className="set-hint">{t.intro}</p>
              <div className="set-switch">
                <div>
                  <span className="wz-label">{t.pauseAll}</span>
                  {paused && <p className="set-hint auto-paused">{t.paused}</p>}
                </div>
                <Toggle checked={paused} onChange={togglePause} label={t.pauseAll} />
              </div>
              {automations.length === 0 ? (
                <p className="wz-muted">{t.none}</p>
              ) : (
                <ul className="auto-list">
                  {automations.map((a) => (
                    <li key={a.id} className={a.enabled ? "" : "off"}>
                      <div className="auto-main">
                        <span className="auto-name">
                          {a.name}
                          {a.guarded && <span className="auto-badge" title={t.form.confirmTitle}>!</span>}
                        </span>
                        <span className="auto-desc">
                          {describeTrigger(station, a.trigger)}
                          {describeConditions(a.conditions) && <> · {describeConditions(a.conditions)}</>}
                          {" → "}
                          {describeActions(station, a.actions)}
                        </span>
                        <span className="auto-row-actions">
                          <button type="button" className="link-btn" onClick={() => setEditing({ id: a.id, draft: a })}>
                            {t.edit}
                          </button>
                          <button type="button" className="link-btn danger" onClick={() => remove(a)}>
                            {t.delete}
                          </button>
                        </span>
                      </div>
                      <Toggle
                        checked={a.enabled}
                        busy={busy}
                        label={t.enabledLabel(a.name)}
                        onChange={(enabled) => void save({ ...a, enabled }, a.id)}
                      />
                    </li>
                  ))}
                </ul>
              )}
              <div className="set-actions">
                <button type="button" className="wz-btn wz-primary" onClick={() => setEditing({ id: null, draft: blankDraft(station) })}>
                  {t.add}
                </button>
              </div>
            </section>
            <section className="sheet-section">
              <h3>{t.templates}</h3>
              <ul className="auto-templates">
                {templates(station).map((tpl) => (
                  <li key={tpl.key}>
                    <button
                      type="button"
                      className="auto-template"
                      disabled={busy}
                      onClick={() => (tpl.pair ? void createPair(tpl.pair) : tpl.draft && setEditing({ id: null, draft: tpl.draft }))}
                    >
                      <span className="auto-name">{tpl.title}</span>
                      <span className="auto-desc">{tpl.hint}</span>
                    </button>
                  </li>
                ))}
              </ul>
            </section>
          </>
        ) : failed ? (
          <div className="sheet-section">
            <p className="wz-error" role="alert">
              {t.loadFailed}
            </p>
            <button type="button" className="btn" onClick={load}>
              {copy.settings.retry}
            </button>
          </div>
        ) : (
          <p className="wz-muted sheet-section">{t.loading}</p>
        )}
      </div>
    </div>
      {asking && (
        <ConfirmDialog
          request={asking}
          onCancel={() => setAsking(null)}
          onConfirm={() => {
            const run = asking.run;
            setAsking(null);
            run();
          }}
        />
      )}
    </>
  );
}
