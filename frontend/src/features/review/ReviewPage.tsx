import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { useParams } from "react-router-dom";
import { toast } from "sonner";

import { Badge, type BadgeProps } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { DataTable, type Column } from "@/components/ui/data-table";
import { Field } from "@/components/ui/field";
import { Input } from "@/components/ui/input";
import { Sheet, SheetBody, SheetContent, SheetFooter, SheetHeader, SheetTitle } from "@/components/ui/sheet";
import { Skeleton } from "@/components/ui/skeleton";
import { Spinner } from "@/components/ui/spinner";
import { Tabs } from "@/components/ui/tabs";
import { queryKeys } from "@/lib/query-keys";

import { getSubmission, listQueue, reviewAction, type ReviewActionKind, type Submission } from "./api";
import { SubmissionAnswers } from "./SubmissionAnswers";

const STATE_TABS = [
  { key: "", label: "All open" },
  { key: "synced", label: "Awaiting review" },
  { key: "under_review", label: "Under review" },
];

// `superseded` falls through to the neutral default on purpose: the record was replaced by
// its own author before review began, which is not a verdict and must not read as one
// (sync contract §7.6). It never appears in the queue — the queue lists open states — but it
// can appear on a submission opened directly or reached from an audit trail.
const stateTone = (state: string): BadgeProps["variant"] =>
  state === "approved" ? "success" : state === "rejected" ? "destructive" : state === "redo_requested" || state === "under_review" ? "warning" : "default";

const COLUMNS: Column<Submission>[] = [
  {
    key: "tool_name",
    header: "Tool",
    render: (s) => (
      <div>
        <div className="font-medium text-foreground">{s.tool_name}</div>
        <div className="text-caption text-muted-foreground">{s.tool_code}</div>
      </div>
    ),
  },
  { key: "community_name", header: "Community", render: (s) => s.community_name || "—" },
  { key: "submitted_by", header: "Submitted by", render: (s) => s.submitted_by || "—" },
  { key: "state", header: "State", render: (s) => <Badge variant={stateTone(s.state)}>{s.state.replace("_", " ")}</Badge> },
  { key: "created_at", header: "Received", render: (s) => <span className="text-muted-foreground">{new Date(s.created_at).toLocaleString()}</span> },
];

const PAGE_SIZE = 50;

export function ReviewPage() {
  const { projectId = "" } = useParams();
  const [state, setState] = useState("");
  const [tool, setTool] = useState("");
  const [page, setPage] = useState(0);
  const [openId, setOpenId] = useState<string | null>(null);

  const filters: Record<string, string> = { project: projectId, limit: String(PAGE_SIZE), offset: String(page * PAGE_SIZE) };
  if (state) filters.state = state;
  if (tool) filters.tool_code = tool;

  const queueQuery = useQuery({
    queryKey: queryKeys.reviewQueue(JSON.stringify(filters)),
    queryFn: async () => (await listQueue(filters)).data,
    // A reviewer working a backlog jumps pages constantly; keeping the previous
    // page on screen while the next loads avoids a full-table skeleton flash.
    placeholderData: (previous) => previous,
  });

  // Any filter change is a new queue — go back to its first page.
  const onFilter = (apply: () => void) => {
    apply();
    setPage(0);
  };

  const total = queueQuery.data?.count ?? 0;
  const shown = queueQuery.data?.items ?? [];
  const from = total === 0 ? 0 : page * PAGE_SIZE + 1;
  const to = page * PAGE_SIZE + shown.length;
  const hasMore = to < total;

  return (
    <div className="space-y-6">
      <div className="flex flex-col gap-4 sm:flex-row sm:items-center sm:justify-between">
        <Tabs tabs={STATE_TABS} active={state} onChange={(next) => onFilter(() => setState(next))} />
        <Input value={tool} onChange={(e) => onFilter(() => setTool(e.target.value))} placeholder="Filter by tool code…" className="sm:w-56" />
      </div>

      <DataTable
        columns={COLUMNS}
        rows={shown}
        loading={queueQuery.isLoading}
        error={queueQuery.isError ? "The review queue didn't load." : null}
        onRetry={() => queueQuery.refetch()}
        onRowClick={(s) => setOpenId(s.id)}
        empty="No submissions awaiting review."
      />

      {total > 0 ? (
        <div className="flex items-center justify-between text-small text-muted-foreground">
          <span aria-live="polite">
            Showing {from}–{to} of {total} awaiting review
          </span>
          <div className="flex gap-2">
            <Button variant="secondary" size="sm" disabled={page === 0} onClick={() => setPage((p) => Math.max(0, p - 1))}>
              Previous
            </Button>
            <Button variant="secondary" size="sm" disabled={!hasMore} onClick={() => setPage((p) => p + 1)}>
              Next
            </Button>
          </div>
        </div>
      ) : null}

      <ReviewSheet submissionId={openId} onClose={() => setOpenId(null)} />
    </div>
  );
}

function ReviewSheet({ submissionId, onClose }: { submissionId: string | null; onClose: () => void }) {
  const queryClient = useQueryClient();
  const [reason, setReason] = useState("");
  const [reasonCode, setReasonCode] = useState("");

  const query = useQuery({
    queryKey: queryKeys.submission(submissionId ?? ""),
    queryFn: async () => (await getSubmission(submissionId!)).data,
    enabled: !!submissionId,
  });

  const act = useMutation({
    mutationFn: (action: ReviewActionKind) => reviewAction(submissionId!, action, reasonCode, reason),
    onSuccess: (res) => {
      if (res.status) {
        toast.success(res.message);
        queryClient.invalidateQueries({ queryKey: ["review"] });
        close();
      } else {
        toast.error(res.message);
      }
    },
  });

  const close = () => {
    setReason("");
    setReasonCode("");
    onClose();
  };

  const submission = query.data;
  const needsReason = !reasonCode.trim() && !reason.trim();

  return (
    <Sheet open={!!submissionId} onOpenChange={(o) => (o ? undefined : close())}>
      <SheetContent side="right" className="sm:max-w-xl">
        <SheetHeader>
          <SheetTitle>{submission ? `${submission.tool_name} · v${submission.form_version}` : "Submission"}</SheetTitle>
          {submission ? (
            <div className="flex flex-wrap gap-x-6 gap-y-1 text-small text-muted-foreground">
              <span>
                Submitted by <span className="font-medium text-foreground">{submission.submitted_by || "—"}</span>
              </span>
              <span>
                Community <span className="font-medium text-foreground">{submission.community_name || "—"}</span>
              </span>
            </div>
          ) : null}
        </SheetHeader>

        <SheetBody className="space-y-4">
          {query.isLoading || !submission ? (
            <div className="space-y-2">
              <Skeleton className="h-4 w-3/4" />
              <Skeleton className="h-4 w-1/2" />
              <Skeleton className="h-32 w-full" />
            </div>
          ) : (
            <>
              <AnswerPanel submission={submission} />
              <div className="grid gap-3 sm:grid-cols-2">
                <Field label="Reason code" htmlFor="r-code" hint="Required to reject or request a redo.">
                  <Input id="r-code" value={reasonCode} onChange={(e) => setReasonCode(e.target.value)} placeholder="e.g. incomplete" />
                </Field>
                <Field label="Reason note" htmlFor="r-note">
                  <Input id="r-note" value={reason} onChange={(e) => setReason(e.target.value)} placeholder="Optional detail" />
                </Field>
              </div>
            </>
          )}
        </SheetBody>

        <SheetFooter>
          <Button variant="outline" onClick={() => act.mutate("request_redo")} disabled={act.isPending || needsReason || !submission}>
            Request redo
          </Button>
          <Button variant="destructive" onClick={() => act.mutate("reject")} disabled={act.isPending || needsReason || !submission}>
            Reject
          </Button>
          <Button onClick={() => act.mutate("approve")} disabled={act.isPending || !submission}>
            {act.isPending ? <Spinner /> : "Approve submission"}
          </Button>
        </SheetFooter>
      </SheetContent>
    </Sheet>
  );
}

const ANSWER_TABS = [
  { key: "answers", label: "Answers" },
  { key: "raw", label: "Raw JSON" },
];

/**
 * The reviewer's read of the record. `display` is the resolved tree; `payload` is
 * what the device actually stored. Both are kept: the raw view is the escape hatch
 * for the first time a document renders wrong in production, and it is also the
 * fallback when the server could not build a tree at all (`unavailable`).
 */
function AnswerPanel({ submission }: { submission: Submission }) {
  const [tab, setTab] = useState("answers");
  const display = submission.display;
  const payload = submission.payload ?? {};
  const renderable = display && !display.unavailable;

  return (
    <div className="space-y-3">
      {renderable ? <Tabs tabs={ANSWER_TABS} active={tab} onChange={setTab} /> : null}

      <div className="rounded-md border border-border bg-muted/50 p-3">
        {renderable && tab === "answers" ? (
          <SubmissionAnswers display={display} />
        ) : (
          <>
            {display?.unavailable ? (
              <p className="mb-3 text-small text-muted-foreground">
                This tool's form version is not available, so the answers are shown as captured.
              </p>
            ) : null}
            <PayloadView payload={payload} />
          </>
        )}
      </div>
    </div>
  );
}

function PayloadView({ payload }: { payload: Record<string, unknown> }) {
  const entries = Object.entries(payload);
  if (!entries.length) return <p className="text-small text-muted-foreground">Empty payload.</p>;
  return (
    <dl className="space-y-1.5 text-small">
      {entries.map(([key, value]) => (
        <div key={key} className="flex gap-2">
          <dt className="w-40 shrink-0 font-medium text-muted-foreground">{key}</dt>
          <dd className="min-w-0 break-words text-foreground">{typeof value === "object" ? JSON.stringify(value) : String(value)}</dd>
        </div>
      ))}
    </dl>
  );
}
