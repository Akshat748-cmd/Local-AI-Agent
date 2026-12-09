"use client";

import Link from "next/link";
import {
  useCallback,
  useEffect,
  useRef,
  useState,
  type FormEvent,
} from "react";
import {
  AlertCircle,
  Ban,
  Loader2,
  Play,
  Plus,
  RefreshCw,
  ShieldCheck,
} from "lucide-react";
import { ConfirmDialog } from "@/components/ConfirmDialog";
import { ExecutionPanel } from "@/components/ExecutionPanel";
import { PlanDetailsView } from "@/components/PlanDetailsView";
import { RiskBadge, TaskStatusBadge } from "@/components/TaskBadges";
import { fetchSystemStatus } from "@/lib/health";
import {
  cancelTask,
  createTaskPlan,
  executeTask,
  getTaskDetail,
  getTaskLogs,
  listTasks,
  type ExecutionLogEntry,
  type TaskDetailResponse,
  type TaskPlan,
} from "@/lib/tasks";

export function TasksWorkspace() {
  const [instruction, setInstruction] = useState("");
  const [tasks, setTasks] = useState<TaskPlan[]>([]);
  const [selectedDetail, setSelectedDetail] =
    useState<TaskDetailResponse | null>(null);
  const [executionLogs, setExecutionLogs] = useState<ExecutionLogEntry[]>([]);
  const [isLoading, setIsLoading] = useState(true);
  const [isPlanning, setIsPlanning] = useState(false);
  const [isMutating, setIsMutating] = useState(false);
  const [isExecuting, setIsExecuting] = useState(false);
  const [cancelTargetId, setCancelTargetId] = useState<string | null>(null);
  const [errorMessage, setErrorMessage] = useState<string | null>(null);
  const [configuredModel, setConfiguredModel] = useState<string | null>(null);

  const planningRef = useRef(false);
  const executingRef = useRef(false);

  const loadLogsIfPresent = useCallback(async (detail: TaskDetailResponse) => {
    if (detail.execution) {
      try {
        const logs = await getTaskLogs(detail.plan.task_id);
        setExecutionLogs(logs);
      } catch {
        setExecutionLogs([]);
      }
    } else {
      setExecutionLogs([]);
    }
  }, []);

  const refreshTasks = useCallback(
    async (selectTaskId?: string) => {
      setIsLoading(true);
      try {
        const items = await listTasks();
        setTasks(items);
        const targetId = selectTaskId ?? items[0]?.task_id;
        if (targetId) {
          const detail = await getTaskDetail(targetId);
          setSelectedDetail(detail);
          await loadLogsIfPresent(detail);
        } else {
          setSelectedDetail(null);
          setExecutionLogs([]);
        }
        setErrorMessage(null);
      } catch (err) {
        setErrorMessage(
          err instanceof Error ? err.message : "Failed to load tasks."
        );
      } finally {
        setIsLoading(false);
      }
    },
    [loadLogsIfPresent]
  );

  useEffect(() => {
    void refreshTasks();
    void fetchSystemStatus()
      .then((sys) => setConfiguredModel(sys.ollama.model))
      .catch(() => setConfiguredModel(null));
  }, [refreshTasks]);

  const handlePlanSubmit = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    const trimmed = instruction.trim();
    if (!trimmed) {
      setErrorMessage("Please enter a task instruction before planning.");
      return;
    }
    if (planningRef.current) {
      return;
    }

    planningRef.current = true;
    setIsPlanning(true);
    setErrorMessage(null);

    try {
      const created = await createTaskPlan(trimmed);
      setInstruction("");
      setTasks((prev) => [created.plan, ...prev]);
      setSelectedDetail(created);
      setExecutionLogs([]);
    } catch (err) {
      setErrorMessage(
        err instanceof Error ? err.message : "Failed to generate task plan."
      );
    } finally {
      planningRef.current = false;
      setIsPlanning(false);
    }
  };

  const handleSelectTask = async (taskId: string) => {
    try {
      const detail = await getTaskDetail(taskId);
      setSelectedDetail(detail);
      await loadLogsIfPresent(detail);
      setErrorMessage(null);
    } catch (err) {
      setErrorMessage(
        err instanceof Error ? err.message : "Failed to load task details."
      );
    }
  };

  const handleExecute = async (plan: TaskPlan) => {
    if (executingRef.current || isExecuting) return;
    executingRef.current = true;
    setIsExecuting(true);
    setErrorMessage(null);
    try {
      const updated = await executeTask(
        plan.task_id,
        plan.plan_version,
        plan.plan_hash
      );
      setSelectedDetail(updated);
      setTasks((prev) =>
        prev.map((item) =>
          item.task_id === plan.task_id ? updated.plan : item
        )
      );
      await loadLogsIfPresent(updated);
    } catch (err) {
      setErrorMessage(
        err instanceof Error ? err.message : "Task execution failed."
      );
    } finally {
      executingRef.current = false;
      setIsExecuting(false);
    }
  };

  const confirmCancel = async () => {
    if (!cancelTargetId || isMutating) return;
    setIsMutating(true);
    setErrorMessage(null);
    try {
      const updated = await cancelTask(
        cancelTargetId,
        "Cancelled by user from Tasks view"
      );
      setSelectedDetail(updated);
      setTasks((prev) =>
        prev.map((item) =>
          item.task_id === cancelTargetId ? updated.plan : item
        )
      );
      setCancelTargetId(null);
    } catch (err) {
      setErrorMessage(
        err instanceof Error ? err.message : "Failed to cancel task."
      );
    } finally {
      setIsMutating(false);
    }
  };

  const pendingCount = tasks.filter(
    (t) => t.status === "AWAITING_APPROVAL"
  ).length;

  return (
    <div className="space-y-6">
      {/* Task Planner Form */}
      <section className="rounded-2xl border border-[var(--border-subtle)] bg-[var(--bg-surface)] p-5 shadow-[var(--card-shadow)]">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div>
            <h2 className="text-[15px] font-semibold text-[var(--text-primary)]">
              Create Execution Plan
            </h2>
            <p className="mt-0.5 text-[12px] text-[var(--text-secondary)]">
              {configuredModel
                ? `Uses your configured local model (${configuredModel}) to break instructions into ordered steps.`
                : "Uses your configured local Ollama model to break instructions into ordered steps."}{" "}
              Every executable plan requires explicit approval before execution.
            </p>
          </div>
          <div className="flex flex-wrap items-center gap-2">
            <Link
              href="/approvals"
              className="inline-flex items-center gap-1.5 rounded-[10px] border border-[var(--border-accent)] bg-[var(--accent-light)] px-3 py-1.5 text-[12px] font-medium text-[var(--accent-bright)] hover:brightness-110"
            >
              <ShieldCheck className="h-3.5 w-3.5" />
              <span>Approvals ({pendingCount})</span>
            </Link>
            <button
              type="button"
              onClick={() => void refreshTasks(selectedDetail?.plan.task_id)}
              disabled={isLoading}
              className="inline-flex items-center gap-1.5 rounded-[10px] border border-[var(--border-subtle)] bg-[var(--bg-surface-subtle)] px-3 py-1.5 text-[12px] font-medium text-[var(--text-primary)] hover:bg-[var(--bg-surface-hover)] disabled:opacity-50"
            >
              <RefreshCw
                className={`h-3.5 w-3.5 text-[var(--text-secondary)] ${isLoading ? "animate-spin" : ""}`}
              />
              <span>Refresh</span>
            </button>
          </div>
        </div>

        <form
          onSubmit={handlePlanSubmit}
          className="mt-4 flex flex-col gap-3 sm:flex-row"
        >
          <input
            type="text"
            value={instruction}
            onChange={(e) => setInstruction(e.target.value)}
            disabled={isPlanning}
            placeholder="Describe a task (e.g., List workspace files, analyze a public webpage, or save a summary note)"
            aria-label="Task instruction"
            className="flex-1 rounded-[10px] border border-[var(--border-subtle)] bg-[var(--bg-surface-subtle)] px-3.5 py-2 text-[13px] text-[var(--text-primary)] placeholder:text-[var(--text-muted)] focus:border-[#7047EB] focus:outline-none disabled:opacity-60"
          />
          <button
            type="submit"
            disabled={isPlanning || !instruction.trim()}
            className="inline-flex items-center justify-center gap-2 rounded-[10px] bg-gradient-to-r from-[#7C3AED] to-[#7047EB] px-4 py-2 text-[13px] font-medium text-white shadow-[0_2px_10px_rgba(112,71,235,0.35)] transition-all hover:brightness-110 disabled:cursor-not-allowed disabled:opacity-45"
          >
            {isPlanning ? (
              <Loader2 className="h-4 w-4 animate-spin" />
            ) : (
              <Plus className="h-4 w-4" />
            )}
            <span>{isPlanning ? "Planning..." : "Generate Plan"}</span>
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

      {/* Task List & Detail Split */}
      <div className="grid gap-6 lg:grid-cols-12">
        <section className="space-y-3 lg:col-span-5">
          <h3 className="text-[11px] font-semibold uppercase tracking-wide text-[var(--text-secondary)]">
            Planned Tasks ({tasks.length})
          </h3>

          {isLoading && tasks.length === 0 ? (
            <div className="rounded-2xl border border-[var(--border-subtle)] bg-[var(--bg-surface)] p-6 text-center text-[12px] text-[var(--text-secondary)]">
              Loading persisted tasks...
            </div>
          ) : tasks.length === 0 ? (
            <div className="rounded-2xl border border-dashed border-[var(--border-strong)] bg-[var(--bg-surface)] p-6 text-center text-[12px] text-[var(--text-secondary)]">
              No tasks planned yet. Submit an instruction above to generate a
              structured plan.
            </div>
          ) : (
            <div className="space-y-2.5">
              {tasks.map((task) => {
                const isSelected =
                  selectedDetail?.plan.task_id === task.task_id;
                const toolNames = Array.from(
                  new Set(
                    task.steps
                      .map((s) => s.tool_name)
                      .filter((name): name is string => Boolean(name))
                  )
                );
                return (
                  <button
                    key={task.task_id}
                    type="button"
                    onClick={() => void handleSelectTask(task.task_id)}
                    className={`w-full rounded-2xl border p-4 text-left transition-colors ${
                      isSelected
                        ? "border-[#7047EB] bg-[var(--bg-surface-elevated)] ring-1 ring-[#7047EB]"
                        : "border-[var(--border-subtle)] bg-[var(--bg-surface)] hover:border-[var(--border-accent)]"
                    }`}
                  >
                    <div className="flex flex-wrap items-center justify-between gap-2">
                      <TaskStatusBadge status={task.status} />
                      <RiskBadge risk={task.risk_classification} />
                    </div>
                    <p className="mt-2 line-clamp-2 text-[14px] font-semibold text-[var(--text-primary)]">
                      {task.objective}
                    </p>
                    <p className="mt-1 line-clamp-1 text-[12px] text-[var(--text-secondary)]">
                      {task.user_instruction}
                    </p>
                    <div className="mt-2.5 flex flex-wrap items-center justify-between gap-2 text-[11px] text-[var(--text-muted)]">
                      <span>
                        v{task.plan_version} · {task.steps.length} steps
                        {toolNames.length > 0
                          ? ` · ${toolNames.join(", ")}`
                          : ""}
                      </span>
                      <span>{new Date(task.created_at).toLocaleString()}</span>
                    </div>
                  </button>
                );
              })}
            </div>
          )}
        </section>

        <section className="lg:col-span-7">
          {selectedDetail ? (
            <div className="rounded-2xl border border-[var(--border-subtle)] bg-[var(--bg-surface)] p-5 shadow-[var(--card-shadow)]">
              <PlanDetailsView plan={selectedDetail.plan} />

              <div className="mt-5 flex flex-wrap items-center justify-between gap-3 border-t border-[var(--border-subtle)] pt-4">
                <span className="text-[12px] text-[var(--text-secondary)]">
                  Execution Eligible:{" "}
                  <strong className="text-[var(--text-primary)]">
                    {selectedDetail.execution_eligible
                      ? "Yes (approved for execution)"
                      : selectedDetail.plan.status === "COMPLETED"
                        ? "Completed"
                        : "No"}
                  </strong>
                </span>

                <div className="flex flex-wrap items-center gap-2">
                  {selectedDetail.plan.status === "AWAITING_APPROVAL" && (
                    <Link
                      href="/approvals"
                      className="inline-flex items-center gap-1.5 rounded-[10px] border border-[var(--border-accent)] bg-[var(--accent-light)] px-3 py-2 text-[12px] font-medium text-[var(--accent-bright)] hover:brightness-110"
                    >
                      <ShieldCheck className="h-3.5 w-3.5" />
                      <span>Review in Approvals</span>
                    </Link>
                  )}

                  {selectedDetail.execution_eligible && (
                    <button
                      type="button"
                      onClick={() => void handleExecute(selectedDetail.plan)}
                      disabled={isExecuting}
                      className="inline-flex items-center gap-1.5 rounded-[10px] bg-[#7047EB] px-3.5 py-2 text-[12px] font-medium text-white transition-colors hover:bg-[#5F37D6] disabled:opacity-50"
                    >
                      {isExecuting ? (
                        <Loader2 className="h-3.5 w-3.5 animate-spin" />
                      ) : (
                        <Play className="h-3.5 w-3.5" />
                      )}
                      <span>
                        {isExecuting ? "Executing..." : "Execute Approved Task"}
                      </span>
                    </button>
                  )}

                  {selectedDetail.plan.status !== "CANCELLED" &&
                    selectedDetail.plan.status !== "COMPLETED" &&
                    selectedDetail.plan.status !== "RUNNING" && (
                      <button
                        type="button"
                        onClick={() =>
                          setCancelTargetId(selectedDetail.plan.task_id)
                        }
                        disabled={isMutating || isExecuting}
                        className="inline-flex items-center gap-1.5 rounded-[10px] border border-[var(--border-subtle)] bg-[var(--bg-surface-subtle)] px-3 py-2 text-[12px] font-medium text-[var(--text-primary)] hover:bg-[var(--bg-surface-hover)] disabled:opacity-50"
                      >
                        <Ban className="h-3.5 w-3.5 text-[var(--text-secondary)]" />
                        <span>Cancel Task</span>
                      </button>
                    )}
                </div>
              </div>

              {selectedDetail.plan.status === "NEEDS_REVIEW" &&
                selectedDetail.execution?.status === "NEEDS_REVIEW" && (
                  <div
                    role="status"
                    className="mt-4 rounded-[12px] border border-[#F59E0B]/30 bg-[#F59E0B]/10 p-3.5 text-[12px] text-[#F59E0B]"
                  >
                    Interrupted or timed-out execution detected. Completed steps
                    and execution logs were preserved; explicit user review is
                    required before any further action.
                  </div>
                )}

              {selectedDetail.execution && (
                <ExecutionPanel
                  execution={selectedDetail.execution}
                  logs={executionLogs}
                />
              )}
            </div>
          ) : (
            <div className="rounded-2xl border border-dashed border-[var(--border-strong)] bg-[var(--bg-surface)] p-8 text-center text-[12px] text-[var(--text-secondary)]">
              Select a task from the list to inspect its structured plan, ordered
              steps, and risk classification.
            </div>
          )}
        </section>
      </div>

      <ConfirmDialog
        open={cancelTargetId !== null}
        title="Cancel this task?"
        description="Cancelling invalidates any existing approval and prevents execution of this task."
        confirmLabel="Cancel Task"
        busy={isMutating}
        onConfirm={() => void confirmCancel()}
        onCancel={() => setCancelTargetId(null)}
      />
    </div>
  );
}
