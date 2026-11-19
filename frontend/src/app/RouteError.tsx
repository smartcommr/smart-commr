import { useNavigate, useRouteError } from "react-router-dom";

import { Button } from "@/components/ui/button";
import { ErrorState } from "@/components/ui/error-state";

/**
 * Router errorElement. `full` renders a standalone page (root level, no shell);
 * otherwise it renders inside the shell so navigation survives a page crash.
 */
export function RouteError({ full = false }: { full?: boolean }) {
  const error = useRouteError();
  const navigate = useNavigate();
  const detail = error instanceof Error ? error.message : "This screen ran into an unexpected problem.";

  const body = (
    <ErrorState
      title="This page didn't load"
      description={detail}
      onRetry={() => window.location.reload()}
    />
  );

  if (!full) {
    return (
      <div className="flex flex-col items-center gap-4">
        {body}
        <Button variant="ghost" size="sm" onClick={() => navigate("/")}>
          Go to dashboard
        </Button>
      </div>
    );
  }

  return (
    <div className="flex min-h-screen flex-col items-center justify-center gap-4 bg-background">
      {body}
      <Button variant="ghost" size="sm" onClick={() => navigate("/")}>
        Go to dashboard
      </Button>
    </div>
  );
}
