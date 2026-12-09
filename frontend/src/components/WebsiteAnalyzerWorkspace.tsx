"use client";

import { useCallback, useEffect, useState, type FormEvent } from "react";
import {
  AlertCircle,
  CheckCircle2,
  ExternalLink,
  Globe,
  History,
  Loader2,
  Play,
  RefreshCw,
  RotateCcw,
  ShieldCheck,
  XCircle,
} from "lucide-react";
import { ConfirmDialog } from "@/components/ConfirmDialog";
import { PlanDetailsView } from "@/components/PlanDetailsView";
import { TaskStatusBadge } from "@/components/TaskBadges";
import { approveTask, rejectTask, type TaskDetailResponse } from "@/lib/tasks";
import {
  executeWebsiteAnalysisTask,
  getWebsiteAnalysis,
  listWebsiteAnalyses,
  planWebsiteAnalysis,
  type EvidenceFinding,
  type WebsiteAnalysisReport,
  type WebsiteAnalysisSummaryItem,
} from "@/lib/websiteAnalyzer";

function FindingBadges({ item }: { item: EvidenceFinding }) {
  return (
    <div className="flex flex-wrap items-center gap-1.5">
      <span
        className={`rounded-full border px-2 py-0.5 text-[10px] font-medium ${
          item.basis === "observed"
            ? "border-[#22C55E]/25 bg-[#22C55E]/10 text-[#22C55E]"
            : "border-[#7047EB]/30 bg-[var(--accent-light)] text-[var(--accent-bright)]"
        }`}
      >
        {item.basis === "observed" ? "Directly Observed" : "AI Inferred"}
      </span>
      <span
        className={`rounded-full border px-2 py-0.5 text-[10px] font-medium ${
          item.confidence === "high"
            ? "border-[#22C55E]/25 bg-[#22C55E]/10 text-[#22C55E]"
            : item.confidence === "medium"
              ? "border-[#F59E0B]/25 bg-[#F59E0B]/10 text-[#F59E0B]"
              : "border-[var(--border-subtle)] bg-[var(--bg-surface)] text-[var(--text-secondary)]"
        }`}
      >
        {item.confidence} confidence
      </span>
    </div>
  );
}

function FindingCard({
  label,
  item,
}: {
  label?: string;
  item: EvidenceFinding | null;
}) {
  if (!item) {
    return (
      <div className="rounded-[10px] border border-[var(--border-subtle)] bg-[var(--bg-surface-subtle)] p-3 text-[12px] text-[var(--text-muted)]">
        {label ? (
          <span className="font-medium text-[var(--text-secondary)]">
            {label}:{" "}
          </span>
        ) : null}
        Not reported on fetched page
      </div>
    );
  }
  return (
    <div className="min-w-0 overflow-hidden rounded-[10px] border border-[var(--border-subtle)] bg-[var(--bg-surface-subtle)] p-3 text-[12px]">
      <div className="flex flex-wrap items-center justify-between gap-2">
        {label ? (
          <span className="text-[11px] font-semibold uppercase tracking-wide text-[var(--text-secondary)]">
            {label}
          </span>
        ) : (
          <span />
        )}
        <FindingBadges item={item} />
      </div>
      <p className="mt-1.5 break-words [overflow-wrap:anywhere] font-medium text-[var(--text-primary)]">
        {item.finding}
      </p>
      {item.evidence && (
        <p className="mt-1 break-all font-mono text-[11px] text-[var(--text-secondary)]">
          Evidence: {item.evidence}
        </p>
      )}
    </div>
  );
}

function FindingList({
  title,
  items,
  emptyLabel = "None identified on fetched page.",
}: {
  title: string;
  items: EvidenceFinding[];
  emptyLabel?: string;
}) {
  return (
    <div className="min-w-0">
      <h4 className="text-[12px] font-semibold text-[var(--text-primary)]">
        {title}
      </h4>
      {items.length === 0 ? (
        <p className="mt-1.5 rounded-[10px] border border-dashed border-[var(--border-strong)] bg-[var(--bg-surface-subtle)] px-3 py-2 text-[12px] text-[var(--text-muted)]">
          {emptyLabel}
        </p>
      ) : (
        <div className="mt-2 space-y-2">
          {items.map((item, idx) => (
            <FindingCard key={`${title}-${idx}`} item={item} />
          ))}
        </div>
      )}
    </div>
  );
}

export function WebsiteAnalyzerWorkspace() {
  const [urlInput, setUrlInput] = useState("");
  const [activeTask, setActiveTask] = useState<TaskDetailResponse | null>(null);
  const [activeReport, setActiveReport] = useState<WebsiteAnalysisReport | null>(
    null
  );
  const [savedAnalyses, setSavedAnalyses] = useState<
    WebsiteAnalysisSummaryItem[]
  >([]);
  const [isPlanning, setIsPlanning] = useState(false);
  const [isMutating, setIsMutating] = useState(false);
  const [isExecuting, setIsExecuting] = useState(false);
  const [isHistoryLoading, setIsHistoryLoading] = useState(true);
  const [isLoadingReport, setIsLoadingReport] = useState(false);
  const [rejectConfirmOpen, setRejectConfirmOpen] = useState(false);
  const [errorMessage, setErrorMessage] = useState<string | null>(null);

  const loadHistory = useCallback(async () => {
    setIsHistoryLoading(true);
    try {
      const items = await listWebsiteAnalyses();
      setSavedAnalyses(items);
    } catch {
      // Surface main errors separately; keep history safe.
    } finally {
      setIsHistoryLoading(false);
    }
  }, []);

  useEffect(() => {
    void loadHistory();
  }, [loadHistory]);

  const startPlanForUrl = async (targetUrl: string) => {
    const trimmed = targetUrl.trim();
    if (!trimmed || isPlanning) return;
    setIsPlanning(true);
    setErrorMessage(null);
    try {
      const planned = await planWebsiteAnalysis(trimmed);
      setActiveTask(planned);
      setActiveReport(null);
    } catch (err) {
      setErrorMessage(
        err instanceof Error ? err.message : "Failed to plan website analysis."
      );
    } finally {
      setIsPlanning(false);
    }
  };

  const handleSubmit = (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    void startPlanForUrl(urlInput);
  };

  const handleApprove = async () => {
    if (!activeTask || isMutating) return;
    setIsMutating(true);
    setErrorMessage(null);
    try {
      const updated = await approveTask(
        activeTask.plan.task_id,
        activeTask.plan.plan_version,
        activeTask.plan.plan_hash,
        "Approved from Website Analyzer"
      );
      setActiveTask(updated);
    } catch (err) {
      setErrorMessage(
        err instanceof Error ? err.message : "Failed to approve fetch plan."
      );
    } finally {
      setIsMutating(false);
    }
  };

  const handleConfirmReject = async () => {
    if (!activeTask || isMutating) return;
    setIsMutating(true);
    setErrorMessage(null);
    try {
      const updated = await rejectTask(
        activeTask.plan.task_id,
        activeTask.plan.plan_version,
        "Rejected from Website Analyzer"
      );
      setActiveTask(updated);
      setRejectConfirmOpen(false);
    } catch (err) {
      setErrorMessage(
        err instanceof Error ? err.message : "Failed to reject fetch plan."
      );
    } finally {
      setIsMutating(false);
    }
  };

  const handleExecute = async () => {
    if (!activeTask || isExecuting) return;
    setIsExecuting(true);
    setErrorMessage(null);
    try {
      const res = await executeWebsiteAnalysisTask(
        activeTask.plan.task_id,
        activeTask.plan.plan_version,
        activeTask.plan.plan_hash
      );
      setActiveTask(res.task_detail);
      if (res.report) {
        setActiveReport(res.report);
        await loadHistory();
      } else {
        setErrorMessage(
          res.task_detail.execution?.error ??
            "Website fetch failed before analysis."
        );
      }
    } catch (err) {
      setErrorMessage(
        err instanceof Error ? err.message : "Failed to execute website task."
      );
    } finally {
      setIsExecuting(false);
    }
  };

  const handleOpenSaved = async (analysisId: string) => {
    setIsLoadingReport(true);
    setErrorMessage(null);
    try {
      const report = await getWebsiteAnalysis(analysisId);
      setActiveReport(report);
      setUrlInput(report.requested_url);
    } catch (err) {
      setErrorMessage(
        err instanceof Error ? err.message : "Failed to open saved report."
      );
    } finally {
      setIsLoadingReport(false);
    }
  };

  return (
    <div className="space-y-6">
      {/* URL Submission Card */}
      <section className="rounded-2xl border border-[var(--border-subtle)] bg-[var(--bg-surface)] p-5 shadow-[var(--card-shadow)]">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div className="flex items-center gap-3">
            <div className="flex h-9 w-9 items-center justify-center rounded-[10px] border border-[#7047EB]/30 bg-[var(--accent-light)] text-[var(--accent-bright)]">
              <Globe className="h-5 w-5" />
            </div>
            <div>
              <h2 className="text-[16px] font-semibold text-[var(--text-primary)]">
                Single-Page Website Intelligence
              </h2>
              <p className="text-[12px] text-[var(--text-secondary)]">
                Paste a public URL → review &amp; approve{" "}
                <code className="font-mono">web.fetch_page</code> → fetch safely →
                analyze locally via Ollama.
              </p>
            </div>
          </div>
          <span className="inline-flex items-center gap-1.5 rounded-full border border-[var(--border-subtle)] bg-[var(--bg-surface-subtle)] px-3 py-1 text-[11px] font-medium text-[var(--text-secondary)]">
            <ShieldCheck className="h-3.5 w-3.5 text-[var(--accent-bright)]" />
            Approval-Gated · SSRF Protected
          </span>
        </div>

        <form
          onSubmit={handleSubmit}
          className="mt-4 flex flex-col gap-3 sm:flex-row"
        >
          <input
            type="url"
            value={urlInput}
            onChange={(e) => setUrlInput(e.target.value)}
            disabled={isPlanning}
            aria-label="Website URL"
            placeholder="https://example.com"
            className="flex-1 rounded-[10px] border border-[var(--border-subtle)] bg-[var(--bg-surface-subtle)] px-3.5 py-2 text-[13px] text-[var(--text-primary)] placeholder:text-[var(--text-muted)] focus:border-[#7047EB] focus:outline-none disabled:opacity-60"
          />
          <button
            type="submit"
            disabled={isPlanning || !urlInput.trim()}
            className="inline-flex items-center justify-center gap-2 rounded-[10px] bg-gradient-to-r from-[#7C3AED] to-[#7047EB] px-4 py-2 text-[13px] font-medium text-white shadow-[0_2px_10px_rgba(112,71,235,0.35)] transition-all hover:brightness-110 disabled:cursor-not-allowed disabled:opacity-45"
          >
            {isPlanning ? (
              <Loader2 className="h-4 w-4 animate-spin" />
            ) : (
              <Globe className="h-4 w-4" />
            )}
            <span>{isPlanning ? "Creating Plan..." : "Analyze Website"}</span>
          </button>
        </form>

        {errorMessage && (
          <div
            role="alert"
            className="mt-3 flex items-center gap-2 rounded-[10px] border border-[#EF4444]/30 bg-[#EF4444]/10 px-3.5 py-2.5 text-[12px] font-medium text-[#EF4444]"
          >
            <AlertCircle className="h-4 w-4 shrink-0" />
            <span>{errorMessage}</span>
          </div>
        )}
      </section>

      <div className="grid min-w-0 gap-6 lg:grid-cols-12">
        {/* Previous Saved Analyses Sidebar */}
        <section className="min-w-0 space-y-3 rounded-2xl border border-[var(--border-subtle)] bg-[var(--bg-surface)] p-5 shadow-[var(--card-shadow)] lg:col-span-4">
          <div className="flex items-center justify-between">
            <div className="flex items-center gap-2">
              <History className="h-4 w-4 text-[var(--accent-bright)]" />
              <h3 className="text-[13px] font-semibold text-[var(--text-primary)]">
                Previous Analyses ({savedAnalyses.length})
              </h3>
            </div>
            <button
              type="button"
              onClick={() => void loadHistory()}
              disabled={isHistoryLoading}
              aria-label="Refresh saved analyses"
              className="rounded-lg border border-[var(--border-subtle)] p-1.5 text-[var(--text-secondary)] hover:bg-[var(--bg-surface-hover)]"
            >
              <RefreshCw
                className={`h-3.5 w-3.5 ${isHistoryLoading ? "animate-spin" : ""}`}
              />
            </button>
          </div>

          {isHistoryLoading && savedAnalyses.length === 0 ? (
            <p className="py-6 text-center text-[12px] text-[var(--text-secondary)]">
              Loading persisted website reports...
            </p>
          ) : savedAnalyses.length === 0 ? (
            <div className="rounded-[12px] border border-dashed border-[var(--border-strong)] bg-[var(--bg-surface-subtle)] p-5 text-center text-[12px] text-[var(--text-secondary)]">
              No saved website analyses yet. Submit a public URL above to create
              your first report.
            </div>
          ) : (
            <div className="max-h-[540px] space-y-2 overflow-y-auto pr-1">
              {savedAnalyses.map((item) => {
                const selected = activeReport?.analysis_id === item.analysis_id;
                return (
                  <button
                    key={item.analysis_id}
                    type="button"
                    onClick={() => void handleOpenSaved(item.analysis_id)}
                    className={`w-full rounded-[12px] border p-3 text-left transition-colors ${
                      selected
                        ? "border-[#7047EB] bg-[var(--accent-light)]"
                        : "border-[var(--border-subtle)] bg-[var(--bg-surface-subtle)] hover:bg-[var(--bg-surface-hover)]"
                    }`}
                  >
                    <p className="truncate text-[13px] font-semibold text-[var(--text-primary)]">
                      {item.page_title || item.final_url}
                    </p>
                    <p className="mt-0.5 truncate font-mono text-[11px] text-[var(--text-secondary)]">
                      {item.requested_url}
                    </p>
                    <div className="mt-2 flex flex-wrap items-center justify-between gap-1 text-[10px]">
                      <span
                        className={`rounded-full px-2 py-0.5 font-medium ${
                          item.ai_analysis_status === "completed"
                            ? "bg-[#22C55E]/15 text-[#22C55E]"
                            : "bg-[#EF4444]/15 text-[#EF4444]"
                        }`}
                      >
                        AI: {item.ai_analysis_status}
                      </span>
                      <span className="text-[var(--text-muted)]">
                        {new Date(item.created_at).toLocaleString()}
                      </span>
                    </div>
                  </button>
                );
              })}
            </div>
          )}
        </section>

        {/* Active Plan Approval Gate + Intelligence Report */}
        <section className="min-w-0 space-y-6 lg:col-span-8">
          {activeTask && (
            <div className="rounded-2xl border border-[var(--border-subtle)] bg-[var(--bg-surface)] p-5 shadow-[var(--card-shadow)]">
              <div className="flex flex-wrap items-center justify-between gap-2 pb-3">
                <h3 className="text-[14px] font-semibold text-[var(--text-primary)]">
                  Approval-Gated Task Plan
                </h3>
                <TaskStatusBadge status={activeTask.plan.status} />
              </div>

              <PlanDetailsView plan={activeTask.plan} />

              <div className="mt-4 flex flex-wrap items-center justify-between gap-3 border-t border-[var(--border-subtle)] pt-4">
                <span className="text-[12px] text-[var(--text-secondary)]">
                  {activeTask.plan.status === "AWAITING_APPROVAL"
                    ? "Human approval is required before fetching this URL."
                    : activeTask.execution_eligible
                      ? "Approved. Ready to execute web.fetch_page + local Ollama analysis."
                      : `Current task status: ${activeTask.plan.status}`}
                </span>

                <div className="flex flex-wrap items-center gap-2">
                  {activeTask.plan.status === "AWAITING_APPROVAL" && (
                    <>
                      <button
                        type="button"
                        onClick={() => void handleApprove()}
                        disabled={isMutating}
                        className="inline-flex items-center gap-1.5 rounded-[10px] bg-[#7047EB] px-3.5 py-2 text-[12px] font-medium text-white hover:bg-[#5F37D6] disabled:opacity-50"
                      >
                        <CheckCircle2 className="h-3.5 w-3.5" />
                        <span>Approve v{activeTask.plan.plan_version}</span>
                      </button>
                      <button
                        type="button"
                        onClick={() => setRejectConfirmOpen(true)}
                        disabled={isMutating}
                        className="inline-flex items-center gap-1.5 rounded-[10px] border border-[#EF4444]/30 bg-[var(--bg-surface-subtle)] px-3 py-2 text-[12px] font-medium text-[#EF4444] hover:bg-[#EF4444]/10 disabled:opacity-50"
                      >
                        <XCircle className="h-3.5 w-3.5" />
                        <span>Reject</span>
                      </button>
                    </>
                  )}

                  {activeTask.execution_eligible && (
                    <button
                      type="button"
                      onClick={() => void handleExecute()}
                      disabled={isExecuting}
                      className="inline-flex items-center gap-1.5 rounded-[10px] bg-[#7047EB] px-4 py-2 text-[12px] font-medium text-white hover:bg-[#5F37D6] disabled:opacity-50"
                    >
                      {isExecuting ? (
                        <Loader2 className="h-3.5 w-3.5 animate-spin" />
                      ) : (
                        <Play className="h-3.5 w-3.5" />
                      )}
                      <span>
                        {isExecuting
                          ? "Fetching & Analyzing..."
                          : "Execute Approved Task"}
                      </span>
                    </button>
                  )}
                </div>
              </div>
            </div>
          )}

          {isLoadingReport && (
            <div className="rounded-2xl border border-[var(--border-subtle)] bg-[var(--bg-surface)] p-8 text-center text-[12px] text-[var(--text-secondary)]">
              Loading website intelligence report...
            </div>
          )}

          {activeReport && !isLoadingReport && (
            <div className="min-w-0 space-y-5 overflow-hidden rounded-2xl border border-[var(--border-subtle)] bg-[var(--bg-surface)] p-6 shadow-[var(--card-shadow)]">
              {/* Report Header Metadata */}
              <div className="flex flex-wrap items-start justify-between gap-3 border-b border-[var(--border-subtle)] pb-4">
                <div className="min-w-0 flex-1">
                  <div className="flex flex-wrap items-center gap-2">
                    <h3 className="break-words [overflow-wrap:anywhere] text-[18px] font-semibold text-[var(--text-primary)]">
                      {activeReport.extracted_data.page_title ||
                        activeReport.final_url}
                    </h3>
                    <span className="rounded-full border border-[#60A5FA]/25 bg-[#60A5FA]/10 px-2.5 py-0.5 text-[11px] font-medium text-[#60A5FA]">
                      HTTP {activeReport.http_status}
                    </span>
                    <span
                      className={`rounded-full border px-2.5 py-0.5 text-[11px] font-medium ${
                        activeReport.ai_analysis_status === "completed"
                          ? "border-[#22C55E]/25 bg-[#22C55E]/10 text-[#22C55E]"
                          : "border-[#EF4444]/25 bg-[#EF4444]/10 text-[#EF4444]"
                      }`}
                    >
                      AI: {activeReport.ai_analysis_status}
                    </span>
                  </div>
                  <dl className="mt-2 grid min-w-0 gap-x-6 gap-y-1 text-[11px] text-[var(--text-secondary)] sm:grid-cols-2">
                    <div className="min-w-0">
                      <span className="font-medium">Original URL: </span>
                      <span className="break-all font-mono text-[var(--text-primary)]">
                        {activeReport.requested_url}
                      </span>
                    </div>
                    <div className="min-w-0">
                      <span className="font-medium">Final URL: </span>
                      <span className="break-all font-mono text-[var(--text-primary)]">
                        {activeReport.final_url}
                      </span>
                    </div>
                    <div className="min-w-0">
                      <span className="font-medium">Model Used: </span>
                      <span className="break-all font-mono text-[var(--text-primary)]">
                        {activeReport.model_used}
                      </span>
                    </div>
                    <div className="min-w-0">
                      <span className="font-medium">
                        Extraction Completeness:{" "}
                      </span>
                      <span className="font-semibold text-[var(--text-primary)]">
                        {activeReport.extraction_completeness}
                      </span>
                    </div>
                    <div className="min-w-0">
                      <span className="font-medium">Timestamp: </span>
                      <span>
                        {new Date(activeReport.created_at).toLocaleString()}
                      </span>
                    </div>
                    <div className="min-w-0">
                      <span className="font-medium">Analysis ID: </span>
                      <span className="break-all font-mono">
                        {activeReport.analysis_id}
                      </span>
                    </div>
                  </dl>
                </div>

                <button
                  type="button"
                  onClick={() => {
                    setUrlInput(activeReport.requested_url);
                    void startPlanForUrl(activeReport.requested_url);
                  }}
                  disabled={isPlanning}
                  className="inline-flex items-center gap-1.5 rounded-[10px] border border-[var(--border-subtle)] bg-[var(--bg-surface-subtle)] px-3 py-1.5 text-[12px] font-medium text-[var(--text-primary)] hover:bg-[var(--bg-surface-hover)] disabled:opacity-50"
                >
                  <RotateCcw className="h-3.5 w-3.5 text-[var(--accent-bright)]" />
                  <span>Analyze Again</span>
                </button>
              </div>

              {/* Partial / Scope & AI Failure Disclaimers */}
              {activeReport.truncation_disclosure && (
                <div className="rounded-[10px] border border-[#F59E0B]/30 bg-[#F59E0B]/10 px-3.5 py-2.5 text-[12px] text-[#F59E0B]">
                  <strong>Scope &amp; Completeness:</strong>{" "}
                  {activeReport.truncation_disclosure}
                </div>
              )}

              {activeReport.ai_analysis_status !== "completed" && (
                <div
                  role="alert"
                  className="flex items-start gap-2 rounded-[10px] border border-[#EF4444]/30 bg-[#EF4444]/10 px-3.5 py-2.5 text-[12px] font-medium text-[#EF4444]"
                >
                  <AlertCircle className="mt-0.5 h-4 w-4 shrink-0" />
                  <span>
                    Local AI analysis unavailable/failed (
                    {activeReport.ai_error ?? activeReport.ai_analysis_status}).
                    Extracted webpage facts and SEO metrics are preserved below.
                  </span>
                </div>
              )}

              {/* 1. Overview */}
              <section className="space-y-3 border-t border-[var(--border-subtle)] pt-4">
                <h4 className="text-[14px] font-semibold text-[var(--text-primary)]">
                  1. Overview
                </h4>
                <FindingCard
                  label="Short Summary (AI Interpretation)"
                  item={
                    activeReport.ai_analysis?.overall_analysis.short_summary ??
                    null
                  }
                />
                <div className="grid gap-3 sm:grid-cols-2">
                  <FindingCard
                    label="Website Name"
                    item={
                      activeReport.ai_analysis?.website_identity.website_name ??
                      null
                    }
                  />
                  <FindingCard
                    label="Website Category"
                    item={
                      activeReport.ai_analysis?.website_identity
                        .website_category ?? null
                    }
                  />
                  <FindingCard
                    label="Primary Purpose"
                    item={
                      activeReport.ai_analysis?.website_identity
                        .primary_purpose ?? null
                    }
                  />
                  <FindingCard
                    label="Target Audience"
                    item={
                      activeReport.ai_analysis?.website_identity
                        .target_audience ?? null
                    }
                  />
                </div>
              </section>

              {/* 2. Company and Brand */}
              <section className="space-y-3 border-t border-[var(--border-subtle)] pt-4">
                <h4 className="text-[14px] font-semibold text-[var(--text-primary)]">
                  2. Company and Brand
                </h4>
                <div className="grid gap-3 sm:grid-cols-2">
                  <FindingCard
                    label="Organization / Brand"
                    item={
                      activeReport.ai_analysis?.website_identity
                        .organization_or_brand ?? null
                    }
                  />
                  <FindingCard
                    label="About Company"
                    item={
                      activeReport.ai_analysis?.company_information.about ?? null
                    }
                  />
                </div>
              </section>

              {/* 3. Products and Services */}
              <section className="space-y-3 border-t border-[var(--border-subtle)] pt-4">
                <h4 className="text-[14px] font-semibold text-[var(--text-primary)]">
                  3. Products and Services
                </h4>
                <div className="grid gap-4 sm:grid-cols-2">
                  <FindingList
                    title="Products"
                    items={
                      activeReport.ai_analysis?.products_and_services
                        .products ?? []
                    }
                  />
                  <FindingList
                    title="Services"
                    items={
                      activeReport.ai_analysis?.products_and_services
                        .services ?? []
                    }
                  />
                  <FindingList
                    title="Main Offerings"
                    items={
                      activeReport.ai_analysis?.products_and_services
                        .main_offerings ?? []
                    }
                  />
                  <FindingList
                    title="Explicit Pricing Info"
                    items={
                      activeReport.ai_analysis?.products_and_services
                        .pricing_info ?? []
                    }
                  />
                </div>
              </section>

              {/* 4. Website Structure */}
              <section className="space-y-3 border-t border-[var(--border-subtle)] pt-4">
                <h4 className="text-[14px] font-semibold text-[var(--text-primary)]">
                  4. Website Structure
                </h4>
                <div className="grid min-w-0 gap-4 sm:grid-cols-2">
                  <div className="min-w-0 rounded-[10px] border border-[var(--border-subtle)] bg-[var(--bg-surface-subtle)] p-3 text-[12px]">
                    <p className="font-semibold text-[var(--text-primary)]">
                      Extracted Navigation Links (
                      {activeReport.extracted_data.navigation_links.length})
                    </p>
                    {activeReport.extracted_data.navigation_links.length ===
                    0 ? (
                      <p className="mt-1 text-[var(--text-muted)]">
                        No nav links extracted.
                      </p>
                    ) : (
                      <ul className="mt-1.5 max-h-40 space-y-1 overflow-y-auto font-mono text-[11px] text-[var(--text-secondary)]">
                        {activeReport.extracted_data.navigation_links.map(
                          (link, i) => (
                            <li key={i} className="truncate">
                              {link.text} → {link.url}
                            </li>
                          )
                        )}
                      </ul>
                    )}
                  </div>

                  <div className="min-w-0 rounded-[10px] border border-[var(--border-subtle)] bg-[var(--bg-surface-subtle)] p-3 text-[12px]">
                    <p className="font-semibold text-[var(--text-primary)]">
                      Extracted Links Summary
                    </p>
                    <p className="mt-1.5 text-[var(--text-secondary)]">
                      Internal Links:{" "}
                      <strong className="text-[var(--text-primary)]">
                        {activeReport.extracted_data.internal_links.length}
                      </strong>{" "}
                      · External Links:{" "}
                      <strong className="text-[var(--text-primary)]">
                        {activeReport.extracted_data.external_links.length}
                      </strong>
                    </p>
                    <FindingList
                      title="Content Sections (AI)"
                      items={
                        activeReport.ai_analysis?.website_structure
                          .main_content_sections ?? []
                      }
                    />
                  </div>
                </div>
              </section>

              {/* 5. SEO Analysis */}
              <section className="space-y-3 border-t border-[var(--border-subtle)] pt-4">
                <h4 className="text-[14px] font-semibold text-[var(--text-primary)]">
                  5. SEO Analysis (Measured HTML Facts + Observations)
                </h4>
                <div className="grid min-w-0 gap-3 rounded-[10px] border border-[var(--border-subtle)] bg-[var(--bg-surface-subtle)] p-3.5 text-[12px] sm:grid-cols-2">
                  <div className="min-w-0">
                    <span className="text-[var(--text-secondary)]">
                      SEO Title:{" "}
                    </span>
                    <span className="break-words font-medium text-[var(--text-primary)]">
                      {activeReport.seo_metrics.seo_title || "Missing"}
                    </span>
                  </div>
                  <div className="min-w-0">
                    <span className="text-[var(--text-secondary)]">
                      Canonical URL:{" "}
                    </span>
                    <span className="break-all font-mono text-[var(--text-primary)]">
                      {activeReport.seo_metrics.canonical_url || "Not set"}
                    </span>
                  </div>
                  <div className="min-w-0 sm:col-span-2">
                    <span className="text-[var(--text-secondary)]">
                      Meta Description:{" "}
                    </span>
                    <span className="break-words text-[var(--text-primary)]">
                      {activeReport.seo_metrics.meta_description || "Missing"}
                    </span>
                  </div>
                  <div>
                    <span className="text-[var(--text-secondary)]">
                      Heading Counts:{" "}
                    </span>
                    <span className="font-semibold text-[var(--text-primary)]">
                      H1 ({activeReport.seo_metrics.h1_count}) · H2 (
                      {activeReport.seo_metrics.h2_count}) · H3 (
                      {activeReport.seo_metrics.h3_count})
                    </span>
                  </div>
                  <div>
                    <span className="text-[var(--text-secondary)]">
                      Image Alt Tags:{" "}
                    </span>
                    <span className="font-semibold text-[var(--text-primary)]">
                      {activeReport.seo_metrics.image_alt_count}
                    </span>
                  </div>
                  <div className="flex flex-wrap gap-2 sm:col-span-2">
                    {activeReport.seo_metrics.missing_title && (
                      <span className="rounded-full bg-[#EF4444]/15 px-2.5 py-0.5 text-[11px] font-medium text-[#EF4444]">
                        Missing Title
                      </span>
                    )}
                    {activeReport.seo_metrics.missing_description && (
                      <span className="rounded-full bg-[#F59E0B]/15 px-2.5 py-0.5 text-[11px] font-medium text-[#F59E0B]">
                        Missing Description
                      </span>
                    )}
                    {activeReport.seo_metrics.missing_h1 && (
                      <span className="rounded-full bg-[#EF4444]/15 px-2.5 py-0.5 text-[11px] font-medium text-[#EF4444]">
                        Missing H1
                      </span>
                    )}
                    {activeReport.seo_metrics.multiple_h1 && (
                      <span className="rounded-full bg-[#F59E0B]/15 px-2.5 py-0.5 text-[11px] font-medium text-[#F59E0B]">
                        Multiple H1 Headings ({activeReport.seo_metrics.h1_count})
                      </span>
                    )}
                  </div>
                </div>
                <FindingList
                  title="Structural SEO Observations"
                  items={activeReport.ai_analysis?.seo_observations ?? []}
                />
              </section>

              {/* 6. Technologies and Integrations */}
              <section className="space-y-3 border-t border-[var(--border-subtle)] pt-4">
                <h4 className="text-[14px] font-semibold text-[var(--text-primary)]">
                  6. Technologies and Integrations
                </h4>
                <div className="grid gap-4 sm:grid-cols-2">
                  <FindingList
                    title="Confirmed Evidence (Directly Observed)"
                    items={
                      activeReport.ai_analysis?.technology_and_integrations
                        .confirmed_evidence ?? []
                    }
                    emptyLabel="No directly observable technology markers detected."
                  />
                  <FindingList
                    title="Possible Indicators (Inferred)"
                    items={
                      activeReport.ai_analysis?.technology_and_integrations
                        .possible_indicators ?? []
                    }
                    emptyLabel="No additional technology indicators inferred."
                  />
                </div>
              </section>

              {/* 7. Contact Information */}
              <section className="space-y-3 border-t border-[var(--border-subtle)] pt-4">
                <h4 className="text-[14px] font-semibold text-[var(--text-primary)]">
                  7. Contact Information
                </h4>
                <div className="grid min-w-0 gap-4 md:grid-cols-2">
                  <FindingList
                    title="Contacts"
                    items={
                      activeReport.ai_analysis?.company_information
                        .contact_info ?? []
                    }
                  />
                  <FindingList
                    title="Addresses"
                    items={
                      activeReport.ai_analysis?.company_information.address ?? []
                    }
                  />
                  <div className="min-w-0 md:col-span-2">
                    <FindingList
                      title="Social Links"
                      items={
                        activeReport.ai_analysis?.company_information
                          .social_links ?? []
                      }
                    />
                  </div>
                </div>
              </section>

              {/* 8. Key Findings */}
              <section className="space-y-3 border-t border-[var(--border-subtle)] pt-4">
                <h4 className="text-[14px] font-semibold text-[var(--text-primary)]">
                  8. Key Findings
                </h4>
                <div className="grid min-w-0 gap-4 md:grid-cols-2">
                  <FindingList
                    title="Main Strengths"
                    items={
                      activeReport.ai_analysis?.overall_analysis
                        .main_strengths ?? []
                    }
                  />
                  <FindingList
                    title="Missing or Unclear"
                    items={
                      activeReport.ai_analysis?.overall_analysis
                        .missing_or_unclear ?? []
                    }
                  />
                  <div className="min-w-0 md:col-span-2">
                    <FindingList
                      title="Key Observations"
                      items={
                        activeReport.ai_analysis?.overall_analysis
                          .key_observations ?? []
                      }
                    />
                  </div>
                </div>
              </section>

              {/* 9. Sources and Evidence */}
              <section className="space-y-3 border-t border-[var(--border-subtle)] pt-4">
                <h4 className="text-[14px] font-semibold text-[var(--text-primary)]">
                  9. Sources and Evidence (Raw Extracted Facts)
                </h4>
                <div className="rounded-[10px] border border-[#F59E0B]/30 bg-[#F59E0B]/10 px-3 py-2 text-[11px] text-[#F59E0B]">
                  {activeReport.extracted_data.untrusted_data_notice}
                </div>
                <dl className="grid min-w-0 gap-2 rounded-[10px] border border-[var(--border-subtle)] bg-[var(--bg-surface-subtle)] p-3.5 text-[12px] sm:grid-cols-2">
                  <div className="min-w-0">
                    <dt className="text-[var(--text-secondary)]">
                      Open Graph Title
                    </dt>
                    <dd className="break-words font-medium text-[var(--text-primary)]">
                      {activeReport.extracted_data.og_title || "Not present"}
                    </dd>
                  </div>
                  <div className="min-w-0">
                    <dt className="text-[var(--text-secondary)]">
                      Content Bytes / Chars
                    </dt>
                    <dd className="font-mono text-[var(--text-primary)]">
                      {activeReport.extracted_data.content_length} B /{" "}
                      {activeReport.extracted_data.raw_char_count} chars
                    </dd>
                  </div>
                  <div className="min-w-0 sm:col-span-2">
                    <dt className="text-[var(--text-secondary)]">
                      Readable Page Text Excerpt
                    </dt>
                    <dd className="mt-1 max-h-48 overflow-y-auto whitespace-pre-wrap break-words [overflow-wrap:anywhere] rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface)] p-2.5 font-mono text-[11px] text-[var(--text-primary)]">
                      {activeReport.extracted_data.readable_text ||
                        "(Empty readable text)"}
                    </dd>
                  </div>
                </dl>
              </section>
            </div>
          )}

          {!activeTask && !activeReport && !isLoadingReport && (
            <div className="rounded-2xl border border-dashed border-[var(--border-strong)] bg-[var(--bg-surface)] p-10 text-center text-[13px] text-[var(--text-secondary)]">
              Paste a public website URL above and click{" "}
              <strong className="text-[var(--text-primary)]">
                Analyze Website
              </strong>
              , or select a persisted analysis from the left panel.
              <div className="mt-2 inline-flex items-center gap-1 text-[11px] text-[var(--text-muted)]">
                <ExternalLink className="h-3 w-3" />
                <span>Every fetch requires explicit human approval first.</span>
              </div>
            </div>
          )}
        </section>
      </div>

      <ConfirmDialog
        open={rejectConfirmOpen}
        title="Reject website fetch plan?"
        description="Rejecting blocks execution of this planned web.fetch_page task."
        confirmLabel="Reject"
        busy={isMutating}
        onConfirm={() => void handleConfirmReject()}
        onCancel={() => setRejectConfirmOpen(false)}
      />
    </div>
  );
}
