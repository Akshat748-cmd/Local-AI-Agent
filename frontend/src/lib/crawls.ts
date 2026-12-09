import { API_BASE_URL } from "@/lib/health";
import type { ExtractedWebData, WebsiteSeoMetrics } from "@/lib/websiteAnalyzer";

export type CrawlStatus =
  | "queued"
  | "running"
  | "completed"
  | "failed"
  | "cancelled"
  | "interrupted";

export type CrawlPageStatus =
  | "success"
  | "failed"
  | "skipped"
  | "duplicate"
  | "unchanged";

export type CrawlMode = "full" | "changed_only";

export interface CrawlTimings {
  total_seconds: number;
  wait_seconds: number;
  fetch_seconds: number;
  parse_seconds: number;
  db_write_seconds: number;
  pages_per_minute: number;
  throttle_events: number;
  http_429_count: number;
  http_503_count: number;
}

export interface SummaryContactItem {
  value: string;
  label: string | null;
  source_url: string;
}

export interface SummaryAddressItem {
  value: string;
  source_url: string;
}

export interface SummarySocialItem {
  platform: string;
  url: string;
  source_url: string;
}

export interface ImportantPageItem {
  page_type: string;
  url: string;
  title: string | null;
}

export interface CrawlSiteSummary {
  emails: SummaryContactItem[];
  phones: SummaryContactItem[];
  addresses: SummaryAddressItem[];
  social_profiles: SummarySocialItem[];
  important_pages: Record<string, ImportantPageItem[]>;
  logo_url: string | null;
}

export interface CrawlSessionDetail {
  crawl_id: string;
  project_id: string;
  seed_url: string;
  root_domain: string;
  status: CrawlStatus | string;
  max_pages: number;
  max_depth: number;
  crawl_mode?: CrawlMode | string;
  current_concurrency?: number;
  use_sitemap: boolean;
  sitemap_found: boolean;
  urls_discovered: number;
  pages_crawled: number;
  pages_failed: number;
  pages_skipped: number;
  pages_unchanged?: number;
  total_bytes_fetched: number;
  summary: CrawlSiteSummary | null;
  timings?: CrawlTimings | null;
  error: string | null;
  started_at: string;
  completed_at: string | null;
}

export interface CrawlPageListItem {
  page_id: string;
  crawl_id: string;
  project_id: string;
  requested_url: string;
  canonical_url: string;
  final_url: string | null;
  depth: number;
  discovery_source: string;
  http_status: number | null;
  fetch_status: CrawlPageStatus | string;
  error: string | null;
  page_title: string | null;
  meta_description: string | null;
  word_count: number;
  language: string | null;
  fetched_at: string;
}

export interface CrawlPageListResponse {
  pages: CrawlPageListItem[];
  total: number;
}

export interface StructuredIntelligencePayload {
  business_data?: {
    organization_name?: string | null;
    website_name?: string | null;
    description?: string | null;
    website_url?: string | null;
    schema_types_found?: string[];
    breadcrumbs?: string[][];
    addresses?: Array<{ formatted: string }>;
    products_and_services?: Array<{
      item_type: string;
      name: string;
      description?: string | null;
      price?: string | null;
      price_currency?: string | null;
      url?: string | null;
    }>;
  };
  contacts?: Array<{
    contact_type: string;
    value: string;
    label?: string | null;
  }>;
  social_profiles?: Array<{
    platform: string;
    url: string;
  }>;
  brand_assets?: Array<{
    asset_type: string;
    value: string;
  }>;
}

export interface CrawlExtractedData extends ExtractedWebData {
  headings: {
    h1: string[];
    h2: string[];
    h3: string[];
    h4?: string[];
    h5?: string[];
    h6?: string[];
  };
  structured_intelligence?: StructuredIntelligencePayload | null;
}

export interface CrawlPageDetail extends CrawlPageListItem {
  page_text: string | null;
  extracted_data: CrawlExtractedData | null;
  seo_metrics: WebsiteSeoMetrics | null;
  content_hash: string | null;
}

async function parseCrawlError(
  response: Response,
  fallback: string
): Promise<string> {
  try {
    const body = (await response.json()) as { detail?: unknown };
    if (typeof body.detail === "string" && body.detail.trim()) {
      return body.detail.trim();
    }
  } catch {
    // Ignore non-JSON body.
  }
  return fallback;
}

export async function startProjectCrawl(
  projectId: string,
  maxPages: number,
  maxDepth: number,
  mode: CrawlMode = "full"
): Promise<CrawlSessionDetail> {
  const response = await fetch(
    `${API_BASE_URL}/api/projects/${encodeURIComponent(projectId)}/crawls`,
    {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
        Accept: "application/json",
      },
      body: JSON.stringify({
        max_pages: maxPages,
        max_depth: maxDepth,
        mode,
      }),
      signal: AbortSignal.timeout(10000),
    }
  );
  if (!response.ok) {
    throw new Error(
      await parseCrawlError(
        response,
        `Failed to start crawl (HTTP ${response.status})`
      )
    );
  }
  return (await response.json()) as CrawlSessionDetail;
}

export async function listProjectCrawls(
  projectId: string
): Promise<CrawlSessionDetail[]> {
  const response = await fetch(
    `${API_BASE_URL}/api/projects/${encodeURIComponent(projectId)}/crawls`,
    {
      method: "GET",
      headers: { Accept: "application/json" },
      cache: "no-store",
      signal: AbortSignal.timeout(5000),
    }
  );
  if (!response.ok) {
    throw new Error(
      await parseCrawlError(
        response,
        `Failed to load crawl history (HTTP ${response.status})`
      )
    );
  }
  const data = (await response.json()) as { crawls: CrawlSessionDetail[] };
  return data.crawls;
}

export async function getProjectCrawl(
  projectId: string,
  crawlId: string
): Promise<CrawlSessionDetail> {
  const response = await fetch(
    `${API_BASE_URL}/api/projects/${encodeURIComponent(projectId)}/crawls/${encodeURIComponent(crawlId)}`,
    {
      method: "GET",
      headers: { Accept: "application/json" },
      cache: "no-store",
      signal: AbortSignal.timeout(5000),
    }
  );
  if (!response.ok) {
    throw new Error(
      await parseCrawlError(
        response,
        `Failed to load crawl session (HTTP ${response.status})`
      )
    );
  }
  return (await response.json()) as CrawlSessionDetail;
}

export async function cancelProjectCrawl(
  projectId: string,
  crawlId: string
): Promise<CrawlSessionDetail> {
  const response = await fetch(
    `${API_BASE_URL}/api/projects/${encodeURIComponent(projectId)}/crawls/${encodeURIComponent(crawlId)}/cancel`,
    {
      method: "POST",
      headers: { Accept: "application/json" },
      signal: AbortSignal.timeout(10000),
    }
  );
  if (!response.ok) {
    throw new Error(
      await parseCrawlError(
        response,
        `Failed to cancel crawl (HTTP ${response.status})`
      )
    );
  }
  return (await response.json()) as CrawlSessionDetail;
}

export async function listCrawlPages(
  projectId: string,
  crawlId: string,
  status?: CrawlPageStatus,
  limit = 100,
  offset = 0
): Promise<CrawlPageListResponse> {
  const params = new URLSearchParams();
  if (status) params.set("status", status);
  params.set("limit", String(limit));
  params.set("offset", String(offset));

  const response = await fetch(
    `${API_BASE_URL}/api/projects/${encodeURIComponent(projectId)}/crawls/${encodeURIComponent(crawlId)}/pages?${params.toString()}`,
    {
      method: "GET",
      headers: { Accept: "application/json" },
      cache: "no-store",
      signal: AbortSignal.timeout(5000),
    }
  );
  if (!response.ok) {
    throw new Error(
      await parseCrawlError(
        response,
        `Failed to load crawled pages (HTTP ${response.status})`
      )
    );
  }
  return (await response.json()) as CrawlPageListResponse;
}

export async function getCrawlPageDetail(
  projectId: string,
  pageId: string
): Promise<CrawlPageDetail> {
  const response = await fetch(
    `${API_BASE_URL}/api/projects/${encodeURIComponent(projectId)}/pages/${encodeURIComponent(pageId)}`,
    {
      method: "GET",
      headers: { Accept: "application/json" },
      cache: "no-store",
      signal: AbortSignal.timeout(5000),
    }
  );
  if (!response.ok) {
    throw new Error(
      await parseCrawlError(
        response,
        `Failed to load page detail (HTTP ${response.status})`
      )
    );
  }
  return (await response.json()) as CrawlPageDetail;
}
