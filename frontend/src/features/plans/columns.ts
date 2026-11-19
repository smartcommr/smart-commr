import type { GridColumn } from "@/components/ui/repeatable-grid";
import type { OptionChoice } from "@/features/refdata/useOptionItems";

/**
 * Column configs for the plan grids. Shapes mirror the backend row schemas
 * (`mobilization/plan_schemas.py`); the **coded** columns take their options from
 * reference data, passed in.
 *
 * They used to be hardcoded here, which is why an option an admin added never
 * appeared in a plan grid — and why three copies of `communication_channels` had
 * drifted apart (this file said `sms`, the row schema said `sms`, refdata said
 * `sms_text_messages`, and the deployment and comms variants disagreed with each
 * other too). `PLAN_OPTION_LISTS` in `plan_schemas.py` is the server's half of this
 * binding; keep the two in step.
 */

/** Option sets keyed by refdata list code, as `useOptionSets` returns them. */
export type OptionSets = Record<string, OptionChoice[]>;

/** The lists the plan grids bind — the argument to `useOptionSets`. */
export const PLAN_OPTION_LISTS = [
  "plan_activity_status",
  "mobilization_strategies",
  "advocacy_stakeholder_type",
  "progress_status",
  "engagement_strategy",
  "communication_channels",
  "comms_languages",
  "message_frequency",
  "readiness_status",
] as const;

const of = (sets: OptionSets, code: string): OptionChoice[] => sets[code] ?? [];

export function actionColumns(sets: OptionSets): GridColumn[] {
  return [
    { key: "activity", header: "Activity", width: 200 },
    { key: "objective", header: "Objective", width: 200 },
    {
      key: "responsible_person_team",
      header: "Responsible person/team",
      width: 190,
    },
    { key: "resources_needed", header: "Resources needed", width: 170 },
    {
      key: "partners_stakeholders",
      header: "Partners/stakeholders",
      width: 190,
    },
    { key: "timeline", header: "Timeline", width: 140 },
    { key: "expected_outcome", header: "Expected outcome", width: 190 },
    { key: "key_indicators", header: "Key indicators", width: 170 },
    {
      key: "status",
      header: "Status",
      type: "select",
      width: 130,
      options: of(sets, "plan_activity_status"),
    },
    { key: "mov", header: "MOV", width: 150 },
  ];
}

export function resmobColumns(sets: OptionSets): GridColumn[] {
  return [
    { key: "goal", header: "Goal", width: 180 },
    { key: "objectives", header: "Objectives", width: 200 },
    { key: "target_community", header: "Target community", width: 170 },
    { key: "stakeholder", header: "Stakeholder", width: 170 },
    {
      key: "roles_responsibilities",
      header: "Roles & responsibilities",
      width: 200,
    },
    {
      key: "mobilization_strategies",
      header: "Mobilization strategies",
      type: "multiselect",
      width: 200,
      options: of(sets, "mobilization_strategies"),
    },
    { key: "activities", header: "Activities", width: 180 },
    { key: "resources", header: "Resources", width: 160 },
    { key: "sources_of_resource", header: "Sources of resource", width: 180 },
    { key: "timeline", header: "Timeline", width: 140 },
    { key: "expected_outcomes", header: "Expected outcomes", width: 190 },
    {
      key: "sustainability_measures",
      header: "Sustainability measures",
      width: 200,
    },
  ];
}

// --- MOB-16 Community Deployment Plan -------------------------------------- #

export function deploymentColumns(sets: OptionSets): GridColumn[] {
  return [
    { key: "goal", header: "Goal", width: 180 },
    { key: "team", header: "Team", width: 150 },
    { key: "location", header: "Location", width: 150 },
    { key: "activity_schedule", header: "Activity schedule", width: 180 },
    { key: "resource_allocation", header: "Resource allocation", width: 180 },
    {
      key: "engagement_strategy",
      header: "Engagement strategy",
      type: "multiselect",
      width: 190,
      options: of(sets, "engagement_strategy"),
    },
    {
      key: "training_orientation_needed",
      header: "Training/orientation needed",
      width: 200,
    },
    {
      key: "communication_channels",
      header: "Communication channels",
      type: "multiselect",
      width: 200,
      options: of(sets, "communication_channels"),
    },
    { key: "monitoring_tools", header: "Monitoring tools", width: 170 },
    { key: "risk_identified", header: "Risk identified", width: 170 },
    { key: "risk_mitigation", header: "Risk mitigation", width: 170 },
    { key: "reporting_strategy", header: "Reporting strategy", width: 180 },
    { key: "community_feedback", header: "Community feedback", width: 180 },
    { key: "transition_strategy", header: "Transition strategy", width: 180 },
  ];
}

// --- MOB-17 Communication & Dissemination Plan ---------------------------- #
export function commsColumns(sets: OptionSets): GridColumn[] {
  return [
    { key: "objectives", header: "Objectives", width: 190 },
    { key: "target_audiences", header: "Target audiences", width: 180 },
    { key: "key_messages", header: "Key messages", width: 190 },
    {
      key: "languages",
      header: "Languages",
      type: "multiselect",
      width: 150,
      options: of(sets, "comms_languages"),
    },
    {
      key: "channels",
      header: "Channels",
      type: "multiselect",
      width: 190,
      options: of(sets, "communication_channels"),
    },
    {
      key: "message_frequency",
      header: "Message frequency",
      type: "select",
      width: 160,
      options: of(sets, "message_frequency"),
    },
    {
      key: "engagement_method",
      header: "Engagement method",
      type: "multiselect",
      width: 190,
      options: of(sets, "engagement_strategy"),
    },
    { key: "feedback_mechanisms", header: "Feedback mechanisms", width: 190 },
    { key: "inclusivity_measures", header: "Inclusivity measures", width: 190 },
    { key: "challenges", header: "Challenges", width: 170 },
    {
      key: "documentation_reporting",
      header: "Documentation & reporting",
      width: 200,
    },
    { key: "responsible_person", header: "Responsible person", width: 180 },
  ];
}

// --- MOB-18 Program Transition Road Map ----------------------------------- #
// timeline is a month-range → two "YYYY-MM" month cells feeding the Gantt strip.
// Activities auto-suggest from the community's FINAL Action Plan (W-BE-012).
export function transitionColumns(activitySuggestions: string[]): GridColumn[] {
  return [
    {
      key: "activity",
      header: "Activity",
      width: 200,
      suggestions: activitySuggestions,
    },
    {
      key: "description_of_action",
      header: "Description of action",
      width: 220,
    },
    { key: "transition_milestone", header: "Transition milestone", width: 200 },
    {
      key: "responsible_persons_team",
      header: "Responsible persons/team",
      width: 200,
    },
    {
      key: "timeline_start",
      header: "Timeline (from)",
      type: "month",
      width: 150,
    },
    { key: "timeline_end", header: "Timeline (to)", type: "month", width: 150 },
  ];
}

// --- MOB-19 Sustainability Readiness Assessment & Plan -------------------- #
// The `area` column is display-only text (a select over the ten fixed labels);
// rows are seeded server-side and the grid is rendered with fixedRows.
/**
 * MOB-19's ten areas, deliberately still a constant.
 *
 * Not a vocabulary but the *key* of a fixed grid: `PlanService.save_plan` refuses a
 * row whose area is not one of these ten, and `seed_sustainability_rows` creates
 * exactly them. Reading it from refdata would let an admin add an eleventh area the
 * server then rejects — and a stored code that matches no option renders as a
 * permanent "—" in a grid the user cannot add or delete rows in.
 *
 * `sustainability_areas` is a `closed` list server-side for the same reason, and
 * `test_closed_vocabularies` asserts these ten and its codes are the same set.
 */
export const SUSTAINABILITY_AREA_LABELS: Record<string, string> = {
  community_ownership: "Community Ownership",
  leadership_governance: "Leadership & Governance",
  funding_resource_mobilization: "Funding & Resource Mobilization",
  capacity_building: "Capacity Building",
  government_engagement: "Government Engagement",
  partnerships_networking: "Partnerships & Networking",
  monitoring_documentation: "Monitoring & Documentation",
  resource_management_maintenance: "Resource Management & Maintenance",
  community_contribution: "Community Contribution",
  risk_management: "Risk Management",
};

export function sustainabilityColumns(sets: OptionSets): GridColumn[] {
  return [
    {
      key: "area",
      header: "Sustainability area",
      type: "select",
      width: 220,
      options: Object.entries(SUSTAINABILITY_AREA_LABELS).map(([value, label]) => ({ value, label })),
    },
    {
      key: "readiness_status",
      header: "Readiness",
      type: "select",
      width: 130,
      options: of(sets, "readiness_status"),
    },
    { key: "gap_identified", header: "Gap identified", width: 180 },
    { key: "milestone", header: "Milestone", width: 170 },
    { key: "strategy_approach", header: "Strategy/approach", width: 190 },
    {
      key: "responsible_stakeholders",
      header: "Responsible stakeholders",
      width: 200,
    },
    {
      key: "resource_support_needed",
      header: "Resource/support needed",
      width: 200,
    },
    { key: "source_of_resource", header: "Source of resource", width: 180 },
    { key: "timeline", header: "Timeline", width: 150 },
  ];
}

// Advocacy objective/target_stakeholder gain suggestions from MOB-14 prefill.
export function advocacyColumns(sets: OptionSets, objectiveSuggestions: string[], stakeholderSuggestions: string[]): GridColumn[] {
  return [
    {
      key: "objective",
      header: "Objective",
      width: 200,
      suggestions: objectiveSuggestions,
    },
    {
      key: "target_stakeholder",
      header: "Target stakeholder",
      width: 190,
      suggestions: stakeholderSuggestions,
    },
    {
      key: "type",
      header: "Type",
      type: "select",
      width: 150,
      options: of(sets, "advocacy_stakeholder_type"),
    },
    { key: "contact_person", header: "Contact person", width: 170 },
    { key: "method_used", header: "Method used", width: 160 },
    {
      key: "date_of_engagement",
      header: "Date of engagement",
      type: "date",
      width: 160,
    },
    { key: "requested_resource", header: "Requested resource", width: 180 },
    {
      key: "progress_status",
      header: "Progress",
      type: "select",
      width: 140,
      options: of(sets, "progress_status"),
    },
    { key: "actual_contribution", header: "Actual contribution", width: 170 },
    { key: "use_of_resource", header: "Use of resource", width: 170 },
    { key: "impact_result", header: "Impact/result", width: 170 },
    { key: "follow_up_action", header: "Follow-up action", width: 170 },
    { key: "responsible_person", header: "Responsible person", width: 180 },
    { key: "notes", header: "Notes", width: 160 },
  ];
}
