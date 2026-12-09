import type {
  AutoRankCheckRequestPayload,
  AutoRankRunStatus,
  HealthResponse,
  RankCheckRequestPayload,
  RankCheckResponse,
} from "@/lib/types";

export const API_BASE_URL =
  process.env.NEXT_PUBLIC_API_BASE_URL ?? "http://127.0.0.1:8001";

const CONTROL_OR_SPACE_RE = /[\s\x00-\x1f\x7f]/;
const UNSUPPORTED_SCHEME_PREFIX_RE = /^[a-zA-Z][a-zA-Z0-9+.-]*:/;
const BARE_HOST_PORT_RE = /^[A-Za-z0-9.-]+:\d+(?:[/?#]|$)/;

/**
 * Align client-side URL syntax checks with backend url_normalizer.py.
 * Backend validation remains authoritative on submission.
 */
export function validateUrlSyntax(raw: string, allowBareHost: boolean): boolean {
  const cleaned = raw.trim();
  if (!cleaned || cleaned.length > 2048 || CONTROL_OR_SPACE_RE.test(cleaned)) {
    return false;
  }

  let candidate = cleaned;
  if (allowBareHost && !cleaned.includes("://")) {
    if (
      UNSUPPORTED_SCHEME_PREFIX_RE.test(cleaned) &&
      !BARE_HOST_PORT_RE.test(cleaned)
    ) {
      return false;
    }
    if (
      cleaned.startsWith("/") ||
      cleaned.startsWith("\\") ||
      cleaned.startsWith(".")
    ) {
      return false;
    }
    candidate = `https://${cleaned}`;
  }

  try {
    const parsed = new URL(candidate);
    if (parsed.protocol !== "http:" && parsed.protocol !== "https:") {
      return false;
    }
    if (parsed.username || parsed.password) {
      return false;
    }
    const schemeEnd = candidate.indexOf("://");
    const afterScheme = schemeEnd >= 0 ? candidate.slice(schemeEnd + 3) : candidate;
    const authority = afterScheme.split(/[/?#]/, 1)[0] ?? "";
    if (authority.includes("@")) {
      return false;
    }
    if (parsed.port === "0") {
      return false;
    }
    const host = parsed.hostname;
    const isIpv6Bracket = host.startsWith("[") && host.endsWith("]");
    if (!host || (!host.includes(".") && !isIpv6Bracket)) {
      return false;
    }
    return true;
  } catch {
    return false;
  }
}

export function parseMultilineUrls(rawText: string): string[] {
  return rawText
    .split(/\r?\n/)
    .map((line) => line.trim())
    .filter((line) => line.length > 0);
}

async function extractErrorDetail(
  response: Response,
  fallback: string
): Promise<string> {
  try {
    const body = (await response.json()) as { detail?: unknown };
    if (typeof body.detail === "string" && body.detail.trim()) {
      return body.detail;
    }
    if (Array.isArray(body.detail) && body.detail.length > 0) {
      const first = body.detail[0] as { msg?: unknown; loc?: unknown[] };
      if (typeof first?.msg === "string" && first.msg.trim()) {
        return first.msg;
      }
    }
  } catch {
    // Ignore malformed JSON error payload.
  }
  return fallback;
}

export async function fetchBackendHealth(): Promise<HealthResponse> {
  const response = await fetch(`${API_BASE_URL}/api/health`, {
    method: "GET",
    headers: { Accept: "application/json" },
    cache: "no-store",
    signal: AbortSignal.timeout(4000),
  });
  if (!response.ok) {
    throw new Error(`Health check failed (HTTP ${response.status}).`);
  }
  return (await response.json()) as HealthResponse;
}

export async function submitRankCheck(
  payload: RankCheckRequestPayload
): Promise<RankCheckResponse> {
  let response: Response;
  try {
    response = await fetch(`${API_BASE_URL}/api/rank-check`, {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
        Accept: "application/json",
      },
      body: JSON.stringify(payload),
      signal: AbortSignal.timeout(15000),
    });
  } catch (err) {
    if (err instanceof Error && err.name === "TimeoutError") {
      throw new Error(
        "Request timed out waiting for the local ranking backend (127.0.0.1:8001)."
      );
    }
    throw new Error(
      "Local ranking backend (127.0.0.1:8001) is unreachable. Start the FastAPI server and retry."
    );
  }

  if (!response.ok) {
    const detail = await extractErrorDetail(
      response,
      `Rank check failed (HTTP ${response.status}).`
    );
    throw new Error(detail);
  }

  return (await response.json()) as RankCheckResponse;
}

export function getScreenshotPublicUrl(relativePath: string): string {
  if (relativePath.startsWith("http://") || relativePath.startsWith("https://")) {
    return relativePath;
  }
  const normalizedPath = relativePath.startsWith("/") ? relativePath : `/${relativePath}`;
  return `${API_BASE_URL}${normalizedPath}`;
}

export async function startAutoRankCheck(
  payload: AutoRankCheckRequestPayload
): Promise<AutoRankRunStatus> {
  let response: Response;
  try {
    response = await fetch(`${API_BASE_URL}/api/auto-rank-checks`, {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
        Accept: "application/json",
      },
      body: JSON.stringify(payload),
      signal: AbortSignal.timeout(10000),
    });
  } catch (err) {
    if (err instanceof Error && err.name === "TimeoutError") {
      throw new Error(
        "Request timed out starting the local Microsoft Edge runner (127.0.0.1:8001)."
      );
    }
    throw new Error(
      "Local ranking backend (127.0.0.1:8001) is unreachable. Start the FastAPI server and retry."
    );
  }

  if (!response.ok) {
    const detail = await extractErrorDetail(
      response,
      `Failed to start automatic browser check (HTTP ${response.status}).`
    );
    throw new Error(detail);
  }
  return (await response.json()) as AutoRankRunStatus;
}

export async function getAutoRankRunStatus(
  runId: string
): Promise<AutoRankRunStatus> {
  const response = await fetch(
    `${API_BASE_URL}/api/auto-rank-checks/${encodeURIComponent(runId)}`,
    {
      method: "GET",
      headers: { Accept: "application/json" },
      cache: "no-store",
      signal: AbortSignal.timeout(6000),
    }
  );
  if (!response.ok) {
    const detail = await extractErrorDetail(
      response,
      `Failed to fetch ranking run status (HTTP ${response.status}).`
    );
    throw new Error(detail);
  }
  return (await response.json()) as AutoRankRunStatus;
}

export async function cancelAutoRankRun(
  runId: string
): Promise<AutoRankRunStatus> {
  const response = await fetch(
    `${API_BASE_URL}/api/auto-rank-checks/${encodeURIComponent(runId)}/cancel`,
    {
      method: "POST",
      headers: { Accept: "application/json" },
      signal: AbortSignal.timeout(6000),
    }
  );
  if (!response.ok) {
    const detail = await extractErrorDetail(
      response,
      `Failed to cancel ranking run (HTTP ${response.status}).`
    );
    throw new Error(detail);
  }
  return (await response.json()) as AutoRankRunStatus;
}
