import { lazy } from "react";
import { Navigate, createBrowserRouter } from "react-router-dom";

import { AppShell } from "@/components/layout/AppShell";
import { LoginPage } from "@/features/auth/LoginPage";
import { ResetPasswordPage } from "@/features/auth/ResetPasswordPage";
import { UnsubscribePage } from "@/features/notifications/UnsubscribePage";

import { OnboardingGate } from "./OnboardingGate";
import { RouteError } from "./RouteError";
import { RequireAuth, RequirePermission } from "./guards";

// Route-level code splitting (W-NFR-001): every in-shell page is a lazy chunk,
// loaded through the shell's Suspense boundary. Auth pages stay eager (first
// paint for logged-out users). `named` adapts our named exports to React.lazy.
const named = (loader: () => Promise<Record<string, unknown>>, key: string) =>
  lazy(async () => ({ default: (await loader())[key] as React.ComponentType }));

const DashboardHome = named(() => import("@/features/dashboard/DashboardHome"), "DashboardHome");
const DashboardsPage = named(() => import("@/features/dashboard/DashboardsPage"), "DashboardsPage");
const FrameworkPage = named(() => import("@/features/framework/FrameworkPage"), "FrameworkPage");
const AuditExplorerPage = named(() => import("@/features/identity/AuditExplorerPage"), "AuditExplorerPage");
const NotificationsPage = named(() => import("@/features/notifications/NotificationsPage"), "NotificationsPage");
const NotificationPreferencesPage = named(() => import("@/features/notifications/NotificationPreferencesPage"), "NotificationPreferencesPage");
const ProjectsPage = named(() => import("@/features/projects/ProjectsPage"), "ProjectsPage");
const ProjectHubLayout = named(() => import("@/features/projects/ProjectHubLayout"), "ProjectHubLayout");
const ProjectOverviewPage = named(() => import("@/features/projects/ProjectOverviewPage"), "ProjectOverviewPage");
const MobilizationSection = named(() => import("@/features/projects/ProjectSections"), "MobilizationSection");
const MonitoringSection = named(() => import("@/features/projects/ProjectSections"), "MonitoringSection");
const ReportingSection = named(() => import("@/features/projects/ProjectSections"), "ReportingSection");
const ReportingIndexRedirect = named(() => import("@/features/projects/ProjectSections"), "ReportingIndexRedirect");
const CommunitiesPage = named(() => import("@/features/projects/CommunitiesPage"), "CommunitiesPage");
const CommunityHubLayout = named(() => import("@/features/communities/CommunityHubLayout"), "CommunityHubLayout");
const CommunityProfileTab = named(() => import("@/features/communities/CommunityProfileTab"), "CommunityProfileTab");
const CommunityMobilizationSection = named(() => import("@/features/communities/CommunitySections"), "CommunityMobilizationSection");
const CommunityMonitoringSection = named(() => import("@/features/communities/CommunitySections"), "CommunityMonitoringSection");
const StakeholdersTab = named(() => import("@/features/communities/StakeholdersTab"), "StakeholdersTab");
const MatrixTab = named(() => import("@/features/communities/MatrixTab"), "MatrixTab");
const ResourcesTab = named(() => import("@/features/communities/ResourcesTab"), "ResourcesTab");
const NeedsTab = named(() => import("@/features/communities/NeedsTab"), "NeedsTab");
const ProblemsTab = named(() => import("@/features/communities/ProblemsTab"), "ProblemsTab");
const PlansTab = named(() => import("@/features/communities/PlansTab"), "PlansTab");
const ImplementationTrackerRoute = named(() => import("@/features/communities/CommunitySections"), "ImplementationTrackerRoute");
const TransitionTrackerRoute = named(() => import("@/features/communities/CommunitySections"), "TransitionTrackerRoute");
const SupervisionRoute = named(() => import("@/features/communities/CommunitySections"), "SupervisionRoute");
const AttendanceRoute = named(() => import("@/features/communities/CommunitySections"), "AttendanceRoute");
const CommunityPaymentsRoute = named(() => import("@/features/communities/CommunitySections"), "CommunityPaymentsRoute");
const CommunityReportsRoute = named(() => import("@/features/communities/CommunitySections"), "CommunityReportsRoute");
const CommunityReportingSection = named(() => import("@/features/communities/CommunitySections"), "CommunityReportingSection");
const CommunityActivityRoute = named(() => import("@/features/communities/CommunitySections"), "CommunityActivityRoute");
const ScreeningsPage = named(() => import("@/features/screenings/ScreeningsPage"), "ScreeningsPage");
const ScreeningDetailPage = named(() => import("@/features/screenings/ScreeningDetailPage"), "ScreeningDetailPage");
const ReviewPage = named(() => import("@/features/review/ReviewPage"), "ReviewPage");
const OrganizationPage = named(() => import("@/features/organization/OrganizationPage"), "OrganizationPage");
const ToRPage = named(() => import("@/features/tor/ToRPage"), "ToRPage");
const UsersPage = named(() => import("@/features/identity/UsersPage"), "UsersPage");
const RolesPage = named(() => import("@/features/identity/RolesPage"), "RolesPage");
const ReferenceDataPage = named(() => import("@/features/refdata/ReferenceDataPage"), "ReferenceDataPage");
const ScoringSettingsPage = named(() => import("@/features/scoring/ScoringSettingsPage"), "ScoringSettingsPage");
const FormsPage = named(() => import("@/features/forms/FormsPage"), "FormsPage");
const DipListPage = named(() => import("@/features/dip/DipListPage"), "DipListPage");
const DipPlannerPage = named(() => import("@/features/dip/DipPlannerPage"), "DipPlannerPage");
const OnboardingPage = named(() => import("@/features/organization/OnboardingPage"), "OnboardingPage");
const DisseminationPage = named(() => import("@/features/monitoring/DisseminationPage"), "DisseminationPage");
const CampaignPage = named(() => import("@/features/campaign/CampaignPage"), "CampaignPage");
const ReportsStudioPage = named(() => import("@/features/reports/ReportsStudioPage"), "ReportsStudioPage");
const ReportEditorPage = named(() => import("@/features/reports/ReportEditorPage"), "ReportEditorPage");
const PaymentsPage = named(() => import("@/features/payments/PaymentsPage"), "PaymentsPage");
const PaymentSheetPage = named(() => import("@/features/payments/PaymentSheetPage"), "PaymentSheetPage");
const ActivityGalleryPage = named(() => import("@/features/activities/ActivityGalleryPage"), "ActivityGalleryPage");
const ActivityMovsPage = named(() => import("@/features/activities/ActivityMovsPage"), "ActivityMovsPage");
const IntegrationsPage = named(() => import("@/features/integration/IntegrationsPage"), "IntegrationsPage");

/**
 * Route inventory follows SRD-W §6.3. Project-scoped work lives under the
 * project hub (/projects/:projectId); org/cross-project items are top-level.
 */
export const router = createBrowserRouter([
  { path: "/login", element: <LoginPage />, errorElement: <RouteError full /> },
  { path: "/reset-password", element: <ResetPasswordPage />, errorElement: <RouteError full /> },
  // Public: an email footer link, the signed token is the proof (phase 57).
  { path: "/unsubscribe", element: <UnsubscribePage />, errorElement: <RouteError full /> },
  {
    path: "/onboarding",
    element: (
      <RequireAuth>
        <OnboardingPage />
      </RequireAuth>
    ),
    errorElement: <RouteError full />,
  },
  {
    path: "/",
    element: (
      <RequireAuth>
        <OnboardingGate>
          <AppShell />
        </OnboardingGate>
      </RequireAuth>
    ),
    errorElement: <RouteError full />,
    children: [
      // Child-level error boundary so a page crash keeps the shell + nav alive.
      {
        errorElement: <RouteError />,
        children: [
          { index: true, element: <DashboardHome /> },
          // Doctrine, not data: no permission gate, because the framework is what
          // the product implements and every role is meant to know it.
          { path: "framework", element: <FrameworkPage /> },
          {
            path: "dashboards",
            element: (
              <RequirePermission permission="view_dashboards">
                <DashboardsPage />
              </RequirePermission>
            ),
          },
          { path: "projects", element: <ProjectsPage /> },
          {
            path: "projects/:projectId",
            element: <ProjectHubLayout />,
            children: [
              { index: true, element: <ProjectOverviewPage /> },
              // Each component section owns a second tab bar; its index redirects to
              // the section's first tool, because a section is a grouping rather than
              // a destination. Detail routes sit inside their section so the sub-tabs
              // stay visible and "where am I" survives a drill-down.
              {
                path: "mobilization",
                element: <MobilizationSection />,
                children: [
                  { index: true, element: <Navigate to="communities" replace /> },
                  { path: "communities", element: <CommunitiesPage /> },
                  { path: "screenings", element: <ScreeningsPage /> },
                  { path: "screenings/:screeningId", element: <ScreeningDetailPage /> },
                  { path: "tor", element: <ToRPage /> },
                ],
              },
              {
                path: "monitoring",
                element: <MonitoringSection />,
                children: [
                  { index: true, element: <Navigate to="dip" replace /> },
                  { path: "dip", element: <DipListPage /> },
                  { path: "dip/:dipId", element: <DipPlannerPage /> },
                  {
                    path: "dissemination",
                    element: (
                      <RequirePermission permission="manage_monitoring">
                        <DisseminationPage />
                      </RequirePermission>
                    ),
                  },
                ],
              },
              {
                path: "reporting",
                element: <ReportingSection />,
                children: [
                  { index: true, element: <ReportingIndexRedirect /> },
                  { path: "campaign", element: <CampaignPage /> },
                  {
                    path: "reports",
                    element: (
                      <RequirePermission permission={["manage_reports", "approve_reports"]}>
                        <ReportsStudioPage />
                      </RequirePermission>
                    ),
                  },
                  {
                    path: "reports/:template/:reportId",
                    element: (
                      <RequirePermission permission={["manage_reports", "approve_reports"]}>
                        <ReportEditorPage />
                      </RequirePermission>
                    ),
                  },
                ],
              },
              // The tools' previous project-level paths, kept resolving so links
              // already in circulation (and the e2e suite) do not break.
              { path: "communities", element: <Navigate to="../mobilization/communities" replace /> },
              { path: "dip", element: <Navigate to="../monitoring/dip" replace /> },
              { path: "dip/:dipId", element: <DipPlannerPage /> },
              { path: "campaign", element: <Navigate to="../reporting/campaign" replace /> },
              {
                path: "review",
                element: (
                  <RequirePermission permission="review_submissions">
                    <ReviewPage />
                  </RequirePermission>
                ),
              },
            ],
          },
          // The community hub, one tab per CoMM-R component (W-SYS-021). Route-driven
          // for the same reason the project hub is: a tab held in component state is
          // a tool nobody can link to, and these go two levels deep. Each section's
          // index redirects to its first tool — a section is a grouping, not a
          // destination.
          {
            path: "communities/:communityId",
            element: <CommunityHubLayout />,
            children: [
              { index: true, element: <Navigate to="profile" replace /> },
              { path: "profile", element: <CommunityProfileTab /> },
              {
                path: "mobilization",
                element: <CommunityMobilizationSection />,
                children: [
                  { index: true, element: <Navigate to="stakeholders" replace /> },
                  { path: "stakeholders", element: <StakeholdersTab /> },
                  { path: "matrix", element: <MatrixTab /> },
                  { path: "resources", element: <ResourcesTab /> },
                  { path: "needs", element: <NeedsTab /> },
                  { path: "problems", element: <ProblemsTab /> },
                  { path: "plans", element: <PlansTab /> },
                ],
              },
              {
                path: "monitoring",
                element: <CommunityMonitoringSection />,
                children: [
                  { index: true, element: <Navigate to="implementation" replace /> },
                  { path: "implementation", element: <ImplementationTrackerRoute /> },
                  { path: "transition", element: <TransitionTrackerRoute /> },
                  { path: "supervision", element: <SupervisionRoute /> },
                  // Attendance and the payment sheet moved to Reporting (2026-09-20).
                  // Their old paths redirect rather than 404: a link to "the attendance
                  // sheet for this community" is exactly the thing the hub's routes were
                  // made addressable for, and people have them.
                  // `../..`, not `..`: these sit two route segments deep
                  // (`:communityId` → `monitoring` → here), so one `..` only reaches
                  // `monitoring` and would land on `monitoring/reporting/attendance`.
                  { path: "attendance", element: <Navigate to="../../reporting/attendance" replace /> },
                  { path: "payments", element: <Navigate to="../../reporting/payments" replace /> },
                ],
              },
              {
                path: "reporting",
                element: <CommunityReportingSection />,
                children: [
                  { index: true, element: <Navigate to="reports" replace /> },
                  { path: "reports", element: <CommunityReportsRoute /> },
                  { path: "attendance", element: <AttendanceRoute /> },
                  // REP-03 is role-isolated: the tab is hidden without the role and
                  // the route refuses it, so a copied link cannot get further than
                  // the tab bar would.
                  {
                    path: "payments",
                    element: (
                      <RequirePermission permission={["manage_payments", "manage_reports"]}>
                        <CommunityPaymentsRoute />
                      </RequirePermission>
                    ),
                  },
                ],
              },
              { path: "reports", element: <Navigate to="../reporting/reports" replace /> },
              { path: "activity", element: <CommunityActivityRoute /> },
              // Phase 50: one planned activity's pictures and MOVs, opened from a row
              // menu on the plan or tracker grid. `rowId` may be either row's id.
              { path: "activities/:source/:rowId/gallery", element: <ActivityGalleryPage /> },
              { path: "activities/:source/:rowId/movs", element: <ActivityMovsPage /> },
            ],
          },
          {
            path: "reports",
            element: (
              <RequirePermission permission={["manage_reports", "approve_reports"]}>
                <ReportsStudioPage />
              </RequirePermission>
            ),
          },
          {
            path: "reports/:template/:reportId",
            element: (
              <RequirePermission permission={["manage_reports", "approve_reports"]}>
                <ReportEditorPage />
              </RequirePermission>
            ),
          },
          // REP-03 is role-isolated (W-UI-006): finance (`manage_payments`) works the
          // sheets, a report author (`manage_reports`) may read them with account
          // numbers and phones masked — the API decides which, per request.
          {
            path: "payments",
            element: (
              <RequirePermission permission={["manage_payments", "manage_reports"]}>
                <PaymentsPage />
              </RequirePermission>
            ),
          },
          {
            path: "payments/:sheetId",
            element: (
              <RequirePermission permission={["manage_payments", "manage_reports"]}>
                <PaymentSheetPage />
              </RequirePermission>
            ),
          },
          {
            path: "dissemination",
            element: (
              <RequirePermission permission="manage_monitoring">
                <DisseminationPage />
              </RequirePermission>
            ),
          },
          { path: "screenings", element: <ScreeningsPage /> },
          { path: "screenings/:screeningId", element: <ScreeningDetailPage /> },
          {
            path: "organization",
            element: (
              <RequirePermission permission="manage_organization">
                <OrganizationPage />
              </RequirePermission>
            ),
          },
          { path: "tor", element: <ToRPage /> },
          {
            path: "settings/users",
            element: (
              <RequirePermission permission="manage_users">
                <UsersPage />
              </RequirePermission>
            ),
          },
          {
            path: "settings/roles",
            element: (
              <RequirePermission permission="manage_roles">
                <RolesPage />
              </RequirePermission>
            ),
          },
          {
            path: "settings/reference-data",
            element: (
              <RequirePermission permission="manage_reference_data">
                <ReferenceDataPage />
              </RequirePermission>
            ),
          },
          {
            path: "settings/scoring",
            element: (
              <RequirePermission permission="manage_forms">
                <ScoringSettingsPage />
              </RequirePermission>
            ),
          },
          {
            path: "settings/forms",
            element: (
              <RequirePermission permission="manage_forms">
                <FormsPage />
              </RequirePermission>
            ),
          },
          {
            path: "settings/integrations",
            element: (
              <RequirePermission permission="manage_integrations">
                <IntegrationsPage />
              </RequirePermission>
            ),
          },
          // A person's own notifications: no permission gate (phase 56).
          { path: "notifications", element: <NotificationsPage /> },
          { path: "settings/notifications", element: <NotificationPreferencesPage /> },
          {
            path: "settings/audit",
            element: (
              <RequirePermission permission="view_audit">
                <AuditExplorerPage />
              </RequirePermission>
            ),
          },
        ],
      },
    ],
  },
]);
