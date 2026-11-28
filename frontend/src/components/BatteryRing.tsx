import { copy } from "../copy";

const SIZE = 260;
const R = 112;
const TRACK_R = R - 10;
const CIRC = 2 * Math.PI * TRACK_R;

/** The battery ring: the biggest thing on screen. `caption` sits under the percentage. */
export function BatteryRing({ percent, caption }: { percent: number; caption?: string }) {
  const clamped = Math.min(100, Math.max(0, percent));
  return (
    <svg className="ring" viewBox={`${-SIZE / 2} ${-SIZE / 2} ${SIZE} ${SIZE}`} role="img" aria-label={`${copy.battery} ${Math.round(clamped)}%`}>
      <circle r={R} className="ring-bg" />
      <circle r={TRACK_R} className="ring-track" />
      <circle r={TRACK_R} className="ring-fill" strokeDasharray={`${(CIRC * clamped) / 100} ${CIRC}`} transform="rotate(-90)" />
      <text className="ring-label" textAnchor="middle" dy={-42}>
        {copy.battery}
      </text>
      <text className="ring-pct" textAnchor="middle" dy={14}>
        {Math.round(clamped)}
        <tspan className="ring-unit">%</tspan>
      </text>
      {caption && (
        <text className="ring-caption" textAnchor="middle" dy={44}>
          {caption}
        </text>
      )}
    </svg>
  );
}
