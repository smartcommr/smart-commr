import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Bell, CheckCheck, Settings } from "lucide-react";
import { useState } from "react";
import { useNavigate } from "react-router-dom";

import { Button } from "@/components/ui/button";
import { DropdownMenu, DropdownMenuContent, DropdownMenuItem, DropdownMenuLabel, DropdownMenuSeparator, DropdownMenuTrigger } from "@/components/ui/dropdown-menu";
import { Spinner } from "@/components/ui/spinner";
import { cn } from "@/lib/utils";

import { getUnreadSummary, listNotifications, markAllRead, markRead, notificationKeys, timeAgo, type Notification } from "./api";

/**
 * How often an open tab asks "anything new?". The server answers from a per-user
 * cache, and TanStack does not poll a hidden tab, so this costs a few bytes a
 * minute per person actually looking at the app (phase 56 — polling, not sockets:
 * production runs sync Gunicorn workers, and a held connection per tab would
 * starve them).
 */
export const BELL_POLL_MS = 45_000;

export function NotificationBell() {
  const navigate = useNavigate();
  const queryClient = useQueryClient();
  const [open, setOpen] = useState(false);

  const unread = useQuery({
    queryKey: notificationKeys.unread,
    queryFn: async () => (await getUnreadSummary()).data,
    refetchInterval: BELL_POLL_MS,
    refetchOnWindowFocus: true,
    staleTime: 0,
  });
  const count = unread.data?.count ?? 0;

  // The list is fetched only while the menu is open, keyed on `latest_at` so a
  // change in the poll refreshes it and an unchanged poll does not.
  const latest = useQuery({
    queryKey: notificationKeys.list(`bell:${unread.data?.latest_at ?? ""}`),
    queryFn: async () => (await listNotifications({ limit: 10 })).data,
    enabled: open,
  });

  const refresh = () => queryClient.invalidateQueries({ queryKey: notificationKeys.all });
  const readOne = useMutation({ mutationFn: (id: string) => markRead(id), onSettled: refresh });
  const readAll = useMutation({ mutationFn: markAllRead, onSettled: refresh });

  const openNotification = (n: Notification) => {
    if (!n.read) readOne.mutate(n.id);
    if (n.link) navigate(n.link);
  };

  const label = count ? `Notifications, ${count} unread` : "Notifications";

  return (
    <DropdownMenu open={open} onOpenChange={setOpen}>
      <DropdownMenuTrigger asChild>
        <Button variant="ghost" size="icon" aria-label={label} className="relative">
          <Bell className="h-4 w-4" />
          {count > 0 ? (
            <span
              aria-hidden
              className="absolute -right-0.5 -top-0.5 flex h-4 min-w-4 items-center justify-center rounded-full bg-destructive px-1 text-[10px] font-semibold leading-none text-destructive-foreground tabular-nums"
            >
              {count > 99 ? "99+" : count}
            </span>
          ) : null}
        </Button>
      </DropdownMenuTrigger>
      <DropdownMenuContent align="end" className="w-[22rem] max-w-[calc(100vw-2rem)] p-0">
        <div className="flex items-center justify-between px-3 py-2">
          <DropdownMenuLabel className="p-0 text-small font-medium text-foreground">Notifications</DropdownMenuLabel>
          <Button variant="ghost" size="sm" className="h-7 px-2 text-caption" disabled={count === 0 || readAll.isPending} onClick={() => readAll.mutate()}>
            <CheckCheck className="mr-1 h-3.5 w-3.5" />
            Mark all read
          </Button>
        </div>
        <DropdownMenuSeparator className="my-0" />
        <div className="max-h-[24rem] overflow-y-auto">
          {latest.isLoading ? (
            <div className="flex justify-center py-6 text-interactive"><Spinner className="h-5 w-5" /></div>
          ) : (latest.data?.items ?? []).length === 0 ? (
            <p className="px-3 py-6 text-center text-small text-muted-foreground">You're all caught up.</p>
          ) : (
            (latest.data?.items ?? []).map((n) => (
              <DropdownMenuItem key={n.id} onSelect={() => openNotification(n)} className="flex items-start gap-2 rounded-none px-3 py-2.5">
                <span aria-hidden className={cn("mt-1.5 h-2 w-2 shrink-0 rounded-full", n.read ? "bg-transparent" : "bg-primary")} />
                <span className="min-w-0 flex-1">
                  <span className={cn("block text-small", n.read ? "text-muted-foreground" : "font-medium text-foreground")}>{n.title}</span>
                  {n.body ? <span className="mt-0.5 block truncate text-caption text-muted-foreground">{n.body}</span> : null}
                  <span className="mt-0.5 block text-caption text-muted-foreground">{timeAgo(n.updated_at)}</span>
                </span>
              </DropdownMenuItem>
            ))
          )}
        </div>
        <DropdownMenuSeparator className="my-0" />
        <div className="flex items-center justify-between px-1 py-1">
          <DropdownMenuItem onSelect={() => navigate("/notifications")} className="text-small">View all</DropdownMenuItem>
          <DropdownMenuItem onSelect={() => navigate("/settings/notifications")} className="text-small">
            <Settings className="h-3.5 w-3.5" />
            Settings
          </DropdownMenuItem>
        </div>
      </DropdownMenuContent>
    </DropdownMenu>
  );
}
