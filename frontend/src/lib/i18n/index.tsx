import { createContext, useCallback, useContext, useEffect, useMemo, useState, type ReactNode } from "react";

import en from "./messages/en.json";
import ha from "./messages/ha.json";

/**
 * UI string externalization (W-NFR-005) — English now, Hausa-ready.
 *
 * Hand-rolled rather than i18next, deliberately. What this product needs is lookup,
 * interpolation and a plural form; what i18next adds on top of that is ~40 KB of
 * initial bundle against a 300 KB budget aimed at a 2G connection (W-NFR-001), plus
 * a second configuration language to learn. If the requirement grows — locale-aware
 * dates, gendered forms, a translation-management workflow — swapping in i18next
 * behind this same `t()` is a contained change, because `t()` is all the app sees.
 *
 * Three rules, and they are what the tests enforce:
 *
 *   1. **Keys are dotted paths**, grouped by area: `nav.projects`, `review.approve`.
 *   2. **English is the source of truth.** A key missing from `ha.json` falls back to
 *      English rather than rendering a raw key — a half-translated instance must
 *      still be usable, because that is the state every instance starts in.
 *   3. **Reference data is not UI copy.** Option lists and geo names are *data*, and
 *      their translations live in the database (`name_en` / `name_ha`, W-SYS-012).
 *      `localizedName()` below is how a screen picks the right one.
 */
export const LOCALES = ["en", "ha"] as const;
export type Locale = (typeof LOCALES)[number];

export const LOCALE_LABELS: Record<Locale, string> = { en: "English", ha: "Hausa" };

type Messages = Record<string, unknown>;
const CATALOGUES: Record<Locale, Messages> = { en, ha };
const STORAGE_KEY = "smartcommr-locale";

function lookup(catalogue: Messages, key: string): string | undefined {
  const value = key.split(".").reduce<unknown>((node, part) => (node && typeof node === "object" ? (node as Messages)[part] : undefined), catalogue);
  return typeof value === "string" ? value : undefined;
}

/**
 * Resolve a key and substitute `{placeholders}`.
 *
 * `count` additionally selects a plural form when the message is written as
 * `"one|other"` — Hausa and English share a simple one/other split, which is the
 * only distinction the product's copy actually makes.
 */
export function translate(locale: Locale, key: string, vars?: Record<string, string | number>): string {
  const raw = lookup(CATALOGUES[locale], key) ?? lookup(CATALOGUES.en, key);
  if (raw === undefined) {
    // Loud in development, harmless in production: showing the key is better than
    // showing nothing, and the console line is how a missing string gets noticed.
    if (typeof import.meta !== "undefined" && (import.meta as { env?: { DEV?: boolean } }).env?.DEV) console.warn(`[i18n] missing key: ${key}`);
    return key;
  }

  let message = raw;
  if (raw.includes("|") && vars && typeof vars.count === "number") {
    const [one, other] = raw.split("|");
    message = vars.count === 1 ? one : other;
  }
  return vars ? message.replace(/\{(\w+)\}/g, (match, name) => (name in vars ? String(vars[name]) : match)) : message;
}

interface I18nValue {
  locale: Locale;
  setLocale: (locale: Locale) => void;
  t: (key: string, vars?: Record<string, string | number>) => string;
  /** The right label for a bilingual reference-data row (W-NFR-005, W-SYS-012). */
  localizedName: <T extends { name_en?: string; name_ha?: string; label_en?: string; label_ha?: string }>(row: T) => string;
}

const I18nContext = createContext<I18nValue | null>(null);

export function detectLocale(preferred?: string | null): Locale {
  const stored = typeof localStorage !== "undefined" ? localStorage.getItem(STORAGE_KEY) : null;
  for (const candidate of [stored, preferred]) {
    if (candidate && (LOCALES as readonly string[]).includes(candidate)) return candidate as Locale;
  }
  return "en";
}

export function I18nProvider({ children, preferred }: { children: ReactNode; preferred?: string | null }) {
  const [locale, setLocaleState] = useState<Locale>(() => detectLocale(preferred));

  // The signed-in user's stored preference wins on load, unless this browser has
  // been switched explicitly — a shared field laptop may serve two languages.
  useEffect(() => {
    if (preferred && !localStorage.getItem(STORAGE_KEY)) setLocaleState(detectLocale(preferred));
  }, [preferred]);

  useEffect(() => {
    document.documentElement.lang = locale;
  }, [locale]);

  const setLocale = useCallback((next: Locale) => {
    localStorage.setItem(STORAGE_KEY, next);
    setLocaleState(next);
  }, []);

  const value = useMemo<I18nValue>(
    () => ({
      locale,
      setLocale,
      t: (key, vars) => translate(locale, key, vars),
      localizedName: (row) => {
        const localized = locale === "ha" ? row.name_ha || row.label_ha : "";
        return localized || row.name_en || row.label_en || "";
      },
    }),
    [locale, setLocale],
  );

  return <I18nContext.Provider value={value}>{children}</I18nContext.Provider>;
}

/**
 * English, with no provider mounted.
 *
 * The design-system primitives call `useI18n`, and they are rendered in places that
 * legitimately sit outside the app tree — unit tests, an error boundary above the
 * providers. Throwing there would turn a missing translation context into a blank
 * screen, which is a worse outcome than English text. `setLocale` is a no-op because
 * there is nothing to persist it to.
 */
const DEFAULT_I18N: I18nValue = {
  locale: "en",
  setLocale: () => {},
  t: (key, vars) => translate("en", key, vars),
  localizedName: (row) => row.name_en || row.label_en || "",
};

export function useI18n(): I18nValue {
  return useContext(I18nContext) ?? DEFAULT_I18N;
}

/** The common case: `const t = useT()` then `t("nav.projects")`. */
export function useT() {
  return useI18n().t;
}
