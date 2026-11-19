// Quadrant metadata for MOB-06. The stakeholder *vocabularies* are not here any
// more: `influence_level`, `interest_level`, `sex` and `engagement_strategy` are all
// option lists, read through `useOptionItems` (W-SYS-013).
//
// The note that used to sit where `AGE_CATEGORIES` was is now the rule rather than
// the exception: a copy here said "18-24" while the list said "18_24_years", and the
// two only met when a handset's answer reached the column — as a 500 on approval.
// `engagement_strategy` had drifted the same way (`awareness` for
// `awareness_sensitization`); its old spellings survive as retired items so stored
// rows still resolve a label.
//
// `influence_level`, `interest_level` and `sex` are `closed` lists server-side, so
// their *codes* cannot change — QuadrantService and the GESI counts depend on them.
// Reading them from refdata anyway means an admin's *relabel*, which is allowed,
// shows up, and this file cannot drift from the database.

export interface Option {
  value: string;
  label: string;
}

export interface QuadrantMeta {
  key: string;
  label: string;
  /** grid position: influence (row) × interest (col) */
  influence: "high" | "low";
  interest: "high" | "low";
  hint: string;
}

// Influence is the vertical axis (high on top); interest is horizontal (high on right).
export const QUADRANTS: QuadrantMeta[] = [
  { key: "q2_keep_satisfied", label: "Keep Satisfied", influence: "high", interest: "low", hint: "High influence · Low interest" },
  { key: "q1_key_players", label: "Key Players", influence: "high", interest: "high", hint: "High influence · High interest" },
  { key: "q4_monitor", label: "Monitor", influence: "low", interest: "low", hint: "Low influence · Low interest" },
  { key: "q3_keep_informed", label: "Keep Informed", influence: "low", interest: "high", hint: "Low influence · High interest" },
];

export const REASON_PROMPTS: Record<string, string> = {
  q1_key_players: "Why they are key",
  q2_keep_satisfied: "Why influential",
  q3_keep_informed: "Why interested",
  q4_monitor: "Observations",
};

export const labelOf = (options: Option[], code: string): string => options.find((o) => o.value === code)?.label ?? code;
