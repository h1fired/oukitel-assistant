// PROTOTYPE — throwaway. Question: "What should the main screen look like?"
// Three structurally different variants of the main screen, switchable via `?variant=A|B|C`,
// fed by an in-memory fake P1000E Plus. `?scenario=` picks the station situation, `?theme=` dark|light.
// Run: `cd frontend && npm run prototype`. ←/→ cycle variants.
import { useEffect, useState } from "react";
import "./prototype.css";
import { SCENARIOS, useFakeStation, type ScenarioId } from "./fakeStation";
import type { Theme, VariantProps } from "./ui";
import { VariantA, name as nameA } from "./VariantA";
import { VariantB, name as nameB } from "./VariantB";
import { VariantC, name as nameC } from "./VariantC";

const VARIANTS: { key: string; name: string; C: (p: VariantProps) => React.JSX.Element }[] = [
  { key: "A", name: nameA, C: VariantA },
  { key: "B", name: nameB, C: VariantB },
  { key: "C", name: nameC, C: VariantC },
];

function param(k: string) {
  return new URLSearchParams(window.location.search).get(k);
}
function setParam(k: string, v: string) {
  const u = new URL(window.location.href);
  u.searchParams.set(k, v);
  window.history.replaceState(null, "", u);
}

export function PrototypeApp() {
  const [variant, setVariant] = useState(() => VARIANTS.find((v) => v.key === param("variant"))?.key ?? "A");
  const [scenario, setScenario] = useState<ScenarioId>(() => (SCENARIOS.find((s) => s.id === param("scenario"))?.id ?? "charging"));
  const [theme, setTheme] = useState<Theme>(() => (param("theme") === "light" ? "light" : "dark"));
  const [st, act] = useFakeStation(scenario);

  useEffect(() => setParam("variant", variant), [variant]);
  useEffect(() => setParam("scenario", scenario), [scenario]);
  useEffect(() => {
    setParam("theme", theme);
    document.documentElement.dataset.theme = theme;
  }, [theme]);

  const V = VARIANTS.find((v) => v.key === variant)!;
  return (
    <>
      <V.C st={st} act={act} theme={theme} />
      <PrototypeSwitcher
        variant={variant}
        onVariant={setVariant}
        scenario={scenario}
        onScenario={setScenario}
        theme={theme}
        onTheme={setTheme}
        state={st}
      />
    </>
  );
}

function PrototypeSwitcher(props: {
  variant: string;
  onVariant: (v: string) => void;
  scenario: ScenarioId;
  onScenario: (s: ScenarioId) => void;
  theme: Theme;
  onTheme: (t: Theme) => void;
  state: unknown;
}) {
  const { variant, onVariant, scenario, onScenario, theme, onTheme, state } = props;
  const [showState, setShowState] = useState(false);
  const idx = VARIANTS.findIndex((v) => v.key === variant);
  const go = (d: number) => onVariant(VARIANTS[(idx + d + VARIANTS.length) % VARIANTS.length].key);

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      const t = e.target as HTMLElement | null;
      if (t && (t.tagName === "INPUT" || t.tagName === "TEXTAREA" || t.tagName === "SELECT" || t.isContentEditable)) return;
      if (e.key === "ArrowLeft") go(-1);
      if (e.key === "ArrowRight") go(1);
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  });

  if (import.meta.env.PROD) return null;
  return (
    <>
      {showState && (
        <pre className="proto-state">
          {JSON.stringify(state, (k, v) => (k === "history" ? "[24h series]" : k === "week" ? "[7 days]" : typeof v === "number" ? Math.round(v * 10) / 10 : v), 2)}
        </pre>
      )}
      <div className="proto-bar">
        <button type="button" onClick={() => go(-1)} aria-label="Previous variant">
          ←
        </button>
        <span className="proto-label">
          {variant} <em>({VARIANTS[idx].name})</em>
        </span>
        <button type="button" onClick={() => go(1)} aria-label="Next variant">
          →
        </button>
        <span className="proto-sep" />
        <select value={scenario} onChange={(e) => onScenario(e.target.value as ScenarioId)} aria-label="Scenario">
          {SCENARIOS.map((s) => (
            <option key={s.id} value={s.id}>
              {s.label}
            </option>
          ))}
        </select>
        <button type="button" onClick={() => onTheme(theme === "dark" ? "light" : "dark")} aria-label="Toggle theme">
          {theme === "dark" ? "☀" : "☾"}
        </button>
        <button type="button" onClick={() => setShowState((s) => !s)} aria-label="Show state" className={showState ? "on" : ""}>
          {"{ }"}
        </button>
      </div>
    </>
  );
}
