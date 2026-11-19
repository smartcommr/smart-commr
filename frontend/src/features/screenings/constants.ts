// MOB-02's option sets are reference data, not constants: `useOptionSets` /
// `useOptionLabels` read them from refdata (W-SYS-013). They used to live here as
// seven hardcoded arrays, which is why an option an admin added never appeared on the
// screening form — and why `TRAININGS` said "M&E" where the seeded list says
// "Monitoring and Evaluation".
//
// The backend validates every code against the bound option list now, so a copy here
// could only ever be a way to send codes the server refuses.

export interface Option {
  value: string;
  label: string;
}

/** The lists MOB-02 binds — the argument to `useOptionSets` / `useOptionLabels`. */
export const SCREENING_OPTION_LISTS = [
  "experience_band",
  "qualifications",
  "disciplines",
  "trainings",
  "languages_spoken",
  "core_skills",
  "it_skills",
  "data_applications",
] as const;

export const labelOf = (options: Option[], code: string): string => options.find((o) => o.value === code)?.label ?? code;
