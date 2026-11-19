import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { AlertTriangle, Check, CheckCircle2, FileSpreadsheet, Lock, XCircle } from "lucide-react";
import { useState } from "react";
import { toast } from "sonner";

import { SheetPageRail } from "@/components/sheet-page-rail";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { Field } from "@/components/ui/field";
import { Input } from "@/components/ui/input";
import { Spinner } from "@/components/ui/spinner";
import { Textarea } from "@/components/ui/textarea";
import { queryKeys } from "@/lib/query-keys";
import { bulkCheckable, checkedCount } from "@/lib/review-gate";

import {
  addPaymentExtractPages,
  commitPaymentExtract,
  digitizePaymentExtract,
  downloadPaymentExtract,
  extractIsSettling,
  getPaymentExtract,
  naira,
  rejectPaymentExtract,
  removePaymentExtractPage,
  replacePaymentExtractPage,
  savePaymentExtractReview,
  type PaymentExtractFlag,
  type PaymentExtractRow,
} from "./api";

/**
 * Side-by-side review of a photographed payment sheet (W-REP-014, P-ADR-007).
 *
 * The image on the left, the rows on the right, and a commit the server refuses until
 * every row and every flagged cell has been looked at. That lock is the same one the
 * attendance review has, and here it is load-bearing in a way it is not there: a
 * misread name on an attendance sheet is a wrong name, and a misread digit on this
 * sheet is money in a stranger's account.
 *
 * Two things the screen deliberately makes hard to miss:
 *
 *   * **the two totals.** A payment sheet prints a payee count and a naira total at
 *     the foot of the page. The naira total is the only thing that catches `4,500`
 *     read as `45,000` — a valid amount in a valid row that no format rule can
 *     question — so the running sum sits next to it and disagreement is an error, not
 *     a hint;
 *   * **what is left to do.** The commit button says why it is disabled rather than
 *     simply being grey, because "every row visited" is not a state anybody can infer
 *     by looking.
 */
export function PaymentExtractReview({ extractId, onClose, onCommitted }: { extractId: string; onClose: () => void; onCommitted?: (sheetId: string) => void }) {
  const queryClient = useQueryClient();
  const [draft, setDraft] = useState<Record<string, Record<string, string | number | boolean | null>>>({});
  const [visited, setVisited] = useState<Set<string>>(new Set());
  // Which photograph is on the left. Owned here rather than by the rail: the *grid*
  // moves it, because a reviewer checking the account number on row 137 must be
  // looking at page 14 and not page 1.
  const [activePage, setActivePage] = useState<string | null>(null);
  const [rejecting, setRejecting] = useState(false);
  const [reason, setReason] = useState("");

  const query = useQuery({
    queryKey: queryKeys.paymentExtract(extractId),
    queryFn: async () => (await getPaymentExtract(extractId)).data,
    // The transcription lands asynchronously, so the screen polls while the model
    // reads — the gateway cannot push, and the caller collects on every read.
    refetchInterval: (q) => (extractIsSettling(q.state.data) ? 3000 : false),
  });

  const extract = query.data;
  const invalidate = () => {
    queryClient.invalidateQueries({ queryKey: queryKeys.paymentExtract(extractId) });
    queryClient.invalidateQueries({ queryKey: queryKeys.paymentExtracts() });
  };

  const save = useMutation({
    mutationFn: (body: Parameters<typeof savePaymentExtractReview>[1]) => savePaymentExtractReview(extractId, body),
    onSuccess: (res) => {
      if (!res.status) {
        toast.error(res.message);
        return;
      }
      setDraft({});
      setVisited(new Set());
      invalidate();
    },
  });

  const digitize = useMutation({
    mutationFn: () => digitizePaymentExtract(extractId),
    onSuccess: (res) => (res.status ? invalidate() : toast.error(res.message)),
  });

  // Add, replace and remove all answer with the whole bundle, so one mutation covers
  // the three: the caller hands over the request.
  const pageMutation = useMutation({
    mutationFn: (run: () => ReturnType<typeof addPaymentExtractPages>) => run(),
    onSuccess: (res) => {
      if (!res.status) {
        toast.error(res.message);
        return;
      }
      toast.success(res.message);
      invalidate();
    },
  });

  const commit = useMutation({
    mutationFn: () => commitPaymentExtract(extractId),
    onSuccess: (res) => {
      if (!res.status) {
        // The refusal names what is left; showing it is the point of the lock.
        toast.error(res.message);
        invalidate();
        return;
      }
      toast.success("Payment sheet committed");
      invalidate();
      onCommitted?.(res.data!.sheet.id);
      onClose();
    },
  });

  const reject = useMutation({
    mutationFn: () => rejectPaymentExtract(extractId, reason),
    onSuccess: (res) => {
      if (!res.status) {
        toast.error(res.message);
        return;
      }
      toast.success("Sheet rejected — the officer will see the reason");
      invalidate();
      onClose();
    },
  });

  if (query.isLoading || !extract) {
    return (
      <Dialog open onOpenChange={onClose}>
        <DialogContent className="sm:max-w-[95vw]">
          <Spinner />
        </DialogContent>
      </Dialog>
    );
  }

  const rows = extract.rows.map((row) => ({ ...row, values: { ...cellValues(row), ...(draft[row.row_id] ?? {}) } }));
  const flagsByRow = new Map<string, PaymentExtractFlag[]>();
  const sheetFlags: PaymentExtractFlag[] = [];
  extract.flags.forEach((flag) => {
    if (!flag.row_id) sheetFlags.push(flag);
    else flagsByRow.set(flag.row_id, [...(flagsByRow.get(flag.row_id) ?? []), flag]);
  });

  const activePageNumber = extract.pages.find((page) => page.id === activePage)?.page_number ?? 1;
  const scope = { activePage, pageCount: extract.pages.length, checked: visited };
  // A page, never the bundle — `lib/review-gate` holds the rule and the reasoning, and
  // both paper-sheet reviews share it so it cannot drift on one screen only. It matters
  // most here: a misread name is a wrong name, a misread digit is money in a stranger's
  // account, and no format rule flags a transposed NUBAN.
  const clearable = bulkCheckable(rows, scope);

  /** Refused for a masked reader too: somebody who cannot see the account numbers
   *  cannot have checked them. (The server refuses the save as well.) */
  const checkActivePage = () =>
    setVisited((current) => {
      const next = new Set(current);
      for (const row of clearable) next.add(row.row_id);
      return next;
    });

  const runningTotal = rows.reduce((sum, row) => sum + (Number(row.values.amount) || 0), 0);
  const statedAmount = extract.header.stated_amount?.value ?? null;
  const dirty = Object.keys(draft).length > 0 || visited.size > 0;

  const patch = (rowId: string, column: string, value: string | number | boolean | null) =>
    setDraft((current) => ({ ...current, [rowId]: { ...(current[rowId] ?? {}), [column]: value } }));

  const submitReview = () =>
    save.mutate({
      rows: rows.map((row) => ({ row_id: row.row_id, page: row.page, values: row.values })),
      visited_rows: [...visited].filter((id) => rows.some((row) => row.row_id === id)),
      visited_flags: [...visited].filter((id) => extract.flags.some((flag) => flag.id === id)),
    });

  return (
    <Dialog open onOpenChange={onClose}>
      <DialogContent className="max-h-[95vh] overflow-hidden sm:max-w-[95vw]">
        <DialogHeader>
          <DialogTitle>
            {extract.activity_title}
            <Badge variant="outline" className="ml-2">
              {extract.state_label}
            </Badge>
          </DialogTitle>
        </DialogHeader>

        {extract.masked ? (
          <p className="flex items-start gap-2 text-small text-muted-foreground">
            <Lock className="mt-0.5 h-4 w-4 shrink-0" />
            Account numbers are masked for your role, so this sheet cannot be entered from here. Only the payments role can transcribe or commit it.
          </p>
        ) : null}

        <div className="grid gap-4 overflow-hidden lg:grid-cols-2">
          {/* The photographs. Without them this screen has no purpose — it exists to
              compare a transcription against a page — so they get half the width and
              their own scroll. A real disbursement is a bundle of continuation sheets,
              so the rail steps through the pages while the grid stays one list. */}
          <div className="flex max-h-[70vh] min-h-0 flex-col">
            <SheetPageRail
              pages={extract.pages}
              activePage={activePage}
              onActivePageChange={setActivePage}
              onAddPages={extract.masked ? undefined : (ids) => pageMutation.mutate(() => addPaymentExtractPages(extractId, ids))}
              onReplacePage={extract.masked ? undefined : (pageId, mediaId) => pageMutation.mutate(() => replacePaymentExtractPage(extractId, pageId, mediaId))}
              onRemovePage={extract.masked ? undefined : (pageId) => pageMutation.mutate(() => removePaymentExtractPage(extractId, pageId))}
              busy={pageMutation.isPending}
              readOnly={extract.masked}
              label="Photographed payment sheet"
              imageAlt="The photographed payment sheet"
            />
          </div>

          <div className="max-h-[70vh] space-y-3 overflow-auto">
            {extract.state === "uploaded" ? (
              <div className="space-y-2 rounded-md border p-3">
                <p className="text-small text-muted-foreground">Nothing has been transcribed yet. Ask the model to read it, or type the rows in yourself.</p>
                <Button size="sm" onClick={() => digitize.mutate()} disabled={digitize.isPending}>
                  {digitize.isPending ? "Starting…" : "Read it with the model"}
                </Button>
              </div>
            ) : null}

            {extract.error ? (
              <p className="flex items-start gap-2 rounded-md border border-destructive/40 bg-destructive/5 p-3 text-small text-muted-foreground">
                <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0 text-destructive" /> {extract.error}
              </p>
            ) : null}

            {/* The sheet's own two totals, and the running sum beside the money one.
                This pair is what catches a digit read wrong in an otherwise valid row. */}
            <div className="grid grid-cols-2 gap-2">
              <Field label="Payees written on the sheet" htmlFor="pe-count">
                <Input
                  id="pe-count"
                  type="number"
                  defaultValue={extract.header.stated_total?.value ?? ""}
                  onBlur={(e) => save.mutate({ stated_total: e.target.value === "" ? null : Number(e.target.value) })}
                  disabled={extract.masked}
                />
              </Field>
              <Field label="Total naira written on the sheet" htmlFor="pe-amount">
                <Input
                  id="pe-amount"
                  type="number"
                  defaultValue={statedAmount ?? ""}
                  onBlur={(e) => save.mutate({ stated_amount: e.target.value === "" ? null : Number(e.target.value) })}
                  disabled={extract.masked}
                />
              </Field>
              <p className="col-span-2 text-caption text-muted-foreground">
                The rows add up to <span className="font-medium tabular-nums text-foreground">{naira(runningTotal)}</span>
                {statedAmount !== null ? (
                  runningTotal === statedAmount ? (
                    <span className="text-success"> — matching the sheet.</span>
                  ) : (
                    <span className="text-destructive"> — the sheet says {naira(statedAmount)}.</span>
                  )
                ) : null}
              </p>
            </div>

            {sheetFlags.map((flag) => (
              <FlagLine
                key={flag.id}
                flag={flag}
                visited={visited.has(flag.id)}
                onVisit={() => setVisited((v) => new Set(v).add(flag.id))}
                onShowPage={(pageNumber) => {
                  const page = extract.pages.find((candidate) => candidate.page_number === pageNumber);
                  if (page) setActivePage(page.id);
                }}
              />
            ))}

            {/* Progress, and the one bulk action. Worth its own line rather than hiding in
                a row: "how much is left" is the question a reviewer part-way down a
                sixteen-page bundle actually has, and the commit refusal answers it only
                after they have pressed the button. */}
            {rows.length ? (
              <div className="flex flex-wrap items-center gap-2 rounded-md border border-dashed px-3 py-2">
                <span className="text-caption text-muted-foreground">
                  {checkedCount(rows, visited)} of {rows.length} row(s) checked
                  {extract.pages.length > 1 ? ` · page ${activePageNumber} of ${extract.pages.length}` : ""}
                </span>
                {clearable.length > 1 && !extract.masked ? (
                  <Button size="sm" variant="ghost" className="ml-auto h-6 px-2 text-[10px]" onClick={checkActivePage}>
                    {extract.pages.length > 1
                      ? `Check all ${clearable.length} on page ${activePageNumber}`
                      : `Check all ${clearable.length}`}
                  </Button>
                ) : null}
              </div>
            ) : null}

            {rows.map((row, position) => (
              <div
                key={row.row_id}
                className={`space-y-2 rounded-md border p-3 ${row.visited_at || visited.has(row.row_id) ? "" : "border-warning/60 bg-warning/5"}`}
                // Focusing anywhere in a row brings its page up on the left. Checking a
                // NUBAN against the wrong photograph is the failure this screen exists
                // to prevent, and keeping the rail in sync by hand is how it happens.
                onFocusCapture={() => row.page && row.page !== activePage && setActivePage(row.page)}
              >
                {/* The grid runs continuously — the serial numbers do, on the paper — so
                    a page break is a marker inside one list, not sixteen separate grids.
                    Every check that spans pages needs the single list. */}
                {extract.pages.length > 1 && (position === 0 || rows[position - 1].page !== row.page) ? (
                  <button
                    type="button"
                    onClick={() => row.page && setActivePage(row.page)}
                    className={`-mx-3 -mt-3 mb-1 block w-[calc(100%+1.5rem)] rounded-t-md bg-muted/60 px-3 py-1 text-left text-caption font-medium uppercase tracking-wide ${row.page === activePage ? "text-foreground" : "text-muted-foreground hover:text-foreground"}`}
                  >
                    Page {row.page_number}
                    {row.page === activePage ? " — shown" : " — click to show"}
                  </button>
                ) : null}
                <div className="flex items-center justify-between">
                  <span className="text-caption font-medium text-muted-foreground">Row {row.index + 1}</span>
                  {row.visited_at || visited.has(row.row_id) ? (
                    <Badge variant="success" className="text-[10px]">
                      <Check className="mr-1 h-3 w-3" /> Checked
                    </Badge>
                  ) : (
                    <Button size="sm" variant="ghost" onClick={() => setVisited((v) => new Set(v).add(row.row_id))} disabled={extract.masked}>
                      Mark checked
                    </Button>
                  )}
                </div>
                <div className="grid grid-cols-2 gap-2">
                  {extract.columns.map((column) => (
                    <Field key={column.key} label={column.label} htmlFor={`${row.row_id}-${column.key}`}>
                      {column.type === "boolean" ? (
                        <select
                          id={`${row.row_id}-${column.key}`}
                          className="h-9 rounded-md border bg-background px-2 text-sm"
                          value={row.values[column.key] ? "yes" : "no"}
                          onChange={(e) => patch(row.row_id, column.key, e.target.value === "yes")}
                          disabled={extract.masked}
                        >
                          <option value="yes">Yes</option>
                          <option value="no">No</option>
                        </select>
                      ) : (
                        <Input
                          id={`${row.row_id}-${column.key}`}
                          // Wide enough to compare against the page. Narrow columns
                          // showing "Ibr…" are the one thing this screen must not do.
                          className="min-w-[9rem] tabular-nums"
                          value={String(row.values[column.key] ?? "")}
                          onChange={(e) => patch(row.row_id, column.key, column.type === "number" ? e.target.value : e.target.value)}
                          disabled={extract.masked}
                        />
                      )}
                    </Field>
                  ))}
                </div>
                {(flagsByRow.get(row.row_id) ?? []).map((flag) => (
                  <FlagLine key={flag.id} flag={flag} visited={visited.has(flag.id)} onVisit={() => setVisited((v) => new Set(v).add(flag.id))} />
                ))}
              </div>
            ))}
          </div>
        </div>

        {/* Pinned above the actions, not buried under the grid — a reject panel six
            rows down is off screen, which phase 23 learned the hard way. */}
        {rejecting ? (
          <div className="space-y-2 rounded-md border p-3">
            <Field label="Why can this sheet not be used?" htmlFor="pe-reason">
              <Textarea id="pe-reason" value={reason} onChange={(e) => setReason(e.target.value)} rows={2} />
            </Field>
            <div className="flex gap-2">
              <Button size="sm" variant="destructive" onClick={() => reject.mutate()} disabled={!reason.trim() || reject.isPending}>
                Reject the photograph
              </Button>
              <Button size="sm" variant="ghost" onClick={() => setRejecting(false)}>
                Keep it
              </Button>
            </div>
          </div>
        ) : null}

        <div className="flex flex-wrap items-center justify-between gap-2">
          <p className="text-caption text-muted-foreground">
            {extract.can_commit ? (
              <span className="text-success">Every row and flag has been checked.</span>
            ) : (
              // Says why, rather than being grey. "Every row visited" is not a state
              // anybody can infer by looking at a grid.
              <>
                {extract.unvisited_row_count} row(s) and {extract.unvisited_flag_count} flagged cell(s) still to check
                {extract.review_blockers.length ? " · a required cell is empty" : ""}
              </>
            )}
          </p>
          <div className="flex flex-wrap gap-2">
            {/* Reconciling a sixteen-page bundle against the paper is spreadsheet work.
                Offered only to finance — the workbook writes account numbers in full,
                which is the whole reason it is useful and the reason it is gated. */}
            {!extract.masked ? (
              <Button size="sm" variant="ghost" onClick={() => downloadPaymentExtract(extract.id).catch(() => toast.error("Export failed"))}>
                <FileSpreadsheet className="mr-1.5 h-3.5 w-3.5" /> Export Excel
              </Button>
            ) : null}
            {!extract.masked && extract.state !== "committed" ? (
              <>
                {dirty ? (
                  <Button size="sm" onClick={submitReview} disabled={save.isPending}>
                    {save.isPending ? "Saving…" : "Save review"}
                  </Button>
                ) : null}
                <Button size="sm" variant="ghost" onClick={() => setRejecting(true)}>
                  <XCircle className="mr-1.5 h-3.5 w-3.5" /> Reject photo
                </Button>
                <Button size="sm" variant="secondary" onClick={() => commit.mutate()} disabled={!extract.can_commit || dirty || commit.isPending}>
                  <CheckCircle2 className="mr-1.5 h-3.5 w-3.5" /> Commit as a payment sheet
                </Button>
              </>
            ) : null}
          </div>
        </div>
      </DialogContent>
    </Dialog>
  );
}

function cellValues(row: PaymentExtractRow): Record<string, string | number | boolean | null> {
  return Object.fromEntries(Object.entries(row.cells).map(([key, cell]) => [key, cell.value]));
}

function FlagLine({ flag, visited, onVisit, onShowPage }: { flag: PaymentExtractFlag; visited: boolean; onVisit: () => void; onShowPage?: (pageNumber: number) => void }) {
  const tone = flag.severity === "error" ? "text-destructive" : flag.severity === "warning" ? "text-warning" : "text-muted-foreground";
  return (
    // The message on its own full-width line, never inside a 90px column: a sentence
    // wrapped one word per line pushes the rest of the sheet off screen (phase 23).
    <div className="flex items-start gap-2 rounded-md bg-muted/40 p-2">
      <AlertTriangle className={`mt-0.5 h-3.5 w-3.5 shrink-0 ${tone}`} />
      <span className={`flex-1 text-caption ${visited || flag.visited_at ? "text-muted-foreground line-through" : tone}`}>
        {flag.message}
        {/* A flag about a page can only be checked by looking at that page. */}
        {flag.page_number && onShowPage ? (
          <button type="button" onClick={() => onShowPage(flag.page_number!)} className="ml-1 underline underline-offset-2 hover:text-foreground">
            Show page {flag.page_number}
          </button>
        ) : null}
      </span>
      {visited || flag.visited_at ? (
        <Check className="h-3.5 w-3.5 shrink-0 text-success" />
      ) : (
        <Button size="sm" variant="ghost" className="h-6 px-2 text-[10px]" onClick={onVisit}>
          Looked
        </Button>
      )}
    </div>
  );
}
