import { useQuery } from "@tanstack/react-query";
import { FileStack } from "lucide-react";
import { useState } from "react";

import { Badge } from "@/components/ui/badge";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { EmptyState } from "@/components/ui/empty-state";
import { ErrorState } from "@/components/ui/error-state";
import { PageHeader } from "@/components/ui/page-header";
import { FullScreenSpinner } from "@/components/ui/spinner";
import { Tabs } from "@/components/ui/tabs";
import { queryKeys } from "@/lib/query-keys";
import { cn } from "@/lib/utils";

import { listFormSchemas, type FormSchema } from "./api";
import { describeCondition, describeOptions, getRenderBlock, type RenderField, type RenderSection } from "./render-contract";

/**
 * Read-only catalogue of published form schemas (forms_engine). One query serves
 * both panes — the list endpoint already returns each schema's full document.
 * This is a viewer, not a builder: schemas are authored/published server-side.
 */
export function FormsPage() {
  const query = useQuery({ queryKey: queryKeys.formSchemas, queryFn: async () => (await listFormSchemas()).data ?? [] });
  const [selectedCode, setSelectedCode] = useState<string | null>(null);

  if (query.isLoading) return <FullScreenSpinner />;
  if (query.isError) return <ErrorState title="Couldn't load form schemas" onRetry={() => query.refetch()} />;

  const forms = query.data ?? [];
  const selected = forms.find((f) => f.code === selectedCode) ?? forms[0] ?? null;

  return (
    <div className="space-y-6">
      <PageHeader title="Forms" description="Published form schemas for the mobile-captured tools (read-only)." />

      {forms.length === 0 ? (
        <EmptyState icon={FileStack} title="No form schemas" description="No published form schemas were found." />
      ) : (
        <div className="grid gap-6 lg:grid-cols-[280px_1fr]">
          <div className="space-y-1">
            {forms.map((form) => {
              const active = selected?.code === form.code;
              return (
                <button
                  key={form.code}
                  type="button"
                  onClick={() => setSelectedCode(form.code)}
                  className={cn(
                    "flex w-full items-center justify-between gap-2 rounded-md border px-3 py-2 text-left transition-colors",
                    active ? "border-primary bg-accent" : "border-border hover:bg-accent/50",
                  )}
                >
                  <span className="min-w-0">
                    <span className="block truncate text-body text-foreground">{form.title || form.code}</span>
                    <span className="block truncate text-caption text-muted-foreground">{form.code}</span>
                  </span>
                  <Badge variant="outline">v{form.version}</Badge>
                </button>
              );
            })}
          </div>

          {selected ? <FormDetail key={selected.code} form={selected} /> : null}
        </div>
      )}
    </div>
  );
}

function FormDetail({ form }: { form: FormSchema }) {
  // Rendered (contract-driven) is the default when a render block exists;
  // Fields shows the JSON-Schema table; Raw JSON the underlying document.
  // Keyed by form.code (parent remounts on selection) so each opens on default.
  const render = getRenderBlock(form.document);
  const hasRendered = render !== null && render.mode !== "system";
  const tabs = [...(hasRendered ? [{ key: "rendered", label: "Rendered" }] : []), { key: "fields", label: "Fields" }, { key: "raw", label: "Raw JSON" }];
  const [view, setView] = useState<string>(hasRendered ? "rendered" : "fields");

  return (
    <Card>
      <CardHeader>
        <CardTitle>{form.title || form.code}</CardTitle>
      </CardHeader>
      <CardContent className="space-y-6">
        <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
          <Detail label="Code" value={form.code} />
          <Detail label="Version" value={`v${form.version}`} />
          <div>
            <div className="text-eyebrow uppercase text-muted-foreground">Category</div>
            <div className="mt-0.5"><Badge variant="outline">{form.category}</Badge></div>
          </div>
          <div>
            <div className="text-eyebrow uppercase text-muted-foreground">Status</div>
            <div className="mt-0.5">
              <Badge variant={form.published ? "success" : "outline"}>{form.published ? "Published" : "Draft"}</Badge>
            </div>
          </div>
          {form.published_at ? <Detail label="Published" value={new Date(form.published_at).toLocaleString()} /> : null}
        </div>

        <div className="space-y-3">
          <Tabs tabs={tabs} active={view} onChange={setView} />
          {view === "rendered" && render ? (
            <RenderedSections render={render} requiredIds={new Set((Array.isArray(form.document.required) ? form.document.required : []).map(String))} />
          ) : view === "fields" ? (
            <SchemaFields document={form.document} />
          ) : (
            <pre className="overflow-x-auto rounded-lg border border-border bg-muted/40 p-4 text-caption text-foreground">
              {JSON.stringify(form.document, null, 2)}
            </pre>
          )}
        </div>
      </CardContent>
    </Card>
  );
}

function Detail({ label, value }: { label: string; value: string }) {
  return (
    <div>
      <div className="text-eyebrow uppercase text-muted-foreground">{label}</div>
      <div className="mt-0.5 text-body text-foreground">{value}</div>
    </div>
  );
}

// --- Contract-driven preview (rendering-v1; docs/rendering-contract-v1.md) --- #
function RenderedSections({ render, requiredIds }: { render: NonNullable<ReturnType<typeof getRenderBlock>>; requiredIds: Set<string> }) {
  return (
    <div className="space-y-4">
      <div className="flex items-center gap-2 text-small text-muted-foreground">
        <Badge variant="outline">{render.tool}</Badge>
        <Badge variant="outline">{render.mode}</Badge>
        <span>
          {render.sections.length} section{render.sections.length === 1 ? "" : "s"}
          {render.hidden?.length ? ` · ${render.hidden.length} hidden` : ""}
        </span>
      </div>
      {render.sections.map((section, i) => (
        <RenderedSection key={section.id} section={section} index={i} mode={render.mode} requiredIds={requiredIds} />
      ))}
    </div>
  );
}

function RenderedSection({ section, index, mode, requiredIds }: { section: RenderSection; index: number; mode: string; requiredIds: Set<string> }) {
  return (
    <div className="rounded-lg border border-border">
      <div className="flex items-center gap-2 border-b border-border bg-muted/40 px-3 py-2">
        <span className="text-eyebrow uppercase text-muted-foreground">{mode === "wizard" ? `Step ${index + 1}` : `Section ${index + 1}`}</span>
        <span className="text-body font-medium text-foreground">{section.label.en}</span>
        {section.label.ha ? <span className="text-small text-muted-foreground">· {section.label.ha}</span> : null}
        {section.pictogram ? <Badge variant="outline">{section.pictogram}</Badge> : null}
      </div>
      <div className="divide-y divide-border">
        {section.fields.map((field) => (
          <RenderedField key={field.id} field={field} requiredIds={requiredIds} />
        ))}
      </div>
    </div>
  );
}

function RenderedField({ field, requiredIds, nested = false }: { field: RenderField; requiredIds: Set<string>; nested?: boolean }) {
  const condition = describeCondition(field.visible_when);
  const optionChip = describeOptions(field.options);
  return (
    <div className={cn("px-3 py-2", nested && "bg-muted/20")}>
      <div className="flex flex-wrap items-center gap-2">
        <span className="text-body text-foreground">{field.label.en}</span>
        {field.label.ha ? <span className="text-small text-muted-foreground">· {field.label.ha}</span> : null}
        <Badge variant="outline">
          {field.widget}
          {field.appearance ? ` · ${field.appearance}` : ""}
        </Badge>
        {requiredIds.has(field.id) ? <Badge variant="outline">Required</Badge> : null}
        {optionChip ? <Badge variant="outline">{optionChip}</Badge> : null}
        {field.rule ? <Badge variant="outline">rule: {field.rule}</Badge> : null}
        <span className="font-mono text-caption text-muted-foreground">{field.property ? `${field.property}.${field.id}` : field.id}</span>
      </div>
      {field.help?.en ? <p className="mt-0.5 text-caption text-muted-foreground">{field.help.en}</p> : null}
      {condition ? <p className="mt-0.5 text-caption text-muted-foreground">Visible when: {condition}</p> : null}
      {field.constraints && Object.keys(field.constraints).length ? (
        <p className="mt-0.5 text-caption text-muted-foreground">
          {Object.entries(field.constraints)
            .map(([k, v]) => `${k}: ${v}`)
            .join(" · ")}
        </p>
      ) : null}
      {field.fields?.length ? (
        <div className="mt-2 rounded-md border border-border">
          {field.fields.map((child) => (
            <RenderedField key={child.id} field={child} requiredIds={new Set()} nested />
          ))}
        </div>
      ) : null}
    </div>
  );
}

// --- Readable field view: parse the JSON Schema document (draft 2020-12) ----- #
// Small guards keep this strict-typed without `any`; the document is untyped JSON.
function asObject(value: unknown): Record<string, unknown> | null {
  return value && typeof value === "object" && !Array.isArray(value) ? (value as Record<string, unknown>) : null;
}

interface ParsedField {
  name: string;
  type: string;
  required: boolean;
  options: string[];
  // Nested item fields for a repeatable group (array of objects), one level deep.
  children?: ParsedField[];
}

function enumOptions(schema: Record<string, unknown>): string[] {
  const raw = Array.isArray(schema.enum) ? (schema.enum as unknown[]) : [];
  // Drop the "" sentinel used to mark an optional/blank choice.
  return raw.map((v) => String(v)).filter((v) => v !== "");
}

function typeLabel(schema: Record<string, unknown>): string {
  const t = schema.type;
  const kinds = Array.isArray(t) ? t.map(String) : t != null ? [String(t)] : [];
  if (kinds.includes("array")) {
    const items = asObject(schema.items);
    if (items && String(items.type) === "object") return "repeatable group";
    if (items) {
      const itemType = String(items.type ?? "text");
      return `list of ${itemType === "string" ? "text" : itemType}`;
    }
    return "list";
  }
  if (kinds.includes("object")) return "object";
  if (kinds.length === 0) return "any";
  return kinds.map((k) => (k === "string" ? "text" : k)).join(" / ");
}

function parseFields(schema: Record<string, unknown>): ParsedField[] {
  const properties = asObject(schema.properties);
  if (!properties) return [];
  const required = new Set((Array.isArray(schema.required) ? schema.required : []).map(String));
  return Object.entries(properties).map(([name, rawProp]) => {
    const prop = asObject(rawProp) ?? {};
    const items = asObject(prop.items);
    const isGroup = String(prop.type) === "array" && items && String(items.type) === "object";
    // Options can sit on the prop (scalar enum) or on the array's items (enum list).
    const options = enumOptions(prop).length ? enumOptions(prop) : items ? enumOptions(items) : [];
    return {
      name,
      type: typeLabel(prop),
      required: required.has(name),
      options,
      children: isGroup ? parseFields(items) : undefined,
    };
  });
}

function SchemaFields({ document }: { document: Record<string, unknown> }) {
  const fields = parseFields(document);
  if (fields.length === 0) {
    return <p className="rounded-lg border border-dashed border-border p-4 text-small text-muted-foreground">This form has no defined fields yet.</p>;
  }
  return <FieldTable fields={fields} />;
}

function FieldTable({ fields, nested = false }: { fields: ParsedField[]; nested?: boolean }) {
  return (
    <div className={cn("overflow-x-auto rounded-lg border border-border", nested && "mt-2")}>
      <table className="w-full border-collapse text-small">
        <thead>
          <tr className="border-b border-border bg-muted/40 text-left text-eyebrow uppercase text-muted-foreground">
            <th className="px-3 py-2 font-medium">Field</th>
            <th className="px-3 py-2 font-medium">Type</th>
            <th className="px-3 py-2 font-medium">Required</th>
            <th className="px-3 py-2 font-medium">Options</th>
          </tr>
        </thead>
        <tbody>
          {fields.map((field) => (
            <FieldRows key={field.name} field={field} />
          ))}
        </tbody>
      </table>
    </div>
  );
}

function FieldRows({ field }: { field: ParsedField }) {
  return (
    <>
      <tr className="border-b border-border last:border-0 align-top">
        <td className="px-3 py-2 font-mono text-caption text-foreground">{field.name}</td>
        <td className="px-3 py-2 text-muted-foreground">{field.type}</td>
        <td className="px-3 py-2">{field.required ? <Badge variant="outline">Required</Badge> : <span className="text-muted-foreground">—</span>}</td>
        <td className="px-3 py-2">
          {field.options.length ? (
            <div className="flex flex-wrap gap-1">
              {field.options.map((opt) => (
                <Badge key={opt} variant="outline">{opt}</Badge>
              ))}
            </div>
          ) : (
            <span className="text-muted-foreground">—</span>
          )}
        </td>
      </tr>
      {field.children?.length ? (
        <tr className="border-b border-border last:border-0">
          <td colSpan={4} className="px-3 pb-3 pt-0">
            <div className="text-eyebrow uppercase text-muted-foreground">Each {field.name} row</div>
            <FieldTable fields={field.children} nested />
          </td>
        </tr>
      ) : null}
    </>
  );
}
