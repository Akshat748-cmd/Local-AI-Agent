"use client";

import { useCallback, useEffect, useState, type FormEvent } from "react";
import Link from "next/link";
import {
  AlertCircle,
  ArrowLeft,
  ExternalLink,
  FileText,
  Globe,
  History,
  Loader2,
  Mail,
  MapPin,
  Phone,
  Play,
  RefreshCw,
  Share2,
  X,
  XCircle,
} from "lucide-react";
import {
  cancelProjectCrawl,
  getCrawlPageDetail,
  getProjectCrawl,
  listCrawlPages,
  listProjectCrawls,
  startProjectCrawl,
  type CrawlMode,
  type CrawlPageDetail,
  type CrawlPageListItem,
  type CrawlPageStatus,
  type CrawlSessionDetail,
} from "@/lib/crawls";
import { getProject, updateProject, type ProjectRecord } from "@/lib/projects";

function isActiveCrawlStatus(status: string): boolean {
  return status === "queued" || status === "running";
}

function formatDurationSeconds(seconds: number): string {
  if (!Number.isFinite(seconds) || seconds < 0) return "—";
  if (seconds < 60) return `${Math.round(seconds)}s`;
  const mins = Math.floor(seconds / 60);
  const secs = Math.round(seconds % 60);
  return `${mins}m ${secs}s`;
}

function computeLivePagesPerMinute(crawl: CrawlSessionDetail): number {
  if (crawl.timings && crawl.timings.pages_per_minute > 0) {
    return crawl.timings.pages_per_minute;
  }
  const processed = crawl.pages_crawled + (crawl.pages_unchanged ?? 0);
  if (processed <= 0) return 0;
  const startedMs = new Date(crawl.started_at).getTime();
  if (Number.isNaN(startedMs)) return 0;
  const endMs = crawl.completed_at
    ? new Date(crawl.completed_at).getTime()
    : Date.now();
  const elapsedSec = Math.max(1, (endMs - startedMs) / 1000);
  return (processed / elapsedSec) * 60;
}

function formatPlatformName(platform: string): string {
  if (platform === "x_twitter") return "X / Twitter";
  return platform;
}

function formatDateTime(iso: string | null): string {
  if (!iso) return "—";
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return iso;
  return d.toLocaleString(undefined, {
    month: "short",
    day: "numeric",
    hour: "2-digit",
    minute: "2-digit",
  });
}

function statusPillClasses(status: string): string {
  switch (status) {
    case "completed":
    case "success":
      return "border-[#22C55E]/25 bg-[#22C55E]/10 text-[#22C55E]";
    case "unchanged":
      return "border-[#38BDF8]/30 bg-[#38BDF8]/10 text-[#38BDF8]";
    case "running":
    case "queued":
      return "border-[#7047EB]/30 bg-[var(--accent-light)] text-[var(--accent-bright)]";
    case "failed":
    case "interrupted":
      return "border-[#EF4444]/30 bg-[#EF4444]/10 text-[#EF4444]";
    case "cancelled":
    case "skipped":
    case "duplicate":
      return "border-[#F59E0B]/30 bg-[#F59E0B]/10 text-[#F59E0B]";
    default:
      return "border-[var(--border-subtle)] bg-[var(--bg-surface)] text-[var(--text-secondary)]";
  }
}

export function ProjectDetailWorkspace({ projectId }: { projectId: string }) {
  const [project, setProject] = useState<ProjectRecord | null>(null);
  const [crawls, setCrawls] = useState<CrawlSessionDetail[]>([]);
  const [selectedCrawl, setSelectedCrawl] = useState<CrawlSessionDetail | null>(null);
  const [pages, setPages] = useState<CrawlPageListItem[]>([]);
  const [totalPages, setTotalPages] = useState(0);
  const [pageStatusFilter, setPageStatusFilter] = useState<"all" | CrawlPageStatus>("all");

  const [maxPages, setMaxPages] = useState(25);
  const [maxDepth, setMaxDepth] = useState(3);
  const [crawlMode, setCrawlMode] = useState<CrawlMode>("full");
  const [isUpdatingOwnSite, setIsUpdatingOwnSite] = useState(false);

  const [isLoading, setIsLoading] = useState(true);
  const [isStarting, setIsStarting] = useState(false);
  const [isCancelling, setIsCancelling] = useState(false);
  const [isLoadingPages, setIsLoadingPages] = useState(false);
  const [errorMessage, setErrorMessage] = useState<string | null>(null);

  const [selectedPageDetail, setSelectedPageDetail] = useState<CrawlPageDetail | null>(null);
  const [isLoadingPageDetail, setIsLoadingPageDetail] = useState(false);

  const loadPagesForCrawl = useCallback(
    async (crawlId: string, filter: "all" | CrawlPageStatus) => {
      setIsLoadingPages(true);
      try {
        const res = await listCrawlPages(
          projectId,
          crawlId,
          filter === "all" ? undefined : filter,
          500,
          0
        );
        setPages(res.pages);
        setTotalPages(res.total);
      } catch (err) {
        setErrorMessage(
          err instanceof Error ? err.message : "Failed to load crawled pages."
        );
      } finally {
        setIsLoadingPages(false);
      }
    },
    [projectId]
  );

  const loadWorkspace = useCallback(async () => {
    setIsLoading(true);
    try {
      const [proj, history] = await Promise.all([
        getProject(projectId),
        listProjectCrawls(projectId),
      ]);
      setProject(proj);
      setCrawls(history);
      setErrorMessage(null);
      if (history.length > 0) {
        setSelectedCrawl((prev) => {
          if (prev) {
            const updated = history.find((c) => c.crawl_id === prev.crawl_id);
            if (updated) return updated;
          }
          return history[0];
        });
      } else {
        setSelectedCrawl(null);
      }
    } catch (err) {
      setErrorMessage(
        err instanceof Error ? err.message : "Failed to load project workspace."
      );
    } finally {
      setIsLoading(false);
    }
  }, [projectId]);

  useEffect(() => {
    void loadWorkspace();
  }, [loadWorkspace]);

  // Load pages whenever selectedCrawl or status filter changes
  useEffect(() => {
    if (!selectedCrawl) {
      setPages([]);
      setTotalPages(0);
      return;
    }
    void loadPagesForCrawl(selectedCrawl.crawl_id, pageStatusFilter);
  }, [selectedCrawl?.crawl_id, pageStatusFilter, loadPagesForCrawl]);

  // Poll every 2 seconds while selected crawl is running or queued
  useEffect(() => {
    if (!selectedCrawl || !isActiveCrawlStatus(selectedCrawl.status)) {
      return;
    }

    const timer = setInterval(() => {
      void (async () => {
        try {
          const latest = await getProjectCrawl(projectId, selectedCrawl.crawl_id);
          setSelectedCrawl(latest);
          setCrawls((prev) =>
            prev.map((item) =>
              item.crawl_id === latest.crawl_id ? latest : item
            )
          );
          await loadPagesForCrawl(latest.crawl_id, pageStatusFilter);
        } catch {
          // Keep polling quietly on transient errors
        }
      })();
    }, 2000);

    return () => clearInterval(timer);
  }, [
    projectId,
    selectedCrawl?.crawl_id,
    selectedCrawl?.status,
    pageStatusFilter,
    loadPagesForCrawl,
  ]);

  async function handleStartCrawl(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setErrorMessage(null);
    setIsStarting(true);
    try {
      const boundedPages = Math.min(500, Math.max(1, Number(maxPages) || 25));
      const boundedDepth = Math.min(5, Math.max(1, Number(maxDepth) || 3));
      const created = await startProjectCrawl(
        projectId,
        boundedPages,
        boundedDepth,
        crawlMode
      );
      setCrawls((prev) => [created, ...prev]);
      setSelectedCrawl(created);
      setSelectedPageDetail(null);
    } catch (err) {
      setErrorMessage(
        err instanceof Error ? err.message : "Failed to start crawl."
      );
    } finally {
      setIsStarting(false);
    }
  }

  async function handleCancelCrawl() {
    if (!selectedCrawl) return;
    setIsCancelling(true);
    setErrorMessage(null);
    try {
      const updated = await cancelProjectCrawl(projectId, selectedCrawl.crawl_id);
      setSelectedCrawl(updated);
      setCrawls((prev) =>
        prev.map((c) => (c.crawl_id === updated.crawl_id ? updated : c))
      );
    } catch (err) {
      setErrorMessage(
        err instanceof Error ? err.message : "Failed to cancel crawl."
      );
    } finally {
      setIsCancelling(false);
    }
  }

  async function handleSelectPage(pageId: string) {
    setIsLoadingPageDetail(true);
    try {
      const detail = await getCrawlPageDetail(projectId, pageId);
      setSelectedPageDetail(detail);
    } catch (err) {
      setErrorMessage(
        err instanceof Error ? err.message : "Failed to load page detail."
      );
    } finally {
      setIsLoadingPageDetail(false);
    }
  }

  async function handleToggleOwnSite(nextValue: boolean) {
    if (!project) return;
    setIsUpdatingOwnSite(true);
    setErrorMessage(null);
    try {
      const updated = await updateProject(project.project_id, {
        is_own_site: nextValue,
      });
      setProject(updated);
    } catch (err) {
      setErrorMessage(
        err instanceof Error ? err.message : "Failed to update Own site setting."
      );
    } finally {
      setIsUpdatingOwnSite(false);
    }
  }

  const activeCrawlRunning = crawls.some((c) => isActiveCrawlStatus(c.status));
  const summary = selectedCrawl?.summary ?? null;
  const livePpm = selectedCrawl ? computeLivePagesPerMinute(selectedCrawl) : 0;
  const remainingPages = selectedCrawl
    ? Math.max(
        0,
        selectedCrawl.max_pages -
          (selectedCrawl.pages_crawled + (selectedCrawl.pages_unchanged ?? 0))
      )
    : 0;
  const etaSeconds = livePpm > 0 ? (remainingPages / livePpm) * 60 : null;

  return (
    <div className="mx-auto max-w-6xl space-y-6">
      {/* Top Bar */}
      <div className="flex flex-wrap items-center justify-between gap-4">
        <div className="space-y-1">
          <Link
            href="/projects"
            className="inline-flex items-center gap-1.5 text-[12px] font-medium text-[var(--text-secondary)] hover:text-[var(--text-primary)]"
          >
            <ArrowLeft className="h-3.5 w-3.5" />
            Back to Projects
          </Link>
          <div className="flex flex-wrap items-center gap-2.5">
            <h2 className="text-[20px] font-semibold text-[var(--text-primary)]">
              {project ? project.name : "Project Crawler"}
            </h2>
            {project && (
              <span
                className={`rounded-full border px-2 py-0.5 text-[11px] font-medium capitalize ${
                  project.status === "active"
                    ? "border-[#22C55E]/25 bg-[#22C55E]/10 text-[#22C55E]"
                    : "border-[var(--border-subtle)] bg-[var(--bg-surface)] text-[var(--text-muted)]"
                }`}
              >
                {project.status}
              </span>
            )}
          </div>
          {project && (
            <p className="flex items-center gap-1.5 text-[12.5px] text-[var(--text-secondary)]">
              <Globe className="h-3.5 w-3.5 text-[var(--accent-bright)]" />
              <span>{project.website_url}</span>
            </p>
          )}
        </div>

        <button
          type="button"
          onClick={() => void loadWorkspace()}
          disabled={isLoading}
          className="inline-flex items-center gap-1.5 rounded-[10px] border border-[var(--border-subtle)] bg-[var(--bg-surface)] px-3 py-1.5 text-[12px] font-medium text-[var(--text-primary)] transition-colors hover:bg-[var(--bg-surface-hover)] disabled:opacity-50"
        >
          <RefreshCw className={`h-3.5 w-3.5 ${isLoading ? "animate-spin" : ""}`} />
          Refresh
        </button>
      </div>

      {errorMessage && (
        <div
          role="alert"
          className="flex items-start gap-2 rounded-xl border border-[#EF4444]/30 bg-[#EF4444]/10 px-4 py-3 text-[13px] text-[#EF4444]"
        >
          <AlertCircle className="mt-0.5 h-4 w-4 shrink-0" />
          <span>{errorMessage}</span>
        </div>
      )}

      {/* Crawl Launch Form */}
      <section className="rounded-2xl border border-[var(--border-subtle)] bg-[var(--bg-surface)] p-5 shadow-[var(--card-shadow)]">
        <div className="flex flex-wrap items-start justify-between gap-4">
          <div>
            <h3 className="text-[15px] font-semibold text-[var(--text-primary)]">
              Website Crawler
            </h3>
            <p className="mt-1 text-[12.5px] text-[var(--text-secondary)]">
              Collects HTML pages, metadata, headings, contacts, social profiles, and SEO signals locally without calling the LLM.
            </p>
          </div>

          {project && (
            <label className="flex max-w-sm cursor-pointer items-start gap-2.5 rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-subtle)] px-3.5 py-2.5">
              <input
                id="project-own-site-toggle"
                type="checkbox"
                checked={Boolean(project.is_own_site)}
                disabled={isUpdatingOwnSite || activeCrawlRunning}
                onChange={(e) => void handleToggleOwnSite(e.target.checked)}
                className="mt-0.5 h-4 w-4 rounded border-[var(--border-strong)] accent-[#7047EB]"
              />
              <div>
                <span className="block text-[12.5px] font-medium text-[var(--text-primary)]">
                  Own site
                </span>
                <span className="block text-[11px] leading-snug text-[var(--text-secondary)]">
                  Enable only for websites you own. It crawls faster and ignores crawl delays.
                </span>
              </div>
            </label>
          )}
        </div>

        <form
          onSubmit={handleStartCrawl}
          className="mt-4 flex flex-wrap items-end gap-4"
        >
          <div>
            <label
              htmlFor="crawl-max-pages"
              className="block text-[12px] font-medium text-[var(--text-secondary)]"
            >
              Max pages (1–500)
            </label>
            <input
              id="crawl-max-pages"
              type="number"
              min={1}
              max={500}
              value={maxPages}
              onChange={(e) => setMaxPages(Number(e.target.value))}
              className="mt-1.5 w-32 rounded-[10px] border border-[var(--border-subtle)] bg-[var(--bg-surface-subtle)] px-3 py-2 text-[13px] text-[var(--text-primary)] focus:border-[var(--accent-bright)] focus:outline-none"
            />
          </div>

          <div>
            <label
              htmlFor="crawl-max-depth"
              className="block text-[12px] font-medium text-[var(--text-secondary)]"
            >
              Max depth (1–5)
            </label>
            <input
              id="crawl-max-depth"
              type="number"
              min={1}
              max={5}
              value={maxDepth}
              onChange={(e) => setMaxDepth(Number(e.target.value))}
              className="mt-1.5 w-32 rounded-[10px] border border-[var(--border-subtle)] bg-[var(--bg-surface-subtle)] px-3 py-2 text-[13px] text-[var(--text-primary)] focus:border-[var(--accent-bright)] focus:outline-none"
            />
          </div>

          <div>
            <label
              htmlFor="crawl-mode-select"
              className="block text-[12px] font-medium text-[var(--text-secondary)]"
            >
              Crawl mode
            </label>
            <select
              id="crawl-mode-select"
              value={crawlMode}
              onChange={(e) => setCrawlMode(e.target.value as CrawlMode)}
              className="mt-1.5 rounded-[10px] border border-[var(--border-subtle)] bg-[var(--bg-surface-subtle)] px-3 py-2 text-[13px] text-[var(--text-primary)] focus:border-[var(--accent-bright)] focus:outline-none"
            >
              <option value="full">Full</option>
              <option value="changed_only">Changed pages only</option>
            </select>
          </div>

          <button
            type="submit"
            disabled={
              isStarting ||
              activeCrawlRunning ||
              (project !== null && project.status !== "active")
            }
            className="inline-flex items-center gap-2 rounded-[10px] bg-[#7047EB] px-4 py-2 text-[13px] font-medium text-white transition-colors hover:bg-[#5F37D6] disabled:opacity-50"
          >
            {isStarting ? (
              <>
                <Loader2 className="h-3.5 w-3.5 animate-spin" />
                Starting crawl...
              </>
            ) : (
              <>
                <Play className="h-3.5 w-3.5" />
                Crawl website
              </>
            )}
          </button>
        </form>

        {maxPages > 50 && (
          <p className="mt-3 rounded-[10px] border border-[#F59E0B]/30 bg-[#F59E0B]/10 px-3 py-2 text-[12px] text-[#F59E0B]">
            Large crawls can take several minutes
          </p>
        )}
      </section>

      {/* Live Progress Panel + History */}
      <div className="grid grid-cols-1 gap-6 lg:grid-cols-3">
        {/* Progress Panel */}
        <section
          aria-label="Crawl progress"
          className="rounded-2xl border border-[var(--border-subtle)] bg-[var(--bg-surface)] p-5 shadow-[var(--card-shadow)] lg:col-span-2"
        >
          <div className="flex flex-wrap items-center justify-between gap-3">
            <h3 className="text-[15px] font-semibold text-[var(--text-primary)]">
              Crawl progress
            </h3>
            {selectedCrawl && (
              <div className="flex items-center gap-2">
                <span
                  className={`rounded-full border px-2.5 py-0.5 text-[11px] font-medium capitalize ${statusPillClasses(selectedCrawl.status)}`}
                >
                  {selectedCrawl.status}
                </span>
                {isActiveCrawlStatus(selectedCrawl.status) && (
                  <button
                    type="button"
                    onClick={() => void handleCancelCrawl()}
                    disabled={isCancelling}
                    className="inline-flex items-center gap-1 rounded-[8px] border border-[#EF4444]/30 bg-[#EF4444]/10 px-2.5 py-1 text-[12px] font-medium text-[#EF4444] hover:bg-[#EF4444]/20 disabled:opacity-50"
                  >
                    <XCircle className="h-3.5 w-3.5" />
                    Cancel
                  </button>
                )}
              </div>
            )}
          </div>

          {!selectedCrawl ? (
            <p className="mt-4 rounded-[12px] border border-dashed border-[var(--border-strong)] bg-[var(--bg-surface-subtle)] px-4 py-6 text-center text-[13px] text-[var(--text-muted)]">
              No crawl sessions yet. Start a crawl above to collect site data.
            </p>
          ) : (
            <div className="mt-4 space-y-4">
              <div className="grid grid-cols-2 gap-3 sm:grid-cols-3 lg:grid-cols-5">
                <div className="rounded-[10px] border border-[var(--border-subtle)] bg-[var(--bg-surface-subtle)] p-3">
                  <div className="text-[11px] text-[var(--text-secondary)]">
                    Pages crawled
                  </div>
                  <div className="mt-1 text-[16px] font-semibold text-[var(--text-primary)]">
                    {selectedCrawl.pages_crawled} / {selectedCrawl.max_pages}
                  </div>
                </div>
                <div className="rounded-[10px] border border-[var(--border-subtle)] bg-[var(--bg-surface-subtle)] p-3">
                  <div className="text-[11px] text-[var(--text-secondary)]">
                    Discovered
                  </div>
                  <div className="mt-1 text-[16px] font-semibold text-[var(--text-primary)]">
                    {selectedCrawl.urls_discovered}
                  </div>
                </div>
                <div className="rounded-[10px] border border-[var(--border-subtle)] bg-[var(--bg-surface-subtle)] p-3">
                  <div className="text-[11px] text-[var(--text-secondary)]">
                    Unchanged
                  </div>
                  <div className="mt-1 text-[16px] font-semibold text-[#38BDF8]">
                    {selectedCrawl.pages_unchanged ?? 0}
                  </div>
                </div>
                <div className="rounded-[10px] border border-[var(--border-subtle)] bg-[var(--bg-surface-subtle)] p-3">
                  <div className="text-[11px] text-[var(--text-secondary)]">
                    Failed
                  </div>
                  <div className="mt-1 text-[16px] font-semibold text-[#EF4444]">
                    {selectedCrawl.pages_failed}
                  </div>
                </div>
                <div className="rounded-[10px] border border-[var(--border-subtle)] bg-[var(--bg-surface-subtle)] p-3">
                  <div className="text-[11px] text-[var(--text-secondary)]">
                    Skipped
                  </div>
                  <div className="mt-1 text-[16px] font-semibold text-[#F59E0B]">
                    {selectedCrawl.pages_skipped}
                  </div>
                </div>
              </div>

              <div className="grid grid-cols-2 gap-3 sm:grid-cols-3">
                <div className="rounded-[10px] border border-[var(--border-subtle)] bg-[var(--bg-surface-subtle)] px-3 py-2">
                  <div className="text-[11px] text-[var(--text-secondary)]">
                    Concurrency
                  </div>
                  <div className="mt-0.5 text-[14px] font-semibold text-[var(--text-primary)]">
                    {selectedCrawl.current_concurrency ?? 1} workers
                  </div>
                </div>
                <div className="rounded-[10px] border border-[var(--border-subtle)] bg-[var(--bg-surface-subtle)] px-3 py-2">
                  <div className="text-[11px] text-[var(--text-secondary)]">
                    Speed
                  </div>
                  <div className="mt-0.5 text-[14px] font-semibold text-[var(--text-primary)]">
                    {livePpm > 0 ? `${livePpm.toFixed(1)} pages/min` : "—"}
                  </div>
                </div>
                <div className="rounded-[10px] border border-[var(--border-subtle)] bg-[var(--bg-surface-subtle)] px-3 py-2">
                  <div className="text-[11px] text-[var(--text-secondary)]">
                    ETA
                  </div>
                  <div className="mt-0.5 text-[14px] font-semibold text-[var(--text-primary)]">
                    {isActiveCrawlStatus(selectedCrawl.status)
                      ? etaSeconds !== null
                        ? formatDurationSeconds(etaSeconds)
                        : "Calculating..."
                      : "Done"}
                  </div>
                </div>
              </div>

              <div className="flex flex-wrap items-center gap-x-4 gap-y-1 text-[12px] text-[var(--text-secondary)]">
                <span>
                  Mode:{" "}
                  {selectedCrawl.crawl_mode === "changed_only"
                    ? "Changed pages only"
                    : "Full"}
                </span>
                <span>Depth limit: {selectedCrawl.max_depth}</span>
                <span>
                  Sitemap: {selectedCrawl.sitemap_found ? "Found" : "Not found"}
                </span>
                <span>Started: {formatDateTime(selectedCrawl.started_at)}</span>
                {selectedCrawl.completed_at && (
                  <span>
                    Finished: {formatDateTime(selectedCrawl.completed_at)}
                  </span>
                )}
              </div>

              {!isActiveCrawlStatus(selectedCrawl.status) && selectedCrawl.timings && (
                <div className="rounded-[10px] border border-[var(--border-subtle)] bg-[var(--bg-surface-subtle)] p-3">
                  <div className="text-[11px] font-semibold uppercase tracking-wide text-[var(--text-secondary)]">
                    Timings breakdown
                  </div>
                  <div className="mt-2 grid grid-cols-2 gap-2 text-[12px] sm:grid-cols-3 lg:grid-cols-6">
                    <div>
                      <span className="text-[var(--text-secondary)]">Total: </span>
                      <span className="font-medium text-[var(--text-primary)]">
                        {selectedCrawl.timings.total_seconds.toFixed(1)}s
                      </span>
                    </div>
                    <div>
                      <span className="text-[var(--text-secondary)]">Speed: </span>
                      <span className="font-medium text-[var(--text-primary)]">
                        {selectedCrawl.timings.pages_per_minute.toFixed(1)}/min
                      </span>
                    </div>
                    <div>
                      <span className="text-[var(--text-secondary)]">Fetch: </span>
                      <span className="font-medium text-[var(--text-primary)]">
                        {selectedCrawl.timings.fetch_seconds.toFixed(1)}s
                      </span>
                    </div>
                    <div>
                      <span className="text-[var(--text-secondary)]">Parse: </span>
                      <span className="font-medium text-[var(--text-primary)]">
                        {selectedCrawl.timings.parse_seconds.toFixed(1)}s
                      </span>
                    </div>
                    <div>
                      <span className="text-[var(--text-secondary)]">Wait: </span>
                      <span className="font-medium text-[var(--text-primary)]">
                        {selectedCrawl.timings.wait_seconds.toFixed(1)}s
                      </span>
                    </div>
                    <div>
                      <span className="text-[var(--text-secondary)]">DB: </span>
                      <span className="font-medium text-[var(--text-primary)]">
                        {selectedCrawl.timings.db_write_seconds.toFixed(2)}s
                      </span>
                    </div>
                  </div>
                  {selectedCrawl.timings.throttle_events > 0 && (
                    <p className="mt-1.5 text-[11.5px] text-[#F59E0B]">
                      Throttles: {selectedCrawl.timings.throttle_events} (HTTP 429:{" "}
                      {selectedCrawl.timings.http_429_count}, 503:{" "}
                      {selectedCrawl.timings.http_503_count})
                    </p>
                  )}
                </div>
              )}

              {selectedCrawl.error && (
                <p className="rounded-[10px] border border-[#EF4444]/30 bg-[#EF4444]/10 px-3 py-2 text-[12px] text-[#EF4444]">
                  {selectedCrawl.error}
                </p>
              )}
            </div>
          )}
        </section>

        {/* Crawl History */}
        <section className="rounded-2xl border border-[var(--border-subtle)] bg-[var(--bg-surface)] p-5 shadow-[var(--card-shadow)]">
          <div className="flex items-center gap-2">
            <History className="h-4 w-4 text-[var(--accent-bright)]" />
            <h3 className="text-[15px] font-semibold text-[var(--text-primary)]">
              Crawl history
            </h3>
          </div>

          {crawls.length === 0 ? (
            <p className="mt-4 text-[12.5px] text-[var(--text-muted)]">
              No previous crawls.
            </p>
          ) : (
            <div className="mt-3 space-y-2">
              {crawls.map((item) => {
                const isSelected = selectedCrawl?.crawl_id === item.crawl_id;
                return (
                  <button
                    key={item.crawl_id}
                    type="button"
                    onClick={() => {
                      setSelectedCrawl(item);
                      setSelectedPageDetail(null);
                    }}
                    className={`w-full rounded-[10px] border p-3 text-left transition-colors ${
                      isSelected
                        ? "border-[var(--accent-bright)] bg-[var(--accent-light)]"
                        : "border-[var(--border-subtle)] bg-[var(--bg-surface-subtle)] hover:bg-[var(--bg-surface-hover)]"
                    }`}
                  >
                    <div className="flex items-center justify-between gap-2">
                      <span className="text-[12px] font-medium text-[var(--text-primary)]">
                        {formatDateTime(item.started_at)}
                      </span>
                      <span
                        className={`rounded-full border px-2 py-0.5 text-[10px] font-medium capitalize ${statusPillClasses(item.status)}`}
                      >
                        {item.status}
                      </span>
                    </div>
                    <div className="mt-1 text-[11.5px] text-[var(--text-secondary)]">
                      {item.pages_crawled}/{item.max_pages} pages • {item.pages_failed} failed • {item.pages_skipped} skipped
                    </div>
                  </button>
                );
              })}
            </div>
          )}
        </section>
      </div>

      {/* Site Summary Card */}
      {summary && (
        <section className="rounded-2xl border border-[var(--border-subtle)] bg-[var(--bg-surface)] p-5 shadow-[var(--card-shadow)]">
          <h3 className="text-[15px] font-semibold text-[var(--text-primary)]">
            Site summary
          </h3>

          <div className="mt-4 grid grid-cols-1 gap-4 md:grid-cols-2 lg:grid-cols-3">
            {/* Logo */}
            <div className="rounded-[10px] border border-[var(--border-subtle)] bg-[var(--bg-surface-subtle)] p-3.5">
              <div className="text-[11.5px] font-semibold uppercase tracking-wide text-[var(--text-secondary)]">
                Logo
              </div>
              {summary.logo_url ? (
                <a
                  href={summary.logo_url}
                  target="_blank"
                  rel="noreferrer"
                  className="mt-2 inline-flex items-center gap-1 break-all text-[12px] text-[var(--accent-bright)] hover:underline"
                >
                  {summary.logo_url}
                  <ExternalLink className="h-3 w-3 shrink-0" />
                </a>
              ) : (
                <p className="mt-2 text-[12px] text-[var(--text-muted)]">
                  No logo detected
                </p>
              )}
            </div>

            {/* Emails */}
            <div className="rounded-[10px] border border-[var(--border-subtle)] bg-[var(--bg-surface-subtle)] p-3.5">
              <div className="flex items-center gap-1.5 text-[11.5px] font-semibold uppercase tracking-wide text-[var(--text-secondary)]">
                <Mail className="h-3.5 w-3.5" />
                Emails ({summary.emails.length})
              </div>
              {summary.emails.length === 0 ? (
                <p className="mt-2 text-[12px] text-[var(--text-muted)]">None found</p>
              ) : (
                <ul className="mt-2 space-y-1 text-[12px]">
                  {summary.emails.map((email) => (
                    <li key={email.value} className="break-all text-[var(--text-primary)]">
                      {email.value}{" "}
                      <span className="text-[11px] text-[var(--text-muted)]">
                        ({email.source_url})
                      </span>
                    </li>
                  ))}
                </ul>
              )}
            </div>

            {/* Phones */}
            <div className="rounded-[10px] border border-[var(--border-subtle)] bg-[var(--bg-surface-subtle)] p-3.5">
              <div className="flex items-center gap-1.5 text-[11.5px] font-semibold uppercase tracking-wide text-[var(--text-secondary)]">
                <Phone className="h-3.5 w-3.5" />
                Phones ({summary.phones.length})
              </div>
              {summary.phones.length === 0 ? (
                <p className="mt-2 text-[12px] text-[var(--text-muted)]">None found</p>
              ) : (
                <ul className="mt-2 space-y-1 text-[12px]">
                  {summary.phones.map((phone) => (
                    <li key={phone.value} className="text-[var(--text-primary)]">
                      {phone.value}{" "}
                      <span className="text-[11px] text-[var(--text-muted)]">
                        ({phone.source_url})
                      </span>
                    </li>
                  ))}
                </ul>
              )}
            </div>

            {/* Addresses */}
            <div className="rounded-[10px] border border-[var(--border-subtle)] bg-[var(--bg-surface-subtle)] p-3.5">
              <div className="flex items-center gap-1.5 text-[11.5px] font-semibold uppercase tracking-wide text-[var(--text-secondary)]">
                <MapPin className="h-3.5 w-3.5" />
                Addresses ({summary.addresses.length})
              </div>
              {summary.addresses.length === 0 ? (
                <p className="mt-2 text-[12px] text-[var(--text-muted)]">None found</p>
              ) : (
                <ul className="mt-2 space-y-1 text-[12px]">
                  {summary.addresses.map((addr) => (
                    <li key={addr.value} className="text-[var(--text-primary)]">
                      {addr.value}
                    </li>
                  ))}
                </ul>
              )}
            </div>

            {/* Social profiles */}
            <div className="rounded-[10px] border border-[var(--border-subtle)] bg-[var(--bg-surface-subtle)] p-3.5">
              <div className="flex items-center gap-1.5 text-[11.5px] font-semibold uppercase tracking-wide text-[var(--text-secondary)]">
                <Share2 className="h-3.5 w-3.5" />
                Socials ({summary.social_profiles.length})
              </div>
              {summary.social_profiles.length === 0 ? (
                <p className="mt-2 text-[12px] text-[var(--text-muted)]">None found</p>
              ) : (
                <ul className="mt-2 space-y-1 text-[12px]">
                  {summary.social_profiles.map((soc) => (
                    <li key={soc.url} className="break-all">
                      <span className="font-medium capitalize text-[var(--text-secondary)]">
                        {formatPlatformName(soc.platform)}:{" "}
                      </span>
                      <a
                        href={soc.url}
                        target="_blank"
                        rel="noreferrer"
                        className="text-[var(--accent-bright)] hover:underline"
                      >
                        {soc.url}
                      </a>
                    </li>
                  ))}
                </ul>
              )}
            </div>

            {/* Important pages */}
            <div className="rounded-[10px] border border-[var(--border-subtle)] bg-[var(--bg-surface-subtle)] p-3.5">
              <div className="flex items-center gap-1.5 text-[11.5px] font-semibold uppercase tracking-wide text-[var(--text-secondary)]">
                <FileText className="h-3.5 w-3.5" />
                Important pages
              </div>
              {Object.keys(summary.important_pages).length === 0 ? (
                <p className="mt-2 text-[12px] text-[var(--text-muted)]">None classified</p>
              ) : (
                <div className="mt-2 space-y-1.5 text-[12px]">
                  {Object.entries(summary.important_pages).map(([pageType, items]) => (
                    <div key={pageType}>
                      <span className="font-semibold capitalize text-[var(--text-primary)]">
                        {pageType.replace("_", " ")}:{" "}
                      </span>
                      <span className="break-all text-[var(--text-secondary)]">
                        {items.map((item) => item.url).join(", ")}
                      </span>
                    </div>
                  ))}
                </div>
              )}
            </div>
          </div>
        </section>
      )}

      {/* Crawled Pages Table */}
      {selectedCrawl && (
        <section className="rounded-2xl border border-[var(--border-subtle)] bg-[var(--bg-surface)] p-5 shadow-[var(--card-shadow)]">
          <div className="flex flex-wrap items-center justify-between gap-3">
            <h3 className="text-[15px] font-semibold text-[var(--text-primary)]">
              Crawled pages ({totalPages})
            </h3>

            <div className="inline-flex flex-wrap rounded-[10px] border border-[var(--border-subtle)] bg-[var(--bg-surface-subtle)] p-0.5 text-[12px]">
              {(["all", "success", "unchanged", "failed", "skipped", "duplicate"] as const).map(
                (tab) => (
                  <button
                    key={tab}
                    type="button"
                    onClick={() => setPageStatusFilter(tab)}
                    className={`rounded-[8px] px-2.5 py-1 font-medium capitalize transition-colors ${
                      pageStatusFilter === tab
                        ? "bg-[var(--bg-surface)] text-[var(--text-primary)] shadow-xs"
                        : "text-[var(--text-secondary)] hover:text-[var(--text-primary)]"
                    }`}
                  >
                    {tab}
                  </button>
                )
              )}
            </div>
          </div>

          {isLoadingPages && pages.length === 0 ? (
            <div className="mt-4 flex items-center justify-center gap-2 py-8 text-[13px] text-[var(--text-secondary)]">
              <Loader2 className="h-4 w-4 animate-spin" />
              Loading pages...
            </div>
          ) : pages.length === 0 ? (
            <p className="mt-4 rounded-[12px] border border-dashed border-[var(--border-strong)] bg-[var(--bg-surface-subtle)] px-4 py-6 text-center text-[13px] text-[var(--text-muted)]">
              No crawled pages match this filter.
            </p>
          ) : (
            <div className="mt-4 overflow-x-auto">
              <table className="w-full border-collapse text-left text-[12.5px]">
                <thead>
                  <tr className="border-b border-[var(--border-subtle)] text-[11px] uppercase tracking-wide text-[var(--text-secondary)]">
                    <th className="py-2 pr-3 font-medium">Status</th>
                    <th className="py-2 pr-3 font-medium">Title</th>
                    <th className="py-2 pr-3 font-medium">URL</th>
                    <th className="py-2 pr-3 font-medium">Depth</th>
                    <th className="py-2 pr-3 font-medium">Source</th>
                    <th className="py-2 font-medium text-right">Words</th>
                  </tr>
                </thead>
                <tbody>
                  {pages.map((page) => (
                    <tr
                      key={page.page_id}
                      onClick={() => void handleSelectPage(page.page_id)}
                      className="cursor-pointer border-b border-[var(--border-subtle)]/70 transition-colors hover:bg-[var(--bg-surface-hover)]"
                    >
                      <td className="py-2.5 pr-3">
                        <span
                          className={`inline-block rounded-full border px-2 py-0.5 text-[10.5px] font-medium capitalize ${statusPillClasses(page.fetch_status)}`}
                        >
                          {page.fetch_status}
                        </span>
                      </td>
                      <td className="max-w-[220px] truncate py-2.5 pr-3 font-medium text-[var(--text-primary)]">
                        {page.page_title || page.error || "Untitled"}
                      </td>
                      <td className="max-w-[280px] truncate py-2.5 pr-3 text-[var(--accent-bright)]">
                        {page.canonical_url}
                      </td>
                      <td className="py-2.5 pr-3 text-[var(--text-secondary)]">
                        {page.depth}
                      </td>
                      <td className="py-2.5 pr-3 capitalize text-[var(--text-secondary)]">
                        {page.discovery_source}
                      </td>
                      <td className="py-2.5 text-right text-[var(--text-secondary)]">
                        {page.word_count}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </section>
      )}

      {/* Page Detail Panel */}
      {(selectedPageDetail || isLoadingPageDetail) && (
        <section
          aria-label="Page detail"
          className="rounded-2xl border border-[var(--border-strong)] bg-[var(--bg-surface)] p-5 shadow-[var(--card-shadow)]"
        >
          <div className="flex items-start justify-between gap-3">
            <div>
              <h3 className="text-[15px] font-semibold text-[var(--text-primary)]">
                {selectedPageDetail?.page_title || "Page detail"}
              </h3>
              {selectedPageDetail && (
                <p className="mt-1 break-all text-[12px] text-[var(--accent-bright)]">
                  {selectedPageDetail.canonical_url}
                </p>
              )}
            </div>
            <button
              type="button"
              aria-label="Close page detail"
              onClick={() => setSelectedPageDetail(null)}
              className="rounded-[8px] border border-[var(--border-subtle)] bg-[var(--bg-surface-subtle)] p-1.5 text-[var(--text-secondary)] hover:text-[var(--text-primary)]"
            >
              <X className="h-4 w-4" />
            </button>
          </div>

          {isLoadingPageDetail ? (
            <div className="mt-4 flex items-center gap-2 text-[13px] text-[var(--text-secondary)]">
              <Loader2 className="h-4 w-4 animate-spin" />
              Loading page detail...
            </div>
          ) : selectedPageDetail ? (
            <div className="mt-4 space-y-5 text-[12.5px]">
              {/* Metadata summary */}
              <div className="flex flex-wrap gap-3 text-[12px] text-[var(--text-secondary)]">
                <span>HTTP: {selectedPageDetail.http_status ?? "—"}</span>
                <span>Language: {selectedPageDetail.language ?? "—"}</span>
                <span>Words: {selectedPageDetail.word_count}</span>
                <span>Source: {selectedPageDetail.discovery_source}</span>
              </div>

              {selectedPageDetail.error && (
                <p className="rounded-[10px] border border-[#EF4444]/30 bg-[#EF4444]/10 px-3 py-2 text-[#EF4444]">
                  {selectedPageDetail.error}
                </p>
              )}

              {/* Headings */}
              {selectedPageDetail.extracted_data && (
                <div>
                  <h4 className="font-semibold text-[var(--text-primary)]">
                    Headings (H1–H6)
                  </h4>
                  <div className="mt-2 grid grid-cols-1 gap-2 md:grid-cols-3">
                    {(["h1", "h2", "h3", "h4", "h5", "h6"] as const).map((lvl) => {
                      const list =
                        selectedPageDetail.extracted_data?.headings[lvl] ?? [];
                      if (list.length === 0) return null;
                      return (
                        <div
                          key={lvl}
                          className="rounded-[10px] border border-[var(--border-subtle)] bg-[var(--bg-surface-subtle)] p-3"
                        >
                          <div className="text-[11px] font-semibold uppercase text-[var(--text-secondary)]">
                            {lvl} ({list.length})
                          </div>
                          <ul className="mt-1 space-y-1 text-[var(--text-primary)]">
                            {list.map((h, i) => (
                              <li key={`${lvl}-${i}`}>{h}</li>
                            ))}
                          </ul>
                        </div>
                      );
                    })}
                  </div>
                </div>
              )}

              {/* Contacts, Socials, JSON-LD */}
              {selectedPageDetail.extracted_data?.structured_intelligence && (
                <div className="grid grid-cols-1 gap-4 md:grid-cols-3">
                  <div className="rounded-[10px] border border-[var(--border-subtle)] bg-[var(--bg-surface-subtle)] p-3">
                    <div className="text-[11px] font-semibold uppercase text-[var(--text-secondary)]">
                      Contacts
                    </div>
                    <ul className="mt-1.5 space-y-1">
                      {(
                        selectedPageDetail.extracted_data.structured_intelligence
                          .contacts ?? []
                      ).map((c, idx) => (
                        <li key={idx} className="text-[var(--text-primary)]">
                          <span className="capitalize text-[var(--text-secondary)]">
                            {c.contact_type}:{" "}
                          </span>
                          {c.value}
                        </li>
                      ))}
                    </ul>
                  </div>

                  <div className="rounded-[10px] border border-[var(--border-subtle)] bg-[var(--bg-surface-subtle)] p-3">
                    <div className="text-[11px] font-semibold uppercase text-[var(--text-secondary)]">
                      Social profiles
                    </div>
                    <ul className="mt-1.5 space-y-1">
                      {(
                        selectedPageDetail.extracted_data.structured_intelligence
                          .social_profiles ?? []
                      ).map((s, idx) => (
                        <li key={idx} className="break-all text-[var(--text-primary)]">
                          <span className="capitalize text-[var(--text-secondary)]">
                            {formatPlatformName(s.platform)}:{" "}
                          </span>
                          {s.url}
                        </li>
                      ))}
                    </ul>
                  </div>

                  <div className="rounded-[10px] border border-[var(--border-subtle)] bg-[var(--bg-surface-subtle)] p-3">
                    <div className="text-[11px] font-semibold uppercase text-[var(--text-secondary)]">
                      JSON-LD / Structured Data
                    </div>
                    <pre className="mt-1.5 max-h-40 overflow-auto text-[11px] text-[var(--text-secondary)]">
                      {JSON.stringify(
                        selectedPageDetail.extracted_data.structured_intelligence
                          .business_data ?? {},
                        null,
                        2
                      )}
                    </pre>
                  </div>
                </div>
              )}

              {/* SEO Metrics */}
              {selectedPageDetail.seo_metrics && (
                <div className="rounded-[10px] border border-[var(--border-subtle)] bg-[var(--bg-surface-subtle)] p-3">
                  <div className="text-[11px] font-semibold uppercase text-[var(--text-secondary)]">
                    SEO metrics
                  </div>
                  <div className="mt-2 grid grid-cols-2 gap-2 sm:grid-cols-4">
                    <div>H1 count: {selectedPageDetail.seo_metrics.h1_count}</div>
                    <div>H2 count: {selectedPageDetail.seo_metrics.h2_count}</div>
                    <div>H3 count: {selectedPageDetail.seo_metrics.h3_count}</div>
                    <div>Image alts: {selectedPageDetail.seo_metrics.image_alt_count}</div>
                    <div>
                      Missing title:{" "}
                      {selectedPageDetail.seo_metrics.missing_title ? "Yes" : "No"}
                    </div>
                    <div>
                      Missing description:{" "}
                      {selectedPageDetail.seo_metrics.missing_description ? "Yes" : "No"}
                    </div>
                    <div>
                      Missing H1:{" "}
                      {selectedPageDetail.seo_metrics.missing_h1 ? "Yes" : "No"}
                    </div>
                    <div>
                      Multiple H1:{" "}
                      {selectedPageDetail.seo_metrics.multiple_h1 ? "Yes" : "No"}
                    </div>
                  </div>
                </div>
              )}

              {/* Full cleaned text */}
              <div>
                <h4 className="font-semibold text-[var(--text-primary)]">
                  Full extracted text
                </h4>
                <pre className="mt-2 max-h-72 overflow-auto whitespace-pre-wrap rounded-[10px] border border-[var(--border-subtle)] bg-[var(--bg-surface-subtle)] p-3 text-[12px] text-[var(--text-primary)]">
                  {selectedPageDetail.page_text || "(No extracted text)"}
                </pre>
              </div>
            </div>
          ) : null}
        </section>
      )}
    </div>
  );
}
