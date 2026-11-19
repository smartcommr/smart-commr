import { NavLink } from "react-router-dom";

import { cn } from "@/lib/utils";

export interface TabNavItem {
  to: string;
  label: string;
  end?: boolean;
}

/** Route-driven tab bar (NavLink) sharing the underline language of Tabs. */
export function TabNav({ items }: { items: TabNavItem[] }) {
  return (
    <nav className="flex gap-1 overflow-x-auto border-b border-border">
      {items.map((item) => (
        <NavLink
          key={item.to}
          to={item.to}
          end={item.end}
          className={({ isActive }) =>
            cn(
              "-mb-px whitespace-nowrap border-b-2 px-4 py-2 text-body font-medium transition-colors",
              "focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring focus-visible:ring-offset-2 focus-visible:ring-offset-background",
              isActive ? "border-interactive text-interactive" : "border-transparent text-muted-foreground hover:text-foreground",
            )
          }
        >
          {item.label}
        </NavLink>
      ))}
    </nav>
  );
}
