import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Banknote, CalendarCheck, ClipboardList, Paperclip, Save, Upload, Users } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import { toast } from "sonner";

import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Checkbox } from "@/components/ui/checkbox";
import { ImageLightbox } from "@/components/ui/image-lightbox";
import { Spinner } from "@/components/ui/spinner";
import type { ActivityPhoto } from "@/features/activities/api";
import { uploadFile } from "@/features/media/upload";
import { queryKeys } from "@/lib/query-keys";

import { listReportEvidence, selectEvidence, type EvidenceElement, type EvidenceItem, type ReportDetail } from "./api";

const KIND_ICON = { attendance_session: Users, supervision_visit: ClipboardList, payment_sheet: Banknote, media: Paperclip } as const;
const KIND_LABEL = { attendance_session: "Attendance session", supervision_visit: "Supervision visit", payment_sheet: "Payment sheet", media: "File" } as const;

const keyOf = (item: EvidenceItem) => `${item.kind}:${item.id}`;

/**
 * What the server will actually accept (`media_svc.ALLOWED_MIME`).
 *
 * Without this the picker offered every file on the machine and the upload was
 * refused afterwards — a `.docx`, a `.csv`, or an iPhone's default HEIC all read as
 * "Attach a photo or file" failing for no stated reason. HEIC is the sharp edge:
 * it *is* a photo, and it is what an iPhone produces unless told otherwise.
 */
const ACCEPTED_MIME = "image/jpeg,image/png,image/webp,application/pdf";

/**
 * The evidence picker (REP-01/REP-05 `mov`, REP-02 `photos_materials`).
 *
 * The facts builder assembles every candidate in the report's period; which of them
 * the report actually *cites* is this choice. Only the selection prints in the PDF —
 * before the picker existed the export listed every candidate, which claimed the
 * report verified itself with every session in its period.
 */
export function EvidencePicker({ report, onSaved }: { report: ReportDetail; onSaved: () => void }) {
  const query = useQuery({
    queryKey: queryKeys.reportEvidence(report.id, report.facts_version),
    queryFn: async () => (await listReportEvidence(report.template, report.id)).data,
  });

  if (query.isLoading) return <Spinner />;
  const elements = query.data?.elements ?? [];
  const photos = query.data?.activity_photos ?? [];
  if (!elements.length && !photos.length) return null;

  return (
    <>
      {elements.map((element) => (
        <EvidenceElementCard key={element.path} report={report} element={element} onSaved={onSaved} />
      ))}
      {photos.length ? <ActivityPicturesCard photos={photos} /> : null}
    </>
  );
}

/** The field officer's pictures of the activity (phase 49). Read-only: they arrive
 * with the report from the handset and print in its "Activity pictures" section. */
function ActivityPicturesCard({ photos }: { photos: ActivityPhoto[] }) {
  const [open, setOpen] = useState<number | null>(null);
  return (
    <Card>
      <CardHeader>
        <CardTitle className="text-base">Activity pictures</CardTitle>
        <CardDescription>
          {photos.length} picture{photos.length === 1 ? "" : "s"} taken in the field. They print in the Word and PDF exports.
        </CardDescription>
      </CardHeader>
      <CardContent>
        <ul className="grid grid-cols-3 gap-2 sm:grid-cols-4">
          {photos.map((photo, index) => (
            <li key={photo.id}>
              <button type="button" onClick={() => setOpen(index)} className="block w-full overflow-hidden rounded border" aria-label={`Open picture ${index + 1}${photo.caption ? `: ${photo.caption}` : ""}`}>
                <img src={photo.thumbnail_url} alt={photo.caption || `Activity picture ${index + 1}`} loading="lazy" className="aspect-square w-full object-cover" />
              </button>
              {photo.caption ? <p className="mt-1 line-clamp-2 text-caption text-muted-foreground">{photo.caption}</p> : null}
            </li>
          ))}
        </ul>
      </CardContent>
      <ImageLightbox images={photos.map((p, i) => ({ url: p.url, caption: p.caption, alt: p.caption || `Activity picture ${i + 1}` }))} index={open} onIndexChange={setOpen} onClose={() => setOpen(null)} />
    </Card>
  );
}

function EvidenceElementCard({ report, element, onSaved }: { report: ReportDetail; element: EvidenceElement; onSaved: () => void }) {
  const queryClient = useQueryClient();
  const stored = [...element.candidates.filter((c) => c.selected), ...element.attached];
  const [selection, setSelection] = useState<EvidenceItem[]>(stored);
  const [uploading, setUploading] = useState(false);
  /** Which cited sheet's roster is open. One at a time: the tables are wide, and a
   * page of expanded rosters is a page nobody can read the selection off. */
  const [expanded, setExpanded] = useState<string | null>(null);
  /**
   * Whether the user has changed the selection since it was last saved.
   *
   * The effect below re-syncs from the server, and it used to do so unconditionally:
   * `ReportEditorPage` polls every 1.5s while the facts are building and the evidence
   * query is keyed on `facts_version`, so a rebuild landing mid-edit silently threw
   * away a just-attached file — leaving its bytes in the bucket, cited by nothing.
   * A ref rather than state because it must not itself trigger a render.
   */
  const touched = useRef(false);
  useEffect(() => {
    if (touched.current) return; // never clobber unsaved work
    setSelection(stored);
  }, [element.path, element.selected_count, element.candidates.length]); // eslint-disable-line react-hooks/exhaustive-deps

  const storedKeys = new Set(stored.map(keyOf));
  const selectedKeys = new Set(selection.map(keyOf));
  const dirty = storedKeys.size !== selectedKeys.size || [...selectedKeys].some((k) => !storedKeys.has(k));

  const save = useMutation({
    mutationFn: () => selectEvidence(report.template, report.id, element.path, selection),
    onSuccess: (res) => {
      if (!res.status) {
        toast.error(res.message);
        return;
      }
      toast.success(selection.length ? `${selection.length} means of verification cited` : "Cleared the evidence selection");
      touched.current = false; // saved — the server is authoritative again
      queryClient.invalidateQueries({ queryKey: queryKeys.reportEvidenceAll(report.id) });
      onSaved();
    },
    onError: () => toast.error("Couldn't save the selection. Check your connection and try again."),
  });

  const toggle = (item: EvidenceItem) => {
    touched.current = true;
    setSelection((current) => (current.some((i) => keyOf(i) === keyOf(item)) ? current.filter((i) => keyOf(i) !== keyOf(item)) : [...current, item]));
  };

  const attach = async (file: File) => {
    setUploading(true);
    const { media, error } = await uploadFile(file, file.type.startsWith("image/") ? "image" : "document");
    setUploading(false);
    if (!media) {
      toast.error(error ?? "Upload failed.");
      return;
    }
    touched.current = true;
    setSelection((current) => [...current, { kind: "media", id: media.id, label: file.name, date: null }]);
    toast.success(`${file.name} attached — press "Save selection" to cite it.`);
  };

  const serverRows = [...element.candidates.map((c) => ({ ...c, candidate: true })), ...element.attached.map((a) => ({ ...a, candidate: false }))];
  const serverKeys = new Set(serverRows.map(keyOf));
  /**
   * Files uploaded in this sitting but not yet saved against the report.
   *
   * They exist only in `selection`, and the list used to be built purely from server
   * state — so attaching a file changed nothing visible. With no candidates in the
   * period the user saw the empty-state paragraph and *nothing happened at all*,
   * which is how the attach control was reported as non-functional.
   */
  const pendingRows = selection.filter((item) => !serverKeys.has(keyOf(item))).map((item) => ({ ...item, candidate: false, pending: true }));
  const rows: Array<(typeof serverRows)[number] & { pending?: boolean }> = [...serverRows, ...pendingRows];
  const canEdit = report.permissions.can_edit;

  return (
    <Card>
      <CardContent className="space-y-3 pt-4">
        <div className="flex items-start justify-between gap-2">
          <div>
            <h2 className="text-h3 text-foreground">{element.label}</h2>
            <p className="text-caption text-muted-foreground">
              Approved attendance sessions, finalized payment sheets and supervision visits from this period, plus any file you attach. Only what you tick is printed in the
              report — a cited sheet prints its people as a table, and the photographed pages they were read from.
            </p>
          </div>
          <Badge variant={selection.length ? "success" : "outline"}>{selection.length} cited</Badge>
        </div>

        {rows.length === 0 ? (
          <p className="text-small text-muted-foreground">
            No means of verification exist for this period yet. Attendance sessions and supervision visits become available here once they are recorded.
          </p>
        ) : (
          <ul className="divide-y divide-border">
            {rows.map((item) => {
              const Icon = KIND_ICON[item.kind] ?? Paperclip;
              const checked = selectedKeys.has(keyOf(item));
              const roster = item.attendee_rows ?? [];
              const payees = item.payee_rows ?? [];
              const pages = item.sheet_images ?? [];
              const open = expanded === keyOf(item);
              return (
                <li key={keyOf(item)} className="py-2">
                  <div className="flex items-center gap-3">
                    <Checkbox checked={checked} disabled={!canEdit} onCheckedChange={() => toggle(item)} aria-label={`Cite ${item.label}`} />
                    <Icon className="h-4 w-4 shrink-0 text-muted-foreground" />
                    <div className="min-w-0 flex-1">
                      <div className="flex flex-wrap items-center gap-1.5">
                        <span className="truncate text-body text-foreground">{item.label || "—"}</span>
                        {/* An exact anchor and a date-window guess are different
                            claims, so the picker says which this is. */}
                        {item.anchored ? <Badge variant="success">Attendance for this activity</Badge> : null}
                      </div>
                      <div className="text-caption text-muted-foreground">
                        {KIND_LABEL[item.kind] ?? item.kind}
                        {item.date ? ` · ${item.date}` : ""}
                        {typeof item.attendees === "number" ? ` · ${item.attendees} attendees` : ""}
                        {typeof item.payees === "number" ? ` · ${item.payees} payees` : ""}
                        {item.total_amount_label ? ` · ${item.total_amount_label}` : ""}
                        {pages.length ? ` · ${pages.length} photographed page${pages.length === 1 ? "" : "s"}` : ""}
                        {item.candidate ? "" : " · attached"}
                        {item.pending ? <span className="text-warning"> · not saved yet</span> : null}
                      </div>
                    </div>
                    {roster.length || payees.length || pages.length ? (
                      <Button size="sm" variant="ghost" onClick={() => setExpanded(open ? null : keyOf(item))} aria-expanded={open}>
                        {open ? "Hide sheet" : "Show sheet"}
                      </Button>
                    ) : null}
                  </div>
                  {/* The roster the Word and PDF exports print as a table under this
                      line — shown here so an author can see what citing it publishes. */}
                  {open && roster.length ? (
                    <div className="mt-2 overflow-x-auto rounded-md border">
                      <table className="w-full min-w-[560px] text-caption">
                        <thead className="bg-muted/50 text-left uppercase text-muted-foreground">
                          <tr>
                            <th className="px-2 py-1.5">#</th>
                            <th className="px-2 py-1.5">Full name</th>
                            <th className="px-2 py-1.5">Sex</th>
                            <th className="px-2 py-1.5">Designation</th>
                            <th className="px-2 py-1.5">Organization</th>
                            <th className="px-2 py-1.5">Phone</th>
                            <th className="px-2 py-1.5">Signature</th>
                          </tr>
                        </thead>
                        <tbody>
                          {roster.map((attendee, index) => (
                            <tr key={`${attendee.full_name}-${index}`} className="border-t">
                              <td className="px-2 py-1.5 tabular-nums text-muted-foreground">{index + 1}</td>
                              <td className="px-2 py-1.5 font-medium text-foreground">{attendee.full_name || "—"}</td>
                              <td className="px-2 py-1.5 text-muted-foreground">{attendee.sex_label || attendee.sex || "—"}</td>
                              <td className="px-2 py-1.5 text-muted-foreground">{attendee.designation || "—"}</td>
                              <td className="px-2 py-1.5 text-muted-foreground">{attendee.organization || "—"}</td>
                              <td className="px-2 py-1.5 text-muted-foreground">{attendee.phone || "—"}</td>
                              <td className="px-2 py-1.5 text-muted-foreground">{attendee.signature_present ? "Yes" : "—"}</td>
                            </tr>
                          ))}
                        </tbody>
                      </table>
                    </div>
                  ) : null}
                  {/* The payees on a cited payment sheet, exactly as the exports print
                      them — bank details included (W-REP-015.1 records why the usual
                      masking does not apply inside a report). Ten columns, so the
                      table scrolls inside its own box and never widens the page. */}
                  {open && payees.length ? (
                    <div className="mt-2 overflow-x-auto rounded-md border">
                      <table className="w-full min-w-[900px] text-caption">
                        <thead className="bg-muted/50 text-left uppercase text-muted-foreground">
                          <tr>
                            <th className="px-2 py-1.5">#</th>
                            <th className="px-2 py-1.5">Full name</th>
                            <th className="px-2 py-1.5">Sex</th>
                            <th className="px-2 py-1.5">Designation</th>
                            <th className="px-2 py-1.5">Phone</th>
                            <th className="px-2 py-1.5">Account name</th>
                            <th className="px-2 py-1.5">Account number</th>
                            <th className="px-2 py-1.5">Bank</th>
                            <th className="px-2 py-1.5 text-right">Amount</th>
                            <th className="px-2 py-1.5">Signature</th>
                          </tr>
                        </thead>
                        <tbody>
                          {payees.map((payee, index) => (
                            <tr key={`${payee.full_name}-${index}`} className="border-t">
                              <td className="px-2 py-1.5 tabular-nums text-muted-foreground">{index + 1}</td>
                              <td className="px-2 py-1.5 font-medium text-foreground">{payee.full_name || "—"}</td>
                              <td className="px-2 py-1.5 text-muted-foreground">{payee.sex_label || payee.sex || "—"}</td>
                              <td className="px-2 py-1.5 text-muted-foreground">{payee.designation || "—"}</td>
                              <td className="px-2 py-1.5 text-muted-foreground">{payee.phone || "—"}</td>
                              <td className="px-2 py-1.5 text-muted-foreground">{payee.account_name || "—"}</td>
                              <td className="px-2 py-1.5 tabular-nums text-muted-foreground">{payee.account_number || "—"}</td>
                              <td className="px-2 py-1.5 text-muted-foreground">{payee.bank_name || "—"}</td>
                              <td className="px-2 py-1.5 text-right tabular-nums text-foreground">{payee.amount_label}</td>
                              <td className="px-2 py-1.5 text-muted-foreground">{payee.signature_present ? "Yes" : "—"}</td>
                            </tr>
                          ))}
                        </tbody>
                      </table>
                    </div>
                  ) : null}
                  {open && payees.length ? (
                    <p className="mt-1 text-caption text-muted-foreground">
                      {payees.length} payee{payees.length === 1 ? "" : "s"} paid
                      {item.total_amount_label ? ` · ${item.total_amount_label} total` : ""}
                      {item.excluded_count ? ` · ${item.excluded_count} row${item.excluded_count === 1 ? "" : "s"} excluded and not paid` : ""}
                    </p>
                  ) : null}
                  {/* The photographs the roster was transcribed from, which the exports
                      print under the table. A signed MinIO URL carries its own
                      credentials in the query string (P-ADR-008), so a plain <img>
                      works here even though the access token lives in memory. */}
                  {open && pages.length ? (
                    <div className="mt-2 flex flex-wrap gap-2">
                      {pages.map((page) => (
                        <a
                          key={page.media_id}
                          href={page.url}
                          target="_blank"
                          rel="noreferrer"
                          className="group w-28 shrink-0 rounded-md border p-1 hover:border-primary focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"
                        >
                          <img
                            src={page.thumbnail_url}
                            alt={`Signed sheet, page ${page.page_number}`}
                            loading="lazy"
                            className="h-32 w-full rounded-sm object-cover"
                          />
                          <span className="mt-1 block text-center text-caption text-muted-foreground group-hover:text-foreground">Page {page.page_number}</span>
                        </a>
                      ))}
                    </div>
                  ) : null}
                </li>
              );
            })}
          </ul>
        )}

        {canEdit ? (
          <div className="flex flex-wrap items-center gap-2">
            <Button size="sm" variant="outline" asChild disabled={uploading}>
              <label className="cursor-pointer">
                <Upload className="mr-1.5 h-3.5 w-3.5" /> {uploading ? "Uploading…" : "Attach a photo or file"}
                <input
                  type="file"
                  className="sr-only"
                  accept={ACCEPTED_MIME}
                  onChange={(e) => {
                    const file = e.target.files?.[0];
                    e.target.value = "";
                    if (file) void attach(file);
                  }}
                />
              </label>
            </Button>
            {dirty ? (
              <Button size="sm" onClick={() => save.mutate()} disabled={save.isPending}>
                <Save className="mr-1.5 h-3.5 w-3.5" /> {save.isPending ? "Saving…" : "Save selection"}
              </Button>
            ) : element.chosen ? (
              <span className="inline-flex items-center gap-1 text-caption text-muted-foreground">
                <CalendarCheck className="h-3.5 w-3.5" /> Selection saved against facts v{report.facts_version}
              </span>
            ) : (
              <span className="text-caption text-muted-foreground">Nothing cited yet — tick what this report verifies itself with.</span>
            )}
            <span className="w-full text-caption text-muted-foreground">JPEG, PNG, WebP or PDF. iPhone HEIC photos are not supported.</span>
          </div>
        ) : (
          // Rendering nothing here is what made a locked report look broken: the attach
          // control simply was not on the page, with no hint that the report's state or
          // the viewer's permissions — not a bug — is the reason. `can_edit` is false for
          // either of those, so the copy has to distinguish them rather than guess.
          <p className="text-caption text-muted-foreground">
            {report.state === "approved"
              ? "This report is approved, so its cited evidence is locked. Reopen it for revision to change what it verifies itself with."
              : "You don't have permission to change what this report cites."}
          </p>
        )}
      </CardContent>
    </Card>
  );
}
