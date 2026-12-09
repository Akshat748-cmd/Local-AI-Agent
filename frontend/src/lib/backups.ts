import { API_BASE_URL } from "@/lib/health";

export type BackupLastStatus = "ok" | "failed" | "skipped" | "never";

export interface BackupFileInfo {
  filename: string;
  created_at: string;
  size_bytes: number;
  size_mb: number;
}

export interface BackupListResponse {
  enabled: boolean;
  backup_dir: string;
  interval_days: number;
  keep_count: number;
  copy_dir: string | null;
  is_running: boolean;
  last_backup_at: string | null;
  last_backup_file: string | null;
  last_backup_size_mb: number | null;
  last_status: BackupLastStatus;
  last_error: string | null;
  next_scheduled_backup_at: string | null;
  backups: BackupFileInfo[];
}

export interface BackupTriggerResponse {
  status: BackupLastStatus;
  backup: BackupFileInfo;
  copy_warning: string | null;
}

async function parseBackupError(
  response: Response,
  fallback: string
): Promise<string> {
  try {
    const body = (await response.json()) as { detail?: unknown };
    if (typeof body.detail === "string" && body.detail.trim()) {
      return body.detail.trim();
    }
  } catch {
    // Ignore non-JSON body.
  }
  return fallback;
}

export async function fetchBackups(): Promise<BackupListResponse> {
  const response = await fetch(`${API_BASE_URL}/api/backups`, {
    method: "GET",
    headers: { Accept: "application/json" },
    cache: "no-store",
    signal: AbortSignal.timeout(5000),
  });
  if (!response.ok) {
    throw new Error(
      await parseBackupError(
        response,
        `Failed to load backup status (HTTP ${response.status})`
      )
    );
  }
  return (await response.json()) as BackupListResponse;
}

export async function triggerBackupNow(): Promise<BackupTriggerResponse> {
  const response = await fetch(`${API_BASE_URL}/api/backups`, {
    method: "POST",
    headers: { Accept: "application/json" },
    signal: AbortSignal.timeout(30000),
  });
  if (!response.ok) {
    throw new Error(
      await parseBackupError(
        response,
        `Backup failed (HTTP ${response.status})`
      )
    );
  }
  return (await response.json()) as BackupTriggerResponse;
}
