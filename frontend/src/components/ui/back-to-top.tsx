import { ArrowUp } from "lucide-react";
import { useEffect, useState } from "react";

import { cn } from "@/lib/utils";

/**
 * A floating "back to top" button for long pages (the Report Studio editor). The
 * window scrolls — the app shell's `<main>` is not an overflow container — so this
 * listens to and scrolls the window. Hidden until the reader is a screen down.
 */
export function BackToTop({ threshold }: { threshold?: number }) {
  const [visible, setVisible] = useState(false);

  useEffect(() => {
    const limit = threshold ?? window.innerHeight;
    const onScroll = () => setVisible(window.scrollY > limit);
    onScroll();
    window.addEventListener("scroll", onScroll, { passive: true });
    return () => window.removeEventListener("scroll", onScroll);
  }, [threshold]);

  return (
    <button
      type="button"
      aria-label="Back to top"
      title="Back to top"
      onClick={() => window.scrollTo({ top: 0, behavior: "smooth" })}
      className={cn(
        "fixed bottom-6 right-6 z-40 flex h-11 w-11 items-center justify-center rounded-full border border-border bg-primary text-primary-foreground shadow-lg transition-all",
        "hover:opacity-90 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring focus-visible:ring-offset-2",
        visible ? "translate-y-0 opacity-100" : "pointer-events-none translate-y-2 opacity-0",
      )}
      tabIndex={visible ? 0 : -1}
      aria-hidden={!visible}
    >
      <ArrowUp className="h-5 w-5" />
    </button>
  );
}
