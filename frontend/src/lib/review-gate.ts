/**
 * The rule a "check all" button is allowed to follow, shared by both paper-sheet
 * reviews (MON-04 attendance, REP-03 payments).
 *
 * ## Why this is a function and not two inline filters
 *
 * The per-row visit gate is the whole safety argument of assisted transcription
 * (P-ADR-007): the failure it exists to catch is a **confident** misread, which carries
 * no flag and no low-confidence highlight — the prototype's "Ibrahin" scored 0.88. Only
 * a human comparing the grid against the photograph catches it.
 *
 * A bulk-check button is therefore the one affordance that can quietly destroy the
 * feature's value, and it is a single `filter` away from doing so. Keeping the rule in
 * one named, tested place means "check all" cannot drift into "check the whole bundle"
 * on either screen without a test going red.
 *
 * ## The rule
 *
 * **A page, never the bundle.** Ten rows with that page's photograph open beside them
 * is a claim a reviewer can honestly make. One hundred and sixty rows across sixteen
 * sheets, while looking at the first, is not — so it is not offered.
 */

/** The shape both screens' rows share, as far as this rule cares. */
export interface CheckableRow {
  row_id: string;
  /** Which page of the bundle the row was read off; null on a pre-bundle extract. */
  page: string | null;
  /** Set once the server has recorded the visit; a local tick lives in `checked`. */
  visited_at: string | null;
}

export interface BulkCheckScope {
  /** The page currently shown beside the grid. */
  activePage: string | null;
  /** How many pages the bundle has. A single-page sheet has no page to scope to. */
  pageCount: number;
  /** Row ids ticked in this session but not yet saved. */
  checked: ReadonlySet<string>;
}

/**
 * The rows currently on screen beside their photograph.
 *
 * A single-page sheet is every row — there is only one page, so scoping to it is the
 * same set and a page filter would wrongly exclude rows whose `page` is null on an
 * extract parked before bundles existed.
 */
export function rowsOnActivePage<T extends CheckableRow>(rows: readonly T[], scope: BulkCheckScope): T[] {
  if (scope.pageCount <= 1) return [...rows];
  return rows.filter((row) => row.page === scope.activePage);
}

/**
 * What a "check all" press should tick: the unchecked rows of the page on screen.
 *
 * Empty when there is nothing to do, which is what the caller uses to decide whether to
 * render the button at all — a control that clears one row is noise, and a control that
 * clears none is a lie.
 */
export function bulkCheckable<T extends CheckableRow>(rows: readonly T[], scope: BulkCheckScope): T[] {
  return rowsOnActivePage(rows, scope).filter((row) => !row.visited_at && !scope.checked.has(row.row_id));
}

/** How many rows of the whole bundle are settled — the progress a reviewer asks for. */
export function checkedCount<T extends CheckableRow>(rows: readonly T[], checked: ReadonlySet<string>): number {
  return rows.filter((row) => row.visited_at || checked.has(row.row_id)).length;
}
