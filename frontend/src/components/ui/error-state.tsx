import { AlertTriangle } from "lucide-react";

import { cn } from "@/lib/utils";

import { Button } from "./button";

/**
 * Honest error state: a specific message plus a retry path. Prefer a concrete
 * title ("Couldn't load projects") over a generic "Something went wrong".
 */
export function ErrorState({
  title = "Something interrupted this view",
  description,
  onRetry,
  className,
}: {
  title?: string;
  description?: string;
  onRetry?: () => void;
  className?: string;
}) {
  return (
    <div className={cn("flex flex-col items-center justify-center gap-3 px-6 py-16 text-center", className)}>
      <div className="flex h-12 w-12 items-center justify-center rounded-full bg-destructive/10 text-destructive">
        <AlertTriangle className="h-6 w-6" />
      </div>
      <div className="space-y-1">
        <h3 className="text-h3 text-foreground">{title}</h3>
        <p className="mx-auto max-w-sm text-small text-muted-foreground">
          {description ?? "The request didn't complete. Check your connection and try again."}
        </p>
      </div>
      {onRetry ? (
        <Button variant="outline" size="sm" onClick={onRetry} className="mt-2">
          Try again
        </Button>
      ) : null}
    </div>
  );
}
