import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { AlertTriangle, Check, Info, Plus, Trash2 } from "lucide-react";
import { Fragment, useEffect, useMemo, useState } from "react";
import { toast } from "sonner";

import { SheetPageRail } from "@/components/sheet-page-rail";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Checkbox } from "@/components/ui/checkbox";
import { Dialog, DialogContent, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { Input } from "@/components/ui/input";
import { Spinner } from "@/components/ui/spinner";
import { Textarea } from "@/components/ui/textarea";
import { cn } from "@/lib/utils";
import { queryKeys } from "@/lib/query-keys";
import { bulkCheckable } from "@/lib/review-gate";

import {
  addAttendanceExtractPages,
  commitAttendanceExtract,
  downloadAttendanceExtract,
  extractIsSettling,
  getAttendanceExtract,
  rejectAttendanceExtract,
  removeAttendanceExtractPage,
  replaceAttendanceExtractPage,
  digitizeAttendanceExtract,
  saveAttendanceExtractReview,
  type AttendanceExtractDetail,
  type ExtractFlag,
  type ExtractRow,
} from "./api";
import { useAiCapabilities } from "@/features/ai/capabilities";

/**
 * Side-by-side review of a transcribed attendance sheet (FR-W-062 step 3, SAD §13).
 *
 * The photograph is the record; the grid is a claim about it. So the two sit side by
 * side and the reviewer confirms **every row**, not only the flagged ones — the
 * prototype's decisive finding was a misread name at 0.88 confidence, which carries no
 * flag and which only a human comparing the two panes will ever catch (P-ADR-007).
 *
 * The commit button mirrors the server's `can_commit`. It is a courtesy: the endpoint
 * refuses an unfinished review with 409 regardless of what the UI allows.
 */
export function AttendanceExtractReview({ extractId, onClose, onCommitted }: { extractId: string; onClose: () => void; onCommitted: () => void }) {
  const queryClient = useQueryClient();
  const query = useQuery({
    queryKey: queryKeys.attendanceExtract(extractId),
    queryFn: async () => (await getAttendanceExtract(extractId)).data,
    // While the model is reading the page, poll: extraction is a background job and
    // the gateway cannot push. It stops the moment the sheet is ready.
    refetchInterval: (q) => (extractIsSettling(q.state.data) ? 2000 : false),
  });
  const extract = query.data;

  return (
    <Dialog open onOpenChange={(open) => !open && onClose()}>
      <DialogContent className="flex h-[92vh] w-[calc(100%-2rem)] max-w-[96rem] flex-col p-0">
        <DialogHeader className="border-b px-6 py-4">
          <DialogTitle>{extract ? `Digitize: ${extract.activity_title}` : "Digitize photographed sheet"}</DialogTitle>
        </DialogHeader>
        {query.isLoading || !extract ? (
          <div className="flex flex-1 items-center justify-center">
            <Spinner />
          </div>
        ) : extract.state === "failed" ? (
          <Failed extract={extract} />
        ) : extract.state === "committed" || extract.state === "rejected" ? (
          <Closed extract={extract} onClose={onClose} />
        ) : (
          <ReviewBoard
            key={extract.id}
            extract={extract}
            onSaved={(fresh) => queryClient.setQueryData(queryKeys.attendanceExtract(extractId), fresh)}
            onCommitted={onCommitted}
            onClose={onClose}
          />
        )}
      </DialogContent>
    </Dialog>
  );
}

/** What to say about a sheet that has no transcription yet, and what to offer.
 *
 * **`uploaded` and `extracting` are not the same state, and conflating them cost a
 * reviewer a day.** Until a handset could park a sheet, `uploaded` only ever existed
 * for the instant between an upload and its job being queued, so showing "the model is
 * transcribing" for it was true. Since `park` it means the opposite: a sheet handed in
 * with **no job at all**, waiting for somebody to start it. This screen kept claiming a
 * transcription was under way — and never offered the button that would start one — so
 * a parked sheet sat on "this can take a few minutes" indefinitely.
 *
 * Rendered inside the board rather than instead of it, which is the other half of the
 * fix: the photograph is the only thing worth looking at while there is no grid, and
 * this screen used to hide it exactly then. */
function PendingBanner({
  extract,
  onDigitize,
  digitizing,
  vision,
}: {
  extract: AttendanceExtractDetail;
  onDigitize: () => void;
  digitizing: boolean;
  /** Whether this instance has a vision model at all (AI Tier B). Without one the only
   * way forward is typing, and offering a button that can only answer
   * `SERVICE_UNAVAILABLE` would send the reviewer looking for a setting that does not exist. */
  vision: boolean;
}) {
  if (extract.state === "extracting") {
    return (
      <div className="flex items-start gap-3 rounded-lg border border-dashed p-3">
        <Spinner />
        <div className="space-y-1">
          <p className="text-sm font-medium">Reading the sheet…</p>
          <p className="text-sm text-muted-foreground">
            {extract.model_tag || "The vision model"} is transcribing {extract.pages.length > 1 ? `all ${extract.pages.length} pages` : "the photograph"}. This runs on the local
            model and can take a few minutes — you can close this and come back to it.
          </p>
        </div>
      </div>
    );
  }
  return (
    <div className="space-y-2 rounded-lg border border-dashed p-3">
      <p className="text-sm font-medium">Nothing has been transcribed yet</p>
      {vision ? (
        <>
          <p className="text-sm text-muted-foreground">
            This sheet was handed in from a phone and is waiting for someone to enter it. Ask the model to read it, or type the rows in from the photograph — both end in the
            same session.
          </p>
          <Button size="sm" onClick={onDigitize} disabled={digitizing}>
            {digitizing ? "Starting…" : extract.pages.length > 1 ? `Read all ${extract.pages.length} pages with the model` : "Read it with the model"}
          </Button>
        </>
      ) : (
        <p className="text-sm text-muted-foreground">
          This sheet was handed in from a phone and is waiting for someone to enter it. This instance has no vision model, so type the rows in from the photograph — add a row
          for each attendee and commit when the grid matches the sheet.
        </p>
      )}
    </div>
  );
}

function Failed({ extract }: { extract: AttendanceExtractDetail }) {
  return (
    <div className="flex flex-1 flex-col items-center justify-center gap-3 px-8 text-center">
      <AlertTriangle className="h-8 w-8 text-destructive" />
      <p className="text-sm font-medium">The sheet could not be transcribed</p>
      <p className="max-w-md text-sm text-muted-foreground">{extract.error}</p>
      <p className="max-w-md text-sm text-muted-foreground">Digitize the photograph again, or record this session by typing it — manual entry is always available.</p>
    </div>
  );
}

function Closed({ extract, onClose }: { extract: AttendanceExtractDetail; onClose: () => void }) {
  const committed = extract.state === "committed";
  return (
    <div className="flex flex-1 flex-col items-center justify-center gap-3 px-8 text-center">
      {committed ? <Check className="h-8 w-8 text-emerald-600" /> : <AlertTriangle className="h-8 w-8 text-amber-600" />}
      <p className="text-sm font-medium">{committed ? "Committed as an attendance session" : "Rejected — the sheet needs re-photographing"}</p>
      <p className="max-w-md text-sm text-muted-foreground">
        {committed
          ? `${extract.commit_diff?.rows_committed ?? extract.row_count} attendees, ${extract.commit_diff?.cells_edited ?? 0} cell(s) corrected by ${extract.reviewed_by?.user_name || "the reviewer"}.`
          : extract.rejection_reason}
      </p>
      <Button variant="secondary" size="sm" onClick={onClose}>
        Close
      </Button>
    </div>
  );
}

// --------------------------------------------------------------------------- //

type Draft = { row_id?: string; index: number; page: string | null; page_number: number; values: Record<string, unknown>; original: ExtractRow | null };

function toDraft(row: ExtractRow): Draft {
  return {
    row_id: row.row_id,
    index: row.index,
    page: row.page,
    page_number: row.page_number,
    values: Object.fromEntries(Object.entries(row.cells).map(([key, cell]) => [key, cell.value])),
    original: row,
  };
}

function ReviewBoard({
  extract,
  onSaved,
  onCommitted,
  onClose,
}: {
  extract: AttendanceExtractDetail;
  onSaved: (fresh: AttendanceExtractDetail) => void;
  onCommitted: () => void;
  onClose: () => void;
}) {
  const [rows, setRows] = useState<Draft[]>(() => extract.rows.map(toDraft));
  const [visitedRows, setVisitedRows] = useState<Set<string>>(() => new Set(extract.rows.filter((r) => r.visited_at).map((r) => r.row_id)));
  const [visitedFlags, setVisitedFlags] = useState<Set<string>>(() => new Set(extract.flags.filter((f) => f.visited_at).map((f) => f.id)));
  // Which photograph is on the left. Owned here rather than by the rail because the
  // *grid* moves it: a reviewer who clicks row 137 must be looking at page 14, and a
  // rail that owned its own selection would have them checking an account number
  // against the wrong sheet.
  const [activePage, setActivePage] = useState<string | null>(extract.pages[0]?.id ?? null);
  const [rejecting, setRejecting] = useState(false);
  const [reason, setReason] = useState("");
  const { vision } = useAiCapabilities();

  useEffect(() => {
    setRows(extract.rows.map(toDraft));
    setVisitedRows(new Set(extract.rows.filter((r) => r.visited_at).map((r) => r.row_id)));
    setVisitedFlags(new Set(extract.flags.filter((f) => f.visited_at).map((f) => f.id)));
  }, [extract]);

  const flagsByCell = useMemo(() => {
    const map = new Map<string, ExtractFlag[]>();
    for (const flag of extract.flags) {
      if (!flag.row_id) continue;
      const key = `${flag.row_id}:${flag.column}`;
      map.set(key, [...(map.get(key) ?? []), flag]);
    }
    return map;
  }, [extract.flags]);

  const sheetFlags = extract.flags.filter((flag) => !flag.row_id);
  // No transcription yet — parked and unread, or being read right now.
  const pending = extract.state === "uploaded" || extract.state === "extracting";
  // Editing is refused only while the model is *actually* reading: a collect replaces
  // that page's rows, so anything typed underneath would be silently overwritten. A
  // parked sheet is fully editable — typing it in is the whole point of the state, and
  // the only route at all on an instance with Tier B off.
  const locked = extract.state === "extracting";
  // A row is "checked" when the reviewer says so; ticking it also settles the flags
  // on that row, because looking at the row is what those flags were asking for.
  const outstanding = useMemo(() => {
    const unvisitedRows = rows.filter((row) => !row.row_id || !visitedRows.has(row.row_id)).length;
    const unvisitedFlags = extract.flags.filter((flag) => !visitedFlags.has(flag.id) && !(flag.row_id && visitedRows.has(flag.row_id))).length;
    return { rows: unvisitedRows, flags: unvisitedFlags };
  }, [rows, visitedRows, visitedFlags, extract.flags]);

  const payload = () => ({
    // A new row (no `row_id`) says which page it was typed into, so the bundle knows
    // where it belongs; an existing row keeps the page it was read off.
    rows: rows.map((row) => (row.row_id ? { row_id: row.row_id, values: row.values } : { page: row.page, values: row.values })),
    visited_rows: [...visitedRows],
    visited_flags: [...visitedFlags],
  });

  // Adding, replacing and removing a page all answer with the whole bundle, so one
  // mutation covers the three: the caller passes the request and the fresh extract
  // lands the same way a saved review does.
  const pageMutation = useMutation({
    mutationFn: (run: () => ReturnType<typeof addAttendanceExtractPages>) => run(),
    onSuccess: (res) => {
      if (res.status && res.data) {
        onSaved(res.data);
        toast.success(res.message);
      } else toast.error(res.message);
    },
  });

  const digitize = useMutation({
    mutationFn: () => digitizeAttendanceExtract(extract.id),
    onSuccess: (res) => {
      if (res.status && res.data) {
        onSaved(res.data);
        toast.success(res.message);
      } else {
        // With Tier B off this is `SERVICE_UNAVAILABLE`, and the message says so. The
        // sheet is not stranded by it: typing it in reaches the same session.
        toast.error(res.message);
      }
    },
  });

  const save = useMutation({
    mutationFn: () => saveAttendanceExtractReview(extract.id, payload()),
    onSuccess: (res) => {
      if (res.status && res.data) {
        onSaved(res.data);
        toast.success("Review saved");
      } else toast.error(res.message);
    },
  });

  const commit = useMutation({
    // Save first: the server commits what it holds, and the reviewer's last keystroke
    // must not be the thing that goes missing from a committed session.
    mutationFn: async () => {
      const saved = await saveAttendanceExtractReview(extract.id, payload());
      if (!saved.status) return saved;
      return commitAttendanceExtract(extract.id);
    },
    onSuccess: (res) => {
      if (res.status) {
        toast.success("Attendance session committed");
        onCommitted();
      } else toast.error(res.message);
    },
  });

  const reject = useMutation({
    mutationFn: () => rejectAttendanceExtract(extract.id, reason),
    onSuccess: (res) => {
      if (res.status) {
        toast.success("Sheet rejected — the requester will re-photograph it");
        onCommitted();
      } else toast.error(res.message);
    },
  });

  const update = (index: number, key: string, value: unknown) =>
    setRows((current) => current.map((row, i) => (i === index ? { ...row, values: { ...row.values, [key]: value } } : row)));

  const activePageNumber = extract.pages.find((page) => page.id === activePage)?.page_number ?? 1;
  // A page, never the bundle — `lib/review-gate` holds the rule and the reasoning, and
  // REP-03's review shares it so it cannot drift on one screen only. A row the reviewer
  // typed in by hand has no `row_id` yet and is simply not bulk-checkable: it was read
  // off the photograph to write it, and every cell on it is an edit, which already
  // counts as a visit.
  const clearable = bulkCheckable(
    rows.flatMap((row) => (row.row_id ? [{ row_id: row.row_id, page: row.page, visited_at: row.original?.visited_at ?? null }] : [])),
    { activePage, pageCount: extract.pages.length, checked: visitedRows },
  );

  const checkActivePage = () =>
    setVisitedRows((current) => {
      const next = new Set(current);
      for (const row of clearable) next.add(row.row_id);
      return next;
    });

  const toggleRow = (rowId: string | undefined, checked: boolean) => {
    if (!rowId) return;
    setVisitedRows((current) => {
      const next = new Set(current);
      if (checked) next.add(rowId);
      else next.delete(rowId);
      return next;
    });
  };

  return (
    <>
      <div className="grid flex-1 grid-cols-1 gap-0 overflow-hidden lg:grid-cols-[minmax(0,42%)_minmax(0,58%)]">
        {/* The evidence, left — as in the review console: record beside the thing it
            claims to record. A bundle of continuation sheets is one record, so the rail
            steps through its pages while the grid stays a single list. */}
        <div className="flex min-h-0 flex-col border-r p-2">
          <SheetPageRail
            pages={extract.pages}
            activePage={activePage}
            onActivePageChange={setActivePage}
            onAddPages={(ids) => pageMutation.mutate(() => addAttendanceExtractPages(extract.id, ids))}
            onReplacePage={(pageId, mediaId) => pageMutation.mutate(() => replaceAttendanceExtractPage(extract.id, pageId, mediaId))}
            onRemovePage={(pageId) => pageMutation.mutate(() => removeAttendanceExtractPage(extract.id, pageId))}
            busy={pageMutation.isPending}
            label="Photographed sheet"
            imageAlt="Photographed attendance sheet"
          />
        </div>

        {/* The claim, right. */}
        <div className="flex min-h-0 flex-col">
          <div className="min-h-0 flex-1 space-y-3 overflow-auto p-4">
            {pending ? <PendingBanner extract={extract} onDigitize={() => digitize.mutate()} digitizing={digitize.isPending} vision={vision} /> : null}
            {extract.state === "ready_for_review" ? <ProvenanceStrip extract={extract} /> : null}
            {sheetFlags.map((flag) => (
              <FlagBanner
                key={flag.id}
                flag={flag}
                visited={visitedFlags.has(flag.id)}
                onVisit={() => setVisitedFlags((current) => new Set(current).add(flag.id))}
                onShowPage={(pageNumber) => {
                  const page = extract.pages.find((candidate) => candidate.page_number === pageNumber);
                  if (page) setActivePage(page.id);
                }}
              />
            ))}
            <div className="overflow-x-auto rounded-lg border">
              <table className="w-full text-sm">
                <thead className="bg-muted/50 text-left text-xs uppercase text-muted-foreground">
                  <tr>
                    <th className="w-8 px-2 py-2">#</th>
                    {extract.columns.map((column) => (
                      <th key={column.key} className={cn("px-2 py-2 font-medium", COLUMN_WIDTH[column.type] ?? "")}>
                        {column.label}
                      </th>
                    ))}
                    <th className="w-28 px-2 py-2">
                      <div className="flex flex-col items-start gap-0.5">
                        <span>Checked</span>
                        {clearable.length > 1 ? (
                          <button
                            type="button"
                            onClick={checkActivePage}
                            disabled={locked}
                            className="text-[10px] font-medium normal-case text-primary underline underline-offset-2 hover:no-underline disabled:opacity-50"
                          >
                            {extract.pages.length > 1
                              ? `Check all ${clearable.length} on page ${activePageNumber}`
                              : `Check all ${clearable.length}`}
                          </button>
                        ) : null}
                      </div>
                    </th>
                    <th className="w-8 px-2 py-2" />
                  </tr>
                </thead>
                <tbody>
                  {rows.map((row, index) => {
                    const checked = !!row.row_id && visitedRows.has(row.row_id);
                    // Flag messages go on their own full-width line beneath the row, not
                    // inside the cell: a sentence in a 90px phone column wraps one word
                    // per line and shoves the rest of the sheet off screen.
                    const rowFlags = extract.flags.filter((flag) => flag.row_id && flag.row_id === row.row_id);
                    // The grid runs continuously — the serial numbers do, on the paper —
                    // so a page break is a marker inside one list rather than a split
                    // into sixteen grids. Every check that spans pages needs the list.
                    const startsPage = index === 0 || rows[index - 1].page !== row.page;
                    return (
                      <Fragment key={row.row_id ?? `new-${index}`}>
                        {startsPage && extract.pages.length > 1 ? (
                          <tr className="border-t bg-muted/40">
                            <td colSpan={extract.columns.length + 3} className="px-2 py-1">
                              <button
                                type="button"
                                onClick={() => row.page && setActivePage(row.page)}
                                className={cn("text-[11px] font-medium uppercase tracking-wide", row.page === activePage ? "text-foreground" : "text-muted-foreground hover:text-foreground")}
                              >
                                Page {row.page_number}
                                {row.page === activePage ? " — shown" : " — click to show"}
                              </button>
                            </td>
                          </tr>
                        ) : null}
                        <tr
                          className={cn("border-t", checked ? "bg-emerald-50/40 dark:bg-emerald-950/20" : "")}
                          // Focusing anywhere in a row brings its page up on the left. A
                          // reviewer checking row 137 against page 1 is the failure this
                          // screen exists to prevent, and asking them to keep the rail in
                          // sync by hand is asking them to get it wrong.
                          onFocusCapture={() => row.page && row.page !== activePage && setActivePage(row.page)}
                        >
                          <td className="px-2 py-2 text-xs text-muted-foreground">{index + 1}</td>
                          {extract.columns.map((column) => {
                            const flags = flagsByCell.get(`${row.row_id}:${column.key}`) ?? [];
                            const cell = row.original?.cells?.[column.key];
                            const unsure = !flags.length && cell && cell.confidence > 0 && cell.confidence < 0.75;
                            return (
                              <td key={column.key} className="px-2 py-2">
                                {column.type === "boolean" ? (
                                  <Checkbox
                                    checked={!!row.values[column.key]}
                                    disabled={locked}
                                    onCheckedChange={(c) => update(index, column.key, c === true)}
                                    aria-label={`${column.label}, row ${index + 1}`}
                                  />
                                ) : (
                                  <Input
                                    value={String(row.values[column.key] ?? "")}
                                    disabled={locked}
                                    onChange={(e) => update(index, column.key, e.target.value)}
                                    aria-label={`${column.label}, row ${index + 1}`}
                                    title={flags.map((flag) => flag.message).join(" ") || undefined}
                                    className={cn("h-8", flagClass(flags), unsure ? "border-sky-400/60" : "")}
                                  />
                                )}
                              </td>
                            );
                          })}
                          <td className="px-2 py-2">
                            <label className="flex items-center gap-2 text-xs text-muted-foreground">
                              <Checkbox
                                checked={checked}
                                disabled={locked}
                                onCheckedChange={(c) => toggleRow(row.row_id, c === true)}
                                aria-label={`Row ${index + 1} checked against the photograph`}
                              />
                              vs photo
                            </label>
                          </td>
                          <td className="px-2 py-2">
                            <Button
                              size="sm"
                              variant="ghost"
                              disabled={locked}
                              onClick={() => setRows((current) => current.filter((_, i) => i !== index))}
                              aria-label={`Remove row ${index + 1}`}
                            >
                              <Trash2 className="h-4 w-4" />
                            </Button>
                          </td>
                        </tr>
                        {rowFlags.length ? (
                          <tr className={cn(checked ? "bg-emerald-50/40 dark:bg-emerald-950/20" : "")}>
                            <td />
                            <td colSpan={extract.columns.length + 2} className="px-2 pb-2">
                              {rowFlags.map((flag) => {
                                // Flags are the server's, re-derived on save. A message about a
                                // cell the reviewer has just retyped is stale ("required and is
                                // empty" over a filled box reads as a bug), so it is muted and
                                // says what will happen rather than pretending to be current.
                                const stale = flag.column ? !sameValue(row.values[flag.column], row.original?.cells?.[flag.column]?.value) : false;
                                return (
                                  <p
                                    key={flag.id}
                                    className={cn("text-[11px] leading-snug", stale ? "text-muted-foreground/60 line-through" : flag.severity === "error" ? "text-destructive" : "text-muted-foreground")}
                                  >
                                    <span className="font-medium">{columnLabel(extract, flag.column)}:</span> {flag.message}
                                    {stale ? <span className="ml-1 no-underline">— edited, re-checked when you save</span> : null}
                                  </p>
                                );
                              })}
                            </td>
                          </tr>
                        ) : null}
                      </Fragment>
                    );
                  })}
                </tbody>
              </table>
            </div>
            <Button
              size="sm"
              variant="outline"
              disabled={locked}
              onClick={() =>
                setRows((current) => [
                  ...current,
                  // The row belongs to the page on screen: that is the page the reviewer
                  // is reading it off.
                  { index: current.length, page: activePage, page_number: activePageNumber, values: {}, original: null },
                ])
              }
            >
              <Plus className="mr-1.5 h-4 w-4" />
              {extract.state === "uploaded" || !vision
                ? extract.pages.length > 1
                  ? `Add a row from page ${activePageNumber}`
                  : "Add a row from the sheet"
                : extract.pages.length > 1
                  ? `Add a row the model missed on page ${activePageNumber}`
                  : "Add a row the model missed"}
            </Button>
          </div>

          {/* Pinned above the action bar, not appended after the grid: a reject prompt
              that opens below six rows of transcription reads as a button that did
              nothing. */}
          {rejecting ? (
            <div className="space-y-2 border-t border-amber-500/40 bg-amber-500/5 px-4 py-3">
              <p className="text-sm font-medium">Reject this photograph — no session will be created</p>
              <Textarea
                autoFocus
                value={reason}
                onChange={(e) => setReason(e.target.value)}
                placeholder="What should be re-photographed? e.g. the right-hand column is out of frame."
                rows={2}
              />
              <div className="flex gap-2">
                <Button size="sm" variant="destructive" onClick={() => reject.mutate()} disabled={reject.isPending}>
                  {reject.isPending ? "Rejecting…" : "Reject and ask for a new photo"}
                </Button>
                <Button size="sm" variant="ghost" onClick={() => setRejecting(false)}>
                  Cancel
                </Button>
              </div>
            </div>
          ) : null}

          <div className="flex flex-wrap items-center gap-3 border-t px-4 py-3">
            <p className="text-xs text-muted-foreground">
              {pending && rows.length === 0
                ? // "Every row checked" over an empty grid reads as "done", which is the
                  // opposite of what a parked sheet needs to say.
                  locked
                  ? "Waiting for the model to finish reading."
                  : "Nothing entered yet — read it with the model, or start typing the rows."
                : outstanding.rows || outstanding.flags
                  ? `${outstanding.rows} row(s) and ${outstanding.flags} flagged cell(s) still to check against the photograph.`
                  : "Every row checked against the photograph."}
            </p>
            <div className="ml-auto flex gap-2">
              {/* Checking 160 rows against sixteen photographs is work people do in a
                  spreadsheet. The workbook's first row says it is not committed. */}
              <Button size="sm" variant="ghost" onClick={() => downloadAttendanceExtract(extract.id).catch(() => toast.error("Export failed"))}>
                Export Excel
              </Button>
              <Button size="sm" variant="ghost" onClick={() => setRejecting((open) => !open)}>
                Reject photo
              </Button>
              <Button size="sm" variant="secondary" onClick={() => save.mutate()} disabled={save.isPending || locked}>
                {save.isPending ? "Saving…" : "Save progress"}
              </Button>
              <Button
                size="sm"
                onClick={() => commit.mutate()}
                disabled={commit.isPending || locked || outstanding.rows > 0 || outstanding.flags > 0 || rows.length === 0}
                title={outstanding.rows || outstanding.flags ? "Check every row against the photograph first" : undefined}
              >
                {commit.isPending ? "Committing…" : `Commit ${rows.length} attendee(s)`}
              </Button>
              <Button size="sm" variant="ghost" onClick={onClose}>
                Close
              </Button>
            </div>
          </div>
        </div>
      </div>
    </>
  );
}

// Transcribed cells hold handwritten names and organizations; a column narrow enough to
// truncate them ("Ais…") defeats the point of comparing the grid with the photograph. So
// columns get room and the pane scrolls sideways.
const COLUMN_WIDTH: Record<string, string> = { text: "min-w-[10rem]", number: "min-w-[6rem]", boolean: "w-20" };

function columnLabel(extract: AttendanceExtractDetail, key: string): string {
  return extract.columns.find((column) => column.key === key)?.label ?? key;
}

/** Whether a cell still holds what the server holds — same leniency the service uses,
 * where an untouched empty cell arrives as "" over the model's null. */
function sameValue(a: unknown, b: unknown): boolean {
  if (typeof a === "boolean" || typeof b === "boolean") return !!a === !!b;
  return String(a ?? "").trim() === String(b ?? "").trim();
}

function flagClass(flags: ExtractFlag[]): string {
  if (flags.some((flag) => flag.severity === "error")) return "border-destructive focus-visible:ring-destructive";
  if (flags.some((flag) => flag.severity === "warning")) return "border-amber-500 focus-visible:ring-amber-500";
  if (flags.length) return "border-sky-400";
  return "";
}

function FlagBanner({ flag, visited, onVisit, onShowPage }: { flag: ExtractFlag; visited: boolean; onVisit: () => void; onShowPage?: (pageNumber: number) => void }) {
  return (
    <div className={cn("flex items-start gap-2 rounded-lg border p-3 text-sm", visited ? "border-border bg-muted/30" : "border-destructive/50 bg-destructive/5")}>
      <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0 text-destructive" />
      <p className="flex-1 text-muted-foreground">
        {flag.message}
        {/* A flag about a page can only be checked by looking at that page, so it
            carries the way to get there. */}
        {flag.page_number && onShowPage ? (
          <button type="button" onClick={() => onShowPage(flag.page_number!)} className="ml-1 underline underline-offset-2 hover:text-foreground">
            Show page {flag.page_number}
          </button>
        ) : null}
      </p>
      <Button size="sm" variant={visited ? "ghost" : "secondary"} onClick={onVisit} disabled={visited}>
        {visited ? "Checked" : "I've checked this"}
      </Button>
    </div>
  );
}

function ProvenanceStrip({ extract }: { extract: AttendanceExtractDetail }) {
  return (
    <div className="flex flex-wrap items-center gap-2 rounded-lg border border-dashed bg-muted/30 px-3 py-2 text-xs text-muted-foreground">
      <Info className="h-3.5 w-3.5" />
      <span>
        Transcribed by <span className="font-medium text-foreground">{extract.model_tag}</span> ({extract.prompt_version}). Confidence highlights where to look — it is not a
        judgement of correctness, so check every row against the photograph.
      </span>
      <Badge variant="outline" className="ml-auto">
        {extract.row_count} rows · {extract.flag_count} flags
      </Badge>
    </div>
  );
}
