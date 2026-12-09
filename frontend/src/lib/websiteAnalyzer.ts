import { API_BASE_URL } from "@/lib/health";
import type { TaskDetailResponse } from "@/lib/tasks";

export type ConfidenceLevel = "high" | "medium" | "low";
export type FindingBasis = "observed" | "inferred";
export type ExtractionCompleteness = "complete" | "partial" | "empty";
export type AiAnalysisStatus = "completed" | "unavailable" | "error";

export interface EvidenceFinding {
  finding: string;
  evidence: string | null;
  confidence: ConfidenceLevel;
  basis: FindingBasis;
}

export interface WebLinkInfo {
  text: string;
  url: string;
}

export interface ExtractedWebData {
  requested_url: string;
  final_url: string;
  http_status: number;
  page_title: string | null;
  meta_description: string | null;
  meta_keywords: string[];
  canonical_url: string | null;
  og_title: string | null;
  og_description: string | null;
  headings: {
    h1: string[];
    h2: string[];
    h3: string[];
  };
  readable_text: string;
  navigation_links: WebLinkInfo[];
  internal_links: WebLinkInfo[];
  external_links: WebLinkInfo[];
  image_alts: string[];
  technology_indicators: string[];
  extraction_truncated: boolean;
  raw_char_count: number;
  extracted_at: string;
  content_length: number;
  untrusted_data_notice: string;
}

export interface WebsiteSeoMetrics {
  seo_title: string | null;
  meta_description: string | null;
  canonical_url: string | null;
  h1_headings: string[];
  h2_headings: string[];
  h3_headings: string[];
  h1_count: number;
  h2_count: number;
  h3_count: number;
  missing_title: boolean;
  missing_description: boolean;
  missing_h1: boolean;
  multiple_h1: boolean;
  image_alt_count: number;
}

export interface WebsiteAiAnalysis {
  website_identity: {
    website_name: EvidenceFinding | null;
    organization_or_brand: EvidenceFinding | null;
    website_category: EvidenceFinding | null;
    primary_purpose: EvidenceFinding | null;
    target_audience: EvidenceFinding | null;
  };
  products_and_services: {
    products: EvidenceFinding[];
    services: EvidenceFinding[];
    main_offerings: EvidenceFinding[];
    pricing_info: EvidenceFinding[];
  };
  company_information: {
    about: EvidenceFinding | null;
    contact_info: EvidenceFinding[];
    address: EvidenceFinding[];
    social_links: EvidenceFinding[];
  };
  website_structure: {
    main_navigation: EvidenceFinding[];
    important_internal_pages: EvidenceFinding[];
    main_content_sections: EvidenceFinding[];
  };
  seo_observations: EvidenceFinding[];
  technology_and_integrations: {
    confirmed_evidence: EvidenceFinding[];
    possible_indicators: EvidenceFinding[];
  };
  overall_analysis: {
    short_summary: EvidenceFinding | null;
    main_strengths: EvidenceFinding[];
    missing_or_unclear: EvidenceFinding[];
    key_observations: EvidenceFinding[];
  };
  scope_disclosure: string;
}

export interface WebsiteAnalysisReport {
  analysis_id: string;
  task_id: string;
  requested_url: string;
  final_url: string;
  http_status: number;
  model_used: string;
  extraction_completeness: ExtractionCompleteness;
  ai_analysis_status: AiAnalysisStatus;
  ai_error: string | null;
  analysis_partial: boolean;
  truncation_disclosure: string | null;
  extracted_data: ExtractedWebData;
  seo_metrics: WebsiteSeoMetrics;
  ai_analysis: WebsiteAiAnalysis | null;
  created_at: string;
}

export interface WebsiteAnalysisSummaryItem {
  analysis_id: string;
  task_id: string;
  requested_url: string;
  final_url: string;
  http_status: number;
  page_title: string | null;
  model_used: string;
  extraction_completeness: ExtractionCompleteness;
  ai_analysis_status: AiAnalysisStatus;
  analysis_partial: boolean;
  created_at: string;
}

export interface WebsiteExecuteResponse {
  task_detail: TaskDetailResponse;
  report: WebsiteAnalysisReport | null;
}

async function parseWebsiteError(response: Response, fallback: string): Promise<string> {
  try {
    const body = (await response.json()) as { detail?: unknown };
    if (typeof body.detail === "string" && body.detail.trim()) {
      return body.detail;
    }
  } catch {
    // Ignore non-JSON body.
  }
  return fallback;
}

export async function planWebsiteAnalysis(url: string): Promise<TaskDetailResponse> {
  const response = await fetch(`${API_BASE_URL}/api/website-analyzer/plan`, {
    method: "POST",
    headers: {
      "Content-Type": "application/json",
      Accept: "application/json",
    },
    body: JSON.stringify({ url }),
    signal: AbortSignal.timeout(10000),
  });
  if (!response.ok) {
    throw new Error(
      await parseWebsiteError(
        response,
        `Failed to create website plan (HTTP ${response.status})`
      )
    );
  }
  return (await response.json()) as TaskDetailResponse;
}

export async function executeWebsiteAnalysisTask(
  taskId: string,
  planVersion: number,
  planHash: string
): Promise<WebsiteExecuteResponse> {
  const response = await fetch(
    `${API_BASE_URL}/api/website-analyzer/tasks/${encodeURIComponent(taskId)}/execute`,
    {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
        Accept: "application/json",
      },
      body: JSON.stringify({
        plan_version: planVersion,
        plan_hash: planHash,
      }),
      signal: AbortSignal.timeout(180000),
    }
  );
  if (!response.ok) {
    throw new Error(
      await parseWebsiteError(
        response,
        `Website execution failed (HTTP ${response.status})`
      )
    );
  }
  return (await response.json()) as WebsiteExecuteResponse;
}

export async function listWebsiteAnalyses(): Promise<WebsiteAnalysisSummaryItem[]> {
  const response = await fetch(`${API_BASE_URL}/api/website-analyzer/analyses`, {
    method: "GET",
    headers: { Accept: "application/json" },
    cache: "no-store",
    signal: AbortSignal.timeout(5000),
  });
  if (!response.ok) {
    throw new Error(
      await parseWebsiteError(
        response,
        `Failed to load saved analyses (HTTP ${response.status})`
      )
    );
  }
  const data = (await response.json()) as { analyses: WebsiteAnalysisSummaryItem[] };
  return data.analyses;
}

export async function getWebsiteAnalysis(
  analysisId: string
): Promise<WebsiteAnalysisReport> {
  const response = await fetch(
    `${API_BASE_URL}/api/website-analyzer/analyses/${encodeURIComponent(analysisId)}`,
    {
      method: "GET",
      headers: { Accept: "application/json" },
      cache: "no-store",
      signal: AbortSignal.timeout(5000),
    }
  );
  if (!response.ok) {
    throw new Error(
      await parseWebsiteError(
        response,
        `Failed to load report (HTTP ${response.status})`
      )
    );
  }
  return (await response.json()) as WebsiteAnalysisReport;
}
