import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { toast } from "sonner";

import { Card, CardContent } from "@/components/ui/card";
import { ErrorState } from "@/components/ui/error-state";
import { FullScreenSpinner } from "@/components/ui/spinner";
import { FileDrop } from "@/features/media/FileDrop";
import { queryKeys } from "@/lib/query-keys";

import { getProfile, patchProfile } from "./api";
import { ComplianceChecklist } from "./ComplianceChecklist";

export function OrganizationPage() {
  const queryClient = useQueryClient();
  const [logoBroken, setLogoBroken] = useState(false);
  const profileQuery = useQuery({ queryKey: queryKeys.orgProfile, queryFn: async () => (await getProfile()).data });

  const setLogo = useMutation({
    mutationFn: (mediaId: string) => patchProfile({ logo_media_id: mediaId }),
    onSuccess: (res) => {
      if (res.status) {
        setLogoBroken(false); // a new logo deserves a fresh attempt at loading it
        queryClient.invalidateQueries({ queryKey: queryKeys.orgProfile });
        toast.success("Logo updated");
      } else {
        toast.error(res.message);
      }
    },
  });

  if (profileQuery.isLoading) return <FullScreenSpinner />;
  const profile = profileQuery.data;
  if (!profile) return <ErrorState title="Couldn't load the organization profile" onRetry={() => profileQuery.refetch()} />;

  return (
    <div className="max-w-3xl space-y-6">
      <Card>
        <CardContent className="flex flex-col gap-4 pt-6 sm:flex-row sm:items-center">
          {profile.logo_url && !logoBroken ? (
            <img
              src={profile.logo_url}
              alt="Organization logo"
              className="h-16 w-16 rounded-md object-contain ring-1 ring-border"
              // A logo that is stored but unreachable is a media-host problem, not a
              // missing logo, and the two look identical as a broken icon. Saying which
              // it is turns "the photo I uploaded yesterday is broken" into something an
              // administrator can act on.
              onError={() => setLogoBroken(true)}
            />
          ) : (
            <div className="flex h-16 w-16 items-center justify-center rounded-md bg-muted px-1 text-center text-caption text-muted-foreground">
              {logoBroken ? "Logo unreachable" : "No logo"}
            </div>
          )}
          <div className="flex-1">
            <h1 className="text-h1 text-foreground">{profile.org_name}</h1>
            <p className="text-small text-muted-foreground">Organization profile &amp; Government Recognition</p>
            {logoBroken ? (
              <p role="alert" className="mt-1 text-caption text-warning">
                A logo is saved but the browser could not load it — object storage is not reachable from here. Ask an administrator to check the media host configuration.
              </p>
            ) : null}
          </div>
          <div className="flex flex-col items-start gap-1 sm:items-end">
            <FileDrop kind="image" accept="image/png,image/jpeg,image/webp" label="Upload logo (≤2MB)" maxBytes={2 * 1024 * 1024} onUploaded={(m) => setLogo.mutate(m.id)} />
            {/* Named explicitly because an iPhone's default HEIC is *not* on this list and
                the file picker simply greys it out, which reads as a broken button. */}
            <p className="text-caption text-muted-foreground">PNG, JPEG or WebP. iPhone HEIC photos are not supported.</p>
          </div>
        </CardContent>
      </Card>

      <ComplianceChecklist profile={profile} />
    </div>
  );
}
