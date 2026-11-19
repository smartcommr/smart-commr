import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useState } from "react";
import { toast } from "sonner";

import { Button } from "@/components/ui/button";
import { Card, CardContent } from "@/components/ui/card";
import { Checkbox } from "@/components/ui/checkbox";
import { PageHeader } from "@/components/ui/page-header";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { Spinner } from "@/components/ui/spinner";

import { getPreferences, notificationKeys, savePreferences, type EmailMode, type NotificationPreference } from "./api";

const EMAIL_MODES: { value: EmailMode; label: string }[] = [
  { value: "immediate", label: "Immediately" },
  { value: "digest", label: "In a digest" },
  { value: "off", label: "Never" },
];

export function NotificationPreferencesPage() {
  const queryClient = useQueryClient();
  const query = useQuery({ queryKey: notificationKeys.preferences, queryFn: async () => (await getPreferences()).data?.items ?? [] });
  const [rows, setRows] = useState<NotificationPreference[]>([]);
  useEffect(() => {
    if (query.data) setRows(query.data);
  }, [query.data]);

  const save = useMutation({
    mutationFn: () => savePreferences(rows.map(({ kind, in_app, email_mode }) => ({ kind, in_app, email_mode }))),
    onSuccess: (res) => {
      if (res.status) {
        queryClient.setQueryData(notificationKeys.preferences, res.data?.items ?? rows);
        toast.success("Notification settings saved.");
      } else {
        toast.error(res.message);
      }
    },
  });

  // Functional updates: two quick toggles must not race each other's stale copy.
  const patch = (kind: string, change: Partial<NotificationPreference>) => setRows((prev) => prev.map((r) => (r.kind === kind ? { ...r, ...change } : r)));
  const dirty = JSON.stringify(rows) !== JSON.stringify(query.data ?? []);

  return (
    <div className="space-y-6">
      <PageHeader
        title="Notification settings"
        description="Choose what appears in your bell and when it is emailed. A digest bundles records awaiting review into one email instead of one per record."
        actions={
          <Button onClick={() => save.mutate()} disabled={!dirty || save.isPending}>
            {save.isPending ? <Spinner className="mr-1.5 h-4 w-4" /> : null}
            Save
          </Button>
        }
      />
      <Card>
        <CardContent className="p-0">
          {query.isLoading ? (
            <div className="flex justify-center py-12 text-interactive"><Spinner className="h-6 w-6" /></div>
          ) : (
            <table className="w-full text-left">
              <thead>
                <tr className="border-b border-border text-eyebrow uppercase text-muted-foreground">
                  <th scope="col" className="px-4 py-3 font-medium">Notification</th>
                  <th scope="col" className="px-4 py-3 font-medium">In the app</th>
                  <th scope="col" className="px-4 py-3 font-medium">Email</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-border">
                {rows.map((r) => (
                  <tr key={r.kind}>
                    <th scope="row" className="px-4 py-3 text-body font-normal text-foreground">{r.label}</th>
                    <td className="px-4 py-3">
                      <Checkbox aria-label={`${r.label} in the app`} checked={r.in_app} onCheckedChange={(v) => patch(r.kind, { in_app: v === true })} />
                    </td>
                    <td className="px-4 py-3">
                      <Select value={r.email_mode} onValueChange={(v) => patch(r.kind, { email_mode: v as EmailMode })}>
                        <SelectTrigger className="w-40" aria-label={`${r.label} by email`}>
                          <SelectValue />
                        </SelectTrigger>
                        <SelectContent>
                          {EMAIL_MODES.map((m) => (
                            <SelectItem key={m.value} value={m.value}>
                              {m.label}
                              {m.value === r.default_email_mode ? " (default)" : ""}
                            </SelectItem>
                          ))}
                        </SelectContent>
                      </Select>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
        </CardContent>
      </Card>
      <p className="text-small text-muted-foreground">Digests are sent every 30 minutes and include only what you have not already read in the bell.</p>
    </div>
  );
}
