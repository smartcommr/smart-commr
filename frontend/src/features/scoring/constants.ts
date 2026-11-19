// Display labels for the scoring settings editor + needs views. Mirrors
// mobilization/scoring.py sector + indicator keys.

export const SECTOR_LABELS: Record<string, string> = {
  health: "Health",
  wash: "WASH",
  education: "Education",
  livelihood: "Livelihood",
  protection: "Protection",
};

export const INDICATOR_LABELS: Record<string, string> = {
  hf_available: "Health facility available",
  hf_functional: "Health facility functional",
  health_workers_available: "Health workers available",
  access_to_services: "Access to services",
  common_diseases: "Common diseases (≥3)",
  safe_water_available: "Safe water available",
  sanitation_status: "Sanitation status",
  water_reliability: "Water reliability",
  waste_disposal_ok: "Waste disposal",
  water_sources: "Improved water source",
  schools_available: "Schools available",
  school_status: "School status",
  teachers_available: "Teachers available",
  learning_resources: "Learning resources",
  food_available: "Food available",
  roads_markets_access: "Roads / markets access",
  vulnerable_households: "Vulnerable households (>10%)",
  economic_activities: "Unemployment",
  child_protection_concerns: "Child protection concerns",
  gbv_present: "GBV present",
  protection_mechanisms: "Protection mechanisms",
  rights_awareness: "Rights awareness",
  safety_security: "Safety & security",
};

export const indicatorLabel = (code: string) => INDICATOR_LABELS[code] ?? code;
export const sectorLabel = (code: string) => SECTOR_LABELS[code] ?? code;

// Representative sample assessment (mixed deficits) for the live weight preview.
export const SAMPLE_SECTIONS: Record<string, unknown> = {
  estimated_population: 1000,
  hf_available: "yes",
  hf_functional: "non_functional",
  health_workers_available: "no",
  access_to_services: "no",
  common_diseases: ["malaria", "cholera", "measles"],
  safe_water_available: "no",
  sanitation_status: "unimproved",
  water_reliability: "unreliable",
  waste_disposal_ok: "no",
  water_sources: ["unprotected_well", "surface"],
  schools_available: "yes",
  school_status: ["functional", "non_functional"],
  teachers_available: "no",
  learning_resources: "no",
  food_available: "no",
  roads_markets_access: "no",
  vulnerable_households: 300,
  economic_activities: ["unemployed"],
  child_protection_concerns: "yes",
  gbv_present: "no",
  protection_mechanisms: "no",
  rights_awareness: "no",
  safety_security: "yes",
};
