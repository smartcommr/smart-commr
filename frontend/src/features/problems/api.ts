import { api } from "@/lib/api/client";
import { downloadBinary } from "@/lib/api/download";

export interface TreeNode {
  text: string;
  children?: { text: string }[];
}

export interface ProblemTree {
  id: string;
  community: string;
  core_problem: string;
  causes: TreeNode[];
  effects: TreeNode[];
  created_at: string;
  from_mobile: boolean;
}

export interface ProblemAnalysisRow {
  stakeholder_name?: string;
  reported_problem: string;
  root_causes?: string;
  consequences?: string;
  category?: string;
  priority_level?: string;
  proposed_action?: string;
  responsible_persons?: string;
  timeline?: string;
}

export interface ProblemAnalysis {
  id: string;
  community: string;
  completed_by: string;
  rows: ProblemAnalysisRow[];
  created_at: string;
  from_mobile: boolean;
}

export interface ResourceItem {
  id: string;
  resource_type_name: string;
  available: boolean;
  description: string;
  status: string;
  location: string;
  owned_managed_by: string;
  utilization_plan: string;
}

export const listResources = (communityId: string, filters: { status?: string; available?: string; search?: string } = {}) => {
  const qs = new URLSearchParams(Object.entries(filters).filter(([, v]) => v) as [string, string][]).toString();
  return api<ResourceItem[]>(`/communities/${communityId}/resources${qs ? `?${qs}` : ""}`);
};

export const listProblemTrees = (communityId: string) => api<ProblemTree[]>(`/communities/${communityId}/problem-trees`);
export const listProblemAnalyses = (communityId: string, filters: { category?: string; priority?: string } = {}) => {
  const qs = new URLSearchParams(Object.entries(filters).filter(([, v]) => v) as [string, string][]).toString();
  return api<ProblemAnalysis[]>(`/communities/${communityId}/problem-analyses${qs ? `?${qs}` : ""}`);
};

export const downloadTree = (treeId: string, format: "png" | "pdf") =>
  downloadBinary(`/problem-trees/${treeId}/export?format=${format}`, `problem-tree.${format}`);
