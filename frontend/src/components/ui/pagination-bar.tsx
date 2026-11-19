import { Button } from "./button";

/** "Showing 26–50 of 312" with Previous/Next — the Audit Explorer's footer, shared. */
export function PaginationBar({ page, pageSize, total, onPage, noun = "rows" }: { page: number; pageSize: number; total: number; onPage: (page: number) => void; noun?: string }) {
  const from = total === 0 ? 0 : page * pageSize + 1;
  const to = Math.min(total, (page + 1) * pageSize);
  return (
    <div className="flex items-center justify-between">
      <p className="text-small text-muted-foreground">{total === 0 ? `No ${noun}` : `Showing ${from}–${to} of ${total.toLocaleString()}`}</p>
      <div className="flex gap-2">
        <Button variant="secondary" size="sm" disabled={page === 0} onClick={() => onPage(Math.max(0, page - 1))}>
          Previous
        </Button>
        <Button variant="secondary" size="sm" disabled={to >= total} onClick={() => onPage(page + 1)}>
          Next
        </Button>
      </div>
    </div>
  );
}
