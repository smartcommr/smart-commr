import { pickLabel } from "@/features/forms/render-contract";
import { Badge } from "@/components/ui/badge";
import { useI18n } from "@/lib/i18n";

import type { DisplayField, DisplayTree } from "./api";

/**
 * A submission's answers as its own tool presents them (FR-W-040 §2).
 *
 * Every id and code is already resolved server-side — this component only decides
 * how each `kind` looks. It never falls back to the raw payload: when the tree
 * could not be built the server says so in `unavailable`, and the caller shows the
 * raw view instead.
 */
export function SubmissionAnswers({ display }: { display: DisplayTree }) {
  const { locale } = useI18n();
  const hasFields = display.sections.some((s) => s.fields.length > 0);

  return (
    <div className="space-y-5">
      {hasFields ? (
        display.sections.map((section) => (
          <section key={section.id} className="space-y-2">
            <h3 className="text-small font-semibold text-foreground">{pickLabel(section.label, locale, section.id)}</h3>
            <FieldList fields={section.fields} locale={locale} />
          </section>
        ))
      ) : (
        <p className="text-small text-muted-foreground">This tool's form has no fields to show.</p>
      )}

      <OtherValues label="System values" entries={display.system} />
      <OtherValues label="Stored but not on the form" entries={display.extra} />
    </div>
  );
}

function FieldList({ fields, locale }: { fields: DisplayField[]; locale: string }) {
  if (!fields.length) return null;
  return (
    <dl className="space-y-1.5 text-small">
      {fields.map((field) => (
        <FieldRow key={field.id} field={field} locale={locale} />
      ))}
    </dl>
  );
}

function FieldRow({ field, locale }: { field: DisplayField; locale: string }) {
  const label = pickLabel(field.label, locale, field.id);

  if (field.kind === "group") {
    return (
      <div className="border-l-2 border-border pl-3">
        <dt className="mb-1 font-medium text-muted-foreground">{label}</dt>
        <dd className="min-w-0">
          <FieldList fields={field.fields ?? []} locale={locale} />
        </dd>
      </div>
    );
  }

  if (field.kind === "repeatable_group") {
    const items = field.items ?? [];

    // No rows: read as an ordinary unanswered field rather than a heading with a
    // stranded dash under it — a tool with several empty grids is mostly dashes.
    if (!items.length) {
      return (
        <div className="flex gap-2">
          <dt className="w-40 shrink-0 font-medium text-muted-foreground">{label}</dt>
          <dd className="min-w-0 text-muted-foreground">—</dd>
        </div>
      );
    }

    return (
      <div className="space-y-2">
        <dt className="font-medium text-muted-foreground">
          {label} <span className="font-normal">({field.count ?? items.length})</span>
        </dt>
        <dd className="min-w-0 space-y-2">
          {items.map((item) => (
            <div key={item.index} className="rounded-md border border-border p-3">
              <p className="mb-2 text-caption font-semibold uppercase tracking-wide text-muted-foreground">{item.label}</p>
              <FieldList fields={item.fields} locale={locale} />
            </div>
          ))}
        </dd>
      </div>
    );
  }

  return (
    <div className="flex gap-2">
      <dt className="w-40 shrink-0 font-medium text-muted-foreground">{label}</dt>
      <dd className="min-w-0 break-words text-foreground">
        <FieldValue field={field} />
      </dd>
    </div>
  );
}

function FieldValue({ field }: { field: DisplayField }) {
  if (field.state === "empty") return <span className="text-muted-foreground">—</span>;

  const value = <ResolvedValue field={field} />;

  // A field the form hid but whose answer survived anyway. Shown, and shown to be
  // out of place — that discrepancy is what a reviewer is there to catch.
  if (field.state === "hidden") {
    return (
      <span className="flex flex-wrap items-center gap-2">
        {value}
        <Badge variant="warning" className="normal-case">
          not applicable
        </Badge>
      </span>
    );
  }
  return value;
}

function ResolvedValue({ field }: { field: DisplayField }) {
  // An id or code the server could not name. Show the raw value rather than a
  // placeholder — it is the only handle a reviewer has for chasing a bad reference.
  if (field.resolved === false) {
    return (
      <span className="font-mono text-caption text-muted-foreground" title="This reference could not be resolved">
        {field.text}
      </span>
    );
  }

  if (field.kind === "option_multi") {
    const values = field.values ?? [];
    if (!values.length) return <span className="text-muted-foreground">—</span>;
    return (
      <span className="flex flex-wrap gap-1">
        {values.map((v, i) => (
          <Badge key={`${String(v.raw)}-${i}`} className="normal-case">
            {v.text}
          </Badge>
        ))}
      </span>
    );
  }

  // `normal-case` throughout: Badge capitalizes by default, which would render an
  // author's "bOPV" as "BOPV". Labels are shown exactly as reference data spells them.
  if (field.kind === "option") return <Badge className="normal-case">{field.text}</Badge>;

  if (field.kind === "media") {
    return (
      <span className="flex flex-wrap items-baseline gap-2">
        <span>{field.text}</span>
        {field.media?.mime ? <span className="text-caption text-muted-foreground">{field.media.mime}</span> : null}
      </span>
    );
  }

  if (field.kind === "geo") {
    return <span className="font-mono text-caption">{field.text}</span>;
  }

  return <span>{field.text}</span>;
}

/** `system` and `extra`: never dropped, never in the reviewer's way. */
function OtherValues({ label, entries }: { label: string; entries: { key: string; value: unknown }[] }) {
  if (!entries.length) return null;
  return (
    <details className="rounded-md border border-border p-3">
      <summary className="cursor-pointer text-small font-medium text-muted-foreground">
        {label} ({entries.length})
      </summary>
      <dl className="mt-2 space-y-1.5 text-small">
        {entries.map((entry) => (
          <div key={entry.key} className="flex gap-2">
            <dt className="w-40 shrink-0 font-mono text-caption text-muted-foreground">{entry.key}</dt>
            <dd className="min-w-0 break-words text-foreground">{typeof entry.value === "object" ? JSON.stringify(entry.value) : String(entry.value)}</dd>
          </div>
        ))}
      </dl>
    </details>
  );
}
