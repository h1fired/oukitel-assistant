import { BatteryRing } from "./components/BatteryRing";
import { LivePill } from "./components/LivePill";
import { StatTile } from "./components/StatTile";
import { ThemeToggle } from "./components/ThemeToggle";
import { copy } from "./copy";
import { fmtW } from "./format";
import { useStation } from "./station/useStation";
import { useTheme } from "./theme";
import { useNow } from "./useNow";

export function App() {
  const { station, link } = useStation();
  const [theme, toggleTheme] = useTheme();
  const now = useNow();
  const live = link === "live" && station?.connection === "online";

  return (
    <main className="screen">
      <header className="header">
        <div>
          <h1 className="title">{station?.name ?? copy.appName}</h1>
          <div className="sub">{station?.model ?? copy.waiting}</div>
        </div>
        <div className="header-actions">
          <LivePill link={link} station={station} now={now} />
          <ThemeToggle theme={theme} onToggle={toggleTheme} />
        </div>
      </header>

      <section className={`card hero tone-${live ? "live" : "stale"}`}>
        <BatteryRing percent={station?.battery ?? 0} caption={station ? undefined : copy.waiting} />
      </section>

      <section className="stats">
        <StatTile label={copy.input} value={station ? fmtW(station.inputW) : "–"} tone="in" />
        <StatTile label={copy.output} value={station ? fmtW(station.outputW) : "–"} tone="out" />
      </section>
    </main>
  );
}
