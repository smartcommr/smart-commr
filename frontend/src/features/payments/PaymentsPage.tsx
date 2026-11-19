import { keepPreviousData, useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Banknote, Plus, ScanLine, ShieldAlert } from "lucide-react";
import { useState } from "react";
import { useNavigate } from "react-router-dom";
import { toast } from "sonner";

import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent } from "@/components/ui/card";
import { DataTable, type Column } from "@/components/ui/data-table";
import { Dialog, DialogContent, DialogFooter, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { EmptyState } from "@/components/ui/empty-state";
import { Field } from "@/components/ui/field";
import { Input } from "@/components/ui/input";
import { PageHeader } from "@/components/ui/page-header";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { Spinner } from "@/components/ui/spinner";
import { Tabs } from "@/components/ui/tabs";
import { SearchFilterBar } from "@/components/ui/search-filter-bar";
import { useAuth } from "@/features/auth/context";
import { listProjects } from "@/features/projects/api";
import { queryKeys } from "@/lib/query-keys";
import { useListFilters } from "@/lib/use-list-filters";

import {
  createPaymentSheet,
  EXTRACT_IN_FLIGHT,
  EXTRACT_STATE_VARIANT,
  listPaymentExtracts,
  listPaymentSessions,
  listPaymentSheets,
  naira,
  SOURCE_LABEL,
  STATUS_VARIANT,
  type PaymentSheetSummary,
  type SessionOption,
} from "./api";
import { PaymentExtractReview } from "./PaymentExtractReview";

/**
 * REP-03 Payment Sheets (W-REP-006). Isolated on purpose: this is the only screen
 * in the platform that shows bank details, and every view you take here is written
 * to the audit log.
 *
 * Two audiences, one page. `manage_payments` builds and works the sheets; a report
 * author gets the same list and detail with account numbers and phones masked by the
 * API, and none of the affordances that would 403 (W-UI-006).
 */
/**
 * The payment-sheet pool, or one community's slice of it.
 *
 * Pass `communityId` to embed it under a community's Monitoring tab: the list is
 * then the sheets paid for that community, the project selector goes (the
 * community already fixes the project), and the page furniture — header, the
 * financial-PII notice — is left to the host, which has its own. Everything else
 * is the same component, because a sheet opened from a community and a sheet
 * opened from the pool must be the same record with the same masking.
 */
export function PaymentsPage({ communityId }: { communityId?: string } = {}) {
  const navigate = useNavigate();
  const queryClient = useQueryClient();
  const { hasPermission } = useAuth();
  const canManage = hasPermission("manage_payments");
  const embedded = Boolean(communityId);
  const [projectFilter, setProjectFilter] = useState("");
  const [status, setStatus] = useState("all");
  const [creating, setCreating] = useState(false);
  const [openExtract, setOpenExtract] = useState<string | null>(null);

  const { filters: searchFilters, set: setSearch, clear: clearSearch } = useListFilters(["search"]);
  const filters = {
    ...(communityId ? { community: communityId } : {}),
    ...(projectFilter ? { project: projectFilter } : {}),
    ...(status === "all" ? {} : { status }),
    ...searchFilters,
  };
  const sheets = useQuery({
    queryKey: queryKeys.paymentSheets(JSON.stringify(filters)),
    queryFn: async () => (await listPaymentSheets(filters)).data ?? [],
    placeholderData: keepPreviousData,
  });
  const projects = useQuery({ queryKey: queryKeys.projects, queryFn: async () => (await listProjects()).data ?? [] });

  const columns: Column<PaymentSheetSummary>[] = [
    {
      key: "activity",
      header: "Activity",
      render: (sheet) => (
        <div>
          <div className="font-medium text-foreground">{sheet.activity_title}</div>
          <div className="text-caption text-muted-foreground">
            {sheet.activity_location || "—"}
            {sheet.activity_start ? ` · ${sheet.activity_start}` : ""}
          </div>
        </div>
      ),
    },
    {
      key: "status",
      header: "Status",
      render: (sheet) => (
        <div className="flex flex-wrap items-center gap-1.5">
          <Badge variant={STATUS_VARIANT[sheet.status]}>{sheet.status_label}</Badge>
          {/* Where the sheet came from, so a field-filed sheet held for its
              attendance is never read as a draft somebody forgot about. */}
          {sheet.source === "field" ? <Badge variant="outline">{SOURCE_LABEL[sheet.source]}</Badge> : null}
        </div>
      ),
    },
    {
      key: "rows",
      header: "Attendees",
      render: (sheet) => (
        <span className="text-muted-foreground tabular-nums">
          {sheet.paid_count} payable{sheet.excluded_count ? ` · ${sheet.excluded_count} excluded` : ""}
        </span>
      ),
    },
    { key: "total", header: "Total", className: "text-right", render: (sheet) => <span className="tabular-nums text-foreground">{naira(sheet.total_amount)}</span> },
    {
      key: "gaps",
      header: "",
      className: "text-right",
      render: (sheet) => {
        if (sheet.status === "rejected") {
          const unmatched = sheet.validation?.unmatched ?? [];
          return <Badge variant="destructive">{unmatched.length || "some"} not on attendance</Badge>;
        }
        if (sheet.status === "awaiting_attendance") return <Badge variant="warning">Waiting for attendance</Badge>;
        if (sheet.status === "draft" && sheet.incomplete_count) return <Badge variant="warning">{sheet.incomplete_count} incomplete</Badge>;
        return <span className="text-muted-foreground">—</span>;
      },
    },
  ];

  return (
    <div className="space-y-6">
      {openExtract ? (
        <PaymentExtractReview
          extractId={openExtract}
          onClose={() => setOpenExtract(null)}
          onCommitted={() => {
            queryClient.invalidateQueries({ queryKey: queryKeys.paymentSheets(JSON.stringify(filters)) });
          }}
        />
      ) : null}
      {embedded ? (
        canManage ? (
          <div className="flex justify-end">
            <Button onClick={() => setCreating(true)}>
              <Plus className="mr-1.5 h-4 w-4" /> New from session
            </Button>
          </div>
        ) : null
      ) : (
        <PageHeader
          title="Payment sheets"
          description={
            canManage
              ? "Participant disbursement sheets, prefilled from a committed attendance session. Bank details are restricted to the payments role and every view and export is audited."
              : "Participant disbursement sheets for your projects, with bank details masked. Every view is audited."
          }
          actions={
            canManage ? (
              <Button onClick={() => setCreating(true)}>
                <Plus className="mr-1.5 h-4 w-4" /> New from session
              </Button>
            ) : null
          }
        />
      )}

      <Card>
        <CardContent className="flex items-start gap-2 pt-4 text-small text-muted-foreground">
          <ShieldAlert className="mt-0.5 h-4 w-4 shrink-0 text-warning" />
          <span>
            {canManage
              ? "These sheets hold financial personal data. Account numbers are masked for every role except this one, an attendee who is not paid is excluded with a reason rather than removed, and finalizing a sheet freezes it as the disbursement record. A sheet filed from the field is checked against the attendance for its activity before it can be finalized."
              : "These sheets hold financial personal data. You can see what each one totals and who is on it; reading or exporting the bank details needs the payments role."}
          </span>
        </CardContent>
      </Card>

      {/* Photographed sheets waiting to be entered. Above the list on purpose: a
          sheet somebody handed in at a venue is work that has arrived, and a queue
          nobody sees is a queue nobody works. */}
      {canManage ? <PendingPaperSheets communityId={communityId} onOpen={setOpenExtract} /> : null}

      <SearchFilterBar values={searchFilters} onChange={setSearch} onClear={clearSearch} placeholder="Search activity, venue or payee name…" />

      <div className="flex flex-wrap items-center justify-between gap-3">
        <Tabs
          tabs={[
            { key: "all", label: "All" },
            // Between "all" and "drafts", because a sheet needing attention is the
            // one finance has to act on and a tab nobody visits is a queue nobody
            // works (W-REP-013).
            { key: "awaiting_attendance", label: "Awaiting attendance" },
            { key: "rejected", label: "Not matched" },
            { key: "draft", label: "Drafts" },
            { key: "finalized", label: "Finalized" },
          ]}
          active={status}
          onChange={setStatus}
        />
        {/* No project selector when embedded: the community already fixes the project,
            and a selector that could contradict its host is a way to show a list the
            heading disagrees with. */}
        {embedded ? null : (
          <div className="w-64">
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
        )}
      </div>

      <DataTable
        columns={columns}
        rows={sheets.data ?? []}
        loading={sheets.isLoading}
        error={sheets.isError ? "Couldn't load payment sheets." : null}
        onRetry={() => sheets.refetch()}
        onRowClick={(sheet) => navigate(`/payments/${sheet.id}`)}
        emptyState={
          <EmptyState
            icon={Banknote}
            title="No payment sheets yet"
            description={
              canManage
                ? "A sheet starts from a committed attendance session: every attendee becomes a row you complete with bank details and an amount."
                : "Nothing has been disbursed yet. Sheets appear here once the payments role builds one from an attendance session."
            }
            action={canManage ? <Button onClick={() => setCreating(true)}>New from session</Button> : undefined}
          />
        }
      />

      {creating ? (
        <NewSheetDialog
          onClose={() => setCreating(false)}
          onCreated={(sheetId) => {
            queryClient.invalidateQueries({ queryKey: queryKeys.paymentSheetsAll });
            navigate(`/payments/${sheetId}`);
          }}
        />
      ) : null}
    </div>
  );
}

/** Session picker (FR-W-071): committed sessions only, each showing its attendee
 * count and the sheet it already has. */
function NewSheetDialog({ onClose, onCreated }: { onClose: () => void; onCreated: (sheetId: string) => void }) {
  const navigate = useNavigate();
  const [selected, setSelected] = useState<SessionOption | null>(null);
  const [notes, setNotes] = useState("");

  const sessions = useQuery({ queryKey: queryKeys.paymentSessions, queryFn: async () => (await listPaymentSessions()).data ?? [] });
  const create = useMutation({
    mutationFn: () => createPaymentSheet({ attendance_session: selected!.id, notes }),
    onSuccess: (res) => {
      if (!res.status || !res.data) {
        toast.error(res.message);
        return;
      }
      toast.success("Sheet prefilled from the session's attendees");
      onCreated(res.data.id);
    },
  });

  const options = sessions.data ?? [];

  return (
    <Dialog open onOpenChange={(open) => !open && onClose()}>
      <DialogContent className="sm:max-w-2xl">
        <DialogHeader>
          <DialogTitle>New payment sheet</DialogTitle>
        </DialogHeader>
        <div className="space-y-4">
          <p className="text-small text-muted-foreground">
            Pick the committed attendance session being paid for. Every attendee on it becomes a row — nobody is added or dropped here, so the sheet stays a complete account
            of who attended.
          </p>
          {sessions.isLoading ? (
            <Spinner />
          ) : options.length === 0 ? (
            <EmptyState
              icon={Banknote}
              title="No committed sessions"
              description="Record attendance for the activity first — a session with attendees is what a payment sheet is built from."
            />
          ) : (
            <div className="max-h-72 space-y-2 overflow-y-auto">
              {options.map((session) => {
                const taken = Boolean(session.payment_sheet);
                const active = selected?.id === session.id;
                return (
                  <button
                    key={session.id}
                    type="button"
                    onClick={() => (taken ? navigate(`/payments/${session.payment_sheet}`) : setSelected(session))}
                    className={`flex w-full items-start justify-between gap-3 rounded-md border px-3 py-2 text-left transition-colors ${
                      active ? "border-ring ring-1 ring-ring" : "border-border hover:border-ring"
                    }`}
                  >
                    <div>
                      <div className="text-body font-medium text-foreground">{session.activity_title}</div>
                      <div className="text-caption text-muted-foreground">
                        {session.community_name || "—"}
                        {session.activity_start ? ` · ${session.activity_start}` : ""} · {session.attendee_count} attendee
                        {session.attendee_count === 1 ? "" : "s"} · {session.source}
                      </div>
                    </div>
                    {taken ? <Badge variant="outline">Sheet exists — open</Badge> : null}
                  </button>
                );
              })}
            </div>
          )}
          {selected ? (
            <Field label="Notes (optional)" htmlFor="sheet-notes" hint="What this disbursement covers, e.g. transport reimbursement.">
              <Input id="sheet-notes" value={notes} onChange={(e) => setNotes(e.target.value)} />
            </Field>
          ) : null}
        </div>
        <DialogFooter>
          <Button variant="ghost" onClick={onClose}>
            Cancel
          </Button>
          <Button onClick={() => create.mutate()} disabled={!selected || create.isPending}>
            {create.isPending ? "Creating…" : "Create sheet"}
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}

/**
 * The paper queue: sheets photographed at a venue and not yet entered.
 *
 * Polls while anything is in flight, because the transcription lands asynchronously —
 * the gateway cannot push, so the caller collects on every read.
 */
function PendingPaperSheets({ communityId, onOpen }: { communityId?: string; onOpen: (id: string) => void }) {
  const query = useQuery({
    queryKey: queryKeys.paymentExtracts(communityId),
    queryFn: async () => (await listPaymentExtracts(communityId ? { community: communityId } : {})).data ?? [],
    refetchInterval: (q) => ((q.state.data ?? []).some((e) => EXTRACT_IN_FLIGHT.includes(e.state)) ? 3000 : false),
  });

  const pending = (query.data ?? []).filter((extract) => extract.state !== "committed" && extract.state !== "rejected");
  if (pending.length === 0) return null;

  return (
    <Card>
      <CardContent className="space-y-2 pt-4">
        <div className="flex items-center gap-2">
          <ScanLine className="h-4 w-4 text-muted-foreground" />
          <p className="text-small font-medium text-foreground">
            {pending.length} photographed sheet{pending.length > 1 ? "s" : ""} to enter
          </p>
        </div>
        {pending.map((extract) => (
          <button
            key={extract.id}
            type="button"
            onClick={() => onOpen(extract.id)}
            className="flex w-full items-center justify-between gap-3 rounded-md border p-2 text-left hover:bg-muted/40"
          >
            <span className="min-w-0">
              <span className="block truncate text-body text-foreground">{extract.activity_title}</span>
              <span className="text-caption text-muted-foreground">
                {extract.activity_start ?? "—"}
                {extract.page_count > 1 ? ` · ${extract.page_count} pages` : ""}
                {extract.row_count ? ` · ${extract.row_count} rows read` : ""}
                {extract.flag_count ? ` · ${extract.flag_count} to check` : ""}
              </span>
            </span>
            <Badge variant={EXTRACT_STATE_VARIANT[extract.state]}>{extract.state_label}</Badge>
          </button>
        ))}
      </CardContent>
    </Card>
  );
}
