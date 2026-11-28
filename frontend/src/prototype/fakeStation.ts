// PROTOTYPE — throwaway. In-memory fake P1000E Plus (`p11uve`) so the main-screen variants
// can be judged against believable, moving Telemetry. Not the real Simulated Station.
import { useCallback, useEffect, useState } from "react";

export const CAPACITY_WH = 1024;
const PINNED_REMAIN = 5940; // firmware sentinel on p11uve
const SPEEDUP = 60; // battery moves 60x faster than real life so it visibly changes

export type ScenarioId = "charging" | "passthrough" | "outage" | "lowBattery" | "solar" | "offline";

export const SCENARIOS: { id: ScenarioId; label: string }[] = [
  { id: "charging", label: "Charging from grid" },
  { id: "passthrough", label: "Full, passthrough" },
  { id: "outage", label: "Power outage" },
  { id: "lowBattery", label: "Outage, low battery" },
  { id: "solar", label: "Solar charging" },
  { id: "offline", label: "Station stale" },
];

export type PortId = "ac" | "usb1" | "usb2" | "c1" | "c2" | "car";
export type PortKind = "ac" | "usb" | "typec" | "dc";

export interface Port {
  id: PortId;
  label: string;
  kind: PortKind;
  watts: number;
  volts?: number;
  on: boolean;
  switchable: boolean;
}

export type AlertLevel = "info" | "warn" | "critical";
export interface Alert {
  id: string;
  level: AlertLevel;
  title: string;
  at: number; // ms
  active: boolean;
}

export type Led = "off" | "high" | "flash" | "sos";
export interface Settings {
  frequency: 50 | 60;
  voltage: number;
  chargeLimit: number;
  led: Led;
}

export interface History {
  t: number[]; // unix seconds
  input: number[];
  output: number[];
  battery: number[];
}

export interface DayEnergy {
  day: string;
  inKWh: number;
  outKWh: number;
}

export interface StationState {
  name: string;
  model: string;
  scenario: ScenarioId;
  connection: "online" | "stale";
  lastUpdate: number; // ms
  battery: number;
  acInputW: number;
  dcInputW: number;
  inputW: number;
  outputW: number;
  chargeW: number; // + into battery, - out of battery
  onBattery: boolean;
  reportedRemainMin: number;
  runtimeMin: number | null; // time left on battery
  fullInMin: number | null; // time to full
  runtimeIsEstimate: boolean;
  tempC: number;
  ports: Port[];
  settings: Settings;
  alerts: Alert[];
  energyToday: { inKWh: number; outKWh: number };
  history: History;
  week: DayEnergy[];
}

type Loads = Record<PortId, number>;

interface Base {
  battery: number;
  acIn: number;
  dcIn: number;
  loads: Loads;
  stale?: boolean;
  tempC: number;
}

const BASES: Record<ScenarioId, Base> = {
  charging: { battery: 47, acIn: 0, dcIn: 0, loads: { ac: 96, usb1: 7, usb2: 0, c1: 18, c2: 0, car: 0 }, tempC: 31 },
  passthrough: { battery: 100, acIn: 0, dcIn: 0, loads: { ac: 142, usb1: 5, usb2: 0, c1: 9, c2: 0, car: 0 }, tempC: 27 },
  outage: { battery: 72, acIn: 0, dcIn: 0, loads: { ac: 118, usb1: 6, usb2: 4, c1: 22, c2: 0, car: 12 }, tempC: 29 },
  lowBattery: { battery: 14, acIn: 0, dcIn: 0, loads: { ac: 88, usb1: 6, usb2: 0, c1: 15, c2: 0, car: 0 }, tempC: 28 },
  solar: { battery: 63, acIn: 0, dcIn: 236, loads: { ac: 41, usb1: 0, usb2: 0, c1: 12, c2: 0, car: 0 }, tempC: 33 },
  offline: { battery: 58, acIn: 0, dcIn: 0, loads: { ac: 0, usb1: 0, usb2: 0, c1: 0, c2: 0, car: 0 }, stale: true, tempC: 26 },
};

// AC charging input when grid present: charging scenario charges ~300 W on top of the load.
function acInputFor(s: ScenarioId, outputW: number, battery: number): number {
  if (s === "charging") return battery >= 100 ? outputW : outputW + 310;
  if (s === "passthrough") return outputW;
  return 0;
}

const PORT_META: { id: PortId; label: string; kind: PortKind; switchable: boolean; volts?: number }[] = [
  { id: "ac", label: "AC", kind: "ac", switchable: true, volts: 230 },
  { id: "usb1", label: "USB-A 1", kind: "usb", switchable: false },
  { id: "usb2", label: "USB-A 2", kind: "usb", switchable: false },
  { id: "c1", label: "Type-C 1", kind: "typec", switchable: false },
  { id: "c2", label: "Type-C 2", kind: "typec", switchable: false },
  { id: "car", label: "Car DC", kind: "dc", switchable: true, volts: 12.4 },
];

function rng(seed: number) {
  return () => {
    seed |= 0;
    seed = (seed + 0x6d2b79f5) | 0;
    let t = Math.imul(seed ^ (seed >>> 15), 1 | seed);
    t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t;
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
  };
}

function jitter(w: number, pct = 0.06): number {
  if (w <= 0) return 0;
  return Math.max(0, w * (1 + (Math.random() * 2 - 1) * pct));
}

function derive(prev: Omit<StationState, "inputW" | "outputW" | "chargeW" | "onBattery" | "runtimeMin" | "fullInMin" | "runtimeIsEstimate" | "acInputW">): StationState {
  const outputW = prev.ports.reduce((a, p) => a + (p.on ? p.watts : 0), 0);
  const acInputW = acInputFor(prev.scenario, outputW, prev.battery);
  const inputW = acInputW + prev.dcInputW;
  let chargeW = inputW - outputW;
  if (prev.battery >= 100 && chargeW > 0) chargeW = 0;
  const onBattery = inputW === 0 && prev.connection === "online";
  const stored = (prev.battery / 100) * CAPACITY_WH;
  const runtimeMin = chargeW < 0 ? (stored / -chargeW) * 60 : null;
  const fullInMin = chargeW > 0 ? (((100 - prev.battery) / 100) * CAPACITY_WH / chargeW) * 60 : null;
  return {
    ...prev,
    acInputW,
    inputW,
    outputW,
    chargeW,
    onBattery,
    runtimeMin,
    fullInMin,
    runtimeIsEstimate: prev.reportedRemainMin === PINNED_REMAIN,
  };
}

function buildHistory(s: ScenarioId, nowBattery: number, nowSec: number): { history: History; week: DayEnergy[] } {
  const r = rng(s.length * 7919 + 13);
  const step = 300;
  const n = 288;
  const t: number[] = [];
  const input: number[] = [];
  const output: number[] = [];
  for (let i = 0; i < n; i++) {
    const ts = nowSec - (n - 1 - i) * step;
    const hour = new Date(ts * 1000).getHours() + new Date(ts * 1000).getMinutes() / 60;
    // evening-heavy household load on the station
    const load = 60 + 70 * Math.max(0, Math.sin(((hour - 6) / 24) * Math.PI * 2)) + 40 * r();
    const minsAgo = ((n - 1 - i) * step) / 60;
    let inp = load;
    if ((s === "outage" || s === "lowBattery") && minsAgo < (s === "outage" ? 40 : 190)) inp = 0;
    // charging: mains came back 2h ago after a ~3.5h outage
    if (s === "charging") inp = minsAgo < 120 ? load + 310 : minsAgo < 330 ? 0 : load;
    if (s === "solar") {
      const sun = Math.max(0, Math.sin(((hour - 6) / 14) * Math.PI));
      inp = sun * 260 * (0.8 + 0.2 * r());
    }
    if (s === "offline" && minsAgo < 3) {
      t.push(ts);
      input.push(NaN);
      output.push(NaN);
      continue;
    }
    t.push(ts);
    input.push(Math.round(inp));
    output.push(Math.round(load));
  }
  // integrate battery backwards from "now" so the curve lands on the current value
  const battery = new Array<number>(n);
  let b = nowBattery;
  for (let i = n - 1; i >= 0; i--) {
    battery[i] = Math.round(b * 10) / 10;
    const net = (Number.isNaN(input[i]) ? 0 : input[i]) - (Number.isNaN(output[i]) ? 0 : output[i]);
    b -= ((net * (step / 3600)) / CAPACITY_WH) * 100;
    b = Math.min(100, Math.max(3, b));
  }
  const days = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"];
  const today = new Date(nowSec * 1000).getDay(); // 0 = Sun
  const week: DayEnergy[] = [];
  for (let i = 6; i >= 0; i--) {
    const d = (today - i + 7) % 7;
    week.push({
      day: i === 0 ? "Today" : days[(d + 6) % 7],
      inKWh: Math.round((1.6 + r() * 1.8) * 100) / 100,
      outKWh: Math.round((1.4 + r() * 1.6) * 100) / 100,
    });
  }
  return { history: { t, input, output, battery }, week };
}

function alertsFor(s: ScenarioId, now: number): Alert[] {
  const m = 60_000;
  const older: Alert[] = [
    { id: "o1", level: "info", title: "Battery full", at: now - 26 * 60 * m, active: false },
    { id: "o2", level: "critical", title: "Mains power lost", at: now - 29 * 60 * m, active: false },
  ];
  switch (s) {
    case "charging":
      return [{ id: "a", level: "info", title: "Mains power restored", at: now - 2 * 60 * m, active: false }, ...older];
    case "passthrough":
      return [{ id: "a", level: "info", title: "Battery full", at: now - 35 * m, active: false }, ...older];
    case "outage":
      return [{ id: "a", level: "critical", title: "Mains power lost", at: now - 40 * m, active: true }, ...older];
    case "lowBattery":
      return [
        { id: "b", level: "critical", title: "Battery below 20%", at: now - 9 * m, active: true },
        { id: "a", level: "warn", title: "Mains power lost", at: now - 190 * m, active: true },
        ...older,
      ];
    case "solar":
      return [{ id: "a", level: "info", title: "Solar input started", at: now - 4 * 60 * m, active: false }, ...older];
    case "offline":
      return [{ id: "a", level: "warn", title: "No data from station for 3 min", at: now - 1 * m, active: true }, ...older];
  }
}

function initial(scenario: ScenarioId): StationState {
  const base = BASES[scenario];
  const now = Date.now();
  const { history, week } = buildHistory(scenario, base.battery, Math.floor(now / 1000));
  const ports: Port[] = PORT_META.map((m) => ({ ...m, watts: base.loads[m.id], on: m.switchable ? base.loads[m.id] > 0 || m.id === "ac" : true }));
  return derive({
    name: "Living room",
    model: "P1000E Plus",
    scenario,
    connection: base.stale ? "stale" : "online",
    lastUpdate: base.stale ? now - 190_000 : now,
    battery: base.battery,
    dcInputW: base.dcIn,
    reportedRemainMin: PINNED_REMAIN,
    tempC: base.tempC,
    ports,
    settings: { frequency: 50, voltage: 230, chargeLimit: 100, led: "off" },
    alerts: alertsFor(scenario, now),
    energyToday: { inKWh: week[6].inKWh, outKWh: week[6].outKWh },
    history,
    week,
  });
}

function tick(s: StationState): StationState {
  if (s.connection === "stale") return s;
  const base = BASES[s.scenario];
  const now = Date.now();
  const dtH = ((now - s.lastUpdate) / 3_600_000) * SPEEDUP;
  const battery = Math.min(100, Math.max(0, s.battery + ((s.chargeW * dtH) / CAPACITY_WH) * 100));
  const ports = s.ports.map((p) => ({ ...p, watts: p.on ? jitter(base.loads[p.id]) : 0 }));
  const dcInputW = jitter(base.dcIn, 0.04);
  const next = derive({ ...s, battery, ports, dcInputW, lastUpdate: now });
  // keep the newest history point live
  const h = s.history;
  const last = h.t.length - 1;
  const history: History = {
    t: h.t,
    input: [...h.input.slice(0, last), next.inputW],
    output: [...h.output.slice(0, last), next.outputW],
    battery: [...h.battery.slice(0, last), Math.round(battery * 10) / 10],
  };
  return { ...next, history };
}

export interface StationActions {
  setPort: (id: PortId, on: boolean) => void;
  setSettings: (patch: Partial<Settings>) => void;
}

export function useFakeStation(scenario: ScenarioId): [StationState, StationActions] {
  const [state, setState] = useState(() => initial(scenario));
  useEffect(() => setState(initial(scenario)), [scenario]);
  useEffect(() => {
    const id = setInterval(() => setState(tick), 1000);
    return () => clearInterval(id);
  }, []);
  const setPort = useCallback((id: PortId, on: boolean) => {
    setState((s) => derive({ ...s, ports: s.ports.map((p) => (p.id === id ? { ...p, on, watts: on ? BASES[s.scenario].loads[id] : 0 } : p)) }));
  }, []);
  const setSettings = useCallback((patch: Partial<Settings>) => {
    setState((s) => ({ ...s, settings: { ...s.settings, ...patch } }));
  }, []);
  return [state, { setPort, setSettings }];
}
