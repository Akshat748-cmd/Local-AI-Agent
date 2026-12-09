export const FIXED_LOCATION = "Jaipur, Rajasthan, India" as const;

export type RankStatus = "success" | "not_found" | "blocked";
export type PageStatus = "captured" | "blocked";

export interface SerpPageFormDraft {
  id: string;
  pageNumber: number | null;
  status: PageStatus;
  rawUrlsText: string;
}

export interface SerpPageInputPayload {
  page_number: number;
  status: PageStatus;
  result_urls: string[];
}

export interface RankCheckRequestPayload {
  website_url: string;
  target_keyword: string;
  location: typeof FIXED_LOCATION;
  pages: SerpPageInputPayload[];
}

export interface PageEvaluationSummary {
  page_number: number;
  status: PageStatus;
  url_count: number;
  start_position: number | null;
  matched_indices: number[];
}

export interface RankCheckResponse {
  status: RankStatus;
  website_url: string;
  normalized_target_host: string;
  target_keyword: string;
  location: typeof FIXED_LOCATION;
  matched: boolean;
  matching_url: string | null;
  matched_page: number | null;
  position_on_page: number | null;
  absolute_position: number | null;
  absolute_position_known: boolean;
  prior_blocked_pages: number[];
  missing_prior_pages: number[];
  total_pages_submitted: number;
  total_urls_evaluated: number;
  explanation: string;
  manual_capture_disclaimer: string;
  page_summaries: PageEvaluationSummary[];
}

export interface HealthResponse {
  status: "ok";
  service: "google-ranking-checker";
  fixed_location: typeof FIXED_LOCATION;
}

export interface SessionCheckEntry {
  id: string;
  title: string;
  dateLabel: string;
  checkedAt: string;
  websiteUrl: string;
  targetKeyword: string;
  pages: SerpPageFormDraft[];
  result: RankCheckResponse;
  messages: ChatMessage[];
}

export type RunState =
  | "queued"
  | "running"
  | "completed"
  | "blocked"
  | "cancelled"
  | "error";

export type ScreenshotKind = "page" | "match_viewport" | "blocked";

export interface AutoRankCheckRequestPayload {
  website_url: string;
  target_keyword: string;
  location: typeof FIXED_LOCATION;
  max_pages: number;
}

export interface ProgressStepSummary {
  timestamp: string;
  stage: string;
  message: string;
  page_number: number | null;
}

export interface ScreenshotEvidence {
  filename: string;
  kind: ScreenshotKind;
  page_number: number;
  url: string;
  captured_at: string;
}

export interface AutoRankRunStatus {
  run_id: string;
  state: RunState;
  search_engine?: string;
  browser_name: string;
  headless: boolean;
  website_url: string;
  target_keyword: string;
  location: typeof FIXED_LOCATION;
  market_params?: Record<string, string>;
  location_notice?: string;
  search_url?: string | null;
  matched_title?: string | null;
  max_pages: number;
  current_page: number;
  pages_scanned: number;
  current_message: string;
  started_at: string;
  updated_at: string;
  completed_at: string | null;
  blocked_reason: string | null;
  error_detail: string | null;
  terms_notice: string;
  progress_events: ProgressStepSummary[];
  screenshots: ScreenshotEvidence[];
  result: RankCheckResponse | null;
}

export type ConversationStep =
  | "awaiting_website"
  | "awaiting_keyword"
  | "ready_to_search"
  | "auto_running"
  | "awaiting_urls"
  | "confirm_or_add_page"
  | "submitting"
  | "completed";

export interface ChatMessage {
  id: string;
  role: "assistant" | "user";
  text: string;
  result?: RankCheckResponse;
  matchedTitle?: string | null;
  locationNotice?: string | null;
  searchEngine?: string | null;
  searchUrl?: string | null;
  screenshots?: ScreenshotEvidence[];
  completedAt?: string | null;
  termsNotice?: string | null;
  isError?: boolean;
}
