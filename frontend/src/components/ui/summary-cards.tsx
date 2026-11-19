import type { LucideIcon } from "lucide-react";

import { cn } from "@/lib/utils";

import { Skeleton } from "./skeleton";

export interface Stat {
  label: string;
  value: string | number;
  icon?: LucideIcon;
  /** Marks THE key stat — gets a single gold top accent (used sparingly). */
  highlight?: boolean;
}

export function SummaryCards({ stats, loading }: { stats: Stat[]; loading?: boolean }) {
  return (
    <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
      {loading
        ? Array.from({ length: stats.length || 4 }).map((_, i) => (
            <div key={i} className="rounded-lg border border-border bg-card p-4 shadow-xs">
              <Skeleton className="h-3 w-20" />
              <Skeleton className="mt-3 h-8 w-16" />
            </div>
          ))
        : stats.map((s) => {
            const Icon = s.icon;
            return (
              <div key={s.label} className={cn("relative overflow-hidden rounded-lg border border-border bg-card p-4 shadow-xs", s.highlight && "border-t-2 border-t-highlight")}>
                <div className="flex items-start justify-between gap-2">
                  <div className="text-eyebrow uppercase text-muted-foreground">{s.label}</div>
                  {Icon ? <Icon className="h-4 w-4 text-muted-foreground" /> : null}
                </div>
                <div className="mt-1 text-display tabular-nums text-foreground">{s.value}</div>
              </div>
            );
          })}
    </div>
  );
}
