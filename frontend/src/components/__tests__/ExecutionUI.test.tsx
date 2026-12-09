import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { TasksWorkspace } from "@/components/TasksWorkspace";

const APPROVED_WEB_PLAN = {
  task_id: "task-web-001",
  plan_version: 1,
  plan_hash: "hash-web-v1",
  user_instruction: "Analyze https://example.com",
  objective: "Analyze website https://example.com",
  steps: [
    {
      step_number: 1,
      title: "Fetch website",
      description: "Fetch public HTML page.",
      tool_name: "web.fetch_page",
      arguments: { url: "https://example.com" },
      risk_level: "medium" as const,
    },
  ],
  required_tools: [
    {
      tool_name: "web.fetch_page",
      purpose: "Analyze page",
      risk_level: "medium" as const,
      required_arguments: { url: "https://example.com" },
    },
  ],
  missing_information: [],
  clarification_questions: [],
  risk_classification: "medium" as const,
  status: "APPROVED" as const,
  approval_status: "APPROVED" as const,
  created_at: "2026-12-01T10:00:00Z",
  updated_at: "2026-12-01T10:01:00Z",
  decision_comment: null,
};

describe("TasksWorkspace Phase 4 Execution UI", () => {
  afterEach(() => {
    vi.restoreAllMocks();
  });

  it("executes an approved task and renders extracted website metadata and logs", async () => {
    vi.spyOn(globalThis, "fetch").mockImplementation((input) => {
      const url = String(input);
      if (url.endsWith("/api/tasks")) {
        return Promise.resolve(
          new Response(JSON.stringify({ tasks: [APPROVED_WEB_PLAN] }), {
            status: 200,
          })
        );
      }
      if (url.endsWith("/api/tasks/task-web-001")) {
        return Promise.resolve(
          new Response(
            JSON.stringify({
              plan: APPROVED_WEB_PLAN,
              events: [],
              execution_eligible: true,
              execution: null,
            }),
            { status: 200 }
          )
        );
      }
      if (url.endsWith("/api/tasks/task-web-001/execute")) {
        return Promise.resolve(
          new Response(
            JSON.stringify({
              plan: { ...APPROVED_WEB_PLAN, status: "COMPLETED" },
              events: [],
              execution_eligible: false,
              execution: {
                task_id: "task-web-001",
                plan_version: 1,
                plan_hash: "hash-web-v1",
                status: "COMPLETED",
                current_step_number: null,
                total_steps: 1,
                started_at: "2026-12-01T10:02:00Z",
                completed_at: "2026-12-01T10:02:01Z",
                error: null,
                step_results: [
                  {
                    step_number: 1,
                    title: "Fetch website",
                    tool_name: "web.fetch_page",
                    arguments: { url: "https://example.com" },
                    status: "COMPLETED",
                    started_at: "2026-12-01T10:02:00Z",
                    completed_at: "2026-12-01T10:02:01Z",
                    duration_ms: 350,
                    error: null,
                    output: {
                      requested_url: "https://example.com",
                      final_url: "https://example.com/",
                      http_status: 200,
                      page_title: "Example Domain",
                      meta_description: "Example summary",
                      headings: { h1: ["Example Domain"], h2: [], h3: [] },
                      readable_text: "This domain is for use in illustrative examples.",
                      extracted_at: "2026-12-01T10:02:01Z",
                      content_length: 1256,
                    },
                  },
                ],
              },
            }),
            { status: 200 }
          )
        );
      }
      if (url.endsWith("/api/tasks/task-web-001/logs")) {
        return Promise.resolve(
          new Response(
            JSON.stringify({
              task_id: "task-web-001",
              logs: [
                {
                  log_id: "log-1",
                  task_id: "task-web-001",
                  plan_version: 1,
                  step_number: 1,
                  level: "INFO",
                  event: "step_completed",
                  message: "Step 1 completed.",
                  timestamp: "2026-12-01T10:02:01Z",
                },
              ],
            }),
            { status: 200 }
          )
        );
      }
      throw new Error(`Unexpected URL: ${url}`);
    });

    render(<TasksWorkspace />);

    const execBtn = await screen.findByRole("button", {
      name: /Execute Approved Task/i,
    });
    fireEvent.click(execBtn);

    await waitFor(() => {
      expect(screen.getByText("Example Domain")).toBeTruthy();
    });
    expect(
      screen.getByText("This domain is for use in illustrative examples.")
    ).toBeTruthy();
    expect(screen.getByText("Step 1 completed.")).toBeTruthy();
  });

  it("renders workspace directory listing, file preview, and saved note confirmation", async () => {
    const wsPlan = {
      ...APPROVED_WEB_PLAN,
      task_id: "task-ws-002",
      objective: "Inspect workspace and save note",
      steps: [
        {
          step_number: 1,
          title: "List workspace",
          description: "List root",
          tool_name: "workspace.list_dir",
          arguments: { path: "." },
          risk_level: "low" as const,
        },
        {
          step_number: 2,
          title: "Read sample file",
          description: "Read sample.txt",
          tool_name: "workspace.read_file",
          arguments: { path: "sample.txt" },
          risk_level: "low" as const,
        },
        {
          step_number: 3,
          title: "Save note",
          description: "Save summary note",
          tool_name: "notes.save_summary",
          arguments: { title: "Demo Note", body: "Summary body" },
          risk_level: "medium" as const,
        },
      ],
    };

    vi.spyOn(globalThis, "fetch").mockImplementation((input) => {
      const url = String(input);
      if (url.endsWith("/api/tasks")) {
        return Promise.resolve(
          new Response(JSON.stringify({ tasks: [wsPlan] }), { status: 200 })
        );
      }
      if (url.endsWith("/api/tasks/task-ws-002")) {
        return Promise.resolve(
          new Response(
            JSON.stringify({
              plan: { ...wsPlan, status: "COMPLETED" },
              events: [],
              execution_eligible: false,
              execution: {
                task_id: "task-ws-002",
                plan_version: 1,
                plan_hash: "hash-web-v1",
                status: "COMPLETED",
                current_step_number: null,
                total_steps: 3,
                started_at: "2026-12-01T10:02:00Z",
                completed_at: "2026-12-01T10:02:01Z",
                error: null,
                step_results: [
                  {
                    step_number: 1,
                    title: "List workspace",
                    tool_name: "workspace.list_dir",
                    arguments: { path: "." },
                    status: "COMPLETED",
                    started_at: "2026-12-01T10:02:00Z",
                    completed_at: "2026-12-01T10:02:00Z",
                    duration_ms: 4,
                    error: null,
                    output: {
                      requested_path: ".",
                      resolved_relative_path: ".",
                      entries: [
                        {
                          name: "sample.txt",
                          relative_path: "sample.txt",
                          entry_type: "file",
                          size_bytes: 18,
                        },
                      ],
                      total_returned: 1,
                      truncated: false,
                      operation_mode: "read_only",
                    },
                  },
                  {
                    step_number: 2,
                    title: "Read sample file",
                    tool_name: "workspace.read_file",
                    arguments: { path: "sample.txt" },
                    status: "COMPLETED",
                    started_at: "2026-12-01T10:02:00Z",
                    completed_at: "2026-12-01T10:02:00Z",
                    duration_ms: 5,
                    error: null,
                    output: {
                      requested_path: "sample.txt",
                      relative_path: "sample.txt",
                      extension: ".txt",
                      size_bytes: 18,
                      line_count: 1,
                      modified_at: "2026-12-01T10:00:00Z",
                      content: "Sample file body.",
                      operation_mode: "read_only",
                    },
                  },
                  {
                    step_number: 3,
                    title: "Save note",
                    tool_name: "notes.save_summary",
                    arguments: { title: "Demo Note", body: "Summary body" },
                    status: "COMPLETED",
                    started_at: "2026-12-01T10:02:01Z",
                    completed_at: "2026-12-01T10:02:01Z",
                    duration_ms: 7,
                    error: null,
                    output: {
                      title: "Demo Note",
                      relative_path: "data/notes/demo-note.md",
                      filename: "demo-note.md",
                      size_bytes: 64,
                      sha256: "abcdef1234567890abcdef1234567890",
                      created_at: "2026-12-01T10:02:01Z",
                      operation_mode: "write",
                    },
                  },
                ],
              },
            }),
            { status: 200 }
          )
        );
      }
      if (url.endsWith("/api/tasks/task-ws-002/logs")) {
        return Promise.resolve(
          new Response(JSON.stringify({ task_id: "task-ws-002", logs: [] }), {
            status: 200,
          })
        );
      }
      throw new Error(`Unexpected URL: ${url}`);
    });

    render(<TasksWorkspace />);

    expect(await screen.findByText("Sample file body.")).toBeTruthy();
    expect(screen.getByText("Saved Summary Note: Demo Note")).toBeTruthy();
    expect(screen.getByText("data/notes/demo-note.md")).toBeTruthy();
    expect(screen.getAllByText("Read-Only").length).toBeGreaterThanOrEqual(2);
    expect(screen.getAllByText("Write").length).toBeGreaterThanOrEqual(1);
  });
});
