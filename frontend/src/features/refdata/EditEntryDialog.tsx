import { zodResolver } from "@hookform/resolvers/zod";
import { useEffect, useState } from "react";
import { useForm } from "react-hook-form";
import { z } from "zod";

import { GeoScopeSelect, type GeoScope } from "@/components/geo-scope-select";
import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogFooter, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { Field } from "@/components/ui/field";
import { Input } from "@/components/ui/input";
import { Spinner } from "@/components/ui/spinner";
import type { Envelope } from "@/lib/api/client";

import type { EntryEdit, RegistryEntry } from "./api";

const schema = z.object({
  name_en: z.string().trim().min(1, "Enter a name."),
  name_ha: z.string().trim().optional(),
  sort_order: z.coerce.number().int().min(0, "Order cannot be negative."),
  acronym: z.string().trim().optional(),
  facility_type: z.string().trim().optional(),
});
type FormValues = z.infer<typeof schema>;

/**
 * Edit a geo node or registry entry (W-SYS-014, phase 54).
 *
 * The code is shown but not editable: it is what devices, imports and the DHIS2
 * middleware match on, so the server refuses a change rather than silently
 * re-keying every record that points here. A health facility also gets its LGA,
 * picked through the same State → LGA cascade the rest of the app uses.
 */
export function EditEntryDialog({
  entry,
  title,
  hasAcronym,
  hasType,
  hasLga,
  onSave,
  onClose,
  onSaved,
}: {
  entry: RegistryEntry | null;
  title: string;
  hasAcronym?: boolean;
  hasType?: boolean;
  hasLga?: boolean;
  onSave: (body: EntryEdit) => Promise<Envelope<unknown>>;
  onClose: () => void;
  onSaved: () => void;
}) {
  const [error, setError] = useState<string | null>(null);
  const [geo, setGeo] = useState<GeoScope>({});
  const {
    register,
    handleSubmit,
    reset,
    formState: { errors, isSubmitting },
  } = useForm<FormValues>({ resolver: zodResolver(schema) });

  // Prefill once per opened entry, by id — a refetch hands back a new object and
  // must not reset what the admin has typed (see EditProjectDialog).
  const entryId = entry?.id ?? null;
  useEffect(() => {
    if (!entry) return;
    setError(null);
    reset({
      name_en: entry.name_en,
      name_ha: entry.name_ha ?? "",
      sort_order: entry.sort_order ?? 0,
      acronym: entry.acronym ?? "",
      facility_type: entry.facility_type ?? "",
    });
    setGeo({ state: entry.lga_state ?? undefined, lga: entry.lga ?? undefined });
    // Keyed on the id on purpose, not on `entry`.
  }, [entryId, reset]);

  const submit = handleSubmit(async (values) => {
    setError(null);
    const body: EntryEdit = { name_en: values.name_en, name_ha: values.name_ha ?? "", sort_order: values.sort_order };
    if (hasAcronym) body.acronym = values.acronym ?? "";
    if (hasType) body.facility_type = values.facility_type ?? "";
    if (hasLga) body.lga_id = geo.lga ?? "";
    const res = await onSave(body);
    if (!res.status) {
      setError(res.message);
      return;
    }
    onSaved();
  });

  return (
    <Dialog open={!!entry} onOpenChange={(open) => !open && onClose()}>
      <DialogContent>
        <DialogHeader>
          <DialogTitle>{title}</DialogTitle>
        </DialogHeader>
        <form className="space-y-4" onSubmit={submit} noValidate>
          <Field label="Code" htmlFor="ee-code" hint="Codes are permanent: devices, imports and integrations match on them.">
            <Input id="ee-code" value={entry?.code ?? ""} readOnly disabled />
          </Field>
          <Field label="Name (English)" htmlFor="ee-name" error={errors.name_en?.message}>
            <Input id="ee-name" {...register("name_en")} />
          </Field>
          <Field label="Name (Hausa)" htmlFor="ee-name-ha">
            <Input id="ee-name-ha" {...register("name_ha")} />
          </Field>
          {hasAcronym ? (
            <Field label="Acronym" htmlFor="ee-acronym">
              <Input id="ee-acronym" {...register("acronym")} />
            </Field>
          ) : null}
          {hasType ? (
            <Field label="Facility type" htmlFor="ee-type">
              <Input id="ee-type" {...register("facility_type")} />
            </Field>
          ) : null}
          {hasLga ? (
            <div className="grid gap-4 sm:grid-cols-2">
              <GeoScopeSelect value={geo} onChange={setGeo} includeWard={false} idPrefix="ee-geo" allLabels={{ state: "No state", lga: "No LGA" }} />
            </div>
          ) : null}
          <Field label="Sort order" htmlFor="ee-order" error={errors.sort_order?.message}>
            <Input id="ee-order" type="number" min={0} {...register("sort_order")} />
          </Field>
          {error ? (
            <p role="alert" className="rounded-md border border-destructive/20 bg-destructive/10 px-3 py-2 text-small text-destructive">
              {error}
            </p>
          ) : null}
          <DialogFooter>
            <Button type="button" variant="ghost" onClick={onClose}>
              Cancel
            </Button>
            <Button type="submit" disabled={isSubmitting}>
              {isSubmitting ? <Spinner /> : "Save changes"}
            </Button>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  );
}
