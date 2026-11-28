import { useCallback, useState } from "react";
import { AutomationsButton } from "./automations/AutomationsButton";
import { AutomationsPanel } from "./automations/AutomationsPanel";
import { AlertBanner } from "./components/AlertBanner";
import { AlertFeed } from "./components/AlertFeed";
import { ConfirmDialog } from "./components/ConfirmDialog";
import { ConnectionBanner } from "./components/ConnectionBanner";
import { DemoBar } from "./components/DemoBar";
import { FeedbackToast } from "./components/FeedbackToast";
import { FlowDiagram } from "./components/FlowDiagram";
import { PortCard } from "./components/PortCard";
import { StatTile } from "./components/StatTile";
import { StationSettings } from "./components/StationSettings";
import { StatusPill } from "./components/StatusPill";
import { ThemeToggle } from "./components/ThemeToggle";
import { copy } from "./copy";
import { fmtKWh, fmtW } from "./format";
import { HistoryCard } from "./history/HistoryCard";
import { useHistory } from "./history/useHistory";
import { SettingsButton } from "./settings/SettingsButton";
import { SettingsPanel } from "./settings/SettingsPanel";
import { useControls } from "./station/useControls";
import { useStation } from "./station/useStation";
import { isLive, toneOf } from "./station/view";
import { useTheme } from "./theme";
import { useMedia } from "./useMedia";
import { useNow } from "./useNow";

/** The main screen (prototype Variant A, "Power flow"). */
export function App() {
  const { station, link, alerts, runs } = useStation();
  const [theme, toggleTheme] = useTheme();
  const history = useHistory(station?.id);
  const today = history.week?.at(-1);
  const now = useNow();
  const vertical = useMedia("(max-width: 720px)");
  const live = isLive(link, station);
  const tone = toneOf(link, station);
  const watts = (w: number) => (live ? fmtW(w) : "–");
  const controls = useControls(station);
  const [settingsOpen, setSettingsOpen] = useState(false);
  const closeSettings = useCallback(() => setSettingsOpen(false), []);
  const [automationsOpen, setAutomationsOpen] = useState(false);
  const closeAutomations = useCallback(() => setAutomationsOpen(false), []);

  return (
    <main className="screen">
      <DemoBar />
      <header className="header">
        <div>
          <h1 className="title">{station?.name ?? copy.appName}</h1>
          <div className="sub">
            {station ? [station.model, station.tempC != null ? `${Math.round(station.tempC)}°C` : null].filter(Boolean).join(" · ") : copy.waiting}
          </div>
        </div>
        <div className="header-actions">
          <StatusPill link={link} station={station} now={now} />
          <ThemeToggle theme={theme} onToggle={toggleTheme} />
          {station && <AutomationsButton onClick={() => setAutomationsOpen(true)} />}
          <SettingsButton onClick={() => setSettingsOpen(true)} />
        </div>
      </header>

      <ConnectionBanner link={link} station={station} now={now} />
      <AlertBanner alerts={alerts} now={now} />

      <section className={`card hero tone-${tone}`}>
        {station ? (
          <FlowDiagram station={station} live={live} tone={tone} vertical={vertical} now={now} />
        ) : (
          <p className="hero-waiting">{copy.waiting}</p>
        )}
      </section>

      <section className="stats">
        <StatTile label={copy.input} value={station ? watts(station.inputW) : "–"} tone="in" />
        <StatTile label={copy.output} value={station ? watts(station.outputW) : "–"} tone="out" />
        <StatTile label={copy.inToday} value={fmtKWh(today?.inKWh)} />
        <StatTile label={copy.outToday} value={fmtKWh(today?.outKWh)} />
      </section>

      {station && station.ports.length > 0 && (
        <>
          <h2 className="section-title">{copy.ports}</h2>
          <section className="ports">
            {station.ports.map((p) => {
              const switchId = p.control;
              return (
                <PortCard
                  key={p.id}
                  port={p}
                  live={live}
                  voltageSetting={p.kind === "ac" ? station.outputVoltage : null}
                  onSwitch={switchId ? (on) => controls.change(switchId, on) : undefined}
                  busy={switchId ? controls.busy[switchId] : false}
                />
              );
            })}
          </section>
        </>
      )}

      {station && <HistoryCard data={history} theme={theme} />}

      {station && <StationSettings station={station} enabled={live} busy={controls.busy} onChange={controls.change} />}

      {station && <AlertFeed alerts={alerts} runs={runs} now={now} />}

      {controls.asking && <ConfirmDialog request={controls.asking} onConfirm={controls.confirm} onCancel={controls.cancel} />}
      {settingsOpen && <SettingsPanel stationId={station?.id} onClose={closeSettings} />}
      {automationsOpen && station && <AutomationsPanel station={station} onClose={closeAutomations} />}
      <FeedbackToast feedback={controls.feedback} onDismiss={controls.dismiss} />
    </main>
  );
}
