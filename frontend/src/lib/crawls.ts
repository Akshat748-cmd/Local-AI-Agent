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
  | "unchanged"
  | "canonical_duplicate";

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
  workers?: number;
  post_process_seconds?: number;
}

export interface BrokenLinkItem {
  url: string;
  http_status: number | null;
  error: string | null;
  source_pages: string[];
}

export interface LinkedPageItem {
  url: string;
  title: string | null;
  inlinks: number;
}

export interface CrawlLinksSummary {
  internal_links_total: number;
  external_links_total: number;
  targets_checked: number;
  broken_links_count: number;
  broken_links: BrokenLinkItem[];
  orphan_pages_count: number;
  orphan_pages: string[];
  top_linked_pages: LinkedPageItem[];
  pages_without_internal_links: string[];
  coverage_note: string | null;
}

export interface PageImageItem {
  src: string;
  alt: string | null;
  width: number | null;
  height: number | null;
  in_main_content: boolean;
  is_logo: boolean;
  source_page_type: string | null;
}

export type CrawlExportFormat = "csv" | "json";
export type CrawlExportWhat = "pages" | "links" | "images";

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
  links_summary?: CrawlLinksSummary | null;
  status_counts?: Record<string, number> | null;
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
  main_word_count?: number;
  inlinks_count?: number;
  outlinks_count?: number;
  noindex?: boolean;
  nofollow?: boolean;
  canonical_url_declared?: string | null;
  language: string | null;
  fetched_at: string;
}

export interface CrawlPageListResponse {
  pages: CrawlPageListItem[];
  total: number;
  limit?: number;
  offset?: number;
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
  main_text?: string | null;
  robots_meta?: string | null;
  images?: PageImageItem[];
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
  offset = 0,
  query?: string
): Promise<CrawlPageListResponse> {
  const params = new URLSearchParams();
  if (status) params.set("status", status);
  if (query && query.trim()) params.set("q", query.trim());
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

export function crawlExportUrl(
  projectId: string,
  crawlId: string,
  format: CrawlExportFormat,
  what: CrawlExportWhat
): string {
  const params = new URLSearchParams({ format, what });
  return `${API_BASE_URL}/api/projects/${encodeURIComponent(projectId)}/crawls/${encodeURIComponent(crawlId)}/export?${params.toString()}`;
}

export interface BrandColourItem {
  hex: string;
  count: number;
  score: number;
  found_in: string[];
}

export interface BrandFontItem {
  family: string;
  count: number;
  google_font: boolean;
}

export interface BrandKit {
  logo_url: string | null;
  favicon_url: string | null;
  apple_touch_icon_url: string | null;
  theme_color: string | null;
  brand_colours: BrandColourItem[];
  neutral_colours: BrandColourItem[];
  fonts: BrandFontItem[];
  pages_analyzed: number;
  pages_with_inline_styles: number;
  confidence_note: string;
}

export interface TechDetection {
  name: string;
  category: "cms" | "analytics" | "ads" | "engagement" | string;
  evidence: string;
  evidence_source: string;
  pages: string[];
  ids: string[];
}

export interface TechInsight {
  level: "high" | "medium" | "low" | "info" | string;
  text: string;
}

export interface TechReport {
  detections: TechDetection[];
  insights: TechInsight[];
  pages_analyzed: number;
  note: string;
}

export interface SiteKeyword {
  phrase: string;
  key: string;
  score: number;
  pages_count: number;
  pages: string[];
  found_in: string[];
  search_volume: number | null;
}

export interface PageKeywords {
  url: string;
  title: string | null;
  keywords: Array<{ phrase: string; score: number; search_volume: number | null }>;
  primary_keyword: string | null;
}

export interface KeywordTopic {
  name: string;
  keywords: string[];
  pages_count: number;
  pages: string[];
}

export interface KeywordMap {
  site_keywords: SiteKeyword[];
  page_keywords: PageKeywords[];
  topics: KeywordTopic[];
  local_terms: Array<{ phrase: string; place: string; pages_count: number }>;
  cannibalisation: Array<{ keyword: string; pages: string[] }>;
  pages_analyzed: number;
  search_volume_connected: boolean;
  search_volume_note: string;
}

async function getCrawlJson<T>(
  projectId: string,
  crawlId: string,
  suffix: string,
  label: string
): Promise<T> {
  const response = await fetch(
    `${API_BASE_URL}/api/projects/${encodeURIComponent(projectId)}/crawls/${encodeURIComponent(crawlId)}/${suffix}`,
    {
      method: "GET",
      headers: { Accept: "application/json" },
      cache: "no-store",
      signal: AbortSignal.timeout(10000),
    }
  );
  if (!response.ok) {
    throw new Error(
      await parseCrawlError(response, `Failed to load ${label} (HTTP ${response.status})`)
    );
  }
  return (await response.json()) as T;
}

export function getCrawlBrandKit(projectId: string, crawlId: string): Promise<BrandKit> {
  return getCrawlJson<BrandKit>(projectId, crawlId, "brand-kit", "brand kit");
}

export function getCrawlTech(projectId: string, crawlId: string): Promise<TechReport> {
  return getCrawlJson<TechReport>(projectId, crawlId, "tech", "tech report");
}

export function getCrawlKeywords(projectId: string, crawlId: string): Promise<KeywordMap> {
  return getCrawlJson<KeywordMap>(projectId, crawlId, "keywords", "keyword map");
}

export async function analyzeCrawl(
  projectId: string,
  crawlId: string
): Promise<{ brand_kit: BrandKit; tech: TechReport; keywords: KeywordMap }> {
  const response = await fetch(
    `${API_BASE_URL}/api/projects/${encodeURIComponent(projectId)}/crawls/${encodeURIComponent(crawlId)}/analyze`,
    {
      method: "POST",
      headers: { Accept: "application/json" },
      signal: AbortSignal.timeout(60000),
    }
  );
  if (!response.ok) {
    throw new Error(
      await parseCrawlError(response, `Failed to analyze crawl (HTTP ${response.status})`)
    );
  }
  return (await response.json()) as { brand_kit: BrandKit; tech: TechReport; keywords: KeywordMap };
}
