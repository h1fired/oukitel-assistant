import { useCallback, useEffect, useState } from "react";
import { api, type AppState } from "./api";
import { App } from "./App";
import { copy } from "./copy";
import { Onboarding } from "./onboarding/Onboarding";
import "./styles/onboarding.css";

/** Shows the onboarding wizard until a Station is registered, then the main screen. */
export function Root() {
  const [state, setState] = useState<AppState | null>(null);
  const [failed, setFailed] = useState(false);

  const load = useCallback(() => {
    setFailed(false);
    api.app().then(setState, () => setFailed(true));
  }, []);
  useEffect(load, [load]);

  if (state?.onboarded) return <App />;
  if (state) return <Onboarding demo={state.demo} onDone={load} />;
  return (
    <main className="wz-screen">
      <div className="wz-card wz-center">
        {failed ? (
          <>
            <p className="wz-error" role="alert">
              {copy.onboarding.serverDown}
            </p>
            <button type="button" className="wz-btn" onClick={load}>
              {copy.onboarding.retry}
            </button>
          </>
        ) : (
          <p className="wz-muted">{copy.onboarding.loading}</p>
        )}
      </div>
    </main>
  );
}
