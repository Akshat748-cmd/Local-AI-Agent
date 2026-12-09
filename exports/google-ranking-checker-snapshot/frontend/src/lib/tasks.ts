import { API_BASE_URL } from "@/lib/health";

export type RiskLevel = "low" | "medium" | "high";

export type TaskStatus =
  | "DRAFT"
  | "PLANNED"
  | "AWAITING_APPROVAL"
  | "APPROVED"
  | "REJECTED"
  | "CANCELLED"
  | "RUNNING"
  | "COMPLETED"
  | "FAILED"
  | "NEEDS_REVIEW";

export type ApprovalStatus = "PENDING" | "APPROVED" | "REJECTED" | "INVALIDATED";

export interface ToolRequirement {
  tool_name: string;
  purpose: string;
  risk_level: RiskLevel;
  required_arguments: Record<string, unknown>;
}

export interface PlanStep {
  step_number: number;
  title: string;
  description: string;
  tool_name: string | null;
  arguments: Record<string, unknown>;
  risk_level: RiskLevel;
}

export interface TaskPlan {
  task_id: string;
  plan_version: number;
  plan_hash: string;
  user_instruction: string;
  objective: string;
  steps: PlanStep[];
  required_tools: ToolRequirement[];
  missing_information: string[];
  clarification_questions: string[];
  risk_classification: RiskLevel;
  status: TaskStatus;
  approval_status: ApprovalStatus;
  created_at: string;
  updated_at: string;
  decision_comment: string | null;
}

export interface TaskEvent {
  event_id: string;
  task_id: string;
  event_type: string;
  from_status: TaskStatus | null;
  to_status: TaskStatus;
  plan_version: number;
  detail: string;
  timestamp: string;
}

export type StepExecutionStatus =
  | "PENDING"
  | "RUNNING"
  | "COMPLETED"
  | "FAILED"
  | "NEEDS_REVIEW";

export interface WorkspaceEntry {
  name: string;
  relative_path: string;
  entry_type: "file" | "directory";
  size_bytes: number | null;
}

export interface StepToolOutput {
  operation_mode?: "read_only" | "write";
  // web.fetch_page
  requested_url?: string;
  final_url?: string;
  http_status?: number;
  page_title?: string | null;
  meta_description?: string | null;
  headings?: {
    h1?: string[];
    h2?: string[];
    h3?: string[];
  };
  readable_text?: string;
  extracted_at?: string;
  content_length?: number;
  // workspace.list_dir
  resolved_relative_path?: string;
  entries?: WorkspaceEntry[];
  total_returned?: number;
  truncated?: boolean;
  // workspace.read_file
  relative_path?: string;
  extension?: string;
  size_bytes?: number;
  line_count?: number;
  modified_at?: string;
  content?: string;
  // notes.save_summary
  title?: string;
  filename?: string;
  sha256?: string;
  created_at?: string;
  // shared / reasoning
  untrusted_data_notice?: string;
  note?: string;
}

export interface StepExecutionResult {
  step_number: number;
  title: string;
  tool_name: string | null;
  arguments: Record<string, unknown>;
  status: StepExecutionStatus;
  started_at: string | null;
  completed_at: string | null;
  duration_ms: number | null;
  output: StepToolOutput | null;
  error: string | null;
}

export interface ExecutionLogEntry {
  log_id: string;
  task_id: string;
  plan_version: number;
  step_number: number | null;
  level: "INFO" | "WARNING" | "ERROR";
  event: string;
  message: string;
  timestamp: string;
}

export interface TaskExecutionState {
  task_id: string;
  plan_version: number;
  plan_hash: string;
  status: TaskStatus;
  current_step_number: number | null;
  total_steps: number;
  started_at: string | null;
  completed_at: string | null;
  step_results: StepExecutionResult[];
  error: string | null;
}

export interface ExecutionLogsResponse {
  task_id: string;
  logs: ExecutionLogEntry[];
}

export interface TaskDetailResponse {
  plan: TaskPlan;
  events: TaskEvent[];
  execution_eligible: boolean;
  execution?: TaskExecutionState | null;
}

export interface TaskListResponse {
  tasks: TaskPlan[];
}

export interface ActivityListResponse {
  events: TaskEvent[];
}

export interface DashboardSummaryResponse {
  total_tasks: number;
  completed_tasks: number;
  pending_approvals: number;
  recent_activity: TaskEvent[];
}

async function parseErrorDetail(
  response: Response,
  fallback: string
): Promise<string> {
  try {
    const body = (await response.json()) as { detail?: unknown };
    if (typeof body.detail === "string" && body.detail.trim()) {
      return body.detail;
    }
    if (Array.isArray(body.detail) && body.detail.length > 0) {
      const first = body.detail[0] as { msg?: unknown };
      if (typeof first?.msg === "string" && first.msg.trim()) {
        return first.msg;
      }
    }
  } catch {
    // Ignore non-JSON error payload.
  }
  return fallback;
}

export async function createTaskPlan(
  instruction: string
): Promise<TaskDetailResponse> {
  const response = await fetch(`${API_BASE_URL}/api/tasks/plan`, {
    method: "POST",
    headers: {
      "Content-Type": "application/json",
      Accept: "application/json",
    },
    body: JSON.stringify({ instruction }),
    signal: AbortSignal.timeout(130000),
  });
  if (!response.ok) {
    throw new Error(
      await parseErrorDetail(response, `Planning failed (HTTP ${response.status})`)
    );
  }
  return (await response.json()) as TaskDetailResponse;
}

export async function listTasks(): Promise<TaskPlan[]> {
  const response = await fetch(`${API_BASE_URL}/api/tasks`, {
    method: "GET",
    headers: { Accept: "application/json" },
    cache: "no-store",
    signal: AbortSignal.timeout(5000),
  });
  if (!response.ok) {
    throw new Error(
      await parseErrorDetail(response, `Failed to load tasks (HTTP ${response.status})`)
    );
  }
  const data = (await response.json()) as TaskListResponse;
  return data.tasks;
}

export async function getTaskDetail(taskId: string): Promise<TaskDetailResponse> {
  const response = await fetch(`${API_BASE_URL}/api/tasks/${encodeURIComponent(taskId)}`, {
    method: "GET",
    headers: { Accept: "application/json" },
    cache: "no-store",
    signal: AbortSignal.timeout(5000),
  });
  if (!response.ok) {
    throw new Error(
      await parseErrorDetail(response, `Failed to load task (HTTP ${response.status})`)
    );
  }
  return (await response.json()) as TaskDetailResponse;
}

export async function approveTask(
  taskId: string,
  planVersion: number,
  planHash: string,
  comment?: string
): Promise<TaskDetailResponse> {
  const response = await fetch(
    `${API_BASE_URL}/api/tasks/${encodeURIComponent(taskId)}/approve`,
    {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
        Accept: "application/json",
      },
      body: JSON.stringify({
        plan_version: planVersion,
        plan_hash: planHash,
        ...(comment?.trim() ? { comment: comment.trim() } : {}),
      }),
      signal: AbortSignal.timeout(5000),
    }
  );
  if (!response.ok) {
    throw new Error(
      await parseErrorDetail(response, `Approval failed (HTTP ${response.status})`)
    );
  }
  return (await response.json()) as TaskDetailResponse;
}

export async function rejectTask(
  taskId: string,
  planVersion: number,
  reason?: string
): Promise<TaskDetailResponse> {
  const response = await fetch(
    `${API_BASE_URL}/api/tasks/${encodeURIComponent(taskId)}/reject`,
    {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
        Accept: "application/json",
      },
      body: JSON.stringify({
        plan_version: planVersion,
        ...(reason?.trim() ? { reason: reason.trim() } : {}),
      }),
      signal: AbortSignal.timeout(5000),
    }
  );
  if (!response.ok) {
    throw new Error(
      await parseErrorDetail(response, `Rejection failed (HTTP ${response.status})`)
    );
  }
  return (await response.json()) as TaskDetailResponse;
}

export async function cancelTask(
  taskId: string,
  reason?: string
): Promise<TaskDetailResponse> {
  const response = await fetch(
    `${API_BASE_URL}/api/tasks/${encodeURIComponent(taskId)}/cancel`,
    {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
        Accept: "application/json",
      },
      body: JSON.stringify(reason?.trim() ? { reason: reason.trim() } : {}),
      signal: AbortSignal.timeout(5000),
    }
  );
  if (!response.ok) {
    throw new Error(
      await parseErrorDetail(response, `Cancellation failed (HTTP ${response.status})`)
    );
  }
  return (await response.json()) as TaskDetailResponse;
}

export async function listActivity(): Promise<TaskEvent[]> {
  const response = await fetch(`${API_BASE_URL}/api/activity`, {
    method: "GET",
    headers: { Accept: "application/json" },
    cache: "no-store",
    signal: AbortSignal.timeout(5000),
  });
  if (!response.ok) {
    throw new Error(
      await parseErrorDetail(response, `Failed to load activity (HTTP ${response.status})`)
    );
  }
  const data = (await response.json()) as ActivityListResponse;
  return data.events;
}

export async function fetchDashboardSummary(): Promise<DashboardSummaryResponse> {
  const response = await fetch(`${API_BASE_URL}/api/dashboard/summary`, {
    method: "GET",
    headers: { Accept: "application/json" },
    cache: "no-store",
    signal: AbortSignal.timeout(5000),
  });
  if (!response.ok) {
    throw new Error(
      await parseErrorDetail(
        response,
        `Failed to load dashboard summary (HTTP ${response.status})`
      )
    );
  }
  return (await response.json()) as DashboardSummaryResponse;
}

export async function executeTask(
  taskId: string,
  planVersion: number,
  planHash: string
): Promise<TaskDetailResponse> {
  const response = await fetch(
    `${API_BASE_URL}/api/tasks/${encodeURIComponent(taskId)}/execute`,
    {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
        Accept: "application/json",
      },
      body: JSON.stringify({
        plan_version: planVersion,
        plan_hash: planHash,
      }),
      signal: AbortSignal.timeout(45000),
    }
  );
  if (!response.ok) {
    throw new Error(
      await parseErrorDetail(response, `Execution failed (HTTP ${response.status})`)
    );
  }
  return (await response.json()) as TaskDetailResponse;
}

export async function getTaskLogs(taskId: string): Promise<ExecutionLogEntry[]> {
  const response = await fetch(
    `${API_BASE_URL}/api/tasks/${encodeURIComponent(taskId)}/logs`,
    {
      method: "GET",
      headers: { Accept: "application/json" },
      cache: "no-store",
      signal: AbortSignal.timeout(5000),
    }
  );
  if (!response.ok) {
    throw new Error(
      await parseErrorDetail(
        response,
        `Failed to load execution logs (HTTP ${response.status})`
      )
    );
  }
  const data = (await response.json()) as ExecutionLogsResponse;
  return data.logs;
}
