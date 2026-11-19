import type { ReactNode } from "react";

import logoUrl from "@/assets/commr-logo.png";

import { BrandTagline } from "./BrandTagline";

/**
 * Split auth shell: a navy brand panel on large screens (solid, no gradient),
 * the form card on the right. Collapses to a single centered card on mobile.
 *
 * The lockup sits on a white card because every ink in it fails against the navy
 * panel — measured, not guessed:
 *
 *   navy (the C, OMM-R)   1.03:1     teal   2.42:1     green  2.84:1
 *
 * All three are under the 3:1 floor for non-text contrast, so there is no
 * "reversed" version of this artwork that works here: making it legible would mean
 * lightening the brand greens, which is the designer's decision and not one to take
 * in a layout file. A white card keeps the colours exactly as drawn — the three dots
 * are colour-coded for mobilize / monitor / report — and reads as deliberate at this
 * size. A proper light-on-dark asset would retire the card.
 */
export function AuthLayout({ title, subtitle, children, footer }: { title: string; subtitle?: string; children: ReactNode; footer?: ReactNode }) {
  return (
    <div className="flex min-h-screen bg-background">
      <aside className="relative hidden w-1/2 flex-col items-center justify-center bg-sidebar p-12 text-center text-white lg:flex">
        {/* Logo and tagline are one centred stack, so the lockup reads as the title
            of the line beneath it rather than as a separate mark in the corner. */}
        <div className="space-y-8">
          {/* `width`/`height` are the intrinsic ratio, so the card holds its shape
              before the image decodes and the panel does not reflow. */}
          <span className="inline-flex rounded-xl bg-white px-6 py-5 shadow-sm">
            <img src={logoUrl} alt="SMART CoMM-R" width={640} height={198} className="h-20 w-auto" />
          </span>
          <BrandTagline />
        </div>
        {/* Out of the centred stack so the lockup sits on the panel's true midline. */}
        <p className="absolute bottom-12 left-0 right-0 text-caption text-white/50">Government-recognized. Review-gated. Offline-first.</p>
      </aside>

      <main className="flex flex-1 items-center justify-center p-6">
        <div className="w-full max-w-sm">
          {/* Below `lg` the brand panel is gone, so this is the only branding there is. */}
          <div className="mb-8 lg:hidden">
            <div className="text-h2 font-semibold tracking-tight text-primary">SMART CoMM-R</div>
          </div>
          <div className="space-y-1">
            <h1 className="text-h1 text-foreground">{title}</h1>
            {subtitle ? <p className="text-small text-muted-foreground">{subtitle}</p> : null}
          </div>
          {children}
          {footer ? <div className="mt-6 text-center text-small">{footer}</div> : null}
        </div>
      </main>
    </div>
  );
}
