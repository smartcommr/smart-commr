// Rendering contract v1 (rendering-v1) — hand-written mirror of
// docs/rendering-contract-v1.md (the document is untyped JSONB, so `make
// openapi` cannot generate this). The web preview renders from these shapes;
// the Flutter renderer implements the same contract.

export interface Bilingual {
  en: string;
  ha: string;
}

export type RenderMode = "wizard" | "sectioned" | "form" | "system";

export interface OptionsSource {
  source: "option_list" | "reference" | "inline";
  code?: string; // option_list
  entity?: string; // reference
  parent_field?: string; // reference cascade
  tool?: string; // reference entity=submission
  items?: { code: string; label: Bilingual }[]; // inline
}

export interface VisibleWhen {
  field?: string;
  op?: string;
  value?: unknown;
  all?: VisibleWhen[];
  any?: VisibleWhen[];
}

export interface RenderField {
  id: string;
  widget: string;
  appearance?: string;
  label: Bilingual;
  help?: Bilingual;
  pictogram?: string;
  voice_help?: string;
  options?: OptionsSource;
  visible_when?: VisibleWhen;
  constraints?: Record<string, number>;
  keyboard?: string;
  item_label_field?: string;
  property?: string;
  fields?: RenderField[];
  rule?: string;
}

export interface RenderSection {
  id: string;
  label: Bilingual;
  pictogram?: string;
  voice_help?: string;
  fields: RenderField[];
}

export interface RenderBlock {
  contract: string;
  tool: string;
  title: Bilingual;
  mode: RenderMode;
  sections: RenderSection[];
  hidden?: string[];
}

/** A bilingual label in the reader's locale, per the contract's resolution order:
 * locale → `en` → the fallback (usually a raw id or code). `ha` ships empty across
 * the corpus today, so this is almost always the English string. */
export function pickLabel(label: Bilingual | undefined, locale: string, fallback = ""): string {
  if (!label) return fallback;
  const localized = locale === "ha" ? label.ha : "";
  return localized || label.en || fallback;
}

/** The render block when present and recognizably rendering-v1, else null
 * (callers fall back to the JSON-Schema field table). */
export function getRenderBlock(document: Record<string, unknown>): RenderBlock | null {
  const render = document?.render;
  if (!render || typeof render !== "object" || Array.isArray(render)) return null;
  const block = render as RenderBlock;
  if (block.contract !== "rendering-v1" || !Array.isArray(block.sections)) return null;
  return block;
}

/** Human summary of a visible_when condition for the preview. */
export function describeCondition(cond: VisibleWhen | undefined): string {
  if (!cond) return "";
  if (cond.all) return cond.all.map(describeCondition).join(" AND ");
  if (cond.any) return cond.any.map(describeCondition).join(" OR ");
  if (cond.op === "is_answered") return `${cond.field} is answered`;
  return `${cond.field} ${cond.op} ${JSON.stringify(cond.value)}`;
}

/** Options-source chip text. */
export function describeOptions(options: OptionsSource | undefined): string {
  if (!options) return "";
  if (options.source === "option_list") return `option_list: ${options.code}`;
  if (options.source === "reference") return `reference: ${options.entity}${options.tool ? ` (${options.tool})` : ""}${options.parent_field ? ` ← ${options.parent_field}` : ""}`;
  return `inline (${options.items?.length ?? 0})`;
}
