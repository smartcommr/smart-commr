import { useQuery } from "@tanstack/react-query";

import { Field } from "@/components/ui/field";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { Spinner } from "@/components/ui/spinner";
import { queryKeys } from "@/lib/query-keys";

import { ACTIVITY_SOURCE_LABEL, listActivityRows, PLANNED_SOURCES, type ActivityRowOption, type ActivitySource } from "./api";

/**
 * "Where does this activity come from?" — the activity anchor, on the web
 * (W-MON-04-040).
 *
 * The same question the handset asks, and deliberately the same three answers in
 * the same order: an Action Plan row, a Transition Road Map row, or an activity
 * nobody planned. REP-05 has asked it since phase 35; MON-04 and REP-03 ask it now
 * because an attendance sheet and the payment sheet validated against it have to
 * identify the activity the same way.
 *
 * One component, three callers (the attendance form, the digitize form, the payment
 * sheet), so a change to how an activity is chosen cannot apply to one screen and
 * not the others.
 *
 * Choosing a plan row **fills the title from it**, and only when the title is still
 * blank: a worker who typed their own wording keeps it, which is the same
 * blanks-only rule the handset's plan-row card follows.
 */
export function ActivityAnchorFields({
  idPrefix,
  projectId,
  communityId,
  source,
  rowId,
  title,
  onChange,
}: {
  idPrefix: string;
  projectId?: string;
  communityId: string;
  source: ActivitySource;
  rowId: string;
  title: string;
  /** One updater for all three, so a title filled from a row and the row itself
   * land in the same state update — two `setState` calls dispatched before a
   * re-render both read the same stale closure and the second drops the first. */
  onChange: (patch: { source?: ActivitySource; rowId?: string; title?: string }) => void;
}) {
  const planned = PLANNED_SOURCES.includes(source);
  const options = useQuery({
    queryKey: queryKeys.activityRows(projectId ?? "", communityId),
    queryFn: async () => (await listActivityRows(projectId!, communityId)).data ?? {},
    // Only fetched when a plan is actually being chosen from.
    enabled: Boolean(projectId) && planned,
  });

  const rows: ActivityRowOption[] = options.data?.[source] ?? [];

  return (
    <>
      <Field label="Where does this activity come from?" htmlFor={`${idPrefix}-source`}>
        <Select
          value={source}
          // Changing the source always clears the row, in both directions: an
          // unplanned activity may not reference a plan row it disclaims (the server
          // drops one that arrives anyway), and a row picked from the Action Plan is
          // not a row in the Transition Road Map.
          onValueChange={(value) => onChange({ source: value as ActivitySource, rowId: "" })}
        >
          <SelectTrigger id={`${idPrefix}-source`}>
            <SelectValue />
          </SelectTrigger>
          <SelectContent>
            {(Object.keys(ACTIVITY_SOURCE_LABEL) as ActivitySource[]).map((code) => (
              <SelectItem key={code} value={code}>
                {ACTIVITY_SOURCE_LABEL[code]}
              </SelectItem>
            ))}
          </SelectContent>
        </Select>
      </Field>

      {planned ? (
        <Field label="Plan activity" htmlFor={`${idPrefix}-row`}>
          {!projectId ? (
            <p className="text-xs text-muted-foreground">The project is still loading.</p>
          ) : options.isLoading ? (
            <Spinner />
          ) : rows.length === 0 ? (
            <p className="text-xs text-muted-foreground">
              This community has no {source === "action_plan" ? "Action Plan" : "Transition Road Map"} activities yet. Sync the plan, or record this as an unplanned activity.
            </p>
          ) : (
            <Select
              value={rowId || undefined}
              onValueChange={(value) => {
                const chosen = rows.find((r) => r.row_id === value);
                onChange({ rowId: value, ...(chosen && !title.trim() ? { title: chosen.activity } : {}) });
              }}
            >
              <SelectTrigger id={`${idPrefix}-row`}>
                <SelectValue placeholder="Choose the activity" />
              </SelectTrigger>
              <SelectContent>
                {rows.map((row) => (
                  <SelectItem key={row.row_id} value={row.row_id}>
                    {row.activity || row.row_id}
                    {row.start_date ? ` · ${row.start_date}` : ""}
                  </SelectItem>
                ))}
              </SelectContent>
            </Select>
          )}
        </Field>
      ) : null}
    </>
  );
}

/** Whether the anchor is complete enough to save — the client half of the rule
 * `resolve_activity_anchor` enforces on the server. */
export function anchorIsComplete(source: ActivitySource, rowId: string): boolean {
  return !PLANNED_SOURCES.includes(source) || Boolean(rowId);
}

/** An anchor patch as a state update, dropping the keys the picker did not send.
 *
 * Spelled out because the naive `{...prev, ...next}` writes `undefined` over a field
 * the picker was not talking about — and the field it would most often erase is the
 * title, which the worker typed. */
export function anchorPatch(next: { source?: ActivitySource; rowId?: string; title?: string }): {
  source?: ActivitySource;
  rowId?: string;
  title?: string;
} {
  return {
    ...(next.source !== undefined ? { source: next.source } : {}),
    ...(next.rowId !== undefined ? { rowId: next.rowId } : {}),
    ...(next.title !== undefined ? { title: next.title } : {}),
  };
}
