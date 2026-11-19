import { useMutation, useQueryClient } from "@tanstack/react-query";
import { Check } from "lucide-react";
import { useState } from "react";
import { toast } from "sonner";

import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { FileDrop } from "@/features/media/FileDrop";
import { queryKeys } from "@/lib/query-keys";
import { cn } from "@/lib/utils";

import { patchProfile, type ComplianceElement, type OrgProfile } from "./api";

export function ComplianceProgress({ percent, supplied, total }: { percent: number; supplied: number; total: number }) {
  return (
    <div className="space-y-1.5">
      <div className="flex justify-between text-small">
        <span className="font-medium text-foreground">Government Recognition compliance</span>
        <span className="tabular-nums text-muted-foreground">
          {supplied}/{total} · {percent}%
        </span>
      </div>
      <div className="h-2 w-full overflow-hidden rounded-full bg-muted">
        <div className={cn("h-full rounded-full transition-[width] duration-300", percent === 100 ? "bg-success" : "bg-interactive")} style={{ width: `${percent}%` }} />
      </div>
    </div>
  );
}

export function ComplianceChecklist({ profile }: { profile: OrgProfile }) {
  const queryClient = useQueryClient();
  const invalidate = () => {
    queryClient.invalidateQueries({ queryKey: queryKeys.orgProfile });
    queryClient.invalidateQueries({ queryKey: queryKeys.onboardingStatus });
  };

  return (
    <div className="space-y-4">
      <ComplianceProgress percent={profile.compliance.percent} supplied={profile.compliance.supplied} total={profile.compliance.total} />
      <div className="divide-y divide-border rounded-lg border border-border bg-card">
        {profile.compliance.elements.map((el) => (
          <ElementRow key={el.key} element={el} initial={(profile.profile?.[el.key] as string) ?? ""} onChanged={invalidate} />
        ))}
      </div>
    </div>
  );
}

function ElementRow({ element, initial, onChanged }: { element: ComplianceElement; initial: string; onChanged: () => void }) {
  const [open, setOpen] = useState(false);
  const [content, setContent] = useState(typeof initial === "string" ? initial : "");
  const [movIds, setMovIds] = useState<string[]>(element.mov_media_ids);

  const save = useMutation({
    mutationFn: () => patchProfile({ elements: { [element.key]: { content, mov_media_ids: movIds, supplied: true } } }),
    onSuccess: (res) => {
      if (res.status) {
        setOpen(false);
        onChanged();
      } else {
        toast.error(res.message);
      }
    },
  });

  return (
    <div className="px-4 py-3">
      <div className="flex items-center justify-between gap-3">
        <div className="flex items-center gap-2.5">
          <span
            className={cn(
              "flex h-5 w-5 shrink-0 items-center justify-center rounded-full",
              element.supplied ? "bg-success text-success-foreground" : "border border-border bg-muted text-muted-foreground",
            )}
            aria-hidden
          >
            {element.supplied ? <Check className="h-3 w-3" /> : null}
          </span>
          <span className="text-body text-foreground">{element.label}</span>
          {element.mov_media_ids.length ? <Badge variant="outline">{element.mov_media_ids.length} MOV</Badge> : null}
        </div>
        <Button variant="ghost" size="sm" onClick={() => setOpen((v) => !v)}>
          {element.supplied ? "Update" : "Provide now"}
        </Button>
      </div>

      {open ? (
        <div className="mt-3 space-y-2 rounded-md border border-border bg-muted/50 p-3">
          <Input value={content} onChange={(e) => setContent(e.target.value)} placeholder="Details for this element…" />
          <div className="flex flex-wrap items-center gap-2">
            <FileDrop kind="document" accept="image/*,application/pdf" label="Attach MOV" onUploaded={(m) => setMovIds((ids) => [...ids, m.id])} />
            {movIds.length ? <span className="text-caption text-muted-foreground">{movIds.length} attached</span> : null}
            <div className="flex-1" />
            <Button size="sm" onClick={() => save.mutate()} disabled={save.isPending}>
              Save
            </Button>
          </div>
        </div>
      ) : null}
    </div>
  );
}
