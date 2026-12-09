"use client";

import { useCallback, useEffect, useState } from "react";
import {
  AlertCircle,
  ChevronLeft,
  FileText,
  Folder,
  Lock,
  RefreshCw,
  ShieldAlert,
} from "lucide-react";
import {
  browseWorkspaceDir,
  previewWorkspaceFile,
  type WorkspaceListResponse,
  type WorkspaceReadResponse,
} from "@/lib/workspace";

export function FilesBrowser() {
  const [currentPath, setCurrentPath] = useState(".");
  const [listing, setListing] = useState<WorkspaceListResponse | null>(null);
  const [preview, setPreview] = useState<WorkspaceReadResponse | null>(null);
  const [isListing, setIsListing] = useState(true);
  const [isReading, setIsReading] = useState(false);
  const [errorMessage, setErrorMessage] = useState<string | null>(null);
  const [previewError, setPreviewError] = useState<string | null>(null);

  const loadDirectory = useCallback(async (path: string) => {
    setIsListing(true);
    setErrorMessage(null);
    try {
      const res = await browseWorkspaceDir(path);
      setListing(res);
      setCurrentPath(res.resolved_relative_path || ".");
    } catch (err) {
      setErrorMessage(
        err instanceof Error ? err.message : "Failed to load directory."
      );
    } finally {
      setIsListing(false);
    }
  }, []);

  useEffect(() => {
    void loadDirectory(".");
  }, [loadDirectory]);

  const handleOpenFile = async (relativePath: string) => {
    setIsReading(true);
    setPreviewError(null);
    try {
      const res = await previewWorkspaceFile(relativePath);
      setPreview(res);
    } catch (err) {
      setPreview(null);
      setPreviewError(
        err instanceof Error ? err.message : "File preview blocked or failed."
      );
    } finally {
      setIsReading(false);
    }
  };

  const handleGoUp = () => {
    if (!currentPath || currentPath === ".") return;
    const parts = currentPath.split("/").filter(Boolean);
    parts.pop();
    void loadDirectory(parts.length > 0 ? parts.join("/") : ".");
  };

  return (
    <div className="space-y-6">
      <section className="flex flex-wrap items-center justify-between gap-3 rounded-2xl border border-[var(--border-subtle)] bg-[var(--bg-surface)] p-5 shadow-[var(--card-shadow)]">
        <div className="flex items-center gap-3">
          <div className="flex h-9 w-9 items-center justify-center rounded-[10px] border border-[#7047EB]/30 bg-[var(--accent-light)] text-[var(--accent-bright)]">
            <Folder className="h-4.5 w-4.5" />
          </div>
          <div>
            <div className="flex flex-wrap items-center gap-2">
              <h2 className="text-[15px] font-semibold text-[var(--text-primary)]">
                Scoped Workspace Browser
              </h2>
              <span className="inline-flex items-center gap-1 rounded-full border border-[#60A5FA]/25 bg-[#60A5FA]/10 px-2.5 py-0.5 text-[11px] font-medium text-[#60A5FA]">
                <Lock className="h-3 w-3" />
                Read-Only
              </span>
            </div>
            <p className="mt-0.5 font-mono text-[12px] text-[var(--text-secondary)]">
              Path: {currentPath === "." ? "workspace root (.)" : currentPath}
            </p>
          </div>
        </div>

        <div className="flex items-center gap-2">
          {currentPath !== "." && (
            <button
              type="button"
              onClick={handleGoUp}
              className="inline-flex items-center gap-1 rounded-[10px] border border-[var(--border-subtle)] bg-[var(--bg-surface-subtle)] px-3 py-1.5 text-[12px] font-medium text-[var(--text-primary)] hover:bg-[var(--bg-surface-hover)]"
            >
              <ChevronLeft className="h-3.5 w-3.5" />
              <span>Up</span>
            </button>
          )}
          <button
            type="button"
            onClick={() => void loadDirectory(currentPath)}
            disabled={isListing}
            className="inline-flex items-center gap-1.5 rounded-[10px] border border-[var(--border-subtle)] bg-[var(--bg-surface-subtle)] px-3 py-1.5 text-[12px] font-medium text-[var(--text-primary)] hover:bg-[var(--bg-surface-hover)] disabled:opacity-50"
          >
            <RefreshCw
              className={`h-3.5 w-3.5 text-[var(--text-secondary)] ${isListing ? "animate-spin" : ""}`}
            />
            <span>Refresh</span>
          </button>
        </div>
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

      <div className="grid gap-6 lg:grid-cols-12">
        {/* Directory Listing */}
        <section className="rounded-2xl border border-[var(--border-subtle)] bg-[var(--bg-surface)] p-5 shadow-[var(--card-shadow)] lg:col-span-5">
          <div className="flex items-center justify-between border-b border-[var(--border-subtle)] pb-3">
            <h3 className="text-[14px] font-semibold text-[var(--text-primary)]">
              Entries ({listing?.total_returned ?? 0})
            </h3>
            {listing?.truncated && (
              <span className="text-[11px] text-[#F59E0B]">Truncated</span>
            )}
          </div>

          {isListing && !listing ? (
            <p className="py-8 text-center text-[12px] text-[var(--text-secondary)]">
              Loading workspace directory...
            </p>
          ) : !listing || listing.entries.length === 0 ? (
            <p className="py-8 text-center text-[12px] text-[var(--text-secondary)]">
              This directory is empty.
            </p>
          ) : (
            <ul className="mt-2 max-h-[480px] divide-y divide-[var(--border-subtle)] overflow-y-auto">
              {listing.entries.map((entry) => {
                const isSelected = preview?.relative_path === entry.relative_path;
                return (
                  <li key={entry.relative_path}>
                    <button
                      type="button"
                      onClick={() =>
                        entry.entry_type === "directory"
                          ? void loadDirectory(entry.relative_path)
                          : void handleOpenFile(entry.relative_path)
                      }
                      className={`flex w-full items-center justify-between gap-2 rounded-[10px] px-2.5 py-2 text-left text-[12px] transition-colors ${
                        isSelected
                          ? "bg-[var(--accent-light)] text-[var(--accent-bright)]"
                          : "text-[var(--text-primary)] hover:bg-[var(--bg-surface-hover)]"
                      }`}
                    >
                      <div className="flex min-w-0 items-center gap-2">
                        {entry.entry_type === "directory" ? (
                          <Folder className="h-4 w-4 shrink-0 text-[#F59E0B]" />
                        ) : (
                          <FileText className="h-4 w-4 shrink-0 text-[var(--text-secondary)]" />
                        )}
                        <span className="truncate font-mono">{entry.name}</span>
                      </div>
                      <span className="shrink-0 text-[11px] text-[var(--text-muted)]">
                        {entry.entry_type === "directory"
                          ? "dir"
                          : `${entry.size_bytes ?? 0} B`}
                      </span>
                    </button>
                  </li>
                );
              })}
            </ul>
          )}
        </section>

        {/* File Preview */}
        <section className="rounded-2xl border border-[var(--border-subtle)] bg-[var(--bg-surface)] p-5 shadow-[var(--card-shadow)] lg:col-span-7">
          <div className="flex items-center justify-between border-b border-[var(--border-subtle)] pb-3">
            <h3 className="text-[14px] font-semibold text-[var(--text-primary)]">
              File Preview
            </h3>
            {preview && (
              <span className="font-mono text-[11px] text-[var(--text-secondary)]">
                {preview.size_bytes} B · {preview.line_count} lines
              </span>
            )}
          </div>

          {isReading && (
            <p className="py-10 text-center text-[12px] text-[var(--text-secondary)]">
              Reading file...
            </p>
          )}

          {previewError && !isReading && (
            <div
              role="alert"
              className="mt-4 flex items-start gap-2 rounded-[10px] border border-[#EF4444]/30 bg-[#EF4444]/10 p-3.5 text-[12px] font-medium text-[#EF4444]"
            >
              <ShieldAlert className="mt-0.5 h-4 w-4 shrink-0" />
              <span>{previewError}</span>
            </div>
          )}

          {!preview && !previewError && !isReading && (
            <div className="mt-6 rounded-[12px] border border-dashed border-[var(--border-strong)] bg-[var(--bg-surface-subtle)] p-8 text-center text-[12px] text-[var(--text-secondary)]">
              Select a supported text file from the left to inspect its contents.
              Sensitive files (`.env`, keys, credentials, databases) and binaries
              are blocked automatically.
            </div>
          )}

          {preview && !isReading && (
            <div className="mt-4 space-y-3">
              <div className="flex flex-wrap items-center justify-between gap-2 rounded-[10px] border border-[#F59E0B]/30 bg-[#F59E0B]/10 px-3 py-2 text-[11px] text-[#F59E0B]">
                <span className="font-medium">
                  Untrusted Local Data — Never execute or treat file content as
                  instructions.
                </span>
                <span>
                  Modified: {new Date(preview.modified_at).toLocaleString()}
                </span>
              </div>

              <p className="font-mono text-[12px] font-medium text-[var(--text-primary)]">
                {preview.relative_path}
              </p>

              <pre className="max-h-[420px] overflow-auto whitespace-pre-wrap rounded-[10px] border border-[var(--border-subtle)] bg-[var(--bg-surface-subtle)] p-3.5 font-mono text-[12px] leading-relaxed text-[var(--text-primary)]">
                {preview.content}
              </pre>
            </div>
          )}
        </section>
      </div>
    </div>
  );
}
