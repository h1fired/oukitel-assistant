import { copy } from "../copy";
import { fmtW } from "../format";
import type { StationSnapshot } from "../station/types";
import { portGroups, timeLabel, type Tone } from "../station/view";
import { BoltIcon, SunIcon } from "./icons";

interface Point {
  x: number;
  y: number;
}

interface FlowNode extends Point {
  key: string;
  label: string;
  watts: number;
  side: "in" | "out";
  icon?: "bolt" | "sun";
  badge?: string;
  off?: boolean;
}

/** Faster dashes for more Power: 2.6 s per cycle when barely flowing, down to 0.35 s. */
function flowDuration(watts: number): string {
  return `${Math.max(0.35, 2.6 - watts / 160).toFixed(2)}s`;
}

/** `n` positions spread evenly between `from` and `to`. */
function spread(n: number, from: number, to: number): number[] {
  if (n <= 1) return [(from + to) / 2];
  return Array.from({ length: n }, (_, i) => from + ((to - from) * i) / (n - 1));
}

interface Props {
  station: StationSnapshot;
  /** The numbers are current (browser linked, Station reporting); otherwise paths go idle. */
  live: boolean;
  tone: Tone;
  vertical: boolean;
  now: number;
}

/**
 * The hero: sources (grid, solar/DC) → battery ring → Port groups. Paths carrying Power animate,
 * faster for more Power; idle paths stay grey. Left-to-right, or top-to-bottom when `vertical`.
 */
export function FlowDiagram({ station, live, tone, vertical, now }: Props) {
  const W = vertical ? 360 : 900;
  const H = vertical ? 600 : 380;
  const cx = W / 2;
  const cy = H / 2;
  const R = vertical ? 92 : 112;
  const nodeR = vertical ? 24 : 28;

  const groups = portGroups(station.ports);
  const srcPos = vertical ? spread(2, 110, 250).map((x) => ({ x, y: 58 })) : spread(2, 120, 260).map((y) => ({ x: 100, y }));
  const outPos = vertical
    ? spread(groups.length, 55, 305).map((x) => ({ x, y: 528 }))
    : spread(groups.length, 65, 315).map((y) => ({ x: 760, y }));

  const sources: FlowNode[] = [
    { key: "grid", label: copy.flow.grid, watts: station.acInputW, icon: "bolt", side: "in", ...srcPos[0] },
    { key: "solar", label: copy.flow.solar, watts: station.dcInputW, icon: "sun", side: "in", ...srcPos[1] },
  ];
  const outputs: FlowNode[] = groups.map((g, i) => ({
    key: g.kind,
    label: copy.portGroup[g.kind],
    watts: g.watts,
    badge: copy.portBadge[g.kind],
    off: g.off,
    side: "out",
    ...outPos[i],
  }));

  const inAnchor = vertical ? { x: cx, y: cy - R } : { x: cx - R, y: cy };
  const outAnchor = vertical ? { x: cx, y: cy + R } : { x: cx + R, y: cy };
  // the point on a node's rim that faces the ring
  const rim = (n: FlowNode): Point => {
    const dir = n.side === "in" ? 1 : -1;
    return vertical ? { x: n.x, y: n.y + dir * nodeR } : { x: n.x + dir * nodeR, y: n.y };
  };
  const curve = (a: Point, b: Point) => {
    if (vertical) {
      const my = (a.y + b.y) / 2;
      return `M${a.x},${a.y} C${a.x},${my} ${b.x},${my} ${b.x},${b.y}`;
    }
    const mx = (a.x + b.x) / 2;
    return `M${a.x},${a.y} C${mx},${a.y} ${mx},${b.y} ${b.x},${b.y}`;
  };

  const active = (n: FlowNode) => live && !n.off && n.watts > 0;
  const value = (n: FlowNode) => (n.off ? copy.flow.off : live ? fmtW(n.watts) : "–");

  const trackR = R - 10;
  const circ = 2 * Math.PI * trackR;
  const pct = Math.min(100, Math.max(0, station.battery));
  const net =
    !live || station.chargeW === 0 ? copy.battery : station.chargeW > 0 ? `+${fmtW(station.chargeW)}` : `−${fmtW(-station.chargeW)}`;

  return (
    <svg className={`flow tone-${tone}`} viewBox={`0 0 ${W} ${H}`} role="img" aria-label={`${copy.flow.label}: ${copy.battery} ${Math.round(pct)}%`}>
      {sources.map((n) => (
        <path
          key={`e-${n.key}`}
          d={curve(rim(n), inAnchor)}
          className={`flow-edge in${active(n) ? " live" : ""}`}
          style={{ animationDuration: flowDuration(n.watts) }}
        />
      ))}
      {outputs.map((n) => (
        <path
          key={`e-${n.key}`}
          d={curve(outAnchor, rim(n))}
          className={`flow-edge out${active(n) ? " live" : ""}`}
          style={{ animationDuration: flowDuration(n.watts) }}
        />
      ))}

      {[...sources, ...outputs].map((n) => {
        // labels sit beside the outputs when horizontal; otherwise above (vertical sources) or below
        const beside = !vertical && n.side === "out";
        const above = vertical && n.side === "in";
        return (
          <g key={n.key} transform={`translate(${n.x},${n.y})`} className={`flow-node ${n.side}${active(n) ? " active" : ""}${n.off ? " off" : ""}`}>
            <circle r={nodeR} />
            <g className="flow-node-icon">
              {n.icon === "bolt" && <BoltIcon />}
              {n.icon === "sun" && <SunIcon />}
              {n.badge && (
                <text textAnchor="middle" dy="4.5">
                  {n.badge}
                </text>
              )}
            </g>
            {beside ? (
              <>
                <text className="flow-node-w" x={nodeR + 12} y={-2}>
                  {value(n)}
                </text>
                <text className="flow-node-label" x={nodeR + 12} y={14}>
                  {n.label}
                </text>
              </>
            ) : (
              <>
                <text className="flow-node-w" textAnchor="middle" y={above ? -nodeR - 10 : nodeR + 20}>
                  {value(n)}
                </text>
                <text className="flow-node-label" textAnchor="middle" y={above ? -nodeR - 26 : nodeR + 36}>
                  {n.label}
                </text>
              </>
            )}
          </g>
        );
      })}

      <g transform={`translate(${cx},${cy})`}>
        <circle r={R} className="ring-bg" />
        <circle r={trackR} className="ring-track" />
        <circle r={trackR} className="ring-fill" strokeDasharray={`${(circ * pct) / 100} ${circ}`} transform="rotate(-90)" />
        <text className="ring-net" textAnchor="middle" dy={vertical ? -34 : -42}>
          {net}
        </text>
        <text className="ring-pct" textAnchor="middle" dy={vertical ? 8 : 10}>
          {Math.round(pct)}
          <tspan className="ring-unit">%</tspan>
        </text>
        <text className="ring-time" textAnchor="middle" dy={vertical ? 34 : 40}>
          {timeLabel(station, now)}
        </text>
      </g>
    </svg>
  );
}
