import type { ApprovalStatus, RiskLevel, TaskStatus } from "@/lib/tasks";

const TASK_STATUS_STYLES: Record<TaskStatus, string> = {
  DRAFT:
    "border-[var(--border-subtle)] bg-[var(--bg-surface-subtle)] text-[var(--text-secondary)]",
  PLANNED: "border-[#60A5FA]/25 bg-[#60A5FA]/10 text-[#60A5FA]",
  AWAITING_APPROVAL: "border-[#F59E0B]/25 bg-[#F59E0B]/10 text-[#F59E0B]",
  APPROVED:
    "border-[#7047EB]/30 bg-[var(--accent-light)] text-[var(--accent-bright)]",
  REJECTED: "border-[#EF4444]/25 bg-[#EF4444]/10 text-[#EF4444]",
  CANCELLED:
    "border-[var(--border-subtle)] bg-[var(--bg-surface-subtle)] text-[var(--text-secondary)]",
  RUNNING:
    "border-[#7047EB]/35 bg-[var(--accent-light)] text-[var(--accent-bright)]",
  COMPLETED: "border-[#22C55E]/25 bg-[#22C55E]/10 text-[#22C55E]",
  FAILED: "border-[#EF4444]/25 bg-[#EF4444]/10 text-[#EF4444]",
  NEEDS_REVIEW: "border-[#F59E0B]/30 bg-[#F59E0B]/15 text-[#F59E0B]",
};

const APPROVAL_STATUS_STYLES: Record<ApprovalStatus, string> = {
  PENDING: "border-[#F59E0B]/25 bg-[#F59E0B]/10 text-[#F59E0B]",
  APPROVED: "border-[#22C55E]/25 bg-[#22C55E]/10 text-[#22C55E]",
  REJECTED: "border-[#EF4444]/25 bg-[#EF4444]/10 text-[#EF4444]",
  INVALIDATED:
    "border-[var(--border-subtle)] bg-[var(--bg-surface-subtle)] text-[var(--text-secondary)]",
};

const RISK_STYLES: Record<RiskLevel, string> = {
  low: "border-[#22C55E]/25 bg-[#22C55E]/10 text-[#22C55E]",
  medium: "border-[#F59E0B]/25 bg-[#F59E0B]/10 text-[#F59E0B]",
  high: "border-[#EF4444]/25 bg-[#EF4444]/10 text-[#EF4444]",
};

export function TaskStatusBadge({ status }: { status: TaskStatus }) {
  return (
    <span
      className={`inline-flex items-center rounded-full border px-2.5 py-0.5 text-[11px] font-medium ${TASK_STATUS_STYLES[status]}`}
    >
      {status}
    </span>
  );
}

export function ApprovalStatusBadge({ status }: { status: ApprovalStatus }) {
  return (
    <span
      className={`inline-flex items-center rounded-full border px-2.5 py-0.5 text-[11px] font-medium ${APPROVAL_STATUS_STYLES[status]}`}
    >
      Approval: {status}
    </span>
  );
}

export function RiskBadge({ risk }: { risk: RiskLevel }) {
  return (
    <span
      className={`inline-flex items-center rounded-full border px-2.5 py-0.5 text-[11px] font-medium uppercase ${RISK_STYLES[risk]}`}
    >
      {risk} risk
    </span>
  );
}
