import { zodResolver } from "@hookform/resolvers/zod";
import { keepPreviousData, useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Copy, Send } from "lucide-react";
import { useState } from "react";
import { Controller, useForm } from "react-hook-form";
import { toast } from "sonner";
import { z } from "zod";

import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Checkbox } from "@/components/ui/checkbox";
import { DataTable, type Column } from "@/components/ui/data-table";
import { Dialog, DialogContent, DialogFooter, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { Field } from "@/components/ui/field";
import { Input } from "@/components/ui/input";
import { PageHeader } from "@/components/ui/page-header";
import { SearchFilterBar } from "@/components/ui/search-filter-bar";
import { Spinner } from "@/components/ui/spinner";
import { Tabs } from "@/components/ui/tabs";
import { queryKeys } from "@/lib/query-keys";

import {
  createWebhook,
  deleteWebhook,
  getCatalogue,
  getIndicatorPush,
  INDICATORS_EVENT,
  issueToken,
  listDeliveries,
  listTokens,
  listWebhooks,
  pushIndicatorsNow,
  retryDelivery,
  revokeToken,
  rotateToken,
  rotateWebhookSecret,
  sendIndicatorsToWebhook,
  updateWebhook,
  type CatalogueEntry,
  type DeliveryRow,
  type IndicatorDef,
  type IndicatorPushResult,
  type TokenRow,
  type WebhookRow,
} from "./api";

const TABS = [
  { key: "tokens", label: "Tokens" },
  { key: "webhooks", label: "Webhooks" },
  { key: "indicators", label: "Indicators" },
  { key: "deliveries", label: "Delivery log" },
];

/**
 * Settings → Integrations (phase 24). The operator's view of the machine seam:
 * who holds a token and what it may read, which endpoints get told about
 * approvals, and what actually got delivered.
 */
export function IntegrationsPage() {
  const [tab, setTab] = useState("tokens");
  const catalogue = useQuery({ queryKey: queryKeys.integrationCatalogue, queryFn: async () => (await getCatalogue()).data });

  return (
    <div className="space-y-6">
      <PageHeader
        title="Integrations"
        description="Machine access to this instance: scoped API tokens for external consumers (the DHIS2 middleware, a BI tool) and outbound webhooks on approval."
      />
      <Tabs tabs={TABS} active={tab} onChange={setTab} />
      {tab === "tokens" ? <TokensPanel scopes={catalogue.data?.scopes ?? []} /> : null}
      {tab === "webhooks" ? <WebhooksPanel events={catalogue.data?.events ?? []} /> : null}
      {tab === "indicators" ? <IndicatorsPanel onViewDeliveries={() => setTab("deliveries")} /> : null}
      {tab === "deliveries" ? <DeliveriesPanel /> : null}
    </div>
  );
}

function CopyableSecret({ label, value, notice }: { label: string; value: string; notice?: string }) {
  return (
    <div className="space-y-2 rounded-md border border-warning/30 bg-warning/10 p-3">
      <p className="text-small font-medium text-foreground">{label}</p>
      <div className="flex items-center gap-2">
        <code className="flex-1 overflow-x-auto whitespace-nowrap rounded bg-card px-2 py-1 font-mono text-caption text-foreground">{value}</code>
        <Button
          type="button"
          size="sm"
          variant="secondary"
          onClick={() => {
            void navigator.clipboard?.writeText(value);
            toast.success("Copied");
          }}
        >
          <Copy className="h-3.5 w-3.5" />
        </Button>
      </div>
      <p className="text-caption text-muted-foreground">{notice ?? "Copy it now — it is stored hashed and cannot be shown again."}</p>
    </div>
  );
}

// --------------------------------------------------------------------------- //
// Tokens
// --------------------------------------------------------------------------- //
function TokensPanel({ scopes }: { scopes: CatalogueEntry[] }) {
  const queryClient = useQueryClient();
  const [issuing, setIssuing] = useState(false);
  // Shown once, in the page, until the operator dismisses it.
  const [freshSecret, setFreshSecret] = useState<TokenRow | null>(null);

  const [filters, setFilters] = useState<Record<string, string>>({});
  const query = useQuery({ queryKey: [...queryKeys.integrationTokens, filters], queryFn: async () => (await listTokens(filters)).data ?? [], placeholderData: keepPreviousData });
  const invalidate = () => queryClient.invalidateQueries({ queryKey: queryKeys.integrationTokens });

  const rotate = useMutation({
    mutationFn: (id: string) => rotateToken(id),
    onSuccess: (res) => (res.status ? (setFreshSecret(res.data), toast.success("Token rotated"), invalidate()) : toast.error(res.message)),
  });
  const revoke = useMutation({
    mutationFn: (id: string) => revokeToken(id),
    onSuccess: (res) => (res.status ? (toast.success("Token revoked"), invalidate()) : toast.error(res.message)),
  });

  const columns: Column<TokenRow>[] = [
    {
      key: "name",
      header: "Name",
      render: (t) => (
        <span className="flex flex-col">
          <span className="font-medium text-foreground">{t.name}</span>
          <span className="font-mono text-caption text-muted-foreground">commr_{t.prefix}…</span>
        </span>
      ),
    },
    { key: "principal", header: "Acts as", render: (t) => <span className="text-muted-foreground">{t.principal_email}</span> },
    {
      key: "scopes",
      header: "Scopes",
      render: (t) => (
        <span className="flex flex-wrap gap-1">
          {t.scopes.map((scope) => (
            <Badge key={scope} variant="outline" className="normal-case">
              {scope}
            </Badge>
          ))}
        </span>
      ),
    },
    { key: "last_used_at", header: "Last used", render: (t) => <span className="text-muted-foreground">{t.last_used_at ? new Date(t.last_used_at).toLocaleString() : "never"}</span> },
    { key: "active", header: "Status", render: (t) => <Badge variant={t.active ? "success" : "outline"}>{t.active ? "active" : "revoked"}</Badge> },
    {
      key: "actions",
      header: "",
      className: "text-right",
      render: (t) =>
        t.active ? (
          <div className="flex justify-end gap-2">
            <Button variant="secondary" size="sm" onClick={() => rotate.mutate(t.id)}>
              Rotate
            </Button>
            <Button variant="ghost" size="sm" className="text-destructive hover:bg-destructive/10 hover:text-destructive" onClick={() => revoke.mutate(t.id)}>
              Revoke
            </Button>
          </div>
        ) : null,
    },
  ];

  return (
    <div className="space-y-4">
      <div className="flex justify-end">
        <Button onClick={() => setIssuing(true)}>Issue token</Button>
      </div>

      {freshSecret?.token ? (
        <div className="space-y-2">
          <CopyableSecret label={`Token for “${freshSecret.name}”`} value={freshSecret.token} notice={freshSecret.token_notice} />
          <Button variant="ghost" size="sm" onClick={() => setFreshSecret(null)}>
            Done
          </Button>
        </div>
      ) : null}

      <SearchFilterBar values={filters} onChange={(patch) => setFilters(patch.search ? { search: patch.search } : {})} onClear={() => setFilters({})} placeholder="Search tokens…" />
      <DataTable
        columns={columns}
        rows={query.data ?? []}
        loading={query.isLoading}
        error={query.isError ? "We couldn't load integration tokens." : null}
        onRetry={() => query.refetch()}
        empty="No machine tokens issued yet."
      />

      {issuing ? (
        <IssueTokenDialog
          scopes={scopes}
          onClose={() => setIssuing(false)}
          onIssued={(token) => {
            setIssuing(false);
            setFreshSecret(token);
            invalidate();
          }}
        />
      ) : null}
    </div>
  );
}

const tokenSchema = z.object({
  name: z.string().min(1, "Name the consumer this token is for."),
  description: z.string().optional(),
  scopes: z.array(z.string()).min(1, "Pick at least one scope."),
});
type TokenFormValues = z.infer<typeof tokenSchema>;

function IssueTokenDialog({ scopes, onClose, onIssued }: { scopes: CatalogueEntry[]; onClose: () => void; onIssued: (token: TokenRow) => void }) {
  const [error, setError] = useState<string | null>(null);
  const {
    register,
    handleSubmit,
    control,
    formState: { errors, isSubmitting },
  } = useForm<TokenFormValues>({ resolver: zodResolver(tokenSchema), defaultValues: { name: "", description: "", scopes: [] } });

  const issue = useMutation({
    mutationFn: (values: TokenFormValues) => issueToken(values),
    onSuccess: (res) => (res.status ? onIssued(res.data) : setError(res.message)),
  });

  return (
    <Dialog open onOpenChange={(open) => !open && onClose()}>
      <DialogContent>
        <DialogHeader>
          <DialogTitle>Issue integration token</DialogTitle>
        </DialogHeader>
        <form
          className="space-y-4"
          onSubmit={handleSubmit((values) => {
            setError(null);
            return issue.mutateAsync(values);
          })}
          noValidate
        >
          <Field label="Name" htmlFor="t-name" error={errors.name?.message}>
            <Input id="t-name" placeholder="DHIS2 middleware" {...register("name")} />
          </Field>
          <Field label="Description" htmlFor="t-description">
            <Input id="t-description" placeholder="Fetch connector, staging environment" {...register("description")} />
          </Field>

          <div className="space-y-1.5">
            <span className="text-small font-medium text-foreground">Scopes</span>
            <Controller
              control={control}
              name="scopes"
              render={({ field }) => (
                <div className="space-y-2 rounded-md border border-border p-3">
                  {scopes.map((scope) => {
                    const checked = field.value?.includes(scope.code) ?? false;
                    return (
                      <label key={scope.code} className="flex items-start gap-2 text-body text-foreground">
                        <Checkbox
                          checked={checked}
                          onCheckedChange={(v) => field.onChange(v ? [...(field.value ?? []), scope.code] : (field.value ?? []).filter((s) => s !== scope.code))}
                        />
                        <span>
                          <span className="font-mono text-caption text-muted-foreground">{scope.code}</span>
                          <span className="block text-small">{scope.label}</span>
                        </span>
                      </label>
                    );
                  })}
                </div>
              )}
            />
            {errors.scopes ? <p className="text-caption text-destructive">{errors.scopes.message}</p> : null}
          </div>

          <p className="rounded-md border border-border bg-muted/40 px-3 py-2 text-caption text-muted-foreground">
            The token acts as you. It can never read more than your own permissions and geographic scope allow — scopes only narrow that further.
          </p>

          {error ? (
            <p role="alert" className="rounded-md border border-destructive/20 bg-destructive/10 px-3 py-2 text-small text-destructive">
              {error}
            </p>
          ) : null}

          <DialogFooter>
            <Button type="button" variant="secondary" onClick={onClose}>
              Cancel
            </Button>
            <Button type="submit" disabled={isSubmitting}>
              {isSubmitting ? <Spinner /> : "Issue token"}
            </Button>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  );
}

// --------------------------------------------------------------------------- //
// Webhooks
// --------------------------------------------------------------------------- //
function WebhooksPanel({ events }: { events: CatalogueEntry[] }) {
  const queryClient = useQueryClient();
  const [creating, setCreating] = useState(false);
  const [freshSecret, setFreshSecret] = useState<WebhookRow | null>(null);

  const [filters, setFilters] = useState<Record<string, string>>({});
  const query = useQuery({ queryKey: [...queryKeys.integrationWebhooks, filters], queryFn: async () => (await listWebhooks(filters)).data ?? [], placeholderData: keepPreviousData });
  const invalidate = () => queryClient.invalidateQueries({ queryKey: queryKeys.integrationWebhooks });

  const toggle = useMutation({
    mutationFn: ({ id, active }: { id: string; active: boolean }) => updateWebhook(id, { active }),
    onSuccess: (res) => (res.status ? invalidate() : toast.error(res.message)),
  });
  const rotate = useMutation({
    mutationFn: (id: string) => rotateWebhookSecret(id),
    onSuccess: (res) => (res.status ? (setFreshSecret(res.data), toast.success("Signing secret rotated"), invalidate()) : toast.error(res.message)),
  });
  const remove = useMutation({
    mutationFn: (id: string) => deleteWebhook(id),
    onSuccess: (res) => (res.status ? (toast.success("Webhook deleted"), invalidate()) : toast.error(res.message)),
  });
  const sendIndicators = useMutation({
    mutationFn: (id: string) => sendIndicatorsToWebhook(id),
    onSuccess: (res) => (res.status ? (toast.success(pushSummary(res.data)), invalidate(), queryClient.invalidateQueries({ queryKey: ["integration"] })) : toast.error(res.message)),
  });

  const columns: Column<WebhookRow>[] = [
    {
      key: "name",
      header: "Endpoint",
      render: (w) => (
        <span className="flex flex-col">
          <span className="font-medium text-foreground">{w.name}</span>
          <span className="truncate font-mono text-caption text-muted-foreground">{w.url}</span>
        </span>
      ),
    },
    {
      key: "events",
      header: "Events",
      render: (w) => (
        <span className="flex flex-wrap gap-1">
          {w.events.map((event) => (
            <Badge key={event} variant="outline" className="normal-case">
              {event}
            </Badge>
          ))}
        </span>
      ),
    },
    {
      key: "last",
      header: "Last delivery",
      render: (w) =>
        w.last_delivery_at ? (
          <span className="flex flex-col">
            <Badge variant={w.last_delivery_status === "delivered" ? "success" : w.last_delivery_status === "failed" ? "destructive" : "warning"}>{w.last_delivery_status}</Badge>
            <span className="text-caption text-muted-foreground">{new Date(w.last_delivery_at).toLocaleString()}</span>
          </span>
        ) : (
          <span className="text-muted-foreground">never</span>
        ),
    },
    { key: "active", header: "Status", render: (w) => <Badge variant={w.active ? "success" : "outline"}>{w.active ? "active" : "paused"}</Badge> },
    {
      key: "actions",
      header: "",
      className: "text-right",
      render: (w) => (
        <div className="flex justify-end gap-2">
          {w.active && w.events.includes(INDICATORS_EVENT) ? (
            <Button variant="secondary" size="sm" disabled={sendIndicators.isPending} onClick={() => sendIndicators.mutate(w.id)}>
              Send indicators
            </Button>
          ) : null}
          <Button variant="secondary" size="sm" onClick={() => toggle.mutate({ id: w.id, active: !w.active })}>
            {w.active ? "Pause" : "Resume"}
          </Button>
          <Button variant="secondary" size="sm" onClick={() => rotate.mutate(w.id)}>
            Rotate secret
          </Button>
          <Button variant="ghost" size="sm" className="text-destructive hover:bg-destructive/10 hover:text-destructive" onClick={() => remove.mutate(w.id)}>
            Delete
          </Button>
        </div>
      ),
    },
  ];

  return (
    <div className="space-y-4">
      <div className="flex justify-end">
        <Button onClick={() => setCreating(true)}>Register webhook</Button>
      </div>

      {freshSecret?.secret ? (
        <div className="space-y-2">
          <CopyableSecret label={`Signing secret for “${freshSecret.name}”`} value={freshSecret.secret} notice={freshSecret.secret_notice} />
          <Button variant="ghost" size="sm" onClick={() => setFreshSecret(null)}>
            Done
          </Button>
        </div>
      ) : null}

      <SearchFilterBar values={filters} onChange={(patch) => setFilters(patch.search ? { search: patch.search } : {})} onClear={() => setFilters({})} placeholder="Search webhooks…" />
      <DataTable
        columns={columns}
        rows={query.data ?? []}
        loading={query.isLoading}
        error={query.isError ? "We couldn't load webhooks." : null}
        onRetry={() => query.refetch()}
        empty="No webhook endpoints registered."
      />

      {creating ? (
        <WebhookDialog
          events={events}
          onClose={() => setCreating(false)}
          onCreated={(webhook) => {
            setCreating(false);
            setFreshSecret(webhook);
            invalidate();
          }}
        />
      ) : null}
    </div>
  );
}

const webhookSchema = z.object({
  name: z.string().optional(),
  url: z.string().url("Enter the full https:// URL to notify."),
  events: z.array(z.string()).min(1, "Subscribe to at least one event."),
});
type WebhookFormValues = z.infer<typeof webhookSchema>;

function WebhookDialog({ events, onClose, onCreated }: { events: CatalogueEntry[]; onClose: () => void; onCreated: (webhook: WebhookRow) => void }) {
  const [error, setError] = useState<string | null>(null);
  const {
    register,
    handleSubmit,
    control,
    formState: { errors, isSubmitting },
  } = useForm<WebhookFormValues>({ resolver: zodResolver(webhookSchema), defaultValues: { name: "", url: "", events: [] } });

  const create = useMutation({
    mutationFn: (values: WebhookFormValues) => createWebhook(values),
    onSuccess: (res) => (res.status ? onCreated(res.data) : setError(res.message)),
  });

  return (
    <Dialog open onOpenChange={(open) => !open && onClose()}>
      <DialogContent>
        <DialogHeader>
          <DialogTitle>Register webhook</DialogTitle>
        </DialogHeader>
        <form
          className="space-y-4"
          onSubmit={handleSubmit((values) => {
            setError(null);
            return create.mutateAsync(values);
          })}
          noValidate
        >
          <Field label="Name" htmlFor="w-name">
            <Input id="w-name" placeholder="DHIS2 middleware" {...register("name")} />
          </Field>
          <Field label="URL" htmlFor="w-url" error={errors.url?.message}>
            <Input id="w-url" placeholder="https://middleware.example.org/hooks/commr" {...register("url")} />
          </Field>

          <div className="space-y-1.5">
            <span className="text-small font-medium text-foreground">Events</span>
            <Controller
              control={control}
              name="events"
              render={({ field }) => (
                <div className="space-y-2 rounded-md border border-border p-3">
                  {events.map((event) => {
                    const checked = field.value?.includes(event.code) ?? false;
                    return (
                      <label key={event.code} className="flex items-start gap-2 text-body text-foreground">
                        <Checkbox
                          checked={checked}
                          onCheckedChange={(v) => field.onChange(v ? [...(field.value ?? []), event.code] : (field.value ?? []).filter((e) => e !== event.code))}
                        />
                        <span>
                          <span className="font-mono text-caption text-muted-foreground">{event.code}</span>
                          <span className="block text-small">{event.label}</span>
                        </span>
                      </label>
                    );
                  })}
                </div>
              )}
            />
            {errors.events ? <p className="text-caption text-destructive">{errors.events.message}</p> : null}
          </div>

          <p className="rounded-md border border-border bg-muted/40 px-3 py-2 text-caption text-muted-foreground">
            Deliveries are signed <code className="font-mono">HMAC-SHA256</code> over <code className="font-mono">timestamp.body</code> and retried five times with backoff. A failing
            endpoint never blocks an approval.
          </p>

          {error ? (
            <p role="alert" className="rounded-md border border-destructive/20 bg-destructive/10 px-3 py-2 text-small text-destructive">
              {error}
            </p>
          ) : null}

          <DialogFooter>
            <Button type="button" variant="secondary" onClick={onClose}>
              Cancel
            </Button>
            <Button type="submit" disabled={isSubmitting}>
              {isSubmitting ? <Spinner /> : "Register"}
            </Button>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  );
}

// --------------------------------------------------------------------------- //
// Indicators — the CoMM-R indicator snapshot pushed to the DHIS2 middleware (phase 58)
// --------------------------------------------------------------------------- //
const INDICATOR_STATUS: Record<IndicatorDef["status"], { label: string; variant: "success" | "warning" | "outline" }> = {
  available: { label: "available", variant: "success" },
  partial: { label: "partial", variant: "warning" },
  gap: { label: "not captured", variant: "outline" },
};

function pushSummary(result: IndicatorPushResult): string {
  if (!result.snapshot_id) return "No webhook subscribes to indicators.snapshot — nothing sent.";
  const deliveries = result.deliveries.length;
  return `Snapshot of ${result.count} value${result.count === 1 ? "" : "s"} queued to ${deliveries} webhook${deliveries === 1 ? "" : "s"}.`;
}

/** `yyyyMM` → "Oct 2026". */
function periodLabel(period: string): string {
  return new Date(Number(period.slice(0, 4)), Number(period.slice(4)) - 1, 1).toLocaleDateString(undefined, { month: "short", year: "numeric" });
}

export function IndicatorsPanel({ onViewDeliveries }: { onViewDeliveries: () => void }) {
  const queryClient = useQueryClient();
  const query = useQuery({ queryKey: queryKeys.integrationIndicators, queryFn: async () => (await getIndicatorPush()).data });
  const push = useMutation({
    mutationFn: () => pushIndicatorsNow(),
    onSuccess: (res) => {
      if (!res.status) return toast.error(res.message);
      toast.success(pushSummary(res.data), { action: { label: "View deliveries", onClick: onViewDeliveries } });
      queryClient.invalidateQueries({ queryKey: ["integration"] });
    },
  });

  if (query.isLoading) return <Spinner />;
  if (query.isError || !query.data) {
    return (
      <p role="alert" className="text-small text-destructive">
        We couldn't load the indicator push.{" "}
        <Button variant="ghost" size="sm" onClick={() => query.refetch()}>
          Retry
        </Button>
      </p>
    );
  }
  const data = query.data;
  const subscribed = data.subscribers.length > 0;
  const last = data.last_delivery;

  const columns: Column<IndicatorDef & { id: string }>[] = [
    { key: "code", header: "Code", render: (i) => <span className="font-mono text-caption text-foreground">{i.code}</span> },
    {
      key: "name",
      header: "Indicator",
      render: (i) => (
        <span className="flex flex-col">
          <span className="text-foreground">{i.name}</span>
          <span className="text-caption text-muted-foreground">{i.source_tool}</span>
          {i.note ? <span className="text-caption text-muted-foreground">{i.note}</span> : null}
        </span>
      ),
    },
    { key: "disaggregation", header: "Disaggregation", render: (i) => <span className="text-muted-foreground">{i.disaggregation}</span> },
    { key: "status", header: "Status", render: (i) => <Badge variant={INDICATOR_STATUS[i.status].variant}>{INDICATOR_STATUS[i.status].label}</Badge> },
  ];

  return (
    <div className="space-y-4">
      <Card>
        <CardHeader className="flex-row flex-wrap items-start justify-between gap-4">
          <div className="space-y-1">
            <CardTitle>DHIS2 indicator push</CardTitle>
            <CardDescription>
              Every day at {new Date(data.next_run_at).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" })} the CoMM-R indicators for {data.periods.map(periodLabel).join(" and ")} are
              computed from approved records and sent, signed, to every webhook subscribed to <code className="font-mono">{data.event}</code>. Format: <code className="font-mono">{data.documentation}</code>.
            </CardDescription>
            <p className="text-xs text-muted-foreground">
              The middleware can also read the catalogue and category codes from <code className="font-mono">GET /api/v1/public/indicators/metadata</code> and pull any month from{" "}
              <code className="font-mono">GET /api/v1/public/aggregates/indicators</code>. Developer guide: <code className="font-mono">docs/dhis2-middleware-developer-guide.md</code>.
            </p>
          </div>
          <Button onClick={() => push.mutate()} disabled={!subscribed || push.isPending} title={subscribed ? undefined : "Register a webhook subscribed to indicators.snapshot first."}>
            {push.isPending ? <Spinner /> : <Send className="h-4 w-4" />}
            Push indicators now
          </Button>
        </CardHeader>
        <CardContent className="grid gap-4 text-small sm:grid-cols-3">
          <div>
            <p className="text-caption text-muted-foreground">Sends to</p>
            {subscribed ? (
              data.subscribers.map((w) => (
                <p key={w.id} className="truncate text-foreground" title={w.url}>
                  {w.name}
                </p>
              ))
            ) : (
              <p className="text-muted-foreground">No subscribed webhook — register one on the Webhooks tab.</p>
            )}
          </div>
          <div>
            <p className="text-caption text-muted-foreground">Last push</p>
            {last ? (
              <p className="flex items-center gap-2 text-foreground">
                <Badge variant={last.status === "delivered" ? "success" : last.status === "failed" ? "destructive" : "warning"}>{last.status}</Badge>
                {new Date(last.created_at).toLocaleString()}
              </p>
            ) : (
              <p className="text-muted-foreground">never</p>
            )}
          </div>
          <div>
            <p className="text-caption text-muted-foreground">Next scheduled push</p>
            <p className="text-foreground">{new Date(data.next_run_at).toLocaleString()}</p>
          </div>
        </CardContent>
      </Card>

      <DataTable columns={columns} rows={data.catalogue.map((i) => ({ ...i, id: i.code }))} empty="No indicators defined." />
    </div>
  );
}

// --------------------------------------------------------------------------- //
// Delivery log
// --------------------------------------------------------------------------- //
const STATUS_TABS = [
  { key: "", label: "All" },
  { key: "delivered", label: "Delivered" },
  { key: "pending", label: "Pending" },
  { key: "failed", label: "Failed" },
];

function DeliveriesPanel() {
  const queryClient = useQueryClient();
  const [status, setStatus] = useState("");
  const query = useQuery({ queryKey: queryKeys.integrationDeliveries(status), queryFn: async () => (await listDeliveries({ status })).data ?? [] });

  const retry = useMutation({
    mutationFn: (id: string) => retryDelivery(id),
    onSuccess: (res) => {
      if (!res.status) return toast.error(res.message);
      toast.success("Delivery re-queued");
      queryClient.invalidateQueries({ queryKey: ["integration", "deliveries"] });
    },
  });

  const columns: Column<DeliveryRow>[] = [
    {
      key: "event",
      header: "Event",
      render: (d) => (
        <span className="flex flex-col">
          <span className="font-mono text-caption text-foreground">{d.event}</span>
          <span className="text-caption text-muted-foreground">{d.webhook_name}</span>
        </span>
      ),
    },
    {
      key: "status",
      header: "Status",
      render: (d) => <Badge variant={d.status === "delivered" ? "success" : d.status === "failed" ? "destructive" : "warning"}>{d.status}</Badge>,
    },
    { key: "attempts", header: "Attempts", render: (d) => <span className="tabular-nums">{d.attempts}</span> },
    {
      key: "response",
      header: "Last response",
      render: (d) => <span className="text-muted-foreground">{d.response_status ? `${d.response_status} · ${d.response_body.slice(0, 60)}` : d.response_body.slice(0, 60) || "—"}</span>,
    },
    { key: "created_at", header: "Queued", render: (d) => <span className="text-muted-foreground">{new Date(d.created_at).toLocaleString()}</span> },
    {
      key: "actions",
      header: "",
      className: "text-right",
      render: (d) =>
        d.status === "delivered" ? null : (
          <Button variant="secondary" size="sm" onClick={() => retry.mutate(d.id)}>
            Retry
          </Button>
        ),
    },
  ];

  return (
    <div className="space-y-4">
      <Tabs tabs={STATUS_TABS} active={status} onChange={setStatus} />
      <DataTable
        columns={columns}
        rows={query.data ?? []}
        loading={query.isLoading}
        error={query.isError ? "We couldn't load the delivery log." : null}
        onRetry={() => query.refetch()}
        empty="Nothing has been delivered yet."
      />
    </div>
  );
}
