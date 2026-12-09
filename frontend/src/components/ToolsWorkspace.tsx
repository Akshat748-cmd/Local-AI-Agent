"use client";

import Link from "next/link";
import { useCallback, useEffect, useState, type FormEvent } from "react";
import {
  AlertCircle,
  ArrowRight,
  CheckCircle2,
  Loader2,
  Lock,
  RefreshCw,
  ShieldCheck,
  Wrench,
} from "lucide-react";
import { createTaskPlan, listTasks, type TaskDetailResponse } from "@/lib/tasks";
import {
  fetchRegisteredTools,
  type RegisteredToolInfo,
} from "@/lib/workspace";

export function ToolsWorkspace() {
  const [tools, setTools] = useState<RegisteredToolInfo[]>([]);
  const [pendingApprovals, setPendingApprovals] = useState<number>(0);
  const [isLoading, setIsLoading] = useState(true);
  const [errorMessage, setErrorMessage] = useState<string | null>(null);

  const [instruction, setInstruction] = useState("");
  const [isPlanning, setIsPlanning] = useState(false);
  const [createdPlan, setCreatedPlan] = useState<TaskDetailResponse | null>(
    null
  );

  const loadToolsData = useCallback(async () => {
    setIsLoading(true);
    try {
      const [catalog, tasks] = await Promise.all([
        fetchRegisteredTools(),
        listTasks(),
      ]);
      setTools(catalog);
      setPendingApprovals(
        tasks.filter((t) => t.status === "AWAITING_APPROVAL").length
      );
      setErrorMessage(null);
    } catch (err) {
      setErrorMessage(
        err instanceof Error
          ? err.message
          : "Failed to load registered tools from backend."
      );
    } finally {
      setIsLoading(false);
    }
  }, []);

  useEffect(() => {
    void loadToolsData();
  }, [loadToolsData]);

  const handlePlanSubmit = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    const trimmed = instruction.trim();
    if (!trimmed || isPlanning) return;
    setIsPlanning(true);
    setErrorMessage(null);
    try {
      const detail = await createTaskPlan(trimmed);
      setCreatedPlan(detail);
      setInstruction("");
      await loadToolsData();
    } catch (err) {
      setErrorMessage(
        err instanceof Error ? err.message : "Failed to create tool task plan."
      );
    } finally {
      setIsPlanning(false);
    }
  };

  const enabledTools = tools.filter((t) => t.executable);
  const disabledTools = tools.filter((t) => !t.executable);

  return (
    <div className="space-y-6">
      <section className="flex flex-wrap items-center justify-between gap-3 rounded-2xl border border-[var(--border-subtle)] bg-[var(--bg-surface)] p-5 shadow-[var(--card-shadow)]">
        <div className="flex items-center gap-3">
          <div className="flex h-9 w-9 items-center justify-center rounded-[10px] border border-[#7047EB]/30 bg-[var(--accent-light)] text-[var(--accent-bright)]">
            <Wrench className="h-4.5 w-4.5" />
          </div>
          <div>
            <h2 className="text-[15px] font-semibold text-[var(--text-primary)]">
              Registered Local Tools &amp; Execution Gate
            </h2>
            <p className="text-[12px] text-[var(--text-secondary)]">
              All tools run only inside explicit human-approved task plans.
            </p>
          </div>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <Link
            href="/approvals"
            className="inline-flex items-center gap-1.5 rounded-[10px] border border-[var(--border-accent)] bg-[var(--accent-light)] px-3 py-1.5 text-[12px] font-medium text-[var(--accent-bright)] hover:brightness-110"
          >
            <ShieldCheck className="h-3.5 w-3.5" />
            <span>Approvals Queue ({pendingApprovals})</span>
          </Link>
          <button
            type="button"
            onClick={() => void loadToolsData()}
            disabled={isLoading}
            className="inline-flex items-center gap-1.5 rounded-[10px] border border-[var(--border-subtle)] bg-[var(--bg-surface-subtle)] px-3 py-1.5 text-[12px] font-medium text-[var(--text-primary)] hover:bg-[var(--bg-surface-hover)] disabled:opacity-50"
          >
            <RefreshCw
              className={`h-3.5 w-3.5 text-[var(--text-secondary)] ${isLoading ? "animate-spin" : ""}`}
            />
            <span>Refresh</span>
          </button>
        </div>
      </section>

      {/* Quick Plan Launcher */}
      <section className="rounded-2xl border border-[var(--border-subtle)] bg-[var(--bg-surface)] p-5 shadow-[var(--card-shadow)]">
        <h3 className="text-[14px] font-semibold text-[var(--text-primary)]">
          Run a Tool via Approval-Gated Plan
        </h3>
        <p className="mt-0.5 text-[12px] text-[var(--text-secondary)]">
          Describe what you want to do with workspace files, notes, or public
          webpages.
        </p>

        <form
          onSubmit={handlePlanSubmit}
          className="mt-3 flex flex-col gap-3 sm:flex-row"
        >
          <input
            type="text"
            value={instruction}
            onChange={(e) => setInstruction(e.target.value)}
            disabled={isPlanning}
            aria-label="Tool task instruction"
            placeholder="e.g., List files in workspace root or save a summary note"
            className="flex-1 rounded-[10px] border border-[var(--border-subtle)] bg-[var(--bg-surface-subtle)] px-3.5 py-2 text-[13px] text-[var(--text-primary)] placeholder:text-[var(--text-muted)] focus:border-[#7047EB] focus:outline-none"
          />
          <button
            type="submit"
            disabled={isPlanning || !instruction.trim()}
            className="inline-flex items-center justify-center gap-2 rounded-[10px] bg-gradient-to-r from-[#7C3AED] to-[#7047EB] px-4 py-2 text-[13px] font-medium text-white shadow-[0_2px_10px_rgba(112,71,235,0.35)] hover:brightness-110 disabled:cursor-not-allowed disabled:opacity-45"
          >
            {isPlanning ? (
              <Loader2 className="h-4 w-4 animate-spin" />
            ) : (
              <Wrench className="h-4 w-4" />
            )}
            <span>{isPlanning ? "Creating Plan..." : "Create Tool Plan"}</span>
          </button>
        </form>

        {createdPlan && (
          <div className="mt-4 flex flex-wrap items-center justify-between gap-3 rounded-xl border border-[#7047EB]/40 bg-[var(--accent-light)] p-3.5">
            <div className="flex items-start gap-2.5">
              <CheckCircle2 className="mt-0.5 h-4 w-4 shrink-0 text-[var(--accent-bright)]" />
              <div>
                <p className="text-[13px] font-semibold text-[var(--text-primary)]">
                  Plan created: {createdPlan.plan.objective}
                </p>
                <p className="mt-0.5 text-[11px] text-[var(--text-secondary)]">
                  Status: {createdPlan.plan.status} ·{" "}
                  {createdPlan.plan.steps.length} steps
                </p>
              </div>
            </div>
            <Link
              href="/approvals"
              className="inline-flex items-center gap-1 rounded-[10px] bg-[#7047EB] px-3 py-1.5 text-[12px] font-medium text-white hover:bg-[#5F37D6]"
            >
              <span>Review &amp; Approve</span>
              <ArrowRight className="h-3.5 w-3.5" />
            </Link>
          </div>
        )}
      </section>

      {errorMessage && (
        <div
          role="alert"
          className="flex items-center gap-2 rounded-2xl border border-[#EF4444]/30 bg-[#EF4444]/10 px-4 py-3 text-[13px] font-medium text-[#EF4444]"
        >
          <AlertCircle className="h-4 w-4 shrink-0" />
          <span>{errorMessage}</span>
        </div>
      )}

      {isLoading && tools.length === 0 ? (
        <div className="rounded-2xl border border-[var(--border-subtle)] bg-[var(--bg-surface)] p-8 text-center text-[12px] text-[var(--text-secondary)]">
          Loading registered tool catalog from FastAPI backend...
        </div>
      ) : (
        <div className="grid gap-6 md:grid-cols-2">
          <section className="rounded-2xl border border-[var(--border-subtle)] bg-[var(--bg-surface)] p-5 shadow-[var(--card-shadow)]">
            <h3 className="text-[13px] font-semibold uppercase tracking-wide text-[var(--text-primary)]">
              Enabled Tools ({enabledTools.length})
            </h3>
            <div className="mt-3 space-y-3">
              {enabledTools.map((tool) => (
                <div
                  key={tool.name}
                  className="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-subtle)] p-4"
                >
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <span className="font-mono text-[13px] font-semibold text-[var(--text-primary)]">
                      {tool.name}
                    </span>
                    <div className="flex items-center gap-1.5">
                      <span className="rounded-full border border-[#60A5FA]/25 bg-[#60A5FA]/10 px-2 py-0.5 text-[10px] font-medium text-[#60A5FA]">
                        {tool.operation_mode === "write" ? "Write" : "Read-Only"}
                      </span>
                      <span className="rounded-full border border-[#22C55E]/25 bg-[#22C55E]/10 px-2 py-0.5 text-[10px] font-medium text-[#22C55E]">
                        Enabled
                      </span>
                    </div>
                  </div>
                  <p className="mt-1.5 text-[12px] text-[var(--text-secondary)]">
                    {tool.description}
                  </p>
                  <p className="mt-2 font-mono text-[11px] text-[var(--text-muted)]">
                    Args: {tool.parameters_hint}
                  </p>
                </div>
              ))}
            </div>
          </section>

          <section className="rounded-2xl border border-[var(--border-subtle)] bg-[var(--bg-surface)] p-5 shadow-[var(--card-shadow)]">
            <h3 className="text-[13px] font-semibold uppercase tracking-wide text-[var(--text-primary)]">
              Restricted Tools ({disabledTools.length})
            </h3>
            <div className="mt-3 space-y-3">
              {disabledTools.map((tool) => (
                <div
                  key={tool.name}
                  className="rounded-xl border border-[#EF4444]/25 bg-[#EF4444]/5 p-4"
                >
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <span className="font-mono text-[13px] font-semibold text-[var(--text-primary)]">
                      {tool.name}
                    </span>
                    <span className="inline-flex items-center gap-1 rounded-full border border-[#EF4444]/25 bg-[#EF4444]/10 px-2 py-0.5 text-[10px] font-medium text-[#EF4444]">
                      <Lock className="h-3 w-3" />
                      Disabled
                    </span>
                  </div>
                  <p className="mt-1.5 text-[12px] text-[var(--text-secondary)]">
                    {tool.description}
                  </p>
                </div>
              ))}
            </div>
          </section>
        </div>
      )}
    </div>
  );
}
