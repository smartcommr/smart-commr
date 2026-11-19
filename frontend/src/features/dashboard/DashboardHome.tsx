import { useQuery } from "@tanstack/react-query";
import { ArrowRight, Building2, Database, FileText, FolderKanban, Plus, ShieldCheck, Users, type LucideIcon } from "lucide-react";
import { Link, useNavigate } from "react-router-dom";

import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { EmptyState } from "@/components/ui/empty-state";
import { Skeleton } from "@/components/ui/skeleton";
import { useAuth } from "@/features/auth/context";
import { listProjects } from "@/features/projects/api";
import { queryKeys } from "@/lib/query-keys";

import frameworkDiagramUrl from "@/assets/dacr-framework.webp";

interface QuickLink {
  to: string;
  label: string;
  description: string;
  icon: LucideIcon;
  permission?: string;
}

const QUICK_LINKS: QuickLink[] = [
  { to: "/tor", label: "Terms of Reference", description: "Review and export the ToR", icon: FileText },
  { to: "/organization", label: "Organization", description: "Profile & compliance", icon: Building2, permission: "manage_organization" },
  { to: "/settings/users", label: "Users", description: "Manage access", icon: Users, permission: "manage_users" },
  { to: "/settings/roles", label: "Roles", description: "Permission bundles", icon: ShieldCheck, permission: "manage_roles" },
  { to: "/settings/reference-data", label: "Reference data", description: "Vocabularies & registries", icon: Database, permission: "manage_reference_data" },
];

export function DashboardHome() {
  const { user, permissions, hasPermission } = useAuth();
  const navigate = useNavigate();
  const canManageProjects = hasPermission("manage_projects");

  const projectsQuery = useQuery({ queryKey: queryKeys.projects, queryFn: async () => (await listProjects()).data ?? [] });
  const recent = (projectsQuery.data ?? []).slice(0, 5);
  const links = QUICK_LINKS.filter((l) => !l.permission || hasPermission(l.permission));

  return (
    <div className="space-y-6">
      <div className="space-y-1">
        <h1 className="text-display text-foreground">Welcome back, {user?.first_name || user?.email?.split("@")[0]}</h1>
        <p className="text-small text-muted-foreground">Here's where your mobilization work picks up.</p>
      </div>

      <div className="grid gap-6 lg:grid-cols-3">
        {/* The primary column, in reading order: what this platform *is*, and then
            what you were probably coming back to do.

            Home is the first screen a new mobilizer or a visiting stakeholder sees,
            so it opens on the DACR Framework this platform digitizes — but somebody
            who already knows which project is theirs should not have to go to the
            nav for it, so the project list follows directly underneath. */}
        <div className="space-y-6 lg:col-span-2">
          <Card>
            <CardContent className="flex flex-col gap-5 pt-6 sm:flex-row sm:items-center">
              <img
                src={frameworkDiagramUrl}
                alt=""
                className="mx-auto w-64 shrink-0 rounded-lg border border-border bg-white sm:mx-0 sm:w-72"
                width={1254}
                height={1254}
                /* Decorative here: the heading and summary beside it say the same
                   thing, and the framework page carries the described version. */
                aria-hidden
              />
              <div className="space-y-2">
                <h2 className="text-h2 text-foreground">The DACR Framework</h2>
                <p className="text-small text-muted-foreground">
                  A structured, step-by-step guide for meaningful and sustainable community mobilization, monitoring and reporting — built around three
                  interconnected components and delivered through four phases, with the community at the centre.
                </p>
                <p className="text-caption text-muted-foreground">Mobilization · Monitoring · Reporting — Entry, Planning, Implementation, Transition.</p>
                <Link to="/framework" className="inline-flex items-center gap-1 text-small font-medium text-interactive hover:underline">
                  Read more <ArrowRight className="h-3.5 w-3.5" />
                </Link>
              </div>
            </CardContent>
          </Card>

          <Card>
            <CardHeader className="flex-row items-center justify-between">
              <CardTitle>Recent projects</CardTitle>
              {canManageProjects ? (
                <Button size="sm" onClick={() => navigate("/projects")}>
                  <Plus className="h-4 w-4" /> Create project
                </Button>
              ) : null}
            </CardHeader>
            <CardContent className="pt-0">
              {projectsQuery.isLoading ? (
                <div className="space-y-2">
                  {Array.from({ length: 3 }).map((_, i) => (
                    <Skeleton key={i} className="h-14 w-full" />
                  ))}
                </div>
              ) : recent.length === 0 ? (
                <EmptyState
                  icon={FolderKanban}
                  title="No projects yet"
                  description="Projects organize communities, tools and reviews."
                  action={canManageProjects ? <Button onClick={() => navigate("/projects")}>Create project</Button> : undefined}
                />
              ) : (
                <ul className="divide-y divide-border">
                  {recent.map((p) => (
                    <li key={p.id}>
                      <Link
                        to={`/projects/${p.id}`}
                        className="-mx-2 flex items-center justify-between gap-3 rounded-md px-2 py-3 transition-colors hover:bg-accent/50"
                      >
                        <div className="min-w-0">
                          <div className="truncate font-medium text-foreground">{p.name}</div>
                          <div className="text-caption text-muted-foreground">{p.community_count} communities</div>
                        </div>
                        <Badge variant={p.status === "active" ? "success" : "outline"}>{p.status}</Badge>
                      </Link>
                    </li>
                  ))}
                </ul>
              )}
            </CardContent>
          </Card>
        </div>

        {/* Quick links + access */}
        <div className="space-y-6">
          <Card>
            <CardHeader>
              <CardTitle>Quick links</CardTitle>
            </CardHeader>
            <CardContent className="grid gap-2 pt-0">
              {links.map(({ to, label, description, icon: Icon }) => (
                <Link
                  key={to}
                  to={to}
                  className="flex items-center gap-3 rounded-md border border-transparent px-2 py-2 transition-colors hover:border-border hover:bg-accent/50"
                >
                  <span className="flex h-9 w-9 shrink-0 items-center justify-center rounded-md bg-muted text-muted-foreground">
                    <Icon className="h-4 w-4" />
                  </span>
                  <span className="min-w-0">
                    <span className="block truncate text-body font-medium text-foreground">{label}</span>
                    <span className="block truncate text-caption text-muted-foreground">{description}</span>
                  </span>
                </Link>
              ))}
            </CardContent>
          </Card>

          <Card>
            <CardHeader>
              <CardTitle>Your access</CardTitle>
            </CardHeader>
            <CardContent className="pt-0">
              {permissions.length ? (
                <div className="flex flex-wrap gap-1.5">
                  {permissions.map((code) => (
                    <Badge key={code} variant="outline" className="normal-case">
                      {code}
                    </Badge>
                  ))}
                </div>
              ) : (
                <p className="text-small text-muted-foreground">No permissions assigned yet.</p>
              )}
            </CardContent>
          </Card>
        </div>
      </div>
    </div>
  );
}
