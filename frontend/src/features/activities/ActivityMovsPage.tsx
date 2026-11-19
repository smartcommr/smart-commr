import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { FileCheck2, Images, Sparkles } from "lucide-react";
import { useState } from "react";
import { useNavigate, useParams } from "react-router-dom";
import { toast } from "sonner";

import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { EmptyState } from "@/components/ui/empty-state";
import { ErrorState } from "@/components/ui/error-state";
import { ImageLightbox } from "@/components/ui/image-lightbox";
import { Sheet, SheetBody, SheetContent, SheetHeader, SheetTitle } from "@/components/ui/sheet";
import { Skeleton } from "@/components/ui/skeleton";
import { useAiCapabilities } from "@/features/ai/capabilities";
import { useAuth } from "@/features/auth/context";
import { AttendanceExtractReview } from "@/features/monitoring/AttendanceExtractReview";
import { SessionDetail } from "@/features/monitoring/AttendancePanel";
import { digitizeAttendanceExtract } from "@/features/monitoring/api";
import { PaymentExtractReview } from "@/features/payments/PaymentExtractReview";
import { queryKeys } from "@/lib/query-keys";

import { BackLink, SOURCE_LABEL } from "./ActivityGalleryPage";
import { type ActivitySourceKind, getActivityMovs, type MovItem } from "./api";

/** States in which the model has not yet been asked to read a photographed sheet. */
const UNREAD = new Set(["uploaded", "failed"]);

/**
 * An activity's means of verification — the photographed attendance register and
 * payment sheet — opened from a plan or tracker row's menu (phase 50).
 *
 * Opening an attendance sheet goes where its data is: a sheet the AI (or a reviewer)
 * has already read opens on the transcription, with its Excel export; a sheet nobody
 * has read yet asks first whether to send it to the AI, since that is a background
 * job somebody should choose to start.
 */
export function ActivityMovsPage() {
  const { communityId = "", source = "action_plan", rowId = "" } = useParams();
  const kind = source as ActivitySourceKind;
  const navigate = useNavigate();
  const queryClient = useQueryClient();
  const { hasPermission } = useAuth();
  const { vision, vision_reachable } = useAiCapabilities();
  const key = queryKeys.activityMovs(communityId, kind, rowId);
  const query = useQuery({
    queryKey: key,
    queryFn: async () => {
      const res = await getActivityMovs(communityId, kind, rowId);
      if (!res.status) throw new Error(res.message);
      return res.data;
    },
  });

  const [session, setSession] = useState<string | null>(null);
  const [extract, setExtract] = useState<string | null>(null);
  const [paymentExtract, setPaymentExtract] = useState<string | null>(null);
  const [asking, setAsking] = useState<MovItem | null>(null);
  const [photos, setPhotos] = useState<{ item: MovItem; index: number } | null>(null);

  const canReview = hasPermission("manage_monitoring");
  const aiReady = vision && vision_reachable;
  const refresh = () => queryClient.invalidateQueries({ queryKey: key });

  const digitize = useMutation({
    mutationFn: (extractId: string) => digitizeAttendanceExtract(extractId),
    onSuccess: (res, extractId) => {
      if (!res.status) {
        toast.error(res.message);
        return;
      }
      toast.success("Sent to the AI. The transcription appears as each page is read.");
      setAsking(null);
      setExtract(extractId);
      refresh();
    },
  });

  const openAttendance = (item: MovItem) => {
    if (item.kind === "attendance_session" || (item.state === "committed" && item.session_id)) {
      setSession(item.session_id ?? item.id);
    } else if (item.processed || item.state === "extracting") {
      setExtract(item.extract_id);
    } else {
      setAsking(item);
    }
  };

  const openPayment = (item: MovItem) => {
    if (item.kind === "payment_sheet" || (item.state === "committed" && item.sheet_id)) navigate(`/payments/${item.sheet_id}`);
    else if (item.extract_id) setPaymentExtract(item.extract_id);
  };

  const data = query.data;
  return (
    <div className="space-y-4">
      <BackLink />
      <div>
        <h2 className="text-h2 text-foreground">Means of verification</h2>
        <p className="text-small text-muted-foreground">{SOURCE_LABEL[kind] ?? kind} — the signed attendance register and payment sheet for this activity.</p>
      </div>

      {query.isLoading ? (
        <Skeleton className="h-48 w-full" />
      ) : query.isError ? (
        <ErrorState title="Could not load the MOVs" description={(query.error as Error).message} onRetry={() => query.refetch()} />
      ) : data ? (
        <>
          <MovSection
            title="Attendance sheets"
            empty="No attendance sheet has been handed in for this activity yet."
            items={data.attendance}
            onOpen={openAttendance}
            onViewPhotos={(item, index) => setPhotos({ item, index })}
          />
          {data.payments_visible ? (
            <MovSection
              title="Payment sheets"
              empty="No payment sheet has been handed in for this activity yet."
              items={data.payments ?? []}
              onOpen={openPayment}
              onViewPhotos={(item, index) => setPhotos({ item, index })}
            />
          ) : null}
        </>
      ) : null}

      <ImageLightbox
        images={(photos?.item.pages ?? []).map((p) => ({ url: p.url, alt: `${photos?.item.activity_title || "Sheet"}, page ${p.page_number}`, caption: `Page ${p.page_number}` }))}
        index={photos?.index ?? null}
        onIndexChange={(index) => setPhotos((prev) => (prev ? { ...prev, index } : prev))}
        onClose={() => setPhotos(null)}
      />

      <Dialog open={asking !== null} onOpenChange={(open) => !open && setAsking(null)}>
        <DialogContent>
          <DialogHeader>
            <DialogTitle>This sheet hasn't been processed yet</DialogTitle>
            <DialogDescription>
              {asking?.state === "failed"
                ? "The AI could not read this sheet last time. "
                : `${asking?.pages.length ?? 0} photographed page${asking?.pages.length === 1 ? "" : "s"}, not yet transcribed. `}
              {!canReview
                ? "Someone with the monitoring reviewer role can process it."
                : aiReady
                  ? "Do you want the AI to read it now? You review every row before anything is saved."
                  : "AI reading is not available on this instance, so the rows have to be typed in from the photograph."}
            </DialogDescription>
          </DialogHeader>
          <DialogFooter>
            <Button variant="outline" onClick={() => setAsking(null)}>
              Not now
            </Button>
            {canReview && asking?.extract_id ? (
              aiReady ? (
                <Button onClick={() => digitize.mutate(asking.extract_id!)} disabled={digitize.isPending}>
                  <Sparkles className="mr-1.5 h-4 w-4" /> {digitize.isPending ? "Sending…" : "Process with AI"}
                </Button>
              ) : (
                <Button
                  onClick={() => {
                    setExtract(asking.extract_id);
                    setAsking(null);
                  }}
                >
                  Type it in
                </Button>
              )
            ) : null}
          </DialogFooter>
        </DialogContent>
      </Dialog>

      <Sheet open={session !== null} onOpenChange={(open) => !open && setSession(null)}>
        <SheetContent className="sm:max-w-2xl">
          <SheetHeader>
            <SheetTitle>Attendance register</SheetTitle>
          </SheetHeader>
          <SheetBody>{session && <SessionDetail sessionId={session} />}</SheetBody>
        </SheetContent>
      </Sheet>

      {extract ? (
        <AttendanceExtractReview
          extractId={extract}
          onClose={() => {
            setExtract(null);
            refresh();
          }}
          onCommitted={() => {
            setExtract(null);
            refresh();
          }}
        />
      ) : null}
      {paymentExtract ? (
        <PaymentExtractReview
          extractId={paymentExtract}
          onClose={() => {
            setPaymentExtract(null);
            refresh();
          }}
          onCommitted={(sheetId) => {
            setPaymentExtract(null);
            refresh();
            navigate(`/payments/${sheetId}`);
          }}
        />
      ) : null}
    </div>
  );
}

function MovSection({
  title,
  empty,
  items,
  onOpen,
  onViewPhotos,
}: {
  title: string;
  empty: string;
  items: MovItem[];
  onOpen: (item: MovItem) => void;
  onViewPhotos: (item: MovItem, index: number) => void;
}) {
  return (
    <Card>
      <CardHeader>
        <CardTitle className="text-base">{title}</CardTitle>
      </CardHeader>
      <CardContent className="space-y-4">
        {items.length === 0 ? (
          <EmptyState icon={FileCheck2} title="Nothing here yet" description={empty} className="py-8" />
        ) : (
          items.map((item) => (
            <div key={`${item.kind}:${item.id}`} className="space-y-2 rounded-lg border p-3">
              <div className="flex flex-wrap items-center gap-2">
                <span className="font-medium text-foreground">{item.activity_title || "Untitled activity"}</span>
                {item.date ? <span className="text-xs text-muted-foreground">{item.date}</span> : null}
                <Badge variant={item.processed ? "default" : "outline"} className="text-[10px]">
                  {item.processed ? (item.row_count ? `${item.state_label} · ${item.row_count} rows` : item.state_label) : UNREAD.has(item.state) ? "Not processed" : item.state_label}
                </Badge>
                <Button size="sm" variant="outline" className="ml-auto" onClick={() => onOpen(item)}>
                  {item.processed ? "Open data" : "Open"}
                </Button>
              </div>
              {item.pages.length ? (
                <ul className="flex gap-2 overflow-x-auto pb-1">
                  {item.pages.map((page) => (
                    <li key={page.media_id} className="shrink-0">
                      <button
                        type="button"
                        onClick={() => onOpen(item)}
                        className="group relative block overflow-hidden rounded border"
                        aria-label={`Open ${item.activity_title || "sheet"}, page ${page.page_number}`}
                      >
                        <img src={page.thumbnail_url} alt="" loading="lazy" className="h-32 w-24 object-cover transition-opacity group-hover:opacity-90" />
                        <span className="absolute bottom-0 left-0 right-0 bg-background/80 text-center text-[10px] tabular-nums">p{page.page_number}</span>
                      </button>
                    </li>
                  ))}
                  <li className="flex shrink-0 items-center">
                    <Button size="sm" variant="ghost" onClick={() => onViewPhotos(item, 0)}>
                      <Images className="mr-1.5 h-4 w-4" /> View photos
                    </Button>
                  </li>
                </ul>
              ) : (
                <p className="text-xs text-muted-foreground">Typed in from the paper — no photograph.</p>
              )}
            </div>
          ))
        )}
      </CardContent>
    </Card>
  );
}
