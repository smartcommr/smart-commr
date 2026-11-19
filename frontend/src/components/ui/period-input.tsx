import { Input } from "./input";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "./select";

/**
 * Week and month pickers that share one string representation with the URL and the
 * API (`2026-W35`, `2026-08`). Chromium and Android render the native controls;
 * Safari and Firefox render `type="week"` (and Firefox `type="month"`) as a plain
 * text box, so those get two selects producing the same string.
 */
function supports(type: "week" | "month"): boolean {
  if (typeof document === "undefined") return false;
  const el = document.createElement("input");
  el.setAttribute("type", type);
  return el.type === type;
}

const NATIVE = { week: supports("week"), month: supports("month") };

function years(center = new Date().getFullYear()): string[] {
  return Array.from({ length: 6 }, (_, i) => String(center + 1 - i));
}

const pad = (n: number) => String(n).padStart(2, "0");

const WEEKS = Array.from({ length: 53 }, (_, i) => pad(i + 1));

const MONTHS = ["January", "February", "March", "April", "May", "June", "July", "August", "September", "October", "November", "December"];

export function WeekInput({ id, value, onChange, "aria-label": ariaLabel }: { id: string; value: string; onChange: (v: string) => void; "aria-label"?: string }) {
  if (NATIVE.week) return <Input id={id} type="week" value={value} aria-label={ariaLabel} onChange={(e) => onChange(e.target.value)} />;
  const [year = "", week = ""] = value ? value.split("-W") : [];
  return (
    <div className="flex gap-2" role="group" aria-label={ariaLabel}>
      <Select value={year || "_"} onValueChange={(y) => onChange(y === "_" ? "" : `${y}-W${week || "01"}`)}>
        <SelectTrigger id={id} aria-label="Year">
          <SelectValue placeholder="Year" />
        </SelectTrigger>
        <SelectContent>
          <SelectItem value="_">Year</SelectItem>
          {years().map((y) => (
            <SelectItem key={y} value={y}>
              {y}
            </SelectItem>
          ))}
        </SelectContent>
      </Select>
      <Select value={week || "_"} onValueChange={(w) => onChange(w === "_" ? "" : `${year || new Date().getFullYear()}-W${w}`)}>
        <SelectTrigger aria-label="Week">
          <SelectValue placeholder="Week" />
        </SelectTrigger>
        <SelectContent>
          <SelectItem value="_">Week</SelectItem>
          {WEEKS.map((w) => (
            <SelectItem key={w} value={w}>
              W{w}
            </SelectItem>
          ))}
        </SelectContent>
      </Select>
    </div>
  );
}

export function MonthInput({ id, value, onChange, "aria-label": ariaLabel }: { id: string; value: string; onChange: (v: string) => void; "aria-label"?: string }) {
  if (NATIVE.month) return <Input id={id} type="month" value={value} aria-label={ariaLabel} onChange={(e) => onChange(e.target.value)} />;
  const [year = "", month = ""] = value ? value.split("-") : [];
  return (
    <div className="flex gap-2" role="group" aria-label={ariaLabel}>
      <Select value={year || "_"} onValueChange={(y) => onChange(y === "_" ? "" : `${y}-${month || "01"}`)}>
        <SelectTrigger id={id} aria-label="Year">
          <SelectValue placeholder="Year" />
        </SelectTrigger>
        <SelectContent>
          <SelectItem value="_">Year</SelectItem>
          {years().map((y) => (
            <SelectItem key={y} value={y}>
              {y}
            </SelectItem>
          ))}
        </SelectContent>
      </Select>
      <Select value={month || "_"} onValueChange={(m) => onChange(m === "_" ? "" : `${year || new Date().getFullYear()}-${m}`)}>
        <SelectTrigger aria-label="Month">
          <SelectValue placeholder="Month" />
        </SelectTrigger>
        <SelectContent>
          <SelectItem value="_">Month</SelectItem>
          {MONTHS.map((name, i) => (
            <SelectItem key={name} value={pad(i + 1)}>
              {name}
            </SelectItem>
          ))}
        </SelectContent>
      </Select>
    </div>
  );
}
