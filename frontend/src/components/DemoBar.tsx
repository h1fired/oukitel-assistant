import { useEffect, useState } from "react";
import { api } from "../api";
import { copy } from "../copy";
import type { DemoState } from "../station/types";

/** Demo mode only: pick the Simulated Station's situation. Renders nothing outside demo mode. */
export function DemoBar() {
  const [demo, setDemo] = useState<DemoState | null>(null);

  useEffect(() => {
    api.demo().then(setDemo, () => setDemo(null)); // 404 outside demo mode
  }, []);

  if (!demo) return null;

  const pick = (situation: string) => {
    setDemo({ ...demo, situation });
    api.pickSituation(situation).then(setDemo, () => api.demo().then(setDemo, () => setDemo(null)));
  };

  return (
    <div className="demo-bar">
      <span className="demo-tag">{copy.demo.label}</span>
      <label>
        <span className="demo-label">{copy.demo.situation}</span>
        <select value={demo.situation ?? ""} onChange={(e) => pick(e.target.value)}>
          {demo.situation == null && <option value="">{copy.demo.pick}</option>}
          {demo.situations.map((id) => (
            <option key={id} value={id}>
              {copy.demo.situations[id] ?? id}
            </option>
          ))}
        </select>
      </label>
    </div>
  );
}
