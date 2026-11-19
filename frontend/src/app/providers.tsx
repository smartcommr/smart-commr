import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { RouterProvider } from "react-router-dom";

import { ThemeProvider } from "@/components/theme-provider";
import { AppToaster } from "@/components/ui/toaster";
import { TooltipProvider } from "@/components/ui/tooltip";
import { AuthProvider } from "@/features/auth/context";
import { LocalizedApp } from "@/lib/i18n/LocalizedApp";

import { router } from "./router";

const queryClient = new QueryClient({
  defaultOptions: {
    queries: {
      staleTime: 30_000,
      retry: 1,
    },
  },
});

export function AppProviders() {
  return (
    <ThemeProvider>
      <QueryClientProvider client={queryClient}>
        <TooltipProvider delayDuration={200}>
          <AuthProvider>
            {/* Inside AuthProvider: the signed-in user's stored language preference
                is the default locale (W-NFR-005). */}
            <LocalizedApp>
              <RouterProvider router={router} />
            </LocalizedApp>
          </AuthProvider>
        </TooltipProvider>
        <AppToaster />
      </QueryClientProvider>
    </ThemeProvider>
  );
}
