import { BarChart3, Bell, Building2, Database, FileStack, FolderKanban, History, LayoutDashboard, LogOut, Menu, Moon, Languages, PanelLeftClose, PanelLeftOpen, Plug, ShieldCheck, SlidersHorizontal, Sun, Users } from "lucide-react";
import { Suspense, useState } from "react";
import { NavLink, Outlet, useLocation } from "react-router-dom";

import markUrl from "@/assets/commr-mark.png";
import { useTheme } from "@/components/theme-provider";
import { Button } from "@/components/ui/button";
import { Spinner } from "@/components/ui/spinner";
import { DropdownMenu, DropdownMenuContent, DropdownMenuItem, DropdownMenuLabel, DropdownMenuSeparator, DropdownMenuTrigger } from "@/components/ui/dropdown-menu";
import { Sheet, SheetContent } from "@/components/ui/sheet";
import { Tooltip, TooltipContent, TooltipTrigger } from "@/components/ui/tooltip";
import { useAuth } from "@/features/auth/context";
import { NotificationBell } from "@/features/notifications/NotificationBell";
import { LOCALE_LABELS, LOCALES, useI18n } from "@/lib/i18n";
import { cn } from "@/lib/utils";

interface NavItem {
  to: string;
  /** i18n key (W-NFR-005) — the label is resolved at render, not at module load. */
  label: string;
  icon: typeof Users;
  /** A list renders the item when the session holds **any** of the permissions. */
  permission?: string | string[];
}

/**
 * The sidebar is the cross-project view: what you reach without first choosing a
 * project. Screenings, Dissemination, Reports, Payment sheets and Terms of
 * Reference left it because each is project work, and each now sits under the
 * project hub's component tabs (Mobilization · Monitoring · Reporting) — payment
 * sheets one level further in, under a community's Reporting tab, beside the
 * attendance session they are validated against.
 *
 * Their old paths still resolve; they are unlisted, not removed.
 */
const MAIN_NAV: NavItem[] = [
  { to: "/", label: "nav.home", icon: LayoutDashboard },
  { to: "/dashboards", label: "nav.dashboards", icon: BarChart3, permission: "view_dashboards" },
  { to: "/projects", label: "nav.projects", icon: FolderKanban },
];

const SETTINGS_NAV: NavItem[] = [
  { to: "/organization", label: "nav.organization", icon: Building2, permission: "manage_organization" },
  { to: "/settings/users", label: "nav.users", icon: Users, permission: "manage_users" },
  { to: "/settings/roles", label: "nav.roles", icon: ShieldCheck, permission: "manage_roles" },
  { to: "/settings/reference-data", label: "nav.referenceData", icon: Database, permission: "manage_reference_data" },
  { to: "/settings/scoring", label: "nav.scoring", icon: SlidersHorizontal, permission: "manage_forms" },
  { to: "/settings/forms", label: "nav.forms", icon: FileStack, permission: "manage_forms" },
  { to: "/settings/integrations", label: "nav.integrations", icon: Plug, permission: "manage_integrations" },
  { to: "/settings/audit", label: "nav.audit", icon: History, permission: "view_audit" },
  // Everyone's own: no permission, like the bell it configures.
  { to: "/settings/notifications", label: "nav.notifications", icon: Bell },
];

const STORAGE_COLLAPSED = "smartcommr-sidebar";

function NavItemLink({ item, collapsed, onNavigate }: { item: NavItem; collapsed: boolean; onNavigate?: () => void }) {
  const { t } = useI18n();
  const { icon: Icon, to } = item;
  const label = t(item.label);
  const link = (
    <NavLink
      to={to}
      end={to === "/"}
      onClick={onNavigate}
      className={({ isActive }) =>
        cn(
          "group relative flex items-center gap-3 rounded-md px-3 py-2 text-body font-medium transition-colors duration-150",
          "focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-sidebar-active focus-visible:ring-offset-2 focus-visible:ring-offset-sidebar",
          collapsed && "justify-center px-0",
          isActive ? "bg-white/10 text-white" : "text-sidebar-foreground/75 hover:bg-white/5 hover:text-white",
        )
      }
    >
      {({ isActive }) => (
        <>
          {isActive ? <span className="absolute left-0 top-1/2 h-5 w-0.5 -translate-y-1/2 rounded-r bg-sidebar-active" aria-hidden /> : null}
          <Icon className="h-4 w-4 shrink-0" />
          {!collapsed && <span className="truncate">{label}</span>}
        </>
      )}
    </NavLink>
  );

  if (!collapsed) return link;
  return (
    <Tooltip>
      <TooltipTrigger asChild>{link}</TooltipTrigger>
      <TooltipContent side="right">{label}</TooltipContent>
    </Tooltip>
  );
}

function SidebarBody({ collapsed, onNavigate }: { collapsed: boolean; onNavigate?: () => void }) {
  const { hasPermission } = useAuth();
  const { t } = useI18n();
  const allows = (item: NavItem) => !item.permission || (Array.isArray(item.permission) ? item.permission.some(hasPermission) : hasPermission(item.permission));
  const main = MAIN_NAV.filter(allows);
  const settings = SETTINGS_NAV.filter(allows);

  return (
    <div className="flex h-full flex-col bg-sidebar text-sidebar-foreground">
      <div className={cn("flex h-14 items-center gap-2.5 px-5 text-h3 font-semibold tracking-tight text-white", collapsed && "justify-center gap-0 px-0")}>
        {/* The mark is navy, and so is this sidebar — 1.0:1, the same colour. It sits
            on a white tile for the same reason the login logo does in dark mode: the
            three dots are colour-coded for mobilize / monitor / report, so reversing
            the mark to a white silhouette would discard the meaning. Replace the tile
            the day a proper light-on-dark asset exists. */}
        <span className="inline-flex shrink-0 items-center justify-center rounded-md bg-white p-1">
          {/* Decorative beside the wordmark; the accessible name when collapsed. */}
          <img src={markUrl} alt={collapsed ? "SMART CoMM-R" : ""} width={82} height={96} className="h-5 w-auto" />
        </span>
        {!collapsed && <span>SMART CoMM-R</span>}
      </div>
      <nav className="flex-1 space-y-1 overflow-y-auto px-3 py-2">
        {main.map((item) => (
          <NavItemLink key={item.to} item={item} collapsed={collapsed} onNavigate={onNavigate} />
        ))}
        {settings.length > 0 && (
          <div className="pt-4">
            {/* /70, not /50: at 11px the lighter tint measured 3.76:1 against the
                sidebar, under the 4.5:1 AA floor (W-NFR-004). /70 is 5.9:1 light and
                6.1:1 dark, and still reads as a muted section label. */}
            {!collapsed && <div className="px-3 pb-1 text-eyebrow uppercase text-sidebar-foreground/70">{t("nav.settings")}</div>}
            {collapsed && <div className="mx-3 mb-2 border-t border-sidebar-border" aria-hidden />}
            <div className="space-y-1">
              {settings.map((item) => (
                <NavItemLink key={item.to} item={item} collapsed={collapsed} onNavigate={onNavigate} />
              ))}
            </div>
          </div>
        )}
      </nav>
    </div>
  );
}

function ThemeToggle() {
  const { resolved, toggle } = useTheme();
  return (
    <Tooltip>
      <TooltipTrigger asChild>
        <Button variant="ghost" size="icon" onClick={toggle} aria-label="Toggle theme">
          {resolved === "dark" ? <Sun className="h-4 w-4" /> : <Moon className="h-4 w-4" />}
        </Button>
      </TooltipTrigger>
      <TooltipContent>{resolved === "dark" ? "Switch to light" : "Switch to dark"}</TooltipContent>
    </Tooltip>
  );
}

function initials(name: string, email: string): string {
  const source = name?.trim() || email || "";
  const parts = source.split(/[\s@.]+/).filter(Boolean);
  return ((parts[0]?.[0] ?? "") + (parts[1]?.[0] ?? "")).toUpperCase() || "?";
}

const SECTION_LABELS: Record<string, string> = {
  "": "Home",
  dashboards: "Dashboards",
  framework: "DACR Framework",
  projects: "Projects",
  communities: "Communities",
  screenings: "Competency Screenings",
  tor: "Terms of Reference",
  organization: "Organization",
  settings: "Settings",
};

export function AppShell() {
  const { user, logout } = useAuth();
  const { t, locale, setLocale } = useI18n();
  const location = useLocation();
  const [collapsed, setCollapsed] = useState(() => localStorage.getItem(STORAGE_COLLAPSED) === "1");
  const [mobileOpen, setMobileOpen] = useState(false);

  const toggleCollapsed = () => {
    setCollapsed((c) => {
      localStorage.setItem(STORAGE_COLLAPSED, c ? "0" : "1");
      return !c;
    });
  };

  const section = SECTION_LABELS[location.pathname.split("/")[1] ?? ""] ?? "";

  return (
    <div className="flex min-h-screen bg-background text-foreground">
      {/* Desktop sidebar */}
      <aside className={cn("relative hidden shrink-0 border-r border-sidebar-border transition-[width] duration-200 lg:block", collapsed ? "w-16" : "w-64")}>
        <SidebarBody collapsed={collapsed} />
        <button
          type="button"
          onClick={toggleCollapsed}
          aria-label={collapsed ? "Expand sidebar" : "Collapse sidebar"}
          className="absolute -right-3 top-16 flex h-6 w-6 items-center justify-center rounded-full border border-border bg-card text-muted-foreground shadow-sm transition-colors hover:text-foreground"
        >
          {collapsed ? <PanelLeftOpen className="h-3.5 w-3.5" /> : <PanelLeftClose className="h-3.5 w-3.5" />}
        </button>
      </aside>

      {/* Mobile off-canvas sidebar */}
      <Sheet open={mobileOpen} onOpenChange={setMobileOpen}>
        <SheetContent side="left" className="w-64 p-0" showClose={false}>
          <SidebarBody collapsed={false} onNavigate={() => setMobileOpen(false)} />
        </SheetContent>
      </Sheet>

      <div className="flex min-w-0 flex-1 flex-col">
        <header className="sticky top-0 z-30 flex h-14 items-center justify-between border-b border-border bg-card/95 px-4 backdrop-blur lg:px-6">
          <div className="flex items-center gap-2">
            <Button variant="ghost" size="icon" className="lg:hidden" aria-label="Open navigation" onClick={() => setMobileOpen(true)}>
              <Menu className="h-4 w-4" />
            </Button>
            <span className="text-small font-medium text-muted-foreground">{section}</span>
          </div>
          <div className="flex items-center gap-1">
            <NotificationBell />
            <ThemeToggle />
            <DropdownMenu>
              <DropdownMenuTrigger asChild>
                <button
                  type="button"
                  className="flex items-center gap-2 rounded-full py-1 pl-1 pr-2 transition-colors hover:bg-accent focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"
                >
                  <span className="flex h-8 w-8 items-center justify-center rounded-full bg-primary text-caption font-semibold text-primary-foreground">
                    {initials(user?.full_name ?? "", user?.email ?? "")}
                  </span>
                  <span className="hidden max-w-[12rem] truncate text-small text-foreground sm:inline">{user?.full_name || user?.email}</span>
                </button>
              </DropdownMenuTrigger>
              <DropdownMenuContent>
                <DropdownMenuLabel className="flex flex-col gap-0.5">
                  <span className="text-small font-medium text-foreground">{user?.full_name || "Signed in"}</span>
                  <span className="text-caption font-normal text-muted-foreground">{user?.email}</span>
                </DropdownMenuLabel>
                <DropdownMenuSeparator />
                {/* W-NFR-005: the language a field office reads the product in is a
                    per-browser choice, so it lives next to the session, not buried in
                    settings. It persists locally and defaults to the user's stored
                    preference. */}
                <DropdownMenuLabel className="text-caption font-normal text-muted-foreground">{t("app.language")}</DropdownMenuLabel>
                {LOCALES.map((code) => (
                  <DropdownMenuItem key={code} onSelect={() => setLocale(code)}>
                    <Languages className="h-4 w-4" />
                    <span className={cn(code === locale && "font-medium text-foreground")}>{LOCALE_LABELS[code]}</span>
                  </DropdownMenuItem>
                ))}
                <DropdownMenuSeparator />
                <DropdownMenuItem onSelect={() => void logout()}>
                  <LogOut className="h-4 w-4" />
                  {t("app.signOut")}
                </DropdownMenuItem>
              </DropdownMenuContent>
            </DropdownMenu>
          </div>
        </header>

        <main className="flex-1 p-6 lg:p-8">
          <div className="mx-auto w-full max-w-[1400px]">
            <Suspense fallback={<div className="flex justify-center py-20 text-interactive"><Spinner className="h-6 w-6" /></div>}>
              <Outlet />
            </Suspense>
          </div>
        </main>
      </div>
    </div>
  );
}
