import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { ChatPanel } from "@/components/ChatPanel";
import { TasksWorkspace } from "@/components/TasksWorkspace";

describe("Phase 7 Frontend UI States & Conversation Switching", () => {
  afterEach(() => {
    vi.restoreAllMocks();
  });

  it("displays FAILED, CANCELLED, and NEEDS_REVIEW task states clearly", async () => {
    const baseTask = {
      plan_version: 1,
      plan_hash: "hash-1",
      user_instruction: "Test instruction",
      objective: "Failed task",
      steps: [
        {
          step_number: 1,
          title: "Step 1",
          description: "Run step",
          tool_name: "web.fetch_page",
          arguments: { url: "https://example.com" },
          risk_level: "medium" as const,
        },
      ],
      required_tools: [],
      missing_information: [],
      clarification_questions: [],
      risk_classification: "medium" as const,
      approval_status: "INVALIDATED" as const,
      created_at: "2026-12-01T10:00:00Z",
      updated_at: "2026-12-01T10:01:00Z",
      decision_comment: null,
    };

    const tasks = [
      { ...baseTask, task_id: "t-review", objective: "Interrupted task", status: "NEEDS_REVIEW" as const },
      { ...baseTask, task_id: "t-failed", objective: "Failed task", status: "FAILED" as const },
      { ...baseTask, task_id: "t-cancel", objective: "Cancelled task", status: "CANCELLED" as const },
    ];

    vi.spyOn(globalThis, "fetch").mockImplementation((input) => {
      const url = String(input);
      if (url.endsWith("/api/tasks")) {
        return Promise.resolve(new Response(JSON.stringify({ tasks }), { status: 200 }));
      }
      if (url.endsWith("/api/tasks/t-review")) {
        return Promise.resolve(
          new Response(
            JSON.stringify({
              plan: tasks[0],
              events: [],
              execution_eligible: false,
              execution: {
                task_id: "t-review",
                plan_version: 1,
                plan_hash: "hash-1",
                status: "NEEDS_REVIEW",
                current_step_number: null,
                total_steps: 1,
                started_at: "2026-12-01T10:00:00Z",
                completed_at: "2026-12-01T10:01:00Z",
                error: "Backend restarted while task was RUNNING.",
                step_results: [
                  {
                    step_number: 1,
                    title: "Step 1",
                    tool_name: "web.fetch_page",
                    arguments: { url: "https://example.com" },
                    status: "NEEDS_REVIEW",
                    started_at: "2026-12-01T10:00:00Z",
                    completed_at: "2026-12-01T10:01:00Z",
                    duration_ms: 1000,
                    output: null,
                    error: "Step interrupted by backend restart.",
                  },
                ],
              },
            }),
            { status: 200 }
          )
        );
      }
      if (url.endsWith("/api/tasks/t-review/logs")) {
        return Promise.resolve(
          new Response(JSON.stringify({ task_id: "t-review", logs: [] }), { status: 200 })
        );
      }
      throw new Error(`Unexpected URL: ${url}`);
    });

    render(<TasksWorkspace />);

    expect(
      await screen.findByText(/Interrupted or timed-out execution detected/i)
    ).toBeTruthy();
    expect(screen.getAllByText("NEEDS_REVIEW").length).toBeGreaterThanOrEqual(2);
    expect(screen.getByText("FAILED")).toBeTruthy();
    expect(screen.getByText("CANCELLED")).toBeTruthy();
    expect(
      screen.getByText("Backend restarted while task was RUNNING.")
    ).toBeTruthy();
  });

  it("switches cleanly between two persisted conversations without mixing transcripts", async () => {
    vi.spyOn(globalThis, "fetch").mockImplementation((input) => {
      const url = String(input);
      if (url.endsWith("/api/chat/status")) {
        return Promise.resolve(
          new Response(
            JSON.stringify({
              reachable: true,
              model: "qwen3:1.7b",
              model_available: true,
              status: "ready",
              detail: "Connected",
            }),
            { status: 200 }
          )
        );
      }
      if (url.endsWith("/api/conversations")) {
        return Promise.resolve(
          new Response(
            JSON.stringify({
              conversations: [
                {
                  conversation_id: "c1",
                  title: "Topic One",
                  message_count: 1,
                  created_at: "2026-12-01T10:00:00Z",
                  updated_at: "2026-12-01T10:01:00Z",
                },
                {
                  conversation_id: "c2",
                  title: "Topic Two",
                  message_count: 1,
                  created_at: "2026-12-01T09:00:00Z",
                  updated_at: "2026-12-01T09:01:00Z",
                },
              ],
            }),
            { status: 200 }
          )
        );
      }
      if (url.endsWith("/api/conversations/c1/messages")) {
        return Promise.resolve(
          new Response(
            JSON.stringify({
              conversation_id: "c1",
              messages: [
                {
                  message_id: "m1",
                  conversation_id: "c1",
                  role: "user",
                  content: "Alpha transcript only",
                  model: null,
                  duration_ms: null,
                  created_at: "2026-12-01T10:00:00Z",
                },
              ],
            }),
            { status: 200 }
          )
        );
      }
      if (url.endsWith("/api/conversations/c2/messages")) {
        return Promise.resolve(
          new Response(
            JSON.stringify({
              conversation_id: "c2",
              messages: [
                {
                  message_id: "m2",
                  conversation_id: "c2",
                  role: "user",
                  content: "Beta transcript only",
                  model: null,
                  duration_ms: null,
                  created_at: "2026-12-01T09:00:00Z",
                },
              ],
            }),
            { status: 200 }
          )
        );
      }
      throw new Error(`Unexpected URL: ${url}`);
    });

    render(<ChatPanel />);

    expect(await screen.findByText("Alpha transcript only")).toBeTruthy();
    const selector = screen.getByLabelText("Conversation history") as HTMLSelectElement;
    fireEvent.change(selector, { target: { value: "c2" } });

    await waitFor(() => {
      expect(screen.getByText("Beta transcript only")).toBeTruthy();
    });
    expect(screen.queryByText("Alpha transcript only")).toBeNull();
  });
});
