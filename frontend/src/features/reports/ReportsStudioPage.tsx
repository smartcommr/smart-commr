import { useQuery } from "@tanstack/react-query";
import { FileBarChart, Lock, Plus, Sparkles } from "lucide-react";
import { useState } from "react";
import { useNavigate, useParams, useSearchParams } from "react-router-dom";

import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent } from "@/components/ui/card";
import { EmptyState } from "@/components/ui/empty-state";
import { PageHeader } from "@/components/ui/page-header";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { Spinner } from "@/components/ui/spinner";
import { Tabs } from "@/components/ui/tabs";
import { useAuth } from "@/features/auth/context";
import { listProjects } from "@/features/projects/api";
import { queryKeys } from "@/lib/query-keys";
import { cn } from "@/lib/utils";

import { listReportTemplates, type TemplateCard } from "./api";
import { FieldReportsPanel } from "./FieldReportsPanel";
import { GenerateSynthesisDialog } from "./GenerateSynthesisDialog";
import { NewReportDialog } from "./NewReportDialog";
import { OfficialPoolPanel } from "./OfficialPoolPanel";
import { ReportInstanceList } from "./ReportInstanceList";

type View = "studio" | "pool" | "field";
const VIEWS: View[] = ["studio", "pool", "field"];

/**
 * Reports Studio (W-REP-001): template gallery → instance list per template.
 * Templates without a facts builder yet are shown but locked, so the shape of the
 * Reporting component is visible from the first release rather than appearing
 * piecemeal. No AI affordances render anywhere — Tier A is absent (ADD-REP §1.1).
 */
export function ReportsStudioPage() {
  const navigate = useNavigate();
  const { hasPermission } = useAuth();
  // Mounted inside the project hub as "Project reports"; also still reachable at
  // the unlisted /reports, where it is the whole pool.
  const { projectId } = useParams();
  // No hardcoded default: the first available card the gallery returns (the Activity
  // Report since phase 38 — what the field files, and what the roll-ups are built from).
  const [selected, setSelected] = useState<string>("");
  const [projectFilter, setProjectFilter] = useState<string>("");
  const [creating, setCreating] = useState<TemplateCard | null>(null);
  const [synthesising, setSynthesising] = useState(false);
  // The active tab lives in the URL (`?view=field`) so a filtered Field Reports view
  // is a link and survives a reload; the field filters share the same search params.
  const [params, setParams] = useSearchParams();
  const view: View = VIEWS.includes(params.get("view") as View) ? (params.get("view") as View) : "studio";
  const setView = (next: View) => {
    const sp = new URLSearchParams();
    if (next !== "studio") sp.set("view", next);
    setParams(sp, { replace: true });
  };

  // Inside the hub the project is fixed by the route and the selectors are hidden;
  // outside it the selector is the only source. One value, so every consumer below
  // cannot drift from what the heading claims.
  const scopedProject = projectId ?? projectFilter;

  const templates = useQuery({ queryKey: queryKeys.reportTemplates, queryFn: async () => (await listReportTemplates()).data ?? [] });
  const projects = useQuery({ queryKey: queryKeys.projects, queryFn: async () => (await listProjects()).data ?? [] });

  const cards = templates.data ?? [];
  const active = cards.find((c) => c.template === selected) ?? cards.find((c) => c.available);
  const canEdit = hasPermission("manage_reports");

  return (
    <div className="space-y-6">
      <PageHeader
        title="Reports"
        description="Narrative reports whose figures come from approved records only. Write the prose, resolve any flagged number, then sign off."
        actions={
          view === "studio" && active?.available && canEdit ? (
            // A synthesis is generated from field reports, not authored from a blank
            // period — its dialog asks which reports, not which scope anchor.
            <Button onClick={() => (active.template === "project_synthesis" ? setSynthesising(true) : setCreating(active))}>
              {active.template === "project_synthesis" ? <Sparkles className="mr-1.5 h-4 w-4" /> : <Plus className="mr-1.5 h-4 w-4" />}
              {active.template === "project_synthesis" ? "Generate project report" : active.rollup ? `Generate ${active.label.toLowerCase()}` : `New ${active.label.toLowerCase()}`}
            </Button>
          ) : null
        }
      />

      <Tabs
        tabs={[
          { key: "studio", label: "Studio" },
          { key: "pool", label: "Official pool" },
          { key: "field", label: "Field reports" },
        ]}
        active={view}
        onChange={(key) => setView(key as View)}
      />

      {view === "field" ? (
        <FieldReportsPanel
          templates={cards}
          projectId={projectId}
          onOpen={(report) => navigate(projectId ? `/projects/${projectId}/reporting/reports/${report.template}/${report.id}` : `/reports/${report.template}/${report.id}`)}
          onSynthesisCreated={(reportId) => navigate(projectId ? `/projects/${projectId}/reporting/reports/project_synthesis/${reportId}` : `/reports/project_synthesis/${reportId}`)}
        />
      ) : view === "pool" ? (
        <>
          {/* No selector inside a project: the tab already answers "which project",
              and a control that could disagree with its heading is a way to show one
              project's reports under another's name. */}
          <div className={projectId ? "hidden" : "flex justify-end"}>
            <div className="w-64">
              <Select value={projectFilter || "all"} onValueChange={(v) => setProjectFilter(v === "all" ? "" : v)}>
                <SelectTrigger aria-label="Filter the pool by project">
                  <SelectValue />
                </SelectTrigger>
                <SelectContent>
                  <SelectItem value="all">All projects</SelectItem>
                  {(projects.data ?? []).map((p) => (
                    <SelectItem key={p.id} value={p.id}>
                      {p.name}
                    </SelectItem>
                  ))}
                </SelectContent>
              </Select>
            </div>
          </div>
          <OfficialPoolPanel templates={cards.filter((card) => card.available)} projectFilter={scopedProject} />
        </>
      ) : (
        <>
          {templates.isLoading ? (
            <Spinner />
          ) : (
            <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
              {cards.map((card) => (
                <TemplateTile key={card.template} card={card} selected={card.template === active?.template} onSelect={() => card.available && setSelected(card.template)} />
              ))}
            </div>
          )}

          {active?.available ? (
            <div className="space-y-3">
              <div className="flex flex-wrap items-center justify-between gap-3">
                <h2 className="text-h2 text-foreground">{active.label} instances</h2>
                <div className={projectId ? "hidden" : "w-64"}>
                  <Select value={projectFilter || "all"} onValueChange={(v) => setProjectFilter(v === "all" ? "" : v)}>
                    <SelectTrigger aria-label="Filter by project">
                      <SelectValue />
                    </SelectTrigger>
                    <SelectContent>
                      <SelectItem value="all">All projects</SelectItem>
                      {(projects.data ?? []).map((p) => (
                        <SelectItem key={p.id} value={p.id}>
                          {p.name}
                        </SelectItem>
                      ))}
                    </SelectContent>
                  </Select>
                </div>
              </div>
              <ReportInstanceList
                template={active.template}
                filters={scopedProject ? { project: scopedProject } : {}}
                onOpen={(reportId) => navigate(projectId ? `/projects/${projectId}/reporting/reports/${active.template}/${reportId}` : `/reports/${active.template}/${reportId}`)}
                emptyAction={canEdit ? () => setCreating(active) : undefined}
              />
            </div>
          ) : (
            <EmptyState icon={FileBarChart} title="No template selected" description="Pick an available template to see its reports." />
          )}
        </>
      )}

      {synthesising ? (
        <GenerateSynthesisDialog
          open
          onOpenChange={(open) => !open && setSynthesising(false)}
          filters={scopedProject ? { project: scopedProject } : {}}
          period={{ mode: "any" }}
          templates={cards}
          projectId={projectId}
          onCreated={(reportId) => navigate(projectId ? `/projects/${projectId}/reporting/reports/project_synthesis/${reportId}` : `/reports/project_synthesis/${reportId}`)}
        />
      ) : null}

      {creating ? (
        <NewReportDialog
          template={creating}
          open
          // Carry over the project the page is already filtered by: an Activity Report
          // cannot list its activities until a project is chosen, and asking again for
          // something the user just picked left the field disabled and looking broken.
          initialProject={scopedProject}
          onOpenChange={(open) => !open && setCreating(null)}
          onCreated={(reportId) => navigate(projectId ? `/projects/${projectId}/reporting/reports/${creating.template}/${reportId}` : `/reports/${creating.template}/${reportId}`)}
        />
      ) : null}
    </div>
  );
}

function TemplateTile({ card, selected, onSelect }: { card: TemplateCard; selected: boolean; onSelect: () => void }) {
  return (
    <Card
      role={card.available ? "button" : undefined}
      tabIndex={card.available ? 0 : undefined}
      onClick={onSelect}
      onKeyDown={(e) => {
        if (card.available && (e.key === "Enter" || e.key === " ")) {
          e.preventDefault();
          onSelect();
        }
      }}
      className={cn(
        "transition-colors",
        card.available ? "cursor-pointer hover:border-ring" : "opacity-60",
        selected && "border-ring ring-1 ring-ring",
      )}
    >
      <CardContent className="space-y-2 pt-4">
        <div className="flex items-start justify-between gap-2">
          <h3 className="text-h3 text-foreground">{card.label}</h3>
          {card.available ? (
            <div className="flex items-center gap-1">
              {card.requires_ai ? (
                <Badge variant="default" className="gap-1">
                  <Sparkles className="h-3 w-3" /> AI
                </Badge>
              ) : null}
              {card.rollup ? <Badge variant="outline">Roll-up</Badge> : null}
              <Badge variant="outline">{card.section_count} sections</Badge>
            </div>
          ) : (
            <Badge variant="outline" className="gap-1" title={card.requires_ai ? "Drafted with AI — needs Tier A on this instance" : undefined}>
              <Lock className="h-3 w-3" /> {card.requires_ai ? "Needs AI Tier A" : "Later phase"}
            </Badge>
          )}
        </div>
        <p className="text-small text-muted-foreground">{card.description}</p>
      </CardContent>
    </Card>
  );
}
