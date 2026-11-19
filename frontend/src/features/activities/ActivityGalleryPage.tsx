import { useQuery } from "@tanstack/react-query";
import { ArrowLeft, Images } from "lucide-react";
import { useState } from "react";
import { Link, useParams } from "react-router-dom";

import { Card, CardContent } from "@/components/ui/card";
import { EmptyState } from "@/components/ui/empty-state";
import { ErrorState } from "@/components/ui/error-state";
import { ImageLightbox } from "@/components/ui/image-lightbox";
import { Skeleton } from "@/components/ui/skeleton";
import { queryKeys } from "@/lib/query-keys";

import { type ActivitySourceKind, getActivityGallery } from "./api";

export const SOURCE_LABEL: Record<ActivitySourceKind, string> = {
  action_plan: "Action Plan",
  transition_roadmap: "Transition Road Map",
};

/** Every picture the field took of one planned activity, across every Activity Report
 * filed against it (phase 50). Opened from a plan or tracker row's menu. */
export function ActivityGalleryPage() {
  const { communityId = "", source = "action_plan", rowId = "" } = useParams();
  const kind = source as ActivitySourceKind;
  const [open, setOpen] = useState<number | null>(null);
  const query = useQuery({
    queryKey: queryKeys.activityGallery(communityId, kind, rowId),
    queryFn: async () => {
      const res = await getActivityGallery(communityId, kind, rowId);
      if (!res.status) throw new Error(res.message);
      return res.data;
    },
  });
  const photos = query.data?.photos ?? [];
  const title = photos.find((p) => p.activity_title)?.activity_title;

  return (
    <div className="space-y-4">
      <BackLink />
      <div>
        <h2 className="text-h2 text-foreground">Activity gallery</h2>
        <p className="text-small text-muted-foreground">
          {SOURCE_LABEL[kind] ?? kind}
          {title ? ` · ${title}` : ""} — pictures taken in the field for this activity's reports.
        </p>
      </div>
      {query.isLoading ? (
        <div className="grid grid-cols-2 gap-3 sm:grid-cols-3 lg:grid-cols-4">
          {Array.from({ length: 8 }).map((_, i) => (
            <Skeleton key={i} className="aspect-square w-full" />
          ))}
        </div>
      ) : query.isError ? (
        <ErrorState title="Could not load the gallery" description={(query.error as Error).message} />
      ) : photos.length === 0 ? (
        <Card>
          <CardContent className="p-0">
            <EmptyState icon={Images} title="No pictures yet" description="Pictures appear here once a field officer files an Activity Report for this activity with photographs attached." />
          </CardContent>
        </Card>
      ) : (
        <ul className="grid grid-cols-2 gap-3 sm:grid-cols-3 lg:grid-cols-4">
          {photos.map((photo, index) => (
            <li key={photo.id} className="overflow-hidden rounded-lg border bg-card">
              <button type="button" className="block w-full" onClick={() => setOpen(index)} aria-label={`Open picture ${index + 1}${photo.caption ? `: ${photo.caption}` : ""}`}>
                <img src={photo.thumbnail_url} alt={photo.caption || `Activity picture ${index + 1}`} loading="lazy" className="aspect-square w-full object-cover transition-opacity hover:opacity-90" />
              </button>
              <div className="space-y-0.5 px-2 py-1.5 text-xs">
                {photo.caption ? <p className="line-clamp-2 text-foreground">{photo.caption}</p> : null}
                <p className="text-muted-foreground">
                  {photo.created_at ? new Date(photo.created_at).toLocaleDateString() : ""}
                  {photo.report_id ? (
                    <>
                      {" · "}
                      <Link to={`/reports/activity/${photo.report_id}`} className="text-primary hover:underline">
                        Report
                      </Link>
                    </>
                  ) : null}
                </p>
              </div>
            </li>
          ))}
        </ul>
      )}
      <ImageLightbox
        images={photos.map((p, i) => ({ url: p.url, caption: p.caption, alt: p.caption || `Activity picture ${i + 1}` }))}
        index={open}
        onIndexChange={setOpen}
        onClose={() => setOpen(null)}
      />
    </div>
  );
}

export function BackLink() {
  return (
    <button type="button" onClick={() => window.history.back()} className="inline-flex items-center gap-1 text-sm text-muted-foreground hover:text-foreground">
      <ArrowLeft className="h-4 w-4" /> Back to the plan
    </button>
  );
}
