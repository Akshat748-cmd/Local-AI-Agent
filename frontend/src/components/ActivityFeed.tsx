"use client";

import { useCallback, useEffect, useState } from "react";
import { Activity, AlertCircle, ArrowRight, RefreshCw } from "lucide-react";
import { TaskStatusBadge } from "@/components/TaskBadges";
import { listActivity, type TaskEvent } from "@/lib/tasks";

export function ActivityFeed() {
  const [events, setEvents] = useState<TaskEvent[]>([]);
  const [isLoading, setIsLoading] = useState(true);
  const [errorMessage, setErrorMessage] = useState<string | null>(null);

  const loadEvents = useCallback(async () => {
    setIsLoading(true);
    try {
      const items = await listActivity();
      setEvents(items);
      setErrorMessage(null);
    } catch (err) {
      setErrorMessage(
        err instanceof Error ? err.message : "Failed to load activity feed."
      );
    } finally {
      setIsLoading(false);
    }
  }, []);

  useEffect(() => {
    void loadEvents();
  }, [loadEvents]);

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-3 rounded-2xl border border-[var(--border-subtle)] bg-[var(--bg-surface)] p-5 shadow-[var(--card-shadow)]">
        <div className="flex items-center gap-3">
          <div className="flex h-9 w-9 items-center justify-center rounded-[10px] border border-[#7047EB]/30 bg-[var(--accent-light)] text-[var(--accent-bright)]">
            <Activity className="h-5 w-5" />
          </div>
          <div>
            <h2 className="text-[15px] font-semibold text-[var(--text-primary)]">
              Task Lifecycle Timeline ({events.length})
            </h2>
            <p className="text-[12px] text-[var(--text-secondary)]">
              Chronological record of planning, approval, rejection, execution,
              and recovery transitions.
            </p>
          </div>
        </div>
        <button
          type="button"
          onClick={() => void loadEvents()}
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

      {isLoading && events.length === 0 ? (
        <div className="rounded-2xl border border-[var(--border-subtle)] bg-[var(--bg-surface)] p-8 text-center text-[12px] text-[var(--text-secondary)]">
          Loading persisted lifecycle events...
        </div>
      ) : events.length === 0 ? (
        <div className="rounded-2xl border border-dashed border-[var(--border-strong)] bg-[var(--bg-surface)] p-8 text-center text-[12px] text-[var(--text-secondary)]">
          No lifecycle events recorded yet. Create or review a task plan to see
          transitions here.
        </div>
      ) : (
        <div className="space-y-2.5">
          {events.map((event) => (
            <div
              key={event.event_id}
              className="rounded-2xl border border-[var(--border-subtle)] bg-[var(--bg-surface)] p-4 shadow-[var(--card-shadow)]"
            >
              <div className="flex flex-wrap items-center justify-between gap-2">
                <div className="flex flex-wrap items-center gap-2">
                  <span className="rounded-md bg-[var(--accent-light)] px-2 py-0.5 font-mono text-[11px] font-semibold text-[var(--accent-bright)]">
                    {event.event_type}
                  </span>
                  <span className="font-mono text-[11px] text-[var(--text-muted)]">
                    task:{event.task_id.slice(0, 10)} · v{event.plan_version}
                  </span>
                </div>
                <time className="text-[11px] text-[var(--text-muted)]">
                  {new Date(event.timestamp).toLocaleString()}
                </time>
              </div>

              <div className="mt-2.5 flex flex-wrap items-center gap-2">
                {event.from_status && (
                  <>
                    <TaskStatusBadge status={event.from_status} />
                    <ArrowRight className="h-3.5 w-3.5 text-[var(--text-muted)]" />
                  </>
                )}
                <TaskStatusBadge status={event.to_status} />
              </div>

              <p className="mt-2 text-[12px] text-[var(--text-secondary)]">
                {event.detail}
              </p>
            </div>
          ))}
        </div>
      )}
    </div>
  );
}
