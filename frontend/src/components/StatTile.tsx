export function StatTile({ label, value, tone }: { label: string; value: string; tone?: "in" | "out" }) {
  return (
    <div className="stat">
      <span>{label}</span>
      <strong className={tone ? `c-${tone}` : undefined}>{value}</strong>
    </div>
  );
}
