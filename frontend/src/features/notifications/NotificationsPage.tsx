import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Bell, CheckCheck } from "lucide-react";
import { useState } from "react";
import { Link, useNavigate } from "react-router-dom";

import { Button } from "@/components/ui/button";
import { Card, CardContent } from "@/components/ui/card";
import { EmptyState } from "@/components/ui/empty-state";
import { PageHeader } from "@/components/ui/page-header";
import { PaginationBar } from "@/components/ui/pagination-bar";
import { Spinner } from "@/components/ui/spinner";
import { cn } from "@/lib/utils";

import { listNotifications, markAllRead, markRead, notificationKeys, timeAgo, type Notification } from "./api";

const PAGE_SIZE = 20;

export function NotificationsPage() {
  const navigate = useNavigate();
  const queryClient = useQueryClient();
  const [unreadOnly, setUnreadOnly] = useState(false);
  const [page, setPage] = useState(0);

  const query = useQuery({
    queryKey: notificationKeys.list(`page:${unreadOnly}:${page}`),
    queryFn: async () => (await listNotifications({ unread: unreadOnly, limit: PAGE_SIZE, offset: page * PAGE_SIZE })).data,
  });
  const refresh = () => queryClient.invalidateQueries({ queryKey: notificationKeys.all });
  const readOne = useMutation({ mutationFn: (id: string) => markRead(id), onSettled: refresh });
  const readAll = useMutation({ mutationFn: markAllRead, onSettled: refresh });

  const open = (n: Notification) => {
    if (!n.read) readOne.mutate(n.id);
    if (n.link) navigate(n.link);
  };
  const items = query.data?.items ?? [];

  return (
    <div className="space-y-6">
      <PageHeader
        title="Notifications"
        description="Records waiting for your review, and what happened to the reports you work on."
        actions={
          <>
            <Button variant="outline" asChild>
              <Link to="/settings/notifications">Settings</Link>
            </Button>
            <Button variant="outline" onClick={() => readAll.mutate()} disabled={readAll.isPending}>
              <CheckCheck className="mr-1.5 h-4 w-4" />
              Mark all read
            </Button>
          </>
        }
      />
      <div className="flex gap-2" role="group" aria-label="Show">
        {[
          { value: false, label: "All" },
          { value: true, label: "Unread" },
        ].map((f) => (
          <Button
            key={f.label}
            variant={unreadOnly === f.value ? "default" : "outline"}
            size="sm"
            aria-pressed={unreadOnly === f.value}
            onClick={() => {
              setUnreadOnly(f.value);
              setPage(0);
            }}
          >
            {f.label}
          </Button>
        ))}
      </div>
      <Card>
        <CardContent className="p-0">
          {query.isLoading ? (
            <div className="flex justify-center py-12 text-interactive"><Spinner className="h-6 w-6" /></div>
          ) : items.length === 0 ? (
            <EmptyState icon={Bell} title={unreadOnly ? "Nothing unread" : "No notifications yet"} description="New records awaiting review and report activity will appear here." />
          ) : (
            <ul className="divide-y divide-border">
              {items.map((n) => (
                <li key={n.id}>
                  <button
                    type="button"
                    onClick={() => open(n)}
                    className="flex w-full items-start gap-3 px-4 py-3 text-left transition-colors hover:bg-accent focus-visible:bg-accent focus-visible:outline-none"
                  >
                    <span aria-hidden className={cn("mt-1.5 h-2 w-2 shrink-0 rounded-full", n.read ? "bg-transparent" : "bg-primary")} />
                    <span className="min-w-0 flex-1">
                      <span className={cn("block text-body", n.read ? "text-muted-foreground" : "font-medium text-foreground")}>{n.title}</span>
                      {n.body ? <span className="mt-0.5 block text-small text-muted-foreground">{n.body}</span> : null}
                    </span>
                    <span className="shrink-0 text-caption text-muted-foreground">{timeAgo(n.updated_at)}</span>
                    {!n.read ? <span className="sr-only">Unread</span> : null}
                  </button>
                </li>
              ))}
            </ul>
          )}
        </CardContent>
      </Card>
      {query.data && query.data.count > PAGE_SIZE ? <PaginationBar page={page} pageSize={PAGE_SIZE} total={query.data.count} onPage={setPage} noun="notifications" /> : null}
    </div>
  );
}
