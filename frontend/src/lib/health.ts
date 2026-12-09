export interface BackendHealth {
  status: "ok";
  app_name: string;
  version: string;
  environment: string;
  timestamp: string;
}

export interface SystemStatusResponse {
  backend: {
    status: "ok";
    app_name: string;
    version: string;
    environment: string;
    host: string;
    port: number;
  };
  ollama: {
    reachable: boolean;
    model: string;
    model_available: boolean;
    status: "ready" | "model_missing" | "unavailable" | "error";
    detail: string;
  };
  database: {
    status: "ok" | "error";
    path: string;
    wal_mode: boolean;
    foreign_keys: boolean;
    detail: string;
  };
  workspace: {
    status: "ok" | "unavailable" | "error";
    workspace_root: string;
    notes_subdir: string;
    detail: string;
  };
  timestamp: string;
}

export const API_BASE_URL =
  process.env.NEXT_PUBLIC_API_BASE_URL ?? "http://127.0.0.1:8000";

export async function fetchBackendHealth(): Promise<BackendHealth> {
  const response = await fetch(`${API_BASE_URL}/api/health`, {
    method: "GET",
    headers: {
      Accept: "application/json",
    },
    cache: "no-store",
    signal: AbortSignal.timeout(3000),
  });

  if (!response.ok) {
    throw new Error(`Health check failed with HTTP ${response.status}`);
  }

  return (await response.json()) as BackendHealth;
}

export async function fetchSystemStatus(): Promise<SystemStatusResponse> {
  const response = await fetch(`${API_BASE_URL}/api/system/status`, {
    method: "GET",
    headers: {
      Accept: "application/json",
    },
    cache: "no-store",
    signal: AbortSignal.timeout(5000),
  });

  if (!response.ok) {
    throw new Error(`System status failed with HTTP ${response.status}`);
  }

  return (await response.json()) as SystemStatusResponse;
}
