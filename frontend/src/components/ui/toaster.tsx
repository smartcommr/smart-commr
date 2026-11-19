import { Toaster } from "sonner";

import { useTheme } from "@/components/theme-provider";

/** Sonner toaster whose theme follows the app theme; token-styled surfaces. */
export function AppToaster() {
  const { resolved } = useTheme();
  return (
    <Toaster
      theme={resolved}
      position="top-right"
      toastOptions={{
        classNames: {
          toast: "bg-popover text-popover-foreground border border-border shadow-md rounded-lg",
          description: "text-muted-foreground",
          actionButton: "bg-primary text-primary-foreground",
          cancelButton: "bg-muted text-muted-foreground",
          error: "text-destructive",
          success: "text-success",
        },
      }}
    />
  );
}
