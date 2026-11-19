import { useQuery } from "@tanstack/react-query";
import { useMemo, useState } from "react";
import { useSearchParams } from "react-router-dom";

import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent } from "@/components/ui/card";
import { DataTable, type Column } from "@/components/ui/data-table";
import { Field } from "@/components/ui/field";
import { Input } from "@/components/ui/input";
import { PageHeader } from "@/components/ui/page-header";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { AUDIT_VERBS, searchAudit, type AuditEvent, type AuditFilters } from "@/features/dashboard/api";
import { queryKeys } from "@/lib/query-keys";

const ANY = "__any__";
const PAGE_SIZE = 25;

const VERB_LABEL: Record<string, string> = Object.fromEntries(AUDIT_VERBS.map((v) => [v.value, v.label]));

const COLUMNS: Column<AuditEvent>[] = [
  { key: "created_at", header: "When", render: (e) => <span className="whitespace-nowrap text-muted-foreground">{new Date(e.created_at).toLocaleString()}</span> },
  { key: "verb", header: "Action", render: (e) => <Badge variant="outline">{VERB_LABEL[e.verb] ?? e.verb}</Badge> },
  { key: "actor_email", header: "Actor", render: (e) => e.actor_email || <span className="text-muted-foreground">system</span> },
  { key: "entity_type", header: "Entity", render: (e) => <span className="font-mono text-caption text-foreground">{e.entity_type || "—"}</span> },
  { key: "entity_id", header: "Entity ID", render: (e) => <span className="font-mono text-caption text-muted-foreground">{e.entity_id || "—"}</span> },
  { key: "ip", header: "IP", render: (e) => e.ip || "—" },
];

/**
 * Audit Explorer (W-SYS-041) — admins filter the append-only log by actor,
 * entity, verb, and date range. Reachable from a dashboard provenance drill-down
 * (?entity_type=…) to close the P-QA-7 ≤5-min trace path (W-NFR-006).
 */
export function AuditExplorerPage() {
  const [params] = useSearchParams();
  const [verb, setVerb] = useState<string>("");
  const [actorEmail, setActorEmail] = useState("");
  const [entityType, setEntityType] = useState(params.get("entity_type") ?? "");
  const [entityId, setEntityId] = useState(params.get("entity_id") ?? "");
  const [dateFrom, setDateFrom] = useState("");
  const [dateTo, setDateTo] = useState("");
  const [page, setPage] = useState(0);

  const filters: AuditFilters = useMemo(
    () => ({
      ...(verb ? { verb } : {}),
      ...(actorEmail ? { actor_email: actorEmail } : {}),
      ...(entityType ? { entity_type: entityType } : {}),
      ...(entityId ? { entity_id: entityId } : {}),
      ...(dateFrom ? { date_from: new Date(dateFrom).toISOString() } : {}),
      ...(dateTo ? { date_to: new Date(dateTo).toISOString() } : {}),
      limit: PAGE_SIZE,
      offset: page * PAGE_SIZE,
    }),
    [verb, actorEmail, entityType, entityId, dateFrom, dateTo, page],
  );

  const query = useQuery({
    queryKey: queryKeys.auditEvents(JSON.stringify(filters)),
    queryFn: async () => (await searchAudit(filters)).data,
  });

  const total = query.data?.count ?? 0;
  const rows = query.data?.results ?? [];
  const from = total === 0 ? 0 : page * PAGE_SIZE + 1;
  const to = Math.min(total, (page + 1) * PAGE_SIZE);

  // Any filter edit resets to page 0.
  const onFilter = <T,>(setter: (v: T) => void) => (v: T) => {
    setPage(0);
    setter(v);
  };

  return (
    <div className="space-y-6">
      <PageHeader title="Audit Explorer" description="Every write, review, export, and login is recorded here — append-only (W-SYS-041)." />

      <Card>
        <CardContent className="grid gap-3 pt-6 sm:grid-cols-2 lg:grid-cols-3">
          <Field label="Action" htmlFor="audit-verb">
            <Select value={verb || ANY} onValueChange={onFilter((v) => setVerb(v === ANY ? "" : v))}>
              <SelectTrigger id="audit-verb">
                <SelectValue placeholder="Any action" />
              </SelectTrigger>
              <SelectContent>
                <SelectItem value={ANY}>Any action</SelectItem>
                {AUDIT_VERBS.map((v) => (
                  <SelectItem key={v.value} value={v.value}>
                    {v.label}
                  </SelectItem>
                ))}
              </SelectContent>
            </Select>
          </Field>
          <Field label="Actor email" htmlFor="audit-actor">
            <Input id="audit-actor" value={actorEmail} onChange={(e) => onFilter(setActorEmail)(e.target.value)} placeholder="name@org…" />
          </Field>
          <Field label="Entity type" htmlFor="audit-entity">
            <Input id="audit-entity" value={entityType} onChange={(e) => onFilter(setEntityType)(e.target.value)} placeholder="e.g. mobilization.Stakeholder" />
          </Field>
          <Field label="Entity ID" htmlFor="audit-entity-id">
            <Input id="audit-entity-id" value={entityId} onChange={(e) => onFilter(setEntityId)(e.target.value)} placeholder="record UUID" />
          </Field>
          <Field label="From" htmlFor="audit-from">
            <Input id="audit-from" type="datetime-local" value={dateFrom} onChange={(e) => onFilter(setDateFrom)(e.target.value)} />
          </Field>
          <Field label="To" htmlFor="audit-to">
            <Input id="audit-to" type="datetime-local" value={dateTo} onChange={(e) => onFilter(setDateTo)(e.target.value)} />
          </Field>
        </CardContent>
      </Card>

      <DataTable
        columns={COLUMNS}
        rows={rows}
        loading={query.isLoading}
        error={query.isError ? "We couldn't load the audit log." : null}
        onRetry={() => query.refetch()}
        empty="No audit events match these filters."
      />

      <div className="flex items-center justify-between">
        <p className="text-small text-muted-foreground">
          {total === 0 ? "No events" : `Showing ${from}–${to} of ${total.toLocaleString()}`}
        </p>
        <div className="flex gap-2">
          <Button variant="secondary" size="sm" disabled={page === 0} onClick={() => setPage((p) => Math.max(0, p - 1))}>
            Previous
          </Button>
          <Button variant="secondary" size="sm" disabled={to >= total} onClick={() => setPage((p) => p + 1)}>
            Next
          </Button>
        </div>
      </div>
    </div>
  );
}
