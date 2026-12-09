import {
  AlertTriangle,
  CheckCircle2,
  Clock,
  FileCheck2,
  FileText,
  Folder,
  Globe,
  Terminal,
} from "lucide-react";
import { TaskStatusBadge } from "@/components/TaskBadges";
import type { ExecutionLogEntry, TaskExecutionState } from "@/lib/tasks";

interface ExecutionPanelProps {
  execution: TaskExecutionState;
  logs?: ExecutionLogEntry[];
}

function getOperationBadge(
  toolName: string | null,
  outputMode?: "read_only" | "write"
): { label: string; classes: string } | null {
  const mode =
    outputMode ??
    (toolName === "notes.save_summary" || toolName === "workspace.write_file"
      ? "write"
      : toolName
        ? "read_only"
        : null);

  if (mode === "write") {
    return {
      label: "Write",
      classes: "border-[#F59E0B]/30 bg-[#F59E0B]/10 text-[#F59E0B]",
    };
  }
  if (mode === "read_only") {
    return {
      label: "Read-Only",
      classes: "border-[#60A5FA]/25 bg-[#60A5FA]/10 text-[#60A5FA]",
    };
  }
  return null;
}

export function ExecutionPanel({ execution, logs = [] }: ExecutionPanelProps) {
  return (
    <div className="mt-5 space-y-4 border-t border-[var(--border-subtle)] pt-5">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="flex items-center gap-2">
          <Terminal className="h-4 w-4 text-[var(--accent-bright)]" />
          <h4 className="text-sm font-semibold text-[var(--text-primary)]">
            Execution Progress &amp; Results
          </h4>
        </div>
        <div className="flex flex-wrap items-center gap-2 text-xs text-[var(--text-secondary)]">
          <TaskStatusBadge status={execution.status} />
          {execution.current_step_number !== null && (
            <span>
              Current step: {execution.current_step_number}/
              {execution.total_steps}
            </span>
          )}
        </div>
      </div>

      <div className="grid gap-2 rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface-subtle)] p-3 text-xs text-[var(--text-secondary)] sm:grid-cols-2">
        <div>
          <span className="text-[var(--text-muted)]">Started: </span>
          <span className="font-medium text-[var(--text-primary)]">
            {execution.started_at
              ? new Date(execution.started_at).toLocaleString()
              : "Not started"}
          </span>
        </div>
        <div>
          <span className="text-[var(--text-muted)]">Completed: </span>
          <span className="font-medium text-[var(--text-primary)]">
            {execution.completed_at
              ? new Date(execution.completed_at).toLocaleString()
              : "In progress"}
          </span>
        </div>
      </div>

      {execution.error && (
        <div
          role="alert"
          className="flex items-start gap-2 rounded-lg border border-[#EF4444]/30 bg-[#EF4444]/10 p-3 text-xs font-medium text-[#EF4444]"
        >
          <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0" />
          <span>{execution.error}</span>
        </div>
      )}

      <div className="space-y-3">
        {execution.step_results.map((step) => {
          const opBadge = getOperationBadge(
            step.tool_name,
            step.output?.operation_mode
          );

          return (
            <div
              key={step.step_number}
              className="rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface-subtle)] p-3.5 text-xs"
            >
              <div className="flex flex-wrap items-center justify-between gap-2">
                <div className="flex flex-wrap items-center gap-2">
                  {step.status === "COMPLETED" ? (
                    <CheckCircle2 className="h-4 w-4 text-[#22C55E]" />
                  ) : (
                    <Clock className="h-4 w-4 text-[var(--text-muted)]" />
                  )}
                  <span className="font-semibold text-[var(--text-primary)]">
                    Step {step.step_number}: {step.title}
                  </span>
                  {step.tool_name && (
                    <span className="rounded border border-[var(--border-subtle)] bg-[var(--bg-surface)] px-1.5 py-0.5 font-mono text-[11px] text-[var(--text-primary)]">
                      {step.tool_name}
                    </span>
                  )}
                  {opBadge && (
                    <span
                      className={`rounded-full border px-2 py-0.5 text-[10px] font-medium ${opBadge.classes}`}
                    >
                      {opBadge.label}
                    </span>
                  )}
                </div>

                <div className="flex items-center gap-2">
                  <span className="rounded-full border border-[var(--border-subtle)] bg-[var(--bg-surface)] px-2 py-0.5 text-[11px] font-medium text-[var(--text-secondary)]">
                    {step.status}
                  </span>
                  {typeof step.duration_ms === "number" && (
                    <span className="text-[11px] text-[var(--text-muted)]">
                      {step.duration_ms} ms
                    </span>
                  )}
                </div>
              </div>

              {step.error && (
                <p className="mt-2 rounded bg-[#EF4444]/10 px-2.5 py-1.5 font-medium text-[#EF4444]">
                  {step.error}
                </p>
              )}

              {/* web.fetch_page output */}
              {step.output && step.output.requested_url && (
                <div className="mt-3 space-y-2.5 rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface)] p-3">
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <div className="flex items-center gap-1.5 font-semibold text-[var(--text-primary)]">
                      <Globe className="h-3.5 w-3.5 text-[var(--accent-bright)]" />
                      <span>{step.output.page_title || "Untitled Page"}</span>
                    </div>
                    <span className="font-mono text-[11px] text-[var(--text-secondary)]">
                      HTTP {step.output.http_status} ·{" "}
                      {step.output.content_length} bytes
                    </span>
                  </div>

                  <div className="space-y-1 text-[11px] text-[var(--text-secondary)]">
                    <div>
                      <span className="font-medium text-[var(--text-primary)]">
                        Final URL:{" "}
                      </span>
                      <span className="font-mono break-all">
                        {step.output.final_url}
                      </span>
                    </div>
                    {step.output.meta_description && (
                      <div>
                        <span className="font-medium text-[var(--text-primary)]">
                          Meta Description:{" "}
                        </span>
                        <span>{step.output.meta_description}</span>
                      </div>
                    )}
                  </div>

                  {step.output.headings &&
                    ((step.output.headings.h1?.length ?? 0) > 0 ||
                      (step.output.headings.h2?.length ?? 0) > 0 ||
                      (step.output.headings.h3?.length ?? 0) > 0) && (
                      <div className="space-y-1 text-[11px]">
                        <span className="font-semibold text-[var(--text-primary)]">
                          Headings (H1–H3)
                        </span>
                        <div className="flex flex-wrap gap-1.5">
                          {step.output.headings.h1?.map((h, i) => (
                            <span
                              key={`h1-${i}`}
                              className="rounded border border-[var(--border-subtle)] bg-[var(--bg-surface-subtle)] px-2 py-0.5 text-[var(--text-primary)]"
                            >
                              H1: {h}
                            </span>
                          ))}
                          {step.output.headings.h2?.map((h, i) => (
                            <span
                              key={`h2-${i}`}
                              className="rounded border border-[var(--border-subtle)] bg-[var(--bg-surface-subtle)] px-2 py-0.5 text-[var(--text-secondary)]"
                            >
                              H2: {h}
                            </span>
                          ))}
                          {step.output.headings.h3?.map((h, i) => (
                            <span
                              key={`h3-${i}`}
                              className="rounded border border-[var(--border-subtle)] bg-[var(--bg-surface-subtle)] px-2 py-0.5 text-[var(--text-muted)]"
                            >
                              H3: {h}
                            </span>
                          ))}
                        </div>
                      </div>
                    )}

                  {step.output.readable_text && (
                    <div>
                      <span className="text-[11px] font-semibold text-[var(--text-primary)]">
                        Extracted Text (Untrusted External Content)
                      </span>
                      <pre className="mt-1 max-h-48 overflow-y-auto whitespace-pre-wrap rounded border border-[var(--border-subtle)] bg-[var(--bg-surface-subtle)] p-2.5 text-[11px] leading-relaxed text-[var(--text-secondary)]">
                        {step.output.readable_text}
                      </pre>
                    </div>
                  )}
                </div>
              )}

              {/* workspace.list_dir output */}
              {step.output && Array.isArray(step.output.entries) && (
                <div className="mt-3 space-y-2 rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface)] p-3">
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <span className="font-semibold text-[var(--text-primary)]">
                      Directory:{" "}
                      <span className="font-mono">
                        {step.output.resolved_relative_path || "."}
                      </span>
                    </span>
                    <span className="text-[11px] text-[var(--text-secondary)]">
                      {step.output.total_returned} entries
                      {step.output.truncated ? " (truncated)" : ""}
                    </span>
                  </div>
                  <ul className="max-h-48 divide-y divide-[var(--border-subtle)] overflow-y-auto rounded border border-[var(--border-subtle)] bg-[var(--bg-surface-subtle)]">
                    {step.output.entries.map((entry) => (
                      <li
                        key={entry.relative_path}
                        className="flex items-center justify-between gap-2 px-2.5 py-1.5 text-[11px]"
                      >
                        <div className="flex items-center gap-2">
                          {entry.entry_type === "directory" ? (
                            <Folder className="h-3.5 w-3.5 text-[#F59E0B]" />
                          ) : (
                            <FileText className="h-3.5 w-3.5 text-[var(--text-secondary)]" />
                          )}
                          <span className="font-mono text-[var(--text-primary)]">
                            {entry.name}
                          </span>
                        </div>
                        <span className="text-[var(--text-muted)]">
                          {entry.entry_type === "directory"
                            ? "dir"
                            : `${entry.size_bytes ?? 0} B`}
                        </span>
                      </li>
                    ))}
                  </ul>
                </div>
              )}

              {/* workspace.read_file output */}
              {step.output &&
                typeof step.output.content === "string" &&
                step.output.relative_path && (
                  <div className="mt-3 space-y-2 rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface)] p-3">
                    <div className="flex flex-wrap items-center justify-between gap-2">
                      <div className="flex items-center gap-1.5 font-semibold text-[var(--text-primary)]">
                        <FileText className="h-3.5 w-3.5 text-[var(--accent-bright)]" />
                        <span className="font-mono">
                          {step.output.relative_path}
                        </span>
                      </div>
                      <span className="font-mono text-[11px] text-[var(--text-secondary)]">
                        {step.output.size_bytes} bytes ·{" "}
                        {step.output.line_count} lines
                      </span>
                    </div>
                    <span className="block text-[11px] font-semibold text-[var(--text-primary)]">
                      File Preview (Untrusted Local Data)
                    </span>
                    <pre className="max-h-48 overflow-y-auto whitespace-pre-wrap rounded border border-[var(--border-subtle)] bg-[var(--bg-surface-subtle)] p-2.5 font-mono text-[11px] leading-relaxed text-[var(--text-secondary)]">
                      {step.output.content}
                    </pre>
                  </div>
                )}

              {/* notes.save_summary output */}
              {step.output && step.output.sha256 && step.output.relative_path && (
                <div className="mt-3 space-y-1.5 rounded-lg border border-[#22C55E]/30 bg-[#22C55E]/10 p-3 text-[11px] text-[#22C55E]">
                  <div className="flex items-center gap-1.5 font-semibold">
                    <FileCheck2 className="h-4 w-4" />
                    <span>Saved Summary Note: {step.output.title}</span>
                  </div>
                  <div>
                    <span className="font-medium">Relative Path: </span>
                    <span className="font-mono">
                      {step.output.relative_path}
                    </span>
                  </div>
                  <div className="flex flex-wrap gap-3">
                    <span>Size: {step.output.size_bytes} bytes</span>
                    <span className="font-mono">
                      SHA-256: {step.output.sha256.slice(0, 16)}...
                    </span>
                  </div>
                </div>
              )}

              {step.output && step.output.note && !step.output.requested_url && (
                <p className="mt-2 text-[var(--text-secondary)]">
                  {step.output.note}
                </p>
              )}
            </div>
          );
        })}
      </div>

      {logs.length > 0 && (
        <div>
          <h5 className="text-xs font-semibold uppercase tracking-wide text-[var(--text-secondary)]">
            Execution Logs ({logs.length})
          </h5>
          <ul className="mt-2 space-y-1 rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface-subtle)] p-3 font-mono text-[11px] text-[var(--text-secondary)]">
            {logs.map((entry) => (
              <li key={entry.log_id} className="flex flex-wrap gap-2">
                <span className="text-[var(--text-muted)]">
                  {new Date(entry.timestamp).toLocaleTimeString()}
                </span>
                <span className="font-semibold text-[var(--text-primary)]">
                  [{entry.level}]
                </span>
                <span>{entry.event}:</span>
                <span>{entry.message}</span>
              </li>
            ))}
          </ul>
        </div>
      )}
    </div>
  );
}
