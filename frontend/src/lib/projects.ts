import { API_BASE_URL } from "@/lib/health";

export type ProjectStatus = "active" | "archived";

export interface ProjectRecord {
  project_id: string;
  name: string;
  website_url: string;
  root_domain: string;
  description: string | null;
  is_own_site?: boolean;
  status: ProjectStatus;
  created_at: string;
  updated_at: string;
}

export interface ProjectCreateInput {
  name: string;
  website_url: string;
  description?: string | null;
  is_own_site?: boolean;
}

export interface ProjectUpdateInput {
  name?: string;
  description?: string | null;
  status?: ProjectStatus;
  is_own_site?: boolean;
}

export type ProjectFieldName = "name" | "website_url" | "description";
export type ProjectFieldErrors = Partial<Record<ProjectFieldName, string>>;

export class ProjectApiError extends Error {
  readonly status: number;
  readonly fieldErrors: ProjectFieldErrors;

  constructor(
    message: string,
    status: number,
    fieldErrors: ProjectFieldErrors = {}
  ) {
    super(message);
    this.name = "ProjectApiError";
    this.status = status;
    this.fieldErrors = fieldErrors;
  }
}

interface FastApiValidationDetailItem {
  loc?: unknown;
  msg?: unknown;
}

function cleanValidationMessage(raw: string): string {
  return raw.replace(/^Value error,\s*/i, "").trim();
}

function isProjectFieldName(value: unknown): value is ProjectFieldName {
  return value === "name" || value === "website_url" || value === "description";
}

async function parseProjectError(
  response: Response,
  fallback: string
): Promise<ProjectApiError> {
  try {
    const body = (await response.json()) as { detail?: unknown };
    if (typeof body.detail === "string" && body.detail.trim()) {
      const msg = body.detail.trim();
      const fieldErrors: ProjectFieldErrors = {};
      if (response.status === 409) {
        fieldErrors.website_url = msg;
      }
      return new ProjectApiError(msg, response.status, fieldErrors);
    }

    if (Array.isArray(body.detail)) {
      const fieldErrors: ProjectFieldErrors = {};
      const messages: string[] = [];

      for (const item of body.detail as FastApiValidationDetailItem[]) {
        const msg =
          typeof item?.msg === "string" && item.msg.trim()
            ? cleanValidationMessage(item.msg)
            : null;
        if (!msg) continue;
        messages.push(msg);

        const loc: unknown[] = Array.isArray(item?.loc) ? item.loc : [];
        const field = loc[loc.length - 1];
        if (isProjectFieldName(field)) {
          if (!fieldErrors[field]) {
            fieldErrors[field] = msg;
          }
        }
      }

      if (messages.length > 0) {
        return new ProjectApiError(
          messages.join(" "),
          response.status,
          fieldErrors
        );
      }
    }
  } catch {
    // Ignore non-JSON body.
  }

  return new ProjectApiError(fallback, response.status);
}

export async function listProjects(
  status?: ProjectStatus
): Promise<ProjectRecord[]> {
  const query = status ? `?status=${encodeURIComponent(status)}` : "";
  const response = await fetch(`${API_BASE_URL}/api/projects${query}`, {
    method: "GET",
    headers: { Accept: "application/json" },
    cache: "no-store",
    signal: AbortSignal.timeout(5000),
  });
  if (!response.ok) {
    throw await parseProjectError(
      response,
      `Failed to load projects (HTTP ${response.status})`
    );
  }
  const data = (await response.json()) as { projects: ProjectRecord[] };
  return data.projects;
}

export async function getProject(projectId: string): Promise<ProjectRecord> {
  const response = await fetch(
    `${API_BASE_URL}/api/projects/${encodeURIComponent(projectId)}`,
    {
      method: "GET",
      headers: { Accept: "application/json" },
      cache: "no-store",
      signal: AbortSignal.timeout(5000),
    }
  );
  if (!response.ok) {
    throw await parseProjectError(
      response,
      `Failed to load project (HTTP ${response.status})`
    );
  }
  return (await response.json()) as ProjectRecord;
}

export async function createProject(
  input: ProjectCreateInput
): Promise<ProjectRecord> {
  const response = await fetch(`${API_BASE_URL}/api/projects`, {
    method: "POST",
    headers: {
      "Content-Type": "application/json",
      Accept: "application/json",
    },
    body: JSON.stringify({
      name: input.name,
      website_url: input.website_url,
      description: input.description ?? null,
      ...(input.is_own_site !== undefined ? { is_own_site: input.is_own_site } : {}),
    }),
    signal: AbortSignal.timeout(10000),
  });
  if (!response.ok) {
    throw await parseProjectError(
      response,
      `Failed to create project (HTTP ${response.status})`
    );
  }
  return (await response.json()) as ProjectRecord;
}

export async function updateProject(
  projectId: string,
  input: ProjectUpdateInput
): Promise<ProjectRecord> {
  const response = await fetch(
    `${API_BASE_URL}/api/projects/${encodeURIComponent(projectId)}`,
    {
      method: "PATCH",
      headers: {
        "Content-Type": "application/json",
        Accept: "application/json",
      },
      body: JSON.stringify(input),
      signal: AbortSignal.timeout(10000),
    }
  );
  if (!response.ok) {
    throw await parseProjectError(
      response,
      `Failed to update project (HTTP ${response.status})`
    );
  }
  return (await response.json()) as ProjectRecord;
}

export async function archiveProject(projectId: string): Promise<void> {
  const response = await fetch(
    `${API_BASE_URL}/api/projects/${encodeURIComponent(projectId)}`,
    {
      method: "DELETE",
      headers: { Accept: "application/json" },
      signal: AbortSignal.timeout(10000),
    }
  );
  if (!response.ok) {
    throw await parseProjectError(
      response,
      `Failed to archive project (HTTP ${response.status})`
    );
  }
}
