import { useQuery } from "@tanstack/react-query";
import { ChevronDown, ChevronRight, Download, GitBranch, ListTree } from "lucide-react";
import { useState } from "react";
import { useParams } from "react-router-dom";
import { toast } from "sonner";

import { Badge } from "@/components/ui/badge";
import { useOptionSets } from "@/features/refdata/useOptionItems";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { EmptyState } from "@/components/ui/empty-state";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { Spinner } from "@/components/ui/spinner";
import { downloadTree, listProblemAnalyses, listProblemTrees, type ProblemAnalysisRow, type ProblemTree, type TreeNode } from "@/features/problems/api";
import { ExportMenu } from "@/features/projects/ExportMenu";
import { queryKeys } from "@/lib/query-keys";

const ALL = "__all__";

export function ProblemsTab() {
  const { communityId = "" } = useParams();
  const trees = useQuery({ queryKey: queryKeys.problemTrees(communityId), queryFn: async () => (await listProblemTrees(communityId)).data ?? [] });
  // Filter options from reference data, so they cannot disagree with the codes the
  // problem analyses actually store (W-SYS-013).
  const sets = useOptionSets(["problem_category", "priority_level"]).data ?? {};
  const [category, setCategory] = useState<string | undefined>();
  const [priority, setPriority] = useState<string | undefined>();
  const filters = { ...(category ? { category } : {}), ...(priority ? { priority } : {}) };
  const analyses = useQuery({ queryKey: queryKeys.problemAnalyses(communityId, JSON.stringify(filters)), queryFn: async () => (await listProblemAnalyses(communityId, filters)).data ?? [] });

  const treeList = trees.data ?? [];
  const rows = (analyses.data ?? []).flatMap((a) => a.rows);

  return (
    <div className="space-y-6">
      <Card>
        <CardHeader><CardTitle className="flex items-center gap-2"><GitBranch className="h-4 w-4" /> Problem tree</CardTitle></CardHeader>
        <CardContent>
          {trees.isLoading ? (
            <Spinner />
          ) : treeList.length === 0 ? (
            <p className="text-small text-muted-foreground">No problem tree captured yet.</p>
          ) : (
            treeList.map((t) => <TreeBlock key={t.id} tree={t} />)
          )}
        </CardContent>
      </Card>

      <Card>
        <CardHeader className="flex-row items-center justify-between gap-2 space-y-0">
          <CardTitle className="flex items-center gap-2"><ListTree className="h-4 w-4" /> Problem analysis</CardTitle>
          <div className="flex items-center gap-2">
            <FilterSelect value={category} placeholder="Category" onChange={setCategory} options={(sets.problem_category ?? []).map((o) => [o.value, o.label] as [string, string])} />
            <FilterSelect value={priority} placeholder="Priority" onChange={setPriority} options={(sets.priority_level ?? []).map((o) => [o.value, o.label] as [string, string])} />
            <ExportMenu resource="problem-analysis" filters={{ community: communityId }} />
          </div>
        </CardHeader>
        <CardContent>
          {analyses.isLoading ? (
            <Spinner />
          ) : rows.length === 0 ? (
            <EmptyState icon={ListTree} title="No problem analysis" description="Approve a mobile-captured Problem Analysis in the review queue to browse it here." />
          ) : (
            <div className="space-y-2">{rows.map((r, i) => <AnalysisRow key={i} row={r} />)}</div>
          )}
        </CardContent>
      </Card>
    </div>
  );
}

function FilterSelect({ value, placeholder, options, onChange }: { value?: string; placeholder: string; options: [string, string][]; onChange: (v: string | undefined) => void }) {
  return (
    <div className="w-40">
      <Select value={value ?? ALL} onValueChange={(v) => onChange(v === ALL ? undefined : v)}>
        <SelectTrigger aria-label={placeholder}><SelectValue placeholder={placeholder} /></SelectTrigger>
        <SelectContent>
          <SelectItem value={ALL}>All {placeholder.toLowerCase()}</SelectItem>
          {options.map(([v, label]) => (
            <SelectItem key={v} value={v}>{label}</SelectItem>
          ))}
        </SelectContent>
      </Select>
    </div>
  );
}

function TreeBlock({ tree }: { tree: ProblemTree }) {
  const [busy, setBusy] = useState<"png" | "pdf" | null>(null);
  const doExport = async (format: "png" | "pdf") => {
    setBusy(format);
    try {
      await downloadTree(tree.id, format);
    } catch {
      toast.error("Export failed");
    } finally {
      setBusy(null);
    }
  };
  return (
    <div className="space-y-3">
      <div className="flex justify-end gap-2">
        <Button variant="secondary" size="sm" onClick={() => doExport("png")} disabled={busy !== null}><Download className="h-4 w-4" /> {busy === "png" ? "…" : "PNG"}</Button>
        <Button variant="secondary" size="sm" onClick={() => doExport("pdf")} disabled={busy !== null}><Download className="h-4 w-4" /> {busy === "pdf" ? "…" : "PDF"}</Button>
      </div>
      <TreeSvg tree={tree} />
    </div>
  );
}

// Effects (branches) above, core problem (trunk) centre, root causes (roots) below.
function TreeSvg({ tree }: { tree: ProblemTree }) {
  const effects = tree.effects ?? [];
  const causes = tree.causes ?? [];
  const colW = 240;
  const cols = Math.max(effects.length, causes.length, 1);
  const width = Math.max(cols * colW + 40, 560);
  const nodeH = (n: TreeNode) => 34 + (n.children?.length ?? 0) * 20 + 12;
  const effH = Math.max(...effects.map(nodeH), 0) + 20;
  const causeH = Math.max(...causes.map(nodeH), 0) + 20;
  const coreY = 40 + effH + 30;
  const height = coreY + 56 + 30 + causeH + 20;
  const midX = width / 2;

  const cardX = (i: number, count: number) => 20 + i * ((width - 40) / Math.max(count, 1)) + ((width - 40) / Math.max(count, 1) - colW) / 2;

  return (
    <div className="overflow-x-auto">
      <svg viewBox={`0 0 ${width} ${height}`} className="w-full" style={{ minWidth: Math.min(width, 560) }} role="img" aria-label="Problem tree">
        <text x={20} y={28} fontSize={14} fontWeight={700} fill="#b03a2e">EFFECTS</text>
        {effects.map((n, i) => {
          const x = cardX(i, effects.length);
          return (
            <g key={`e${i}`}>
              <line x1={midX} y1={coreY} x2={x + colW / 2} y2={40 + effH} stroke="#e0cfcb" strokeWidth={1.5} />
              <NodeCard node={n} x={x} y={40} color="#b03a2e" />
            </g>
          );
        })}

        <rect x={midX - 220} y={coreY} width={440} height={56} rx={8} fill="#21295c" />
        <text x={midX} y={coreY + 33} textAnchor="middle" fontSize={15} fontWeight={700} fill="#fff">
          {tree.core_problem.length > 52 ? `${tree.core_problem.slice(0, 51)}…` : tree.core_problem}
        </text>

        <text x={20} y={coreY + 56 + 26} fontSize={14} fontWeight={700} fill="#1c7293">ROOT CAUSES</text>
        {causes.map((n, i) => {
          const x = cardX(i, causes.length);
          const y = coreY + 56 + 40;
          return (
            <g key={`c${i}`}>
              <line x1={midX} y1={coreY + 56} x2={x + colW / 2} y2={y} stroke="#cfe0e7" strokeWidth={1.5} />
              <NodeCard node={n} x={x} y={y} color="#1c7293" />
            </g>
          );
        })}
      </svg>
    </div>
  );
}

function NodeCard({ node, x, y, color }: { node: TreeNode; x: number; y: number; color: string }) {
  const children = node.children ?? [];
  const h = 30 + children.length * 20 + (children.length ? 8 : 0);
  return (
    <g>
      <rect x={x} y={y} width={240} height={h} rx={6} fill="#fff" stroke={color} strokeWidth={1.5} />
      <text x={x + 12} y={y + 20} fontSize={13} fontWeight={600} fill="#282828">
        {node.text.length > 30 ? `${node.text.slice(0, 29)}…` : node.text}
      </text>
      {children.map((c, i) => (
        <text key={i} x={x + 20} y={y + 40 + i * 20} fontSize={12} fill="#555">
          – {c.text.length > 30 ? `${c.text.slice(0, 29)}…` : c.text}
        </text>
      ))}
    </g>
  );
}

function AnalysisRow({ row }: { row: ProblemAnalysisRow }) {
  const [open, setOpen] = useState(false);
  const prTone = row.priority_level === "high" ? "destructive" : row.priority_level === "medium" ? "default" : "outline";
  return (
    <div className="rounded-md border border-border bg-card">
      <button type="button" onClick={() => setOpen((o) => !o)} className="flex w-full items-center gap-2 px-3 py-2 text-left">
        {open ? <ChevronDown className="h-4 w-4 shrink-0 text-muted-foreground" /> : <ChevronRight className="h-4 w-4 shrink-0 text-muted-foreground" />}
        <span className="font-medium text-foreground">{row.reported_problem}</span>
        <span className="ml-auto flex items-center gap-1.5">
          {row.category ? <Badge variant="outline" className="capitalize">{row.category}</Badge> : null}
          {row.priority_level ? <Badge variant={prTone} className="capitalize">{row.priority_level}</Badge> : null}
        </span>
      </button>
      {open ? (
        <dl className="grid gap-x-6 gap-y-2 border-t border-border px-9 py-3 text-small sm:grid-cols-2">
          <Detail label="Stakeholder" value={row.stakeholder_name} />
          <Detail label="Root causes" value={row.root_causes} />
          <Detail label="Consequences" value={row.consequences} />
          <Detail label="Proposed action" value={row.proposed_action} />
          <Detail label="Responsible" value={row.responsible_persons} />
          <Detail label="Timeline" value={row.timeline} />
        </dl>
      ) : null}
    </div>
  );
}

function Detail({ label, value }: { label: string; value?: string }) {
  return (
    <div>
      <dt className="text-eyebrow uppercase text-muted-foreground">{label}</dt>
      <dd className="text-foreground">{value || "—"}</dd>
    </div>
  );
}
