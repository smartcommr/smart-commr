import { useMutation } from "@tanstack/react-query";
import { Link, useSearchParams } from "react-router-dom";

import { Button } from "@/components/ui/button";
import { AuthLayout } from "@/features/auth/AuthLayout";
import { api } from "@/lib/api/client";

interface UnsubscribeResult {
  kinds: { kind: string; label: string }[];
}

/**
 * Where an email's "Unsubscribe" footer link lands. Public — no sign-in, the
 * signed token is the proof — and it asks for a click before acting: corporate
 * link scanners open every URL in an inbox, so a page that unsubscribed on load
 * would unsubscribe people who never touched it. Mail clients use the one-click
 * POST in the `List-Unsubscribe` header instead and never see this page.
 */
export function UnsubscribePage() {
  const [params] = useSearchParams();
  const token = params.get("token") ?? "";
  const confirm = useMutation({
    mutationFn: () => api<UnsubscribeResult>(`/notifications/unsubscribe?token=${encodeURIComponent(token)}`, { method: "POST", skipAuthRetry: true }),
  });
  const result = confirm.data;

  return (
    <AuthLayout title="Email notifications" subtitle="Stop receiving these emails from SMART CoMM-R.">
      {!token ? (
        <p className="text-body text-muted-foreground">This link is incomplete. Open it again from the email, or change your choices in Notification settings after signing in.</p>
      ) : result?.status ? (
        <div className="space-y-3" role="status">
          <p className="text-body text-foreground">Done. You will no longer receive:</p>
          <ul className="list-disc pl-5 text-body text-foreground">
            {(result.data?.kinds ?? []).map((k) => (
              <li key={k.kind}>{k.label}</li>
            ))}
          </ul>
          <p className="text-small text-muted-foreground">They still appear in the bell when you sign in. You can turn them back on in Notification settings.</p>
        </div>
      ) : (
        <div className="space-y-4">
          {result && !result.status ? <p role="alert" className="text-small text-destructive">{result.message}</p> : null}
          <Button className="w-full" onClick={() => confirm.mutate()} disabled={confirm.isPending}>
            Unsubscribe
          </Button>
        </div>
      )}
      <p className="mt-6 text-small text-muted-foreground">
        <Link to="/settings/notifications" className="underline underline-offset-2">Notification settings</Link>
      </p>
    </AuthLayout>
  );
}
