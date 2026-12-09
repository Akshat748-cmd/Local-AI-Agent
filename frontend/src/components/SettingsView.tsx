"use client";

import { useCallback, useEffect, useState } from "react";
import {
  AlertCircle,
  Cpu,
  Database,
  Folder,
  Lock,
  RefreshCw,
  Server,
  ShieldCheck,
} from "lucide-react";
import { StatusCard } from "@/components/StatusCard";
import {
  API_BASE_URL,
  fetchSystemStatus,
  type SystemStatusResponse,
} from "@/lib/health";
import {
  fetchRegisteredTools,
  type RegisteredToolInfo,
} from "@/lib/workspace";

export function SettingsView() {
  const [status, setStatus] = useState<SystemStatusResponse | null>(null);
  const [tools, setTools] = useState<RegisteredToolInfo[]>([]);
  const [toolsLoaded, setToolsLoaded] = useState(false);
  const [isLoading, setIsLoading] = useState(true);
  const [errorMessage, setErrorMessage] = useState<string | null>(null);

  const loadSettingsData = useCallback(async () => {
    setIsLoading(true);
    try {
      const [sys, catalog] = await Promise.all([
        fetchSystemStatus(),
        fetchRegisteredTools(),
      ]);
      setStatus(sys);
      setTools(catalog);
      setToolsLoaded(true);
      setErrorMessage(null);
    } catch (err) {
      setStatus(null);
      setTools([]);
      setToolsLoaded(false);
      setErrorMessage(
        err instanceof Error ? err.message : "Failed to load system settings."
      );
    } finally {
      setIsLoading(false);
    }
  }, []);

  useEffect(() => {
    void loadSettingsData();
  }, [loadSettingsData]);

  const enabledTools = tools.filter((t) => t.executable);
  const disabledTools = tools.filter((t) => !t.executable);

  const ollamaBadge = status
    ? status.ollama.status === "ready"
      ? "Connected"
      : status.ollama.status === "model_missing"
        ? "Model Missing"
        : status.ollama.status === "error"
          ? "Error"
          : "Unavailable"
    : errorMessage
      ? "Disconnected"
      : "Checking...";

  const ollamaTone = status
    ? status.ollama.status === "ready"
      ? "ok"
      : status.ollama.status === "model_missing"
        ? "placeholder"
        : "offline"
    : errorMessage
      ? "offline"
      : "neutral";

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-3 rounded-2xl border border-[var(--border-subtle)] bg-[var(--bg-surface)] p-5 shadow-[var(--card-shadow)]">
        <div>
          <h2 className="text-[16px] font-semibold text-[var(--text-primary)]">
            Workspace &amp; Runtime Configuration
          </h2>
          <p className="mt-0.5 text-[12px] text-[var(--text-secondary)]">
            Read-only verification of local AI, backend bindings, SQLite
            storage, workspace scope, and security controls.
          </p>
        </div>
        <button
          type="button"
          onClick={() => void loadSettingsData()}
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

      <div className="grid gap-5 md:grid-cols-2">
        {/* Local AI */}
        <StatusCard
          title="Local AI (Ollama)"
          subtitle="Localhost Ollama inference runtime"
          badge={ollamaBadge}
          tone={ollamaTone}
          action={<Cpu className="h-4 w-4 text-[var(--accent-bright)]" />}
        >
          <dl className="space-y-2.5 text-[12px]">
            <div className="flex justify-between gap-2 border-b border-[var(--border-subtle)] pb-2">
              <dt className="text-[var(--text-secondary)]">Ollama Reachable</dt>
              <dd className="font-medium text-[var(--text-primary)]">
                {status
                  ? status.ollama.reachable
                    ? "Yes"
                    : "No"
                  : errorMessage
                    ? "Unavailable"
                    : "Checking..."}
              </dd>
            </div>
            <div className="flex justify-between gap-2 border-b border-[var(--border-subtle)] pb-2">
              <dt className="text-[var(--text-secondary)]">Configured Model</dt>
              <dd className="font-mono font-medium text-[var(--text-primary)]">
                {status
                  ? status.ollama.model
                  : errorMessage
                    ? "Unavailable"
                    : "Checking..."}
              </dd>
            </div>
            <div className="flex justify-between gap-2 border-b border-[var(--border-subtle)] pb-2">
              <dt className="text-[var(--text-secondary)]">Model Available</dt>
              <dd className="font-medium text-[var(--text-primary)]">
                {status
                  ? status.ollama.model_available
                    ? "Yes"
                    : "No"
                  : errorMessage
                    ? "Unavailable"
                    : "Checking..."}
              </dd>
            </div>
            <p className="pt-1 text-[12px] text-[var(--text-secondary)]">
              {status
                ? status.ollama.detail
                : errorMessage
                  ? "Unable to query Ollama status while backend is disconnected."
                  : "Checking local Ollama runtime..."}
            </p>
          </dl>
        </StatusCard>

        {/* Backend */}
        <StatusCard
          title="Backend Service"
          subtitle="FastAPI modular monolith"
          badge={
            status
              ? "Connected"
              : errorMessage
                ? "Disconnected"
                : "Checking..."
          }
          tone={status ? "ok" : errorMessage ? "offline" : "neutral"}
          action={<Server className="h-4 w-4 text-[var(--accent-bright)]" />}
        >
          <dl className="space-y-2.5 text-[12px]">
            <div className="flex justify-between gap-2 border-b border-[var(--border-subtle)] pb-2">
              <dt className="text-[var(--text-secondary)]">
                Configured API URL
              </dt>
              <dd className="font-mono text-[var(--text-primary)]">
                {API_BASE_URL}
              </dd>
            </div>
            <div className="flex justify-between gap-2 border-b border-[var(--border-subtle)] pb-2">
              <dt className="text-[var(--text-secondary)]">Bound Address</dt>
              <dd className="font-mono text-[var(--text-primary)]">
                {status
                  ? `${status.backend.host}:${status.backend.port}`
                  : errorMessage
                    ? "Disconnected"
                    : "Checking..."}
              </dd>
            </div>
            <div className="flex justify-between gap-2">
              <dt className="text-[var(--text-secondary)]">
                Environment &amp; Version
              </dt>
              <dd className="font-medium text-[var(--text-primary)]">
                {status
                  ? `${status.backend.environment} · v${status.backend.version}`
                  : errorMessage
                    ? "Unavailable"
                    : "Checking..."}
              </dd>
            </div>
          </dl>
        </StatusCard>

        {/* Storage */}
        <StatusCard
          title="SQLite Storage & Backups"
          subtitle="Durable local persistence"
          badge={
            status
              ? status.database.status === "ok"
                ? "Connected"
                : "Error"
              : errorMessage
                ? "Unavailable"
                : "Checking..."
          }
          tone={
            status
              ? status.database.status === "ok"
                ? "ok"
                : "offline"
              : errorMessage
                ? "offline"
                : "neutral"
          }
          action={<Database className="h-4 w-4 text-[var(--accent-bright)]" />}
        >
          <dl className="space-y-2.5 text-[12px]">
            <div className="flex justify-between gap-2 border-b border-[var(--border-subtle)] pb-2">
              <dt className="text-[var(--text-secondary)]">Database Path</dt>
              <dd className="max-w-[260px] truncate font-mono text-[var(--text-primary)]">
                {status
                  ? status.database.path
                  : errorMessage
                    ? "Unavailable"
                    : "Checking..."}
              </dd>
            </div>
            <div className="flex justify-between gap-2 border-b border-[var(--border-subtle)] pb-2">
              <dt className="text-[var(--text-secondary)]">
                WAL / Foreign Keys
              </dt>
              <dd className="font-medium text-[var(--text-primary)]">
                {status
                  ? `WAL: ${status.database.wal_mode ? "ON" : "OFF"} · FK: ${
                      status.database.foreign_keys ? "ON" : "OFF"
                    }`
                  : errorMessage
                    ? "Unavailable"
                    : "Checking..."}
              </dd>
            </div>
            <div className="pt-1">
              <dt className="text-[var(--text-secondary)]">
                WAL-Safe Backup Command
              </dt>
              <dd className="mt-1 rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface-subtle)] px-2.5 py-1.5 font-mono text-[11px] text-[var(--text-primary)]">
                .\.venv\Scripts\python.exe -m app.database.backup
              </dd>
            </div>
          </dl>
        </StatusCard>

        {/* Workspace */}
        <StatusCard
          title="Workspace Scope"
          subtitle="Path containment & notes storage"
          badge={
            status
              ? status.workspace.status === "ok"
                ? "Available"
                : status.workspace.status === "error"
                  ? "Error"
                  : "Unavailable"
              : errorMessage
                ? "Disconnected"
                : "Checking..."
          }
          tone={
            status
              ? status.workspace.status === "ok"
                ? "ok"
                : "offline"
              : errorMessage
                ? "offline"
                : "neutral"
          }
          action={<Folder className="h-4 w-4 text-[var(--accent-bright)]" />}
        >
          <dl className="space-y-2.5 text-[12px]">
            <div className="flex justify-between gap-2 border-b border-[var(--border-subtle)] pb-2">
              <dt className="text-[var(--text-secondary)]">Workspace Root</dt>
              <dd className="max-w-[260px] truncate font-mono text-[var(--text-primary)]">
                {status
                  ? status.workspace.workspace_root
                  : errorMessage
                    ? "Unavailable"
                    : "Checking..."}
              </dd>
            </div>
            <div className="flex justify-between gap-2 border-b border-[var(--border-subtle)] pb-2">
              <dt className="text-[var(--text-secondary)]">Notes Subdirectory</dt>
              <dd className="font-mono text-[var(--text-primary)]">
                {status
                  ? status.workspace.notes_subdir
                  : errorMessage
                    ? "Unavailable"
                    : "Checking..."}
              </dd>
            </div>
            <p className="pt-1 text-[12px] text-[var(--text-secondary)]">
              {status
                ? status.workspace.detail
                : errorMessage
                  ? "Unable to verify workspace while backend is disconnected."
                  : "Checking workspace root..."}
            </p>
          </dl>
        </StatusCard>
      </div>

      {/* Security & Registered Tools */}
      <StatusCard
        title="Security & Registered Tool Catalog"
        subtitle="Human-approved execution gate · Loaded live from FastAPI backend"
        badge={
          toolsLoaded
            ? "Protected"
            : errorMessage
              ? "Unavailable"
              : "Checking..."
        }
        tone={toolsLoaded ? "accent" : errorMessage ? "offline" : "neutral"}
        action={<ShieldCheck className="h-4 w-4 text-[var(--accent-bright)]" />}
      >
        {!toolsLoaded ? (
          <div className="rounded-[10px] border border-dashed border-[var(--border-strong)] bg-[var(--bg-surface-subtle)] p-6 text-center text-[12px] text-[var(--text-secondary)]">
            {errorMessage
              ? "Registered tool catalog is unavailable while FastAPI backend is disconnected."
              : "Loading registered tool catalog from backend..."}
          </div>
        ) : (
          <div className="grid gap-5 md:grid-cols-2">
            <div>
              <h3 className="text-[12px] font-semibold uppercase tracking-wide text-[var(--text-primary)]">
                Enabled Registered Tools ({enabledTools.length})
              </h3>
              <ul className="mt-2.5 space-y-2">
                {enabledTools.map((tool) => (
                  <li
                    key={tool.name}
                    className="rounded-[10px] border border-[var(--border-subtle)] bg-[var(--bg-surface-subtle)] p-3 text-[12px]"
                  >
                    <div className="flex flex-wrap items-center justify-between gap-2">
                      <span className="font-mono font-semibold text-[var(--text-primary)]">
                        {tool.name}
                      </span>
                      <div className="flex items-center gap-1.5">
                        <span className="rounded-full border border-[#60A5FA]/25 bg-[#60A5FA]/10 px-2 py-0.5 text-[10px] font-medium text-[#60A5FA]">
                          {tool.operation_mode === "write"
                            ? "Write"
                            : "Read-Only"}
                        </span>
                        <span className="rounded-full border border-[#22C55E]/25 bg-[#22C55E]/10 px-2 py-0.5 text-[10px] font-medium text-[#22C55E]">
                          Enabled
                        </span>
                      </div>
                    </div>
                    <p className="mt-1 text-[var(--text-secondary)]">
                      {tool.description}
                    </p>
                  </li>
                ))}
              </ul>
            </div>

            <div>
              <h3 className="text-[12px] font-semibold uppercase tracking-wide text-[var(--text-primary)]">
                Disabled Restricted Tools ({disabledTools.length})
              </h3>
              <ul className="mt-2.5 space-y-2">
                {disabledTools.map((tool) => (
                  <li
                    key={tool.name}
                    className="rounded-[10px] border border-[#EF4444]/25 bg-[#EF4444]/5 p-3 text-[12px]"
                  >
                    <div className="flex flex-wrap items-center justify-between gap-2">
                      <span className="font-mono font-semibold text-[var(--text-primary)]">
                        {tool.name} — Disabled
                      </span>
                      <span className="inline-flex items-center gap-1 rounded-full border border-[#EF4444]/25 bg-[#EF4444]/10 px-2 py-0.5 text-[10px] font-medium text-[#EF4444]">
                        <Lock className="h-3 w-3" />
                        Locked
                      </span>
                    </div>
                    <p className="mt-1 text-[var(--text-secondary)]">
                      {tool.description}
                    </p>
                  </li>
                ))}
              </ul>
            </div>
          </div>
        )}
      </StatusCard>
    </div>
  );
}
