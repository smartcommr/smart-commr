import { sectorLabel } from "./constants";

/** Horizontal per-sector deficit bars (0–100%), ordered by a ranking if given. */
export function ScoreBars({ normalized, ranking }: { normalized: Record<string, number>; ranking?: string[] }) {
  const sectors = ranking?.length ? ranking : Object.keys(normalized);
  return (
    <div className="space-y-2">
      {sectors.map((sector) => {
        const pct = Math.round((normalized[sector] ?? 0) * 100);
        return (
          <div key={sector} className="flex items-center gap-3">
            <div className="w-28 shrink-0 text-small text-foreground">{sectorLabel(sector)}</div>
            <div className="h-3 flex-1 overflow-hidden rounded-full bg-muted">
              <div className="h-3 rounded-full bg-interactive transition-[width] duration-300" style={{ width: `${pct}%` }} />
            </div>
            <div className="w-10 shrink-0 text-right text-small tabular-nums text-muted-foreground">{pct}%</div>
          </div>
        );
      })}
    </div>
  );
}
