import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Camera, FileSpreadsheet, Plus, ScanLine, Trash2, Users } from "lucide-react";
import { useState } from "react";
import { toast } from "sonner";

import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Checkbox } from "@/components/ui/checkbox";
import { EmptyState } from "@/components/ui/empty-state";
import { Field } from "@/components/ui/field";
import { Input } from "@/components/ui/input";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { Sheet, SheetBody, SheetContent, SheetFooter, SheetHeader, SheetTitle } from "@/components/ui/sheet";
import { Spinner } from "@/components/ui/spinner";
import { useAiCapabilities } from "@/features/ai/capabilities";
import { FileDrop } from "@/features/media/FileDrop";
import { queryKeys } from "@/lib/query-keys";
import { NG_PHONE_LENGTH, toPhoneDigits } from "@/lib/phone";

import {
  ACTIVITY_SOURCE_LABEL,
  createAttendanceSession,
  downloadAttendanceSession,
  getAttendanceSession,
  listAttendanceExtracts,
  listAttendanceSessions,
  requestAttendanceExtract,
  type ActivitySource,
  type AttendeeRow,
  type AttendanceExtractSummary,
} from "./api";
import { ActivityAnchorFields, anchorIsComplete, anchorPatch } from "./ActivityAnchorFields";
import { AttendanceExtractReview } from "./AttendanceExtractReview";

// How a session was captured, in words. `source` is provenance and not a quality
// grade — all three paths produce the same rows — so the label stays neutral.
const SOURCE_LABEL: Record<string, string> = {
  web: "Web entry",
  mobile: "Mobile capture",
  paper_extraction: "Paper sheet",
};

export function AttendancePanel({ communityId, projectId }: { communityId: string; projectId?: string }) {
  const queryClient = useQueryClient();
  const [creating, setCreating] = useState(false);
  const [digitizing, setDigitizing] = useState(false);
  const [openSession, setOpenSession] = useState<string | null>(null);
  const [openExtract, setOpenExtract] = useState<string | null>(null);
  // W-MON04-110: the paper *capture* path — photographing a sheet from this screen and
  // sending it to the model — renders only where the instance has Tier B. The digital
  // paths below are unconditional; that is the whole degradation rule.
  //
  // The list of sheets already handed in is **not** gated on it, and used to be. A
  // handset parks a photograph regardless of what the server can do with it, so on an
  // `AI_TIER=none` instance the sheet reached the database and this screen hid it —
  // two sat unseen on the live instance on 2026-09-15 with nothing in the UI hinting a
  // record existed. Every state of a parked sheet has a path without the model: the
  // review screen lets a reviewer type the rows in from the photograph.
  const { vision, vision_reachable, vision_model_tag } = useAiCapabilities();
  const key = queryKeys.attendanceSessions(communityId);
  const query = useQuery({ queryKey: key, queryFn: async () => (await listAttendanceSessions(communityId)).data ?? [] });

  if (query.isLoading) return <Spinner />;
  const sessions = query.data ?? [];
  const refreshAll = () => {
    queryClient.invalidateQueries({ queryKey: key });
    queryClient.invalidateQueries({ queryKey: queryKeys.attendanceExtracts(communityId) });
  };

  return (
    <div className="space-y-4">
      <div className="flex justify-end gap-2">
        {vision ? (
          <Button size="sm" variant="secondary" onClick={() => setDigitizing(true)}>
            <ScanLine className="mr-1.5 h-4 w-4" /> Digitize photographed sheet
          </Button>
        ) : null}
        <Button size="sm" onClick={() => setCreating(true)}>
          <Plus className="mr-1.5 h-4 w-4" /> New session
        </Button>
      </div>

      <ExtractsInFlight communityId={communityId} onOpen={setOpenExtract} />
      {sessions.length === 0 ? (
        <EmptyState icon={Users} title="No attendance sessions" description="Record attendance at a venue; sessions link as MOV evidence to plan activities and tracker rows." />
      ) : (
        <div className="overflow-x-auto rounded-lg border">
          <table className="w-full text-sm">
            <thead className="bg-muted/50 text-left text-xs uppercase text-muted-foreground">
              <tr>
                <th className="px-3 py-2">Activity</th>
                <th className="px-3 py-2">From</th>
                <th className="px-3 py-2">Location</th>
                <th className="px-3 py-2">Dates</th>
                <th className="px-3 py-2">Attendees</th>
                <th className="px-3 py-2">Source</th>
              </tr>
            </thead>
            <tbody>
              {sessions.map((s) => (
                <tr key={s.id} className="cursor-pointer border-t hover:bg-muted/30" onClick={() => setOpenSession(s.id)}>
                  <td className="px-3 py-2 font-medium text-foreground">{s.activity_title}</td>
                  {/* Which activity the sheet was signed for — an exact anchor and a
                      plain title read very differently downstream, so the list says
                      which this is. */}
                  <td className="px-3 py-2 text-muted-foreground">{ACTIVITY_SOURCE_LABEL[s.activity_source] ?? s.activity_source}</td>
                  <td className="px-3 py-2 text-muted-foreground">{s.activity_location || "—"}</td>
                  <td className="px-3 py-2 text-muted-foreground">{s.activity_start ? `${s.activity_start}${s.activity_end ? ` → ${s.activity_end}` : ""}` : "—"}</td>
                  <td className="px-3 py-2">{s.attendee_count}</td>
                  <td className="px-3 py-2">
                    <Badge variant="outline">{SOURCE_LABEL[s.source] ?? s.source}</Badge>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}

      <Sheet open={creating} onOpenChange={setCreating}>
        <SheetContent className="sm:max-w-2xl">
          <SheetHeader>
            <SheetTitle>New attendance session</SheetTitle>
          </SheetHeader>
          <SessionForm
            communityId={communityId}
            projectId={projectId}
            onDone={() => {
              setCreating(false);
              queryClient.invalidateQueries({ queryKey: key });
            }}
          />
        </SheetContent>
      </Sheet>

      <Sheet open={openSession !== null} onOpenChange={(o) => !o && setOpenSession(null)}>
        <SheetContent className="sm:max-w-2xl">
          <SheetHeader>
            <SheetTitle>Attendance session</SheetTitle>
          </SheetHeader>
          <SheetBody>{openSession && <SessionDetail sessionId={openSession} />}</SheetBody>
        </SheetContent>
      </Sheet>

      <Sheet open={digitizing} onOpenChange={setDigitizing}>
        <SheetContent className="sm:max-w-xl">
          <SheetHeader>
            <SheetTitle>Digitize a photographed sheet</SheetTitle>
          </SheetHeader>
          <DigitizeForm
            communityId={communityId}
            projectId={projectId}
            unreachable={vision && !vision_reachable ? vision_model_tag : ""}
            onStarted={(extractId) => {
              setDigitizing(false);
              refreshAll();
              setOpenExtract(extractId);
            }}
          />
        </SheetContent>
      </Sheet>

      {openExtract ? (
        <AttendanceExtractReview
          extractId={openExtract}
          onClose={() => {
            setOpenExtract(null);
            refreshAll();
          }}
          onCommitted={() => {
            setOpenExtract(null);
            refreshAll();
          }}
        />
      ) : null}
    </div>
  );
}

/** Sheets on their way to becoming sessions — including rejected ones, which is how
 * the requester learns to re-photograph (there is no notifications subsystem in v1). */
function ExtractsInFlight({ communityId, onOpen }: { communityId: string; onOpen: (id: string) => void }) {
  const query = useQuery({
    queryKey: queryKeys.attendanceExtracts(communityId),
    queryFn: async () => (await listAttendanceExtracts(communityId)).data ?? [],
    refetchInterval: (q) => (q.state.data?.some((e) => ["uploaded", "extracting"].includes(e.state)) ? 3000 : false),
  });
  const open = (query.data ?? []).filter((extract) => extract.state !== "committed");
  if (!open.length) return null;

  return (
    <div className="space-y-2 rounded-lg border border-dashed p-3">
      <p className="flex items-center gap-2 text-xs font-medium uppercase text-muted-foreground">
        <Camera className="h-3.5 w-3.5" /> Photographed sheets
      </p>
      {open.map((extract) => (
        <button
          key={extract.id}
          type="button"
          onClick={() => onOpen(extract.id)}
          className="flex w-full items-center gap-3 rounded-md border px-3 py-2 text-left text-sm hover:bg-muted/40"
        >
          <span className="font-medium text-foreground">{extract.activity_title}</span>
          <ExtractStateBadge extract={extract} />
          <span className="ml-auto text-xs text-muted-foreground">
            {extract.state === "ready_for_review"
              ? `${extract.row_count} rows${extract.page_count > 1 ? ` over ${extract.page_count} pages` : ""} · ${extract.unvisited_row_count + extract.unvisited_flag_count} still to check`
              : extract.state === "rejected"
                ? extract.rejection_reason
                : extract.error || "—"}
          </span>
        </button>
      ))}
    </div>
  );
}

function ExtractStateBadge({ extract }: { extract: AttendanceExtractSummary }) {
  const variant = extract.state === "failed" || extract.state === "rejected" ? "destructive" : extract.state === "ready_for_review" ? "default" : "outline";
  const label = { uploaded: "queued", extracting: "reading…", ready_for_review: "needs review", rejected: "rejected", failed: "failed", committed: "committed" }[extract.state];
  return <Badge variant={variant}>{label}</Badge>;
}

function DigitizeForm({
  communityId,
  projectId,
  unreachable,
  onStarted,
}: {
  communityId: string;
  projectId?: string;
  unreachable: string;
  onStarted: (extractId: string) => void;
}) {
  // One state object rather than four, so choosing a plan row can fill the title in
  // the same update: two `setState` calls dispatched before a re-render both read
  // the same stale closure and the second silently drops the first.
  const [form, setForm] = useState({ title: "", location: "", start: "", source: "unplanned" as ActivitySource, rowId: "" });
  // A **list**, because a CoMM-R register runs to continuation sheets — the real
  // Dambam bundle is sixteen pages of one activity (phase 41). Order matters: it is
  // what the bundle's page numbering is built from, and the paper's own handwritten
  // corner numbers cannot be trusted to agree with it.
  const [mediaIds, setMediaIds] = useState<string[]>([]);
  const patch = (next: Partial<typeof form>) => setForm((prev) => ({ ...prev, ...next }));

  const submit = useMutation({
    mutationFn: () =>
      requestAttendanceExtract({
        source_images: mediaIds,
        community: communityId,
        project: projectId,
        activity_title: form.title,
        activity_location: form.location,
        activity_start: form.start || null,
        activity_source: form.source,
        activity_row_id: form.rowId || null,
      }),
    onSuccess: (res) => {
      if (res.status && res.data) onStarted(res.data.id);
      else toast.error(res.message);
    },
  });

  return (
    <>
      <SheetBody className="space-y-4">
        <p className="text-sm text-muted-foreground">
          The model transcribes the attendee table only — you supply the activity details, and you check every row against the photograph before anything is recorded.
        </p>
        {/* The tier is enabled but the sidecar is not answering. Say so here rather than
            hiding the action (the Studio's rule): the upload would otherwise succeed and
            the transcription fail minutes later inside a worker. */}
        {unreachable ? (
          <p className="rounded-md border border-amber-500/40 bg-amber-500/10 p-3 text-sm text-muted-foreground">
            The vision model is not answering — <span className="font-medium text-foreground">{unreachable}</span> may not have been pulled yet. You can still upload, but the
            transcription will fail until the model is available. Typing the session in by hand always works.
          </p>
        ) : null}
        <div className="grid grid-cols-2 gap-3">
          {/* The anchor first: which activity this sheet was signed for decides what
              the title means, and a plan row fills the title in. */}
          <div className="col-span-2 space-y-3">
            <ActivityAnchorFields
              idPrefix="d"
              projectId={projectId}
              communityId={communityId}
              source={form.source}
              rowId={form.rowId}
              title={form.title}
              onChange={(next) => patch(anchorPatch(next))}
            />
          </div>
          <Field label="Activity title" htmlFor="d-title">
            <Input id="d-title" value={form.title} onChange={(e) => patch({ title: e.target.value })} />
          </Field>
          <Field label="Location" htmlFor="d-loc">
            <Input id="d-loc" value={form.location} onChange={(e) => patch({ location: e.target.value })} />
          </Field>
          <Field label="Activity date" htmlFor="d-start">
            <Input id="d-start" type="date" value={form.start} onChange={(e) => patch({ start: e.target.value })} />
          </Field>
        </div>
        <Field label="Photographs of the sheet" htmlFor="d-photo">
          <div className="flex flex-wrap items-center gap-3">
            <FileDrop
              kind="image"
              accept="image/jpeg,image/png,image/webp"
              multiple
              label={mediaIds.length ? "Add more pages" : "Upload photos"}
              onUploaded={(media) => setMediaIds((current) => [...current, media.id])}
            />
            {mediaIds.length ? (
              <>
                <span className="text-xs text-emerald-600">
                  {mediaIds.length} page{mediaIds.length === 1 ? "" : "s"} uploaded
                </span>
                <Button size="sm" variant="ghost" onClick={() => setMediaIds([])}>
                  Start over
                </Button>
              </>
            ) : (
              <span className="text-xs text-muted-foreground">JPEG, PNG or WebP — pick every page of the sheet, in order</span>
            )}
          </div>
        </Field>
      </SheetBody>
      <SheetFooter>
        <Button onClick={() => submit.mutate()} disabled={!form.title || !mediaIds.length || !anchorIsComplete(form.source, form.rowId) || submit.isPending}>
          {submit.isPending ? "Starting…" : mediaIds.length > 1 ? `Digitize ${mediaIds.length} pages` : "Digitize sheet"}
        </Button>
      </SheetFooter>
    </>
  );
}

function blankAttendee(): AttendeeRow {
  return { full_name: "", sex: "", phone: "", designation: "", organization: "", location_community: "", email: "", special_need: false, signature_present: false };
}

function SessionForm({ communityId, projectId, onDone }: { communityId: string; projectId?: string; onDone: () => void }) {
  // One header object, for the reason spelled out in DigitizeForm: a plan row fills
  // the title, and two updates in one tick lose one of them.
  const [form, setForm] = useState({ title: "", location: "", start: "", end: "", source: "unplanned" as ActivitySource, rowId: "" });
  const [rows, setRows] = useState<AttendeeRow[]>([blankAttendee()]);
  const patch = (next: Partial<typeof form>) => setForm((prev) => ({ ...prev, ...next }));

  const save = useMutation({
    mutationFn: () =>
      createAttendanceSession({
        community: communityId,
        project: projectId,
        activity_title: form.title,
        activity_location: form.location,
        activity_start: form.start || null,
        activity_end: form.end || null,
        activity_source: form.source,
        activity_row_id: form.rowId || null,
        attendees: rows.filter((r) => r.full_name.trim()),
      }),
    onSuccess: (res) => {
      if (res.status) {
        toast.success("Attendance recorded");
        onDone();
      } else toast.error(res.message);
    },
  });

  const update = (i: number, patch: Partial<AttendeeRow>) => setRows((rs) => rs.map((r, idx) => (idx === i ? { ...r, ...patch } : r)));

  return (
    <>
      <SheetBody className="space-y-4">
        <div className="grid grid-cols-2 gap-3">
          <div className="col-span-2 space-y-3">
            <ActivityAnchorFields
              idPrefix="a"
              projectId={projectId}
              communityId={communityId}
              source={form.source}
              rowId={form.rowId}
              title={form.title}
              onChange={(next) => patch(anchorPatch(next))}
            />
          </div>
          <Field label="Activity title" htmlFor="a-title">
            <Input id="a-title" value={form.title} onChange={(e) => patch({ title: e.target.value })} />
          </Field>
          <Field label="Location" htmlFor="a-loc">
            <Input id="a-loc" value={form.location} onChange={(e) => patch({ location: e.target.value })} />
          </Field>
          <Field label="Start date" htmlFor="a-start">
            <Input id="a-start" type="date" value={form.start} onChange={(e) => patch({ start: e.target.value })} />
          </Field>
          <Field label="End date" htmlFor="a-end">
            <Input id="a-end" type="date" value={form.end} onChange={(e) => patch({ end: e.target.value })} />
          </Field>
        </div>
        <div className="space-y-3">
          <p className="text-sm font-medium">Attendees</p>
          {rows.map((r, i) => (
            <div key={i} className="space-y-2 rounded-md border p-3">
              <div className="flex items-center justify-between">
                <span className="text-xs font-medium text-muted-foreground">Attendee {i + 1}</span>
                <Button size="sm" variant="ghost" onClick={() => setRows((rs) => rs.filter((_, idx) => idx !== i))} aria-label="Remove attendee">
                  <Trash2 className="h-4 w-4" />
                </Button>
              </div>
              <div className="grid grid-cols-2 gap-2">
                <Input value={r.full_name} onChange={(e) => update(i, { full_name: e.target.value })} placeholder="Full name" />
                <Select value={r.sex || undefined} onValueChange={(v) => update(i, { sex: v })}>
                  <SelectTrigger>
                    <SelectValue placeholder="Sex" />
                  </SelectTrigger>
                  <SelectContent>
                    <SelectItem value="male">Male</SelectItem>
                    <SelectItem value="female">Female</SelectItem>
                  </SelectContent>
                </Select>
                {/* Digits only, to match the server: `check_attendance` puts any
                    phone given through `validate_ng_phone_number`, so a letter
                    typed here was always going to come back as a rejection on the
                    card it belongs to. Stripped on change rather than filtered on
                    keypress, because a number pasted from a chat app arrives with
                    spaces and a +234. Text, not `type="number"` — every NG number
                    starts with a 0. */}
                <Input
                  value={r.phone}
                  inputMode="numeric"
                  autoComplete="tel"
                  maxLength={NG_PHONE_LENGTH}
                  onChange={(e) => update(i, { phone: toPhoneDigits(e.target.value) })}
                  placeholder="Phone (NG)"
                />
                <Input value={r.designation} onChange={(e) => update(i, { designation: e.target.value })} placeholder="Designation" />
                <Input value={r.organization} onChange={(e) => update(i, { organization: e.target.value })} placeholder="Organization" />
                <Input value={r.location_community} onChange={(e) => update(i, { location_community: e.target.value })} placeholder="Location / community" />
                <Input value={r.email} onChange={(e) => update(i, { email: e.target.value })} placeholder="Email (optional)" />
              </div>
              <div className="flex gap-6 pt-1">
                <label className="flex items-center gap-2 text-sm text-muted-foreground">
                  <Checkbox checked={r.special_need} onCheckedChange={(c) => update(i, { special_need: c === true })} /> Special need
                </label>
                <label className="flex items-center gap-2 text-sm text-muted-foreground">
                  <Checkbox checked={r.signature_present} onCheckedChange={(c) => update(i, { signature_present: c === true })} /> Signature present
                </label>
              </div>
            </div>
          ))}
          <Button size="sm" variant="outline" onClick={() => setRows((rs) => [...rs, blankAttendee()])}>
            <Plus className="mr-1.5 h-4 w-4" /> Add attendee
          </Button>
        </div>
      </SheetBody>
      <SheetFooter>
        <Button onClick={() => save.mutate()} disabled={!form.title || !anchorIsComplete(form.source, form.rowId) || save.isPending}>
          {save.isPending ? "Saving…" : "Record session"}
        </Button>
      </SheetFooter>
    </>
  );
}

export function SessionDetail({ sessionId }: { sessionId: string }) {
  const query = useQuery({ queryKey: ["attendance-session", sessionId], queryFn: async () => (await getAttendanceSession(sessionId)).data });
  if (query.isLoading) return <Spinner />;
  const s = query.data;
  if (!s) return <p className="text-sm text-muted-foreground">Session not found.</p>;
  return (
    <div className="space-y-3">
      <div className="space-y-1">
        <div className="text-sm text-muted-foreground">
          {s.activity_title} · {s.activity_location || "—"}
          {s.activity_start ? ` · ${s.activity_start}${s.activity_end ? ` → ${s.activity_end}` : ""}` : ""} · {s.attendee_count} attendees
        </div>
        {/* Which activity this is the attendance *for* — the anchor an activity
            report matches on and a payment sheet is validated against. */}
        <div className="flex items-center gap-2 text-xs text-muted-foreground">
          <Badge variant="outline">{ACTIVITY_SOURCE_LABEL[s.activity_source] ?? s.activity_source}</Badge>
          <Badge variant="outline">{SOURCE_LABEL[s.source] ?? s.source}</Badge>
          {/* The committed register in eHA's own template, for circulating and filing
              (W-REP-016). `downloadBinary`, never an <a href>: the access token lives
              in memory, so a plain link sends no Authorization header. */}
          <Button size="sm" variant="ghost" className="ml-auto" onClick={() => downloadAttendanceSession(s.id).catch(() => toast.error("Export failed"))}>
            <FileSpreadsheet className="mr-1.5 h-3.5 w-3.5" /> Export Excel
          </Button>
        </div>
      </div>
      <div className="overflow-x-auto rounded-lg border">
        <table className="w-full min-w-[720px] text-sm">
          <thead className="bg-muted/50 text-left text-xs uppercase text-muted-foreground">
            <tr>
              <th className="px-3 py-2">Name</th>
              <th className="px-3 py-2">Sex</th>
              <th className="px-3 py-2">Designation</th>
              <th className="px-3 py-2">Organization</th>
              <th className="px-3 py-2">Phone</th>
              <th className="px-3 py-2">Special need</th>
              <th className="px-3 py-2">Signature</th>
            </tr>
          </thead>
          <tbody>
            {s.attendees.map((a) => (
              <tr key={a.id} className="border-t">
                <td className="px-3 py-2 font-medium text-foreground">
                  {a.full_name}
                  {a.possible_duplicate && (
                    <Badge variant="destructive" className="ml-2 text-[10px]">
                      possible duplicate
                    </Badge>
                  )}
                </td>
                <td className="px-3 py-2 text-muted-foreground">{a.sex || "—"}</td>
                <td className="px-3 py-2 text-muted-foreground">{a.designation || "—"}</td>
                <td className="px-3 py-2 text-muted-foreground">{a.organization || "—"}</td>
                <td className="px-3 py-2 text-muted-foreground">{a.phone || "—"}</td>
                <td className="px-3 py-2 text-muted-foreground">{a.special_need ? "Yes" : "—"}</td>
                <td className="px-3 py-2 text-muted-foreground">{a.signature_present ? "✓" : "—"}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  );
}
