import type { HTMLAttributes } from "react";

import { cn } from "@/lib/utils";

/** A muted, softly pulsing placeholder block. Compose to mirror real content. */
export function Skeleton({ className, ...props }: HTMLAttributes<HTMLDivElement>) {
  return <div className={cn("animate-pulse rounded-md bg-muted", className)} {...props} />;
}
