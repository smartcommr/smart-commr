import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { AlertTriangle, ArrowLeft, CheckCircle2, Clock, Download, Lock, RefreshCw, Save, Trash2, UserMinus, UserPlus } from "lucide-react";
import { useEffect, useMemo, useState } from "react";
import { Link, useNavigate, useParams } from "react-router-dom";
import { toast } from "sonner";

import { AccessDenied, isAccessError, orThrow, retryUnlessDenied } from "@/app/denied";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent } from "@/components/ui/card";
import { Checkbox } from "@/components/ui/checkbox";
import { Dialog, DialogContent, DialogFooter, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { ErrorState } from "@/components/ui/error-state";
import { Field } from "@/components/ui/field";
import { Input } from "@/components/ui/input";
import { FullScreenSpinner } from "@/components/ui/spinner";
import { SummaryChips } from "@/components/ui/summary-chips";
import { queryKeys } from "@/lib/query-keys";

import {
  deletePaymentSheet,
  downloadPaymentSheet,
  finalizePaymentSheet,
  getPaymentSheet,
  isNgPhone,
  isNuban,
  naira,
  RECHECKABLE,
  revalidatePaymentSheet,
  SOURCE_LABEL,
  statusExplanation,
  STATUS_VARIANT,
  updatePaymentSheet,
  type PaymentRow,
  type PaymentRowPatch,
} from "./api";

type Draft = Record<string, PaymentRowPatch>;

/**
 * One payment sheet (REP-03): the prefilled attendee grid, bank fields validated
 * as you type, a live total, and the two ways a row can end — paid, or excluded
 * with a reason. Nothing is deleted: the sheet stays a complete account of the
 * attendance session it came from (FR-W-071).
 */
export function PaymentSheetPage() {
  const { sheetId = "" } = useParams();
  const navigate = useNavigate();
  const queryClient = useQueryClient();
  const [draft, setDraft] = useState<Draft>({});
  const [excluding, setExcluding] = useState<PaymentRow | null>(null);

  const query = useQuery({ queryKey: queryKeys.paymentSheet(sheetId), queryFn: () => orThrow(getPaymentSheet(sheetId)), retry: retryUnlessDenied });
  const sheet = query.data;

  // A saved response is authoritative; drop local edits it has absorbed.
  useEffect(() => setDraft({}), [sheet?.updated_at]);

  const invalidate = () => {
    queryClient.invalidateQueries({ queryKey: queryKeys.paymentSheet(sheetId) });
    queryClient.invalidateQueries({ queryKey: queryKeys.paymentSheetsAll });
  };

  const save = useMutation({
    mutationFn: (rows: PaymentRowPatch[]) => updatePaymentSheet(sheetId, { rows }),
    onSuccess: (res) => {
      if (!res.status) {
        toast.error(res.message);
        return;
      }
      toast.success("Sheet saved");
      setDraft({});
      setExcluding(null);
      invalidate();
    },
  });

  const finalize = useMutation({
    mutationFn: () => finalizePaymentSheet(sheetId),
    onSuccess: (res) => (res.status ? (toast.success("Sheet finalized"), invalidate()) : toast.error(res.message)),
  });

  const recheck = useMutation({
    mutationFn: () => revalidatePaymentSheet(sheetId),
    onSuccess: (res) => {
      if (res.status) {
        toast.success("Payees match this activity's attendance");
        invalidate();
      } else toast.error(res.message);
    },
  });

  const remove = useMutation({
    mutationFn: () => deletePaymentSheet(sheetId),
    onSuccess: (res) => (res.status ? (toast.success("Sheet deleted"), navigate("/payments")) : toast.error(res.message)),
  });

  if (query.isLoading) return <FullScreenSpinner />;
  if (isAccessError(query.error)) return <AccessDenied error={query.error} />;
  if (!sheet) return <ErrorState title="Payment sheet not found" onRetry={() => query.refetch()} />;

  // Finance may fill in bank details on a held sheet — the attendance check is about
  // *who*, not about the account numbers, and waiting for it before typing would
  // idle the work. `can_finalize` is the server's own answer to whether it may be
  // frozen, and the Finalize button mirrors exactly that.
  const editable = (sheet.status === "draft" || sheet.status === "awaiting_attendance") && !sheet.masked;
  const recheckable = RECHECKABLE.includes(sheet.status) && !sheet.masked;
  const rows = sheet.rows.map((row) => ({ ...row, ...draft[row.id] }));
  const invalid = rows.filter((row) => !row.excluded && ((row.account_number && !isNuban(row.account_number)) || (row.phone && !isNgPhone(row.phone))));
  const dirty = Object.keys(draft).length > 0;
  const total = rows.reduce((sum, row) => (row.excluded ? sum : sum + (row.amount ?? 0)), 0);

  const patch = (row: PaymentRow, changes: Partial<PaymentRowPatch>) =>
    setDraft((current) => ({ ...current, [row.id]: { ...(current[row.id] ?? { id: row.id }), ...changes } }));

  return (
    <div className="space-y-5">
      <div className="space-y-2">
        <Link to="/payments" className="inline-flex items-center gap-1 text-small text-interactive hover:underline">
          <ArrowLeft className="h-3.5 w-3.5" /> Payment sheets
        </Link>
        <div className="flex flex-wrap items-start justify-between gap-3">
          <div className="space-y-1">
            <h1 className="text-h1 text-foreground">{sheet.activity_title}</h1>
            <p className="text-small text-muted-foreground">
              {sheet.activity_location || "—"}
              {sheet.activity_start ? ` · ${sheet.activity_start}${sheet.activity_end ? ` → ${sheet.activity_end}` : ""}` : ""}
              {sheet.notes ? ` · ${sheet.notes}` : ""}
            </p>
          </div>
          <div className="flex flex-wrap items-center gap-1.5">
            <Badge variant={STATUS_VARIANT[sheet.status]}>{sheet.status_label}</Badge>
            <Badge variant="outline">{SOURCE_LABEL[sheet.source]}</Badge>
          </div>
        </div>
      </div>

      {/* Why the sheet is where it is. A status tells finance what to look at; this
          tells them what happened, which is the question they actually have. */}
      {sheet.status !== "draft" || sheet.source === "field" ? (
        <Card>
          <CardContent className="space-y-3 pt-4">
            <div className="flex items-start gap-2 text-small text-muted-foreground">
              {sheet.status === "rejected" ? (
                <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0 text-destructive" />
              ) : sheet.status === "awaiting_attendance" ? (
                <Clock className="mt-0.5 h-4 w-4 shrink-0 text-warning" />
              ) : (
                <CheckCircle2 className="mt-0.5 h-4 w-4 shrink-0 text-success" />
              )}
              <span>{statusExplanation(sheet)}</span>
            </div>

            {sheet.validation?.attendee_count !== undefined ? (
              <p className="text-caption text-muted-foreground">
                {sheet.validation.payee_count ?? sheet.row_count} payee(s) against {sheet.validation.attendee_count} attendee(s)
                {sheet.validation.matched !== undefined ? ` · ${sheet.validation.matched} matched` : ""}
                {sheet.validation.checked_at ? ` · checked ${sheet.validation.checked_at.slice(0, 16).replace("T", " ")}` : ""}
              </p>
            ) : null}

            {(sheet.validation?.unmatched ?? []).length ? (
              <div className="space-y-1 rounded-md border border-destructive/40 bg-destructive/5 p-3">
                <p className="text-caption font-medium text-foreground">Not accounted for by the attendance sheet</p>
                <ul className="space-y-0.5 text-caption text-muted-foreground">
                  {(sheet.validation.unmatched ?? []).map((row) => (
                    <li key={`${row.position}-${row.full_name}`}>
                      Row {row.position}: {row.full_name || "unnamed"} — {row.message}
                    </li>
                  ))}
                </ul>
              </div>
            ) : null}

            {sheet.validation?.recovered_from_rejection ? (
              <p className="text-caption text-muted-foreground">
                This sheet was rejected and later re-checked clean. The field officer's record stays rejected — a record's verdict is final, and reopening it would promise
                them a second answer that is not coming.
              </p>
            ) : null}

            {recheckable ? (
              <Button size="sm" variant="secondary" onClick={() => recheck.mutate()} disabled={recheck.isPending}>
                <RefreshCw className="mr-1.5 h-3.5 w-3.5" /> {recheck.isPending ? "Checking…" : "Re-check against attendance"}
              </Button>
            ) : null}
          </CardContent>
        </Card>
      ) : null}

      {sheet.masked ? (
        <Card>
          <CardContent className="flex items-start gap-2 pt-4 text-small text-muted-foreground">
            <Lock className="mt-0.5 h-4 w-4 shrink-0" />
            <span>
              Account numbers and phone numbers are masked for your role. You can see what this sheet totals and who is on it; only the payments role can read or export the
              bank details. This view has been recorded in the audit log.
            </span>
          </CardContent>
        </Card>
      ) : null}

      <Card>
        <CardContent className="flex flex-wrap items-center justify-between gap-3 pt-4">
          <SummaryChips
            chips={[
              { label: "Attendees", value: sheet.row_count },
              { label: "Payable", value: sheet.paid_count },
              { label: "Excluded", value: sheet.excluded_count, variant: sheet.excluded_count ? "warning" : "outline" },
              { label: "Signatures", value: `${sheet.signatures_present}/${sheet.paid_count}` },
              { label: "Total", value: naira(total) },
            ]}
          />
          <div className="flex flex-wrap items-center gap-2">
            {editable && dirty ? (
              <Button size="sm" onClick={() => save.mutate(Object.values(draft))} disabled={save.isPending || invalid.length > 0}>
                <Save className="mr-1.5 h-3.5 w-3.5" /> {save.isPending ? "Saving…" : "Save changes"}
              </Button>
            ) : null}
            {editable && sheet.can_finalize ? (
              <Button size="sm" variant="secondary" onClick={() => finalize.mutate()} disabled={finalize.isPending || dirty}>
                <CheckCircle2 className="mr-1.5 h-3.5 w-3.5" /> Finalize
              </Button>
            ) : null}
            {!sheet.masked ? (
              <>
                <Button size="sm" variant="secondary" onClick={() => downloadPaymentSheet(sheet.id, "xlsx").catch(() => toast.error("Export failed"))}>
                  <Download className="mr-1.5 h-3.5 w-3.5" /> XLSX
                </Button>
                <Button size="sm" variant="secondary" onClick={() => downloadPaymentSheet(sheet.id, "pdf").catch(() => toast.error("Export failed"))}>
                  <Download className="mr-1.5 h-3.5 w-3.5" /> PDF
                </Button>
              </>
            ) : null}
            {editable ? (
              <Button size="sm" variant="ghost" onClick={() => remove.mutate()} disabled={remove.isPending} aria-label="Delete sheet">
                <Trash2 className="h-3.5 w-3.5" />
              </Button>
            ) : null}
          </div>
        </CardContent>
      </Card>

      {sheet.status === "finalized" ? (
        <p className="flex items-center gap-1.5 text-small text-success">
          <CheckCircle2 className="h-4 w-4" /> Finalized by {sheet.finalized_by.user_name || "—"} — {naira(sheet.finalized_by.total_amount)} across{" "}
          {sheet.finalized_by.paid_count ?? sheet.paid_count} attendee(s). This is the disbursement record and can no longer be edited.
        </p>
      ) : sheet.incomplete_count && editable ? (
        <p className="flex items-center gap-1.5 text-small text-warning">
          <AlertTriangle className="h-4 w-4" /> {sheet.incomplete_count} payable row{sheet.incomplete_count > 1 ? "s" : ""} still need an account name, a 10-digit NUBAN, a bank
          and an amount before this sheet can be finalized.
        </p>
      ) : null}

      <RowGrid rows={rows} editable={editable} masked={sheet.masked} onPatch={patch} onExclude={setExcluding} total={total} />

      {excluding ? (
        <ExcludeDialog
          row={excluding}
          pending={save.isPending}
          onCancel={() => setExcluding(null)}
          onConfirm={(reason) => save.mutate([{ id: excluding.id, excluded: true, exclusion_reason: reason }])}
        />
      ) : null}
    </div>
  );
}

function RowGrid({
  rows,
  editable,
  masked,
  onPatch,
  onExclude,
  total,
}: {
  rows: PaymentRow[];
  editable: boolean;
  masked: boolean;
  onPatch: (row: PaymentRow, changes: Partial<PaymentRowPatch>) => void;
  onExclude: (row: PaymentRow) => void;
  total: number;
}) {
  const columns = useMemo(
    () => ["#", "Name", "Designation", "Phone", "Account name", "Account number", "Bank", "Amount (₦)", "Sig.", ""],
    [],
  );

  return (
    <div className="overflow-hidden rounded-lg border border-border bg-card shadow-xs">
      <div className="overflow-x-auto">
        <table className="w-full min-w-[1040px] text-small">
          <thead className="border-b border-border bg-muted/40 text-left">
            <tr>
              {columns.map((label, index) => (
                <th key={label + index} className={`px-3 py-2 text-eyebrow uppercase text-muted-foreground ${index === 7 ? "text-right" : ""}`}>
                  {label}
                </th>
              ))}
            </tr>
          </thead>
          <tbody className="divide-y divide-border">
            {rows.map((row, index) => {
              const nubanBad = Boolean(row.account_number) && !masked && !isNuban(row.account_number);
              const phoneBad = Boolean(row.phone) && !masked && !isNgPhone(row.phone);
              return (
                <tr key={row.id} className={row.excluded ? "bg-muted/30 text-muted-foreground" : ""}>
                  <td className="px-3 py-2 tabular-nums text-muted-foreground">{index + 1}</td>
                  <td className="px-3 py-2 font-medium text-foreground">
                    {row.full_name || "—"}
                    {row.excluded ? <div className="text-caption text-warning">Excluded — {row.exclusion_reason}</div> : null}
                  </td>
                  <td className="px-3 py-2">{row.designation || "—"}</td>
                  <td className="px-3 py-2">
                    {editable && !row.excluded ? (
                      <Input
                        value={row.phone}
                        onChange={(e) => onPatch(row, { phone: e.target.value })}
                        aria-label={`Phone for ${row.full_name}`}
                        aria-invalid={phoneBad}
                        className={phoneBad ? "border-destructive" : ""}
                        placeholder="08012345678"
                      />
                    ) : (
                      row.phone || "—"
                    )}
                  </td>
                  <td className="px-3 py-2">
                    {editable && !row.excluded ? (
                      <Input value={row.account_name} onChange={(e) => onPatch(row, { account_name: e.target.value })} aria-label={`Account name for ${row.full_name}`} />
                    ) : (
                      row.account_name || "—"
                    )}
                  </td>
                  <td className="px-3 py-2">
                    {editable && !row.excluded ? (
                      <>
                        <Input
                          value={row.account_number}
                          onChange={(e) => onPatch(row, { account_number: e.target.value.replace(/\D/g, "").slice(0, 10) })}
                          inputMode="numeric"
                          aria-label={`Account number for ${row.full_name}`}
                          aria-invalid={nubanBad}
                          className={nubanBad ? "border-destructive tabular-nums" : "tabular-nums"}
                          placeholder="10 digits"
                        />
                        {nubanBad ? <span className="text-caption text-destructive">A NUBAN is exactly 10 digits.</span> : null}
                      </>
                    ) : (
                      <span className="tabular-nums">{row.account_number || "—"}</span>
                    )}
                  </td>
                  <td className="px-3 py-2">
                    {editable && !row.excluded ? (
                      <Input value={row.bank_name} onChange={(e) => onPatch(row, { bank_name: e.target.value })} aria-label={`Bank for ${row.full_name}`} />
                    ) : (
                      row.bank_name || "—"
                    )}
                  </td>
                  <td className="px-3 py-2 text-right">
                    {editable && !row.excluded ? (
                      <Input
                        value={row.amount ? String(row.amount) : ""}
                        onChange={(e) => onPatch(row, { amount: Number(e.target.value.replace(/\D/g, "")) || 0 })}
                        inputMode="numeric"
                        aria-label={`Amount for ${row.full_name}`}
                        className="text-right tabular-nums"
                        placeholder="0"
                      />
                    ) : (
                      <span className="tabular-nums">{row.excluded ? "—" : naira(row.amount)}</span>
                    )}
                  </td>
                  <td className="px-3 py-2">
                    {editable && !row.excluded ? (
                      <Checkbox
                        checked={row.signature_present}
                        onCheckedChange={(checked) => onPatch(row, { signature_present: checked === true })}
                        aria-label={`Signature present for ${row.full_name}`}
                      />
                    ) : row.signature_present ? (
                      "✓"
                    ) : (
                      "—"
                    )}
                  </td>
                  <td className="px-3 py-2 text-right">
                    {editable ? (
                      row.excluded ? (
                        <Button size="sm" variant="ghost" onClick={() => onPatch(row, { excluded: false })} aria-label={`Reinstate ${row.full_name}`}>
                          <UserPlus className="h-3.5 w-3.5" />
                        </Button>
                      ) : (
                        <Button size="sm" variant="ghost" onClick={() => onExclude(row)} aria-label={`Exclude ${row.full_name}`}>
                          <UserMinus className="h-3.5 w-3.5" />
                        </Button>
                      )
                    ) : null}
                  </td>
                </tr>
              );
            })}
          </tbody>
          <tfoot className="border-t border-border bg-muted/40">
            <tr>
              <td className="px-3 py-2 text-eyebrow uppercase text-muted-foreground" colSpan={7}>
                Total for {rows.filter((row) => !row.excluded).length} payable attendee(s)
              </td>
              <td className="px-3 py-2 text-right font-semibold tabular-nums text-foreground">{naira(total)}</td>
              <td colSpan={2} />
            </tr>
          </tfoot>
        </table>
      </div>
    </div>
  );
}

/** Excluding an attendee needs a reason — the row is kept, not deleted, and its
 * amount is cleared so the total cannot disagree with what is disbursed. */
function ExcludeDialog({ row, pending, onCancel, onConfirm }: { row: PaymentRow; pending: boolean; onCancel: () => void; onConfirm: (reason: string) => void }) {
  const [reason, setReason] = useState(row.exclusion_reason);

  return (
    <Dialog open onOpenChange={(open) => !open && onCancel()}>
      <DialogContent>
        <DialogHeader>
          <DialogTitle>Exclude {row.full_name || "attendee"}</DialogTitle>
        </DialogHeader>
        <div className="space-y-4">
          <p className="text-small text-muted-foreground">
            The row stays on the sheet with your reason, so the link back to the attendance session stays complete. Its amount is cleared and it drops out of the total.
          </p>
          <Field label="Reason" htmlFor="exclusion-reason" hint="e.g. absent at disbursement, declined payment, duplicate entry.">
            <Input id="exclusion-reason" value={reason} onChange={(e) => setReason(e.target.value)} />
          </Field>
        </div>
        <DialogFooter>
          <Button variant="ghost" onClick={onCancel}>
            Cancel
          </Button>
          <Button onClick={() => onConfirm(reason.trim())} disabled={!reason.trim() || pending}>
            {pending ? "Saving…" : "Exclude"}
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}
