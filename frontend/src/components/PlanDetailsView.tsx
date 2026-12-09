import { HelpCircle, Wrench } from "lucide-react";
import {
  ApprovalStatusBadge,
  RiskBadge,
  TaskStatusBadge,
} from "@/components/TaskBadges";
import type { TaskPlan } from "@/lib/tasks";

interface PlanDetailsViewProps {
  plan: TaskPlan;
}

export function PlanDetailsView({ plan }: PlanDetailsViewProps) {
  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-2 border-b border-[var(--border-subtle)] pb-3.5">
        <div>
          <p className="text-[11px] font-medium text-[var(--text-muted)]">
            Task <span className="font-mono">{plan.task_id.slice(0, 12)}</span>{" "}
            · Plan v{plan.plan_version}
          </p>
          <h3 className="mt-0.5 text-[16px] font-semibold text-[var(--text-primary)]">
            {plan.objective}
          </h3>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          <TaskStatusBadge status={plan.status} />
          <ApprovalStatusBadge status={plan.approval_status} />
          <RiskBadge risk={plan.risk_classification} />
        </div>
      </div>

      <div className="rounded-[12px] border border-[var(--border-subtle)] bg-[var(--bg-surface-subtle)] p-3.5 text-[12px] text-[var(--text-secondary)]">
        <span className="font-semibold text-[var(--text-primary)]">
          Instruction:{" "}
        </span>
        {plan.user_instruction}
        <div className="mt-1.5 font-mono text-[11px] text-[var(--text-muted)]">
          Plan Hash: {plan.plan_hash.slice(0, 16)}...
        </div>
      </div>

      {(plan.missing_information.length > 0 ||
        plan.clarification_questions.length > 0) && (
        <div className="rounded-[12px] border border-[#F59E0B]/30 bg-[#F59E0B]/10 p-3.5 text-[12px] text-[#F59E0B]">
          <div className="flex items-center gap-1.5 font-semibold">
            <HelpCircle className="h-4 w-4" />
            <span>Clarification Needed</span>
          </div>
          {plan.missing_information.length > 0 && (
            <ul className="mt-1.5 list-disc space-y-0.5 pl-5">
              {plan.missing_information.map((item, idx) => (
                <li key={idx}>{item}</li>
              ))}
            </ul>
          )}
          {plan.clarification_questions.length > 0 && (
            <ul className="mt-1.5 list-disc space-y-0.5 pl-5 font-medium">
              {plan.clarification_questions.map((question, idx) => (
                <li key={idx}>{question}</li>
              ))}
            </ul>
          )}
        </div>
      )}

      <div>
        <h4 className="text-[11px] font-semibold uppercase tracking-wide text-[var(--text-secondary)]">
          Ordered Steps ({plan.steps.length})
        </h4>
        {plan.steps.length === 0 ? (
          <p className="mt-2 text-[12px] text-[var(--text-secondary)]">
            No executable steps yet; awaiting clarification.
          </p>
        ) : (
          <ol className="mt-2 space-y-2.5">
            {plan.steps.map((step) => {
              const isWrite =
                step.tool_name === "notes.save_summary" ||
                step.tool_name === "workspace.write_file" ||
                step.tool_name === "system.run_command";
              return (
                <li
                  key={step.step_number}
                  className="rounded-[12px] border border-[var(--border-subtle)] bg-[var(--bg-surface-subtle)] p-3.5 text-[12px]"
                >
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <span className="font-semibold text-[var(--text-primary)]">
                      {step.step_number}. {step.title}
                    </span>
                    <div className="flex flex-wrap items-center gap-1.5">
                      {step.tool_name && (
                        <>
                          <span className="inline-flex items-center gap-1 rounded-md border border-[var(--border-subtle)] bg-[var(--bg-surface)] px-2 py-0.5 font-mono text-[11px] text-[var(--text-primary)]">
                            <Wrench className="h-3 w-3 text-[var(--accent-bright)]" />
                            {step.tool_name}
                          </span>
                          <span
                            className={`rounded-full border px-2 py-0.5 text-[10px] font-medium ${
                              isWrite
                                ? "border-[#F59E0B]/30 bg-[#F59E0B]/10 text-[#F59E0B]"
                                : "border-[#60A5FA]/25 bg-[#60A5FA]/10 text-[#60A5FA]"
                            }`}
                          >
                            {isWrite ? "Write" : "Read-Only"}
                          </span>
                        </>
                      )}
                      <RiskBadge risk={step.risk_level} />
                    </div>
                  </div>
                  <p className="mt-1 text-[var(--text-secondary)]">
                    {step.description}
                  </p>
                  {Object.keys(step.arguments).length > 0 && (
                    <pre className="mt-2 overflow-x-auto rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface)] p-2.5 font-mono text-[11px] text-[var(--text-primary)]">
                      {JSON.stringify(step.arguments, null, 2)}
                    </pre>
                  )}
                </li>
              );
            })}
          </ol>
        )}
      </div>

      {plan.required_tools.length > 0 && (
        <div>
          <h4 className="text-[11px] font-semibold uppercase tracking-wide text-[var(--text-secondary)]">
            Required Registered Tools
          </h4>
          <ul className="mt-2 space-y-1.5">
            {plan.required_tools.map((tool, idx) => (
              <li
                key={`${tool.tool_name}-${idx}`}
                className="flex flex-wrap items-center justify-between gap-2 rounded-[10px] border border-[var(--border-subtle)] bg-[var(--bg-surface-subtle)] px-3 py-2 text-[12px]"
              >
                <div>
                  <span className="font-mono font-semibold text-[var(--text-primary)]">
                    {tool.tool_name}
                  </span>
                  <span className="ml-2 text-[var(--text-secondary)]">
                    {tool.purpose}
                  </span>
                </div>
                <RiskBadge risk={tool.risk_level} />
              </li>
            ))}
          </ul>
        </div>
      )}

      {plan.decision_comment && (
        <p className="text-[12px] text-[var(--text-secondary)]">
          <span className="font-semibold text-[var(--text-primary)]">
            Decision note:
          </span>{" "}
          {plan.decision_comment}
        </p>
      )}
    </div>
  );
}
