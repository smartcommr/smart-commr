import { useCallback, useEffect, useLayoutEffect, useRef, useState } from "react";

import { cn } from "@/lib/utils";

/** The three pillars of CoMM-R, in the order the sentence reads them. */
const PILLARS = ["mobilization", "monitoring", "reporting"] as const;

/** The rule's own height (`h-1`) and the clearance between it and the word below. */
const BAR_HEIGHT = 4;
const LANE_GAP = 4;

/**
 * The brand line, with the amber bar as a movable marker over the three pillars —
 * mobilization, monitoring, reporting, which are the components of the framework
 * itself. Click a word and the bar slides to it.
 *
 * The bar is positioned from *measured* geometry rather than hard-coded offsets, so
 * it survives a font swap, a translation whose words are different lengths, and the
 * browser zoom a field office actually uses.
 *
 * It sits *above* the word, and that only works because the line no longer wraps —
 * the sentence was shortened to the three pillars for exactly this reason. On two
 * lines the position is not expressible: the empty lane above line two is the same
 * lane as the one below line one, so marking a word on line two draws a rule every
 * reader sees as underlining the word on line one. The e2e test asserts all three
 * words share a baseline, so lengthening this copy fails there rather than shipping
 * a marker that points at the wrong word.
 */
export function BrandTagline() {
  const [active, setActive] = useState(0);
  const [bar, setBar] = useState<{ left: number; top: number; width: number } | null>(null);
  const container = useRef<HTMLParagraphElement>(null);
  const words = useRef<(HTMLButtonElement | null)[]>([]);

  const measure = useCallback(() => {
    const word = words.current[active];
    const box = container.current;
    if (!word || !box) return;
    const w = word.getBoundingClientRect();
    const b = box.getBoundingClientRect();
    setBar({ left: w.left - b.left, top: w.top - b.top - BAR_HEIGHT - LANE_GAP, width: w.width });
  }, [active]);

  // Before paint, so the bar is never shown in a stale position for a frame.
  useLayoutEffect(measure, [measure]);

  useEffect(() => {
    // Text metrics change when the webfont swaps in, and when the panel resizes.
    document.fonts?.ready.then(measure).catch(() => {});
    const observer = new ResizeObserver(measure);
    if (container.current) observer.observe(container.current);
    return () => observer.disconnect();
  }, [measure]);

  return (
    // `pt-4` is the lane the rule sits in; without it the rule would be clipped out
    // of the paragraph's box at the top.
    <p ref={container} className="relative mx-auto pt-4 text-h2 font-normal leading-normal text-white/90">
      {/* Decorative: `aria-pressed` on each word is what conveys the selection to a
          screen reader, and a floating rule would only add noise to that. */}
      <span
        aria-hidden
        className={cn("absolute left-0 top-0 h-1 rounded-full bg-sidebar-active transition-[transform,width] duration-300 ease-out motion-reduce:transition-none", bar ? "opacity-100" : "opacity-0")}
        style={bar ? { width: bar.width, transform: `translate(${bar.left}px, ${bar.top}px)` } : undefined}
      />
      {PILLARS.map((pillar, index) => (
        <span key={pillar}>
          <button
            ref={(el) => (words.current[index] = el)}
            type="button"
            aria-pressed={index === active}
            onClick={() => setActive(index)}
            className={cn(
              index === 0 && "capitalize",
              "rounded-sm transition-colors hover:text-white focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-sidebar-active focus-visible:ring-offset-2 focus-visible:ring-offset-sidebar",
              index === active && "text-white",
            )}
          >
            {pillar}
          </button>
          {index === 0 ? ", " : index === 1 ? " & " : "."}
        </span>
      ))}
    </p>
  );
}
