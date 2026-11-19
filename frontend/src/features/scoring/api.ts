import { api } from "@/lib/api/client";

export type Weights = Record<string, Record<string, number>>;

export interface WeightSet {
  version: number;
  label: string;
  weights: Weights;
  notes: string;
  created_at: string;
}

export interface WeightSetList {
  current_version: number;
  versions: WeightSet[];
}

export interface ScoreResult {
  sector_scores: Record<string, number>;
  max_possible: Record<string, number>;
  normalized: Record<string, number>;
  suggested_ranking: string[];
  breakdown: Record<string, { indicator: string; weight: number; deficit: number; contribution: number }[]>;
}

export const listWeightSets = () => api<WeightSetList>("/scoring/weightsets");

export const createWeightSet = (weights: Weights, label: string, notes = "") =>
  api<WeightSet>("/scoring/weightsets", { method: "POST", body: JSON.stringify({ weights, label, notes }) });

export const previewScore = (sections: Record<string, unknown>, weights?: Weights) =>
  api<ScoreResult>("/scoring/preview", { method: "POST", body: JSON.stringify({ sections, ...(weights ? { weights } : {}) }) });
