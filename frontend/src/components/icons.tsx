// Small SVG glyphs, drawn around (0, 0) so they can sit inside other SVG groups.

export function BoltIcon() {
  return <path d="M2 -11 L-7 2 L-1 2 L-3 11 L7 -2 L1 -2 Z" fill="currentColor" />;
}

export function SunIcon() {
  return (
    <g fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round">
      <circle r="5" fill="currentColor" stroke="none" />
      {[0, 45, 90, 135, 180, 225, 270, 315].map((a) => (
        <line key={a} x1="0" y1="-8.5" x2="0" y2="-11.5" transform={`rotate(${a})`} />
      ))}
    </g>
  );
}
