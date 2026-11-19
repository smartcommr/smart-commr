import { useQuery } from "@tanstack/react-query";
import { Download, Grid2x2 } from "lucide-react";
import { useState } from "react";
import { useParams } from "react-router-dom";
import { toast } from "sonner";

import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { EmptyState } from "@/components/ui/empty-state";
import { ErrorState } from "@/components/ui/error-state";
import { Spinner } from "@/components/ui/spinner";
import { queryKeys } from "@/lib/query-keys";

import { downloadMatrix, getStakeholderMatrix, type MatrixChip, type MatrixQuadrant } from "@/features/stakeholders/api";
import { QUADRANTS } from "@/features/stakeholders/constants";

// SVG geometry (viewBox units). Influence = vertical (High top), Interest = horizontal (High right).
const W = 900;
const H = 620;
const PAD_L = 70;
const PAD_T = 20;
const PAD_R = 20;
const PAD_B = 60;
const GRID_L = PAD_L;
const GRID_T = PAD_T;
const GRID_R = W - PAD_R;
const GRID_B = H - PAD_B;
const MID_X = (GRID_L + GRID_R) / 2;
const MID_Y = (GRID_T + GRID_B) / 2;

const CELL_XY: Record<string, { x: number; y: number }> = {
  q2_keep_satisfied: { x: GRID_L, y: GRID_T },
  q1_key_players: { x: MID_X, y: GRID_T },
  q4_monitor: { x: GRID_L, y: MID_Y },
  q3_keep_informed: { x: MID_X, y: MID_Y },
};
const CELL_TINT: Record<string, string> = {
  q1_key_players: "#e8f0e9",
  q2_keep_satisfied: "#ebeef6",
  q3_keep_informed: "#f5f1e9",
  q4_monitor: "#f1f1f3",
};

export function MatrixTab() {
  const { communityId = "" } = useParams();
  const [downloading, setDownloading] = useState<"jpeg" | "pdf" | null>(null);
  const query = useQuery({ queryKey: queryKeys.stakeholderMatrix(communityId), queryFn: async () => (await getStakeholderMatrix(communityId)).data });

  if (query.isLoading) return <div className="flex justify-center py-16"><Spinner className="h-6 w-6" /></div>;
  if (query.isError || !query.data) return <ErrorState title="Couldn't load the matrix" onRetry={() => query.refetch()} />;

  const matrix = query.data;
  const byKey = new Map(matrix.quadrants.map((q) => [q.key, q]));

  const doExport = async (format: "jpeg" | "pdf") => {
    setDownloading(format);
    try {
      await downloadMatrix(communityId, format);
    } catch {
      toast.error("Export failed");
    } finally {
      setDownloading(null);
    }
  };

  if (matrix.stakeholder_count === 0) {
    return (
      <Card>
        <EmptyState
          icon={Grid2x2}
          title="No stakeholders mapped yet"
          description="Add stakeholders in the Stakeholders tab (or approve mobile-captured ones). Each is auto-plotted here by its influence and interest."
        />
      </Card>
    );
  }

  return (
    <div className="space-y-4">
      <div className="flex justify-end gap-2">
        <Button variant="secondary" onClick={() => doExport("jpeg")} disabled={downloading !== null}>
          <Download className="h-4 w-4" /> {downloading === "jpeg" ? "Preparing…" : "JPEG"}
        </Button>
        <Button variant="secondary" onClick={() => doExport("pdf")} disabled={downloading !== null}>
          <Download className="h-4 w-4" /> {downloading === "pdf" ? "Preparing…" : "PDF"}
        </Button>
      </div>

      <Card className="overflow-x-auto p-4">
        <svg viewBox={`0 0 ${W} ${H}`} className="mx-auto w-full max-w-3xl" role="img" aria-label="Stakeholder influence–interest matrix">
          {/* Cell tints */}
          {QUADRANTS.map((q) => {
            const pos = CELL_XY[q.key];
            return <rect key={`bg-${q.key}`} x={pos.x} y={pos.y} width={(GRID_R - GRID_L) / 2} height={(GRID_B - GRID_T) / 2} fill={CELL_TINT[q.key]} />;
          })}

          {/* Frame + dividers */}
          <rect x={GRID_L} y={GRID_T} width={GRID_R - GRID_L} height={GRID_B - GRID_T} fill="none" stroke="#21295c" strokeWidth={2} />
          <line x1={MID_X} y1={GRID_T} x2={MID_X} y2={GRID_B} stroke="#21295c" strokeWidth={2} />
          <line x1={GRID_L} y1={MID_Y} x2={GRID_R} y2={MID_Y} stroke="#21295c" strokeWidth={2} />

          {/* Quadrant labels + chips */}
          {QUADRANTS.map((q) => (
            <QuadrantCell key={q.key} meta={q} data={byKey.get(q.key)} />
          ))}

          {/* Axis labels */}
          <text x={GRID_L} y={GRID_B + 24} className="fill-muted-foreground" fontSize={16}>Low interest</text>
          <text x={GRID_R} y={GRID_B + 24} textAnchor="end" className="fill-muted-foreground" fontSize={16}>High interest</text>
          <text x={MID_X} y={GRID_B + 46} textAnchor="middle" fill="#21295c" fontSize={15} fontWeight={600}>INTEREST →</text>
          <text x={22} y={GRID_T + 14} fill="#21295c" fontSize={15} fontWeight={600} transform={`rotate(-90 22 ${MID_Y})`} textAnchor="middle">↑ INFLUENCE</text>
        </svg>
      </Card>
    </div>
  );
}

function QuadrantCell({ meta, data }: { meta: (typeof QUADRANTS)[number]; data?: MatrixQuadrant }) {
  const pos = CELL_XY[meta.key];
  const chips = data?.stakeholders ?? [];
  const cellW = (GRID_R - GRID_L) / 2;
  const maxChips = 8;
  const shown = chips.slice(0, maxChips);

  return (
    <g>
      <text x={pos.x + 14} y={pos.y + 26} fill="#21295c" fontSize={17} fontWeight={700}>
        {meta.label} ({chips.length})
      </text>
      {shown.map((chip, i) => (
        <Chip key={chip.id} chip={chip} x={pos.x + 14} y={pos.y + 48 + i * 30} maxWidth={cellW - 28} />
      ))}
      {chips.length > maxChips ? (
        <text x={pos.x + 14} y={pos.y + 48 + maxChips * 30} className="fill-muted-foreground" fontSize={14}>
          +{chips.length - maxChips} more
        </text>
      ) : null}
    </g>
  );
}

function Chip({ chip, x, y, maxWidth }: { chip: MatrixChip; x: number; y: number; maxWidth: number }) {
  const text = chip.role ? `${chip.name} — ${chip.role}` : chip.name;
  const display = text.length > 32 ? `${text.slice(0, 31)}…` : text;
  const width = Math.min(maxWidth, display.length * 7.6 + 20);
  return (
    <g>
      <title>{chip.role ? `${chip.name} — ${chip.role}` : chip.name}</title>
      <rect x={x} y={y - 15} width={width} height={22} rx={11} fill="#ffffff" stroke="#c9cee0" />
      <text x={x + 10} y={y} fontSize={13} fill="#282828">{display}</text>
    </g>
  );
}
