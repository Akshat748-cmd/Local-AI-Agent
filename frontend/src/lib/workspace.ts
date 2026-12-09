import { API_BASE_URL } from "@/lib/health";
import type { WorkspaceEntry } from "@/lib/tasks";

export interface WorkspaceListResponse {
  requested_path: string;
  resolved_relative_path: string;
  entries: WorkspaceEntry[];
  total_returned: number;
  truncated: boolean;
  operation_mode: "read_only";
}

export interface WorkspaceReadResponse {
  requested_path: string;
  relative_path: string;
  extension: string;
  size_bytes: number;
  line_count: number;
  modified_at: string;
  content: string;
  operation_mode: "read_only";
  untrusted_data_notice: string;
}

export interface RegisteredToolInfo {
  name: string;
  description: string;
  risk_level: "low" | "medium" | "high";
  operation_mode: "read_only" | "write";
  executable: boolean;
  parameters_hint: string;
}

async function parseApiError(response: Response, fallback: string): Promise<string> {
  try {
    const body = (await response.json()) as { detail?: unknown };
    if (typeof body.detail === "string" && body.detail.trim()) {
      return body.detail;
    }
  } catch {
    // Ignore non-JSON error payload.
  }
  return fallback;
}

export async function browseWorkspaceDir(
  path: string = "."
): Promise<WorkspaceListResponse> {
  const response = await fetch(
    `${API_BASE_URL}/api/workspace/list?path=${encodeURIComponent(path)}`,
    {
      method: "GET",
      headers: { Accept: "application/json" },
      cache: "no-store",
      signal: AbortSignal.timeout(5000),
    }
  );
  if (!response.ok) {
    throw new Error(
      await parseApiError(response, `Failed to list directory (HTTP ${response.status})`)
    );
  }
  return (await response.json()) as WorkspaceListResponse;
}

export async function previewWorkspaceFile(
  path: string
): Promise<WorkspaceReadResponse> {
  const response = await fetch(
    `${API_BASE_URL}/api/workspace/read?path=${encodeURIComponent(path)}`,
    {
      method: "GET",
      headers: { Accept: "application/json" },
      cache: "no-store",
      signal: AbortSignal.timeout(5000),
    }
  );
  if (!response.ok) {
    throw new Error(
      await parseApiError(response, `Cannot preview file (HTTP ${response.status})`)
    );
  }
  return (await response.json()) as WorkspaceReadResponse;
}

export async function fetchRegisteredTools(): Promise<RegisteredToolInfo[]> {
  const response = await fetch(`${API_BASE_URL}/api/tools`, {
    method: "GET",
    headers: { Accept: "application/json" },
    cache: "no-store",
    signal: AbortSignal.timeout(5000),
  });
  if (!response.ok) {
    throw new Error(
      await parseApiError(response, `Failed to load tools (HTTP ${response.status})`)
    );
  }
  const data = (await response.json()) as { tools: RegisteredToolInfo[] };
  return data.tools;
}
