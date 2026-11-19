import type { Config } from "tailwindcss";

/**
 * Design tokens per W-UI-001: navy primary, deep/teal accents, gold highlights,
 * 8-pt spacing (layout gaps use the 2/4/6/8 steps), Inter font, WCAG AA contrast.
 * Colors are CSS variables (see src/index.css) so the same scale drives light +
 * dark. Raw brand hexes stay available under `brand.*` for the rare literal use.
 */
const withOpacity = (v: string) => `hsl(var(${v}) / <alpha-value>)`;

export default {
  darkMode: ["class"],
  content: ["./index.html", "./src/**/*.{ts,tsx}"],
  theme: {
    extend: {
      colors: {
        background: withOpacity("--background"),
        foreground: withOpacity("--foreground"),
        card: { DEFAULT: withOpacity("--card"), foreground: withOpacity("--card-foreground") },
        popover: { DEFAULT: withOpacity("--popover"), foreground: withOpacity("--popover-foreground") },
        primary: { DEFAULT: withOpacity("--primary"), foreground: withOpacity("--primary-foreground") },
        secondary: { DEFAULT: withOpacity("--secondary"), foreground: withOpacity("--secondary-foreground") },
        muted: { DEFAULT: withOpacity("--muted"), foreground: withOpacity("--muted-foreground") },
        accent: { DEFAULT: withOpacity("--accent"), foreground: withOpacity("--accent-foreground") },
        interactive: { DEFAULT: withOpacity("--interactive"), foreground: withOpacity("--interactive-foreground") },
        highlight: { DEFAULT: withOpacity("--highlight"), foreground: withOpacity("--highlight-foreground") },
        destructive: { DEFAULT: withOpacity("--destructive"), foreground: withOpacity("--destructive-foreground") },
        success: { DEFAULT: withOpacity("--success"), foreground: withOpacity("--success-foreground") },
        warning: { DEFAULT: withOpacity("--warning"), foreground: withOpacity("--warning-foreground") },
        border: withOpacity("--border"),
        input: withOpacity("--input"),
        ring: withOpacity("--ring"),
        sidebar: {
          DEFAULT: withOpacity("--sidebar"),
          foreground: withOpacity("--sidebar-foreground"),
          active: withOpacity("--sidebar-active"),
          border: withOpacity("--sidebar-border"),
        },
        // Raw brand escape hatches (e.g. SVG fills that can't use CSS vars).
        brand: { navy: "#21295C", deep: "#065A82", teal: "#1C7293", gold: "#F4A742" },
      },
      borderRadius: {
        lg: "var(--radius)",
        md: "calc(var(--radius) - 2px)",
        sm: "calc(var(--radius) - 4px)",
      },
      fontFamily: {
        sans: ["InterVariable", "Inter", "system-ui", "-apple-system", "Segoe UI", "sans-serif"],
      },
      fontSize: {
        display: ["1.875rem", { lineHeight: "2.25rem", fontWeight: "600", letterSpacing: "-0.025em" }],
        h1: ["1.5rem", { lineHeight: "2rem", fontWeight: "600", letterSpacing: "-0.02em" }],
        h2: ["1.125rem", { lineHeight: "1.75rem", fontWeight: "600", letterSpacing: "-0.015em" }],
        h3: ["1rem", { lineHeight: "1.5rem", fontWeight: "600", letterSpacing: "-0.01em" }],
        body: ["0.875rem", { lineHeight: "1.25rem" }],
        small: ["0.8125rem", { lineHeight: "1.125rem" }],
        caption: ["0.75rem", { lineHeight: "1rem" }],
        eyebrow: ["0.6875rem", { lineHeight: "1rem", fontWeight: "600", letterSpacing: "0.08em" }],
      },
      boxShadow: {
        xs: "0 1px 2px 0 hsl(232 47% 25% / 0.05)",
        sm: "0 1px 2px hsl(232 47% 25% / 0.06), 0 2px 4px hsl(232 47% 25% / 0.05)",
        md: "0 2px 4px hsl(232 47% 25% / 0.06), 0 6px 12px hsl(232 47% 25% / 0.08)",
        lg: "0 8px 16px hsl(232 47% 25% / 0.10), 0 16px 32px hsl(232 47% 25% / 0.10)",
      },
      transitionTimingFunction: {
        DEFAULT: "cubic-bezier(0.4, 0, 0.2, 1)",
      },
      transitionDuration: {
        DEFAULT: "200ms",
      },
      keyframes: {
        "fade-in": { from: { opacity: "0" }, to: { opacity: "1" } },
        "scale-in": { from: { opacity: "0", transform: "scale(0.97)" }, to: { opacity: "1", transform: "scale(1)" } },
        "slide-in-right": { from: { transform: "translateX(100%)" }, to: { transform: "translateX(0)" } },
        "slide-in-left": { from: { transform: "translateX(-100%)" }, to: { transform: "translateX(0)" } },
      },
      animation: {
        "fade-in": "fade-in 150ms cubic-bezier(0.4, 0, 0.2, 1)",
        "scale-in": "scale-in 200ms cubic-bezier(0.4, 0, 0.2, 1)",
        "slide-in-right": "slide-in-right 300ms cubic-bezier(0.4, 0, 0.2, 1)",
        "slide-in-left": "slide-in-left 300ms cubic-bezier(0.4, 0, 0.2, 1)",
      },
    },
  },
  plugins: [require("tailwindcss-animate")],
} satisfies Config;
