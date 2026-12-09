import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { ActivityFeed } from "@/components/ActivityFeed";
import { ApprovalsWorkspace } from "@/components/ApprovalsWorkspace";
import { TasksWorkspace } from "@/components/TasksWorkspace";

const SAMPLE_PLAN = {
  task_id: "task-abc123",
  plan_version: 1,
  plan_hash: "hash-v1-deadbeef",
  user_instruction: "Inspect workspace files",
  objective: "List workspace files",
  steps: [
    {
      step_number: 1,
      title: "List root directory",
      description: "List files in root.",
      tool_name: "workspace.list_dir",
      arguments: { path: "." },
      risk_level: "low" as const,
    },
  ],
  required_tools: [
    {
      tool_name: "workspace.list_dir",
      purpose: "Inspect files",
      risk_level: "low" as const,
      required_arguments: { path: "." },
    },
  ],
  missing_information: [],
  clarification_questions: [],
  risk_classification: "low" as const,
  status: "AWAITING_APPROVAL" as const,
  approval_status: "PENDING" as const,
  created_at: "2026-12-01T10:00:00Z",
  updated_at: "2026-12-01T10:00:00Z",
  decision_comment: null,
};

describe("Phase 3 Dashboard Components", () => {
  afterEach(() => {
    vi.restoreAllMocks();
  });

  it("TasksWorkspace creates and displays a structured plan", async () => {
    vi.spyOn(globalThis, "fetch").mockImplementation((input) => {
      const url = String(input);
      if (url.endsWith("/api/tasks")) {
        return Promise.resolve(
          new Response(JSON.stringify({ tasks: [] }), { status: 200 })
        );
      }
      if (url.endsWith("/api/tasks/plan")) {
        return Promise.resolve(
          new Response(
            JSON.stringify({
              plan: SAMPLE_PLAN,
              events: [],
              execution_eligible: false,
            }),
            { status: 201 }
          )
        );
      }
      throw new Error(`Unexpected URL: ${url}`);
    });

    render(<TasksWorkspace />);

    const input = await screen.findByLabelText("Task instruction");
    fireEvent.change(input, { target: { value: "Inspect workspace files" } });
    fireEvent.click(screen.getByRole("button", { name: /Generate Plan/i }));

    expect(await screen.findByText("1. List root directory")).toBeTruthy();
    expect(screen.getAllByText("AWAITING_APPROVAL").length).toBeGreaterThanOrEqual(1);
  });

  it("ApprovalsWorkspace approves pending plan with version and hash", async () => {
    const fetchMock = vi
      .spyOn(globalThis, "fetch")
      .mockImplementation((input) => {
        const url = String(input);
        if (url.endsWith("/api/tasks")) {
          return Promise.resolve(
            new Response(JSON.stringify({ tasks: [SAMPLE_PLAN] }), { status: 200 })
          );
        }
        if (url.endsWith("/api/tasks/task-abc123/approve")) {
          return Promise.resolve(
            new Response(
              JSON.stringify({
                plan: {
                  ...SAMPLE_PLAN,
                  status: "APPROVED",
                  approval_status: "APPROVED",
                },
                events: [],
                execution_eligible: true,
              }),
              { status: 200 }
            )
          );
        }
        throw new Error(`Unexpected URL: ${url}`);
      });

    render(<ApprovalsWorkspace />);

    const approveBtn = await screen.findByRole("button", {
      name: /Approve v1/i,
    });
    fireEvent.click(approveBtn);

    await waitFor(() => {
      expect(screen.getByText("Approval: APPROVED")).toBeTruthy();
    });

    const approveCall = fetchMock.mock.calls.find(([url]) =>
      String(url).endsWith("/api/tasks/task-abc123/approve")
    );
    expect(approveCall).toBeTruthy();
    const sentBody = JSON.parse(String(approveCall?.[1]?.body));
    expect(sentBody).toEqual({
      plan_version: 1,
      plan_hash: "hash-v1-deadbeef",
    });
  });

  it("ActivityFeed renders lifecycle events", async () => {
    vi.spyOn(globalThis, "fetch").mockResolvedValueOnce(
      new Response(
        JSON.stringify({
          events: [
            {
              event_id: "ev-1",
              task_id: "task-abc123",
              event_type: "plan_approved",
              from_status: "AWAITING_APPROVAL",
              to_status: "APPROVED",
              plan_version: 1,
              detail: "Plan v1 explicitly approved by user.",
              timestamp: "2026-12-01T10:01:00Z",
            },
          ],
        }),
        { status: 200 }
      )
    );

    render(<ActivityFeed />);

    expect(await screen.findByText("plan_approved")).toBeTruthy();
    expect(
      screen.getByText("Plan v1 explicitly approved by user.")
    ).toBeTruthy();
  });
});
