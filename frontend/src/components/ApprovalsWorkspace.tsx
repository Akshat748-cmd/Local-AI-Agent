"use client";

import { useCallback, useEffect, useState } from "react";
import {
  AlertCircle,
  CheckCircle2,
  Loader2,
  Play,
  RefreshCw,
  ShieldCheck,
  XCircle,
} from "lucide-react";
import { ConfirmDialog } from "@/components/ConfirmDialog";
import { ExecutionPanel } from "@/components/ExecutionPanel";
import { PlanDetailsView } from "@/components/PlanDetailsView";
import {
  approveTask,
  executeTask,
  listTasks,
  rejectTask,
  type TaskExecutionState,
  type TaskPlan,
} from "@/lib/tasks";

export function ApprovalsWorkspace() {
  const [tasks, setTasks] = useState<TaskPlan[]>([]);
  const [executions, setExecutions] = useState<
    Record<string, TaskExecutionState>
  >({});
  const [comments, setComments] = useState<Record<string, string>>({});
  const [isLoading, setIsLoading] = useState(true);
  const [activeTaskId, setActiveTaskId] = useState<string | null>(null);
  const [rejectCandidate, setRejectCandidate] = useState<TaskPlan | null>(null);
  const [errorMessage, setErrorMessage] = useState<string | null>(null);

  const loadTasks = useCallback(async () => {
    setIsLoading(true);
    try {
      const items = await listTasks();
      setTasks(items);
      setErrorMessage(null);
    } catch (err) {
      setErrorMessage(
        err instanceof Error ? err.message : "Failed to load approval queue."
      );
    } finally {
      setIsLoading(false);
    }
  }, []);

  useEffect(() => {
    void loadTasks();
  }, [loadTasks]);

  const handleApprove = async (plan: TaskPlan) => {
    if (activeTaskId) return;
    setActiveTaskId(plan.task_id);
    setErrorMessage(null);
    try {
      const updated = await approveTask(
        plan.task_id,
        plan.plan_version,
        plan.plan_hash,
        comments[plan.task_id]
      );
      setTasks((prev) =>
        prev.map((item) =>
          item.task_id === plan.task_id ? updated.plan : item
        )
      );
    } catch (err) {
      setErrorMessage(
        err instanceof Error ? err.message : "Failed to approve plan."
      );
    } finally {
      setActiveTaskId(null);
    }
  };

  const confirmReject = async () => {
    if (!rejectCandidate || activeTaskId) return;
    const plan = rejectCandidate;
    setActiveTaskId(plan.task_id);
    setErrorMessage(null);
    try {
      const updated = await rejectTask(
        plan.task_id,
        plan.plan_version,
        comments[plan.task_id]
      );
      setTasks((prev) =>
        prev.map((item) =>
          item.task_id === plan.task_id ? updated.plan : item
        )
      );
      setRejectCandidate(null);
    } catch (err) {
      setErrorMessage(
        err instanceof Error ? err.message : "Failed to reject plan."
      );
    } finally {
      setActiveTaskId(null);
    }
  };

  const handleExecute = async (plan: TaskPlan) => {
    if (activeTaskId) return;
    setActiveTaskId(plan.task_id);
    setErrorMessage(null);
    try {
      const updated = await executeTask(
        plan.task_id,
        plan.plan_version,
        plan.plan_hash
      );
      setTasks((prev) =>
        prev.map((item) =>
          item.task_id === plan.task_id ? updated.plan : item
        )
      );
      if (updated.execution) {
        setExecutions((prev) => ({
          ...prev,
          [plan.task_id]: updated.execution!,
        }));
      }
    } catch (err) {
      setErrorMessage(
        err instanceof Error ? err.message : "Failed to execute approved plan."
      );
    } finally {
      setActiveTaskId(null);
    }
  };

  const pendingPlans = tasks.filter(
    (task) => task.status === "AWAITING_APPROVAL"
  );
  const reviewedPlans = tasks.filter(
    (task) => task.status !== "AWAITING_APPROVAL"
  );

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-3 rounded-2xl border border-[var(--border-subtle)] bg-[var(--bg-surface)] p-5 shadow-[var(--card-shadow)]">
        <div className="flex items-center gap-3">
          <div className="flex h-9 w-9 items-center justify-center rounded-[10px] border border-[#7047EB]/30 bg-[var(--accent-light)] text-[var(--accent-bright)]">
            <ShieldCheck className="h-5 w-5" />
          </div>
          <div>
            <h2 className="text-[15px] font-semibold text-[var(--text-primary)]">
              Pending Approval Queue ({pendingPlans.length})
            </h2>
            <p className="text-[12px] text-[var(--text-secondary)]">
              Approvals bind strictly on the backend to the exact plan version
              and canonical step arguments.
            </p>
          </div>
        </div>
        <button
          type="button"
          onClick={() => void loadTasks()}
          disabled={isLoading}
          className="inline-flex items-center gap-1.5 rounded-[10px] border border-[var(--border-subtle)] bg-[var(--bg-surface-subtle)] px-3 py-1.5 text-[12px] font-medium text-[var(--text-primary)] hover:bg-[var(--bg-surface-hover)] disabled:opacity-50"
        >
          <RefreshCw
            className={`h-3.5 w-3.5 text-[var(--text-secondary)] ${isLoading ? "animate-spin" : ""}`}
          />
          <span>Refresh</span>
        </button>
      </div>

      {errorMessage && (
        <div
          role="alert"
          className="flex items-center gap-2 rounded-2xl border border-[#EF4444]/30 bg-[#EF4444]/10 px-4 py-3 text-[13px] font-medium text-[#EF4444]"
        >
          <AlertCircle className="h-4 w-4 shrink-0" />
          <span>{errorMessage}</span>
        </div>
      )}

      {isLoading && tasks.length === 0 ? (
        <div className="rounded-2xl border border-[var(--border-subtle)] bg-[var(--bg-surface)] p-8 text-center text-[12px] text-[var(--text-secondary)]">
          Loading persisted approval queue...
        </div>
      ) : pendingPlans.length === 0 ? (
        <div className="rounded-2xl border border-dashed border-[var(--border-strong)] bg-[var(--bg-surface)] p-8 text-center text-[12px] text-[var(--text-secondary)]">
          No plans currently awaiting approval. Generate a new task plan in
          Workspaces or Chat to review it here.
        </div>
      ) : (
        <div className="space-y-4">
          {pendingPlans.map((plan) => {
            const isBusy = activeTaskId === plan.task_id;
            const hasWriteOp = plan.steps.some(
              (s) =>
                s.tool_name === "notes.save_summary" ||
                s.tool_name === "workspace.write_file" ||
                s.tool_name === "system.run_command"
            );
            return (
              <section
                key={plan.task_id}
                className="rounded-2xl border border-[var(--border-subtle)] bg-[var(--bg-surface)] p-5 shadow-[var(--card-shadow)]"
              >
                <div
                  className={`mb-4 flex items-center justify-between rounded-[10px] border px-3.5 py-2 text-[11px] font-semibold uppercase tracking-wide ${
                    hasWriteOp
                      ? "border-[#F59E0B]/30 bg-[#F59E0B]/10 text-[#F59E0B]"
                      : "border-[#60A5FA]/25 bg-[#60A5FA]/10 text-[#60A5FA]"
                  }`}
                >
                  <span>
                    {hasWriteOp ? "WRITE OPERATIONS" : "READ-ONLY OPERATIONS"}
                  </span>
                  <span className="font-mono normal-case">
                    Version {plan.plan_version}
                  </span>
                </div>

                <PlanDetailsView plan={plan} />

                <div className="mt-5 flex flex-col gap-3 border-t border-[var(--border-subtle)] pt-4 sm:flex-row sm:items-center sm:justify-between">
                  <input
                    type="text"
                    value={comments[plan.task_id] ?? ""}
                    onChange={(e) =>
                      setComments((prev) => ({
                        ...prev,
                        [plan.task_id]: e.target.value,
                      }))
                    }
                    disabled={isBusy}
                    placeholder="Optional approval comment or rejection reason"
                    aria-label={`Review note for ${plan.objective}`}
                    className="flex-1 rounded-[10px] border border-[var(--border-subtle)] bg-[var(--bg-surface-subtle)] px-3 py-2 text-[12px] text-[var(--text-primary)] placeholder:text-[var(--text-muted)] focus:border-[#7047EB] focus:outline-none"
                  />

                  <div className="flex items-center gap-2">
                    <button
                      type="button"
                      onClick={() => setRejectCandidate(plan)}
                      disabled={isBusy}
                      className="inline-flex items-center gap-1.5 rounded-[10px] border border-[#EF4444]/30 bg-[var(--bg-surface-subtle)] px-3.5 py-2 text-[12px] font-medium text-[#EF4444] transition-colors hover:bg-[#EF4444]/10 disabled:opacity-50"
                    >
                      <XCircle className="h-4 w-4" />
                      <span>Reject</span>
                    </button>
                    <button
                      type="button"
                      onClick={() => void handleApprove(plan)}
                      disabled={isBusy}
                      className="inline-flex items-center gap-1.5 rounded-[10px] bg-[#7047EB] px-4 py-2 text-[12px] font-medium text-white transition-colors hover:bg-[#5F37D6] disabled:opacity-50"
                    >
                      <CheckCircle2 className="h-4 w-4" />
                      <span>Approve v{plan.plan_version}</span>
                    </button>
                  </div>
                </div>
              </section>
            );
          })}
        </div>
      )}

      {reviewedPlans.length > 0 && (
        <div className="space-y-3">
          <h3 className="text-[11px] font-semibold uppercase tracking-wide text-[var(--text-secondary)]">
            Reviewed &amp; Other Tasks ({reviewedPlans.length})
          </h3>
          <div className="space-y-3">
            {reviewedPlans.map((plan) => {
              const isBusy = activeTaskId === plan.task_id;
              const exec = executions[plan.task_id];
              return (
                <section
                  key={plan.task_id}
                  className="rounded-2xl border border-[var(--border-subtle)] bg-[var(--bg-surface)] p-5 shadow-[var(--card-shadow)]"
                >
                  <PlanDetailsView plan={plan} />

                  {plan.status === "APPROVED" &&
                    plan.approval_status === "APPROVED" && (
                      <div className="mt-4 flex justify-end border-t border-[var(--border-subtle)] pt-3">
                        <button
                          type="button"
                          onClick={() => void handleExecute(plan)}
                          disabled={isBusy}
                          className="inline-flex items-center gap-1.5 rounded-[10px] bg-[#7047EB] px-3.5 py-2 text-[12px] font-medium text-white transition-colors hover:bg-[#5F37D6] disabled:opacity-50"
                        >
                          {isBusy ? (
                            <Loader2 className="h-3.5 w-3.5 animate-spin" />
                          ) : (
                            <Play className="h-3.5 w-3.5" />
                          )}
                          <span>
                            {isBusy ? "Executing..." : "Execute Approved Plan"}
                          </span>
                        </button>
                      </div>
                    )}

                  {exec && <ExecutionPanel execution={exec} />}
                </section>
              );
            })}
          </div>
        </div>
      )}

      <ConfirmDialog
        open={rejectCandidate !== null}
        title="Reject this execution plan?"
        description="Rejecting prevents this plan version from executing. You can include an optional reason in the review note field."
        confirmLabel="Confirm Reject"
        busy={activeTaskId !== null}
        onConfirm={() => void confirmReject()}
        onCancel={() => setRejectCandidate(null)}
      />
    </div>
  );
}
