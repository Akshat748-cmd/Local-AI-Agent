import type { ReactNode } from "react";

type StatusTone = "ok" | "offline" | "placeholder" | "neutral" | "accent";

const TONE_STYLES: Record<StatusTone, string> = {
  ok: "border-[#22C55E]/25 bg-[#22C55E]/10 text-[#22C55E]",
  offline: "border-[#EF4444]/25 bg-[#EF4444]/10 text-[#EF4444]",
  placeholder: "border-[#F59E0B]/25 bg-[#F59E0B]/10 text-[#F59E0B]",
  accent: "border-[#7047EB]/30 bg-[var(--accent-light)] text-[var(--accent-bright)]",
  neutral: "border-[var(--border-subtle)] bg-[var(--bg-surface-subtle)] text-[var(--text-secondary)]",
};

interface StatusCardProps {
  title: string;
  badge: string;
  tone?: StatusTone;
  subtitle?: string;
  action?: ReactNode;
  children: ReactNode;
}

export function StatusCard({
  title,
  badge,
  tone = "neutral",
  subtitle,
  action,
  children,
}: StatusCardProps) {
  return (
    <section className="flex flex-col rounded-2xl border border-[var(--border-subtle)] bg-[var(--bg-surface)] p-5 shadow-[var(--card-shadow)]">
      <div className="flex items-start justify-between gap-3">
        <div>
          <h2 className="text-[15px] font-semibold text-[var(--text-primary)]">
            {title}
          </h2>
          {subtitle && (
            <p className="mt-0.5 text-[12px] text-[var(--text-secondary)]">
              {subtitle}
            </p>
          )}
        </div>
        <div className="flex items-center gap-2">
          <span
            className={`inline-flex items-center rounded-full border px-2.5 py-0.5 text-[11px] font-medium ${TONE_STYLES[tone]}`}
          >
            {badge}
          </span>
          {action}
        </div>
      </div>
      <div className="mt-4 flex-1 text-[13px] text-[var(--text-secondary)]">
        {children}
      </div>
    </section>
  );
}
