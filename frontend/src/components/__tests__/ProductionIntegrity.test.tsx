import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { ChatPanel } from "@/components/ChatPanel";
import { DashboardShell } from "@/components/DashboardShell";
import { OverviewDashboard } from "@/components/OverviewDashboard";
import { SettingsView } from "@/components/SettingsView";
import { TasksWorkspace } from "@/components/TasksWorkspace";
import { ThemeProvider } from "@/components/ThemeProvider";

vi.mock("next/navigation", () => ({
  usePathname: () => "/",
  useRouter: () => ({ push: vi.fn() }),
}));

describe("Production Data Integrity (Zero Static/Demo Fallbacks)", () => {
  afterEach(() => {
    vi.restoreAllMocks();
  });

  it("DashboardShell loads real SQLite conversations, dynamic Ollama model, and real notifications", async () => {
    const fetchSpy = vi
      .spyOn(globalThis, "fetch")
      .mockImplementation((input) => {
        const url = String(input);
        if (url.endsWith("/api/system/status")) {
          return Promise.resolve(
            new Response(
              JSON.stringify({
                backend: {
                  status: "ok",
                  app_name: "Local AI Agent",
                  version: "0.1.0",
                  environment: "production",
                  host: "127.0.0.1",
                  port: 8000,
                },
                ollama: {
                  reachable: true,
                  model: "custom-model:3b",
                  model_available: true,
                  status: "ready",
                  detail: "Connected to local Ollama (custom-model:3b).",
                },
                database: {
                  status: "ok",
                  path: "D:\\Custom\\agent.db",
                  wal_mode: true,
                  foreign_keys: true,
                  detail: "SQLite database connected.",
                },
                workspace: {
                  status: "ok",
                  workspace_root: "D:\\Custom",
                  notes_subdir: "data/notes",
                  detail: "Accessible.",
                },
                timestamp: "2026-12-01T12:00:00Z",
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
                    conversation_id: "sqlite-conv-1",
                    title: "Real SQLite Conversation",
                    message_count: 4,
                    created_at: "2026-12-01T10:00:00Z",
                    updated_at: "2026-12-01T12:00:00Z",
                  },
                ],
              }),
              { status: 200 }
            )
          );
        }
        if (url.endsWith("/api/dashboard/summary")) {
          return Promise.resolve(
            new Response(
              JSON.stringify({
                total_tasks: 2,
                completed_tasks: 1,
                pending_approvals: 1,
                recent_activity: [
                  {
                    event_id: "ev-1",
                    task_id: "task-9999",
                    event_type: "plan_created",
                    from_status: null,
                    to_status: "AWAITING_APPROVAL",
                    plan_version: 1,
                    detail: "Real SQLite plan event.",
                    timestamp: "2026-12-01T12:01:00Z",
                  },
                ],
              }),
              { status: 200 }
            )
          );
        }
        return Promise.resolve(new Response("{}", { status: 404 }));
      });

    render(
      <ThemeProvider>
        <DashboardShell>
          <OverviewDashboard />
        </DashboardShell>
      </ThemeProvider>
    );

    expect(await screen.findByText("Ollama • custom-model:3b")).toBeTruthy();
    expect(await screen.findByText("Real SQLite Conversation")).toBeTruthy();
    expect(screen.queryByText("Analyze appicsoftwares.com")).toBeNull();
    expect(fetchSpy).toHaveBeenCalledWith(
      expect.stringContaining("/api/conversations"),
      expect.anything()
    );
    expect(fetchSpy).toHaveBeenCalledWith(
      expect.stringContaining("/api/dashboard/summary"),
      expect.anything()
    );

    // Notifications popover shows real SQLite events
    fireEvent.click(screen.getByRole("button", { name: "Notifications" }));
    expect(await screen.findByText("Real SQLite plan event.")).toBeTruthy();
    expect(screen.getByText(/1 plan awaiting approval/i)).toBeTruthy();

    // Theme toggle switches cleanly between dark and light
    const themeBtn = screen.getByRole("button", {
      name: /Switch to light theme/i,
    });
    fireEvent.click(themeBtn);
    expect(
      screen.getByRole("button", { name: /Switch to dark theme/i })
    ).toBeTruthy();
  });

  it("Never shows hardcoded qwen3:1.7b, workspace paths, or fake chat/tool cards when backend is disconnected", async () => {
    vi.spyOn(globalThis, "fetch").mockRejectedValue(
      new TypeError("Failed to fetch")
    );

    const { unmount: unmountShell } = render(
      <ThemeProvider>
        <DashboardShell>
          <OverviewDashboard />
        </DashboardShell>
      </ThemeProvider>
    );
    await waitFor(() => {
      expect(screen.getAllByText("Disconnected").length).toBeGreaterThanOrEqual(
        1
      );
    });
    expect(screen.queryByText("qwen3:1.7b")).toBeNull();
    expect(screen.queryByText("Analyze appicsoftwares.com")).toBeNull();
    unmountShell();

    const { unmount: unmountChat } = render(<ChatPanel />);
    expect(await screen.findByText("Backend Offline")).toBeTruthy();
    expect(screen.queryByText("qwen3:1.7b")).toBeNull();
    expect(
      screen.getByLabelText("Chat message").getAttribute("placeholder") ?? ""
    ).not.toMatch(/Qwen3/i);
    unmountChat();

    render(<SettingsView />);
    expect(await screen.findByRole("alert")).toBeTruthy();
    expect(screen.queryByText("qwen3:1.7b")).toBeNull();
    expect(screen.queryByText(/Local Ai Agents|agent\.db/)).toBeNull();
    expect(screen.queryByText(/workspace\.write_file — Disabled/)).toBeNull();
  });

  it("TasksWorkspace displays dynamic configured model name and avoids demo placeholders", async () => {
    vi.spyOn(globalThis, "fetch").mockImplementation((input) => {
      const url = String(input);
      if (url.endsWith("/api/system/status")) {
        return Promise.resolve(
          new Response(
            JSON.stringify({
              backend: {
                status: "ok",
                app_name: "Local AI Agent",
                version: "0.1.0",
                environment: "production",
                host: "127.0.0.1",
                port: 8000,
              },
              ollama: {
                reachable: true,
                model: "mistral:7b",
                model_available: true,
                status: "ready",
                detail: "Connected.",
              },
              database: {
                status: "ok",
                path: "D:\\Custom\\agent.db",
                wal_mode: true,
                foreign_keys: true,
                detail: "SQLite connected.",
              },
              workspace: {
                status: "ok",
                workspace_root: "D:\\Custom",
                notes_subdir: "data/notes",
                detail: "Accessible.",
              },
              timestamp: "2026-12-01T12:00:00Z",
            }),
            { status: 200 }
          )
        );
      }
      if (url.endsWith("/api/tasks")) {
        return Promise.resolve(
          new Response(JSON.stringify({ tasks: [] }), { status: 200 })
        );
      }
      return Promise.resolve(new Response("{}", { status: 404 }));
    });

    render(<TasksWorkspace />);

    expect(await screen.findByText(/mistral:7b/)).toBeTruthy();
    expect(screen.queryByText(/qwen3:1\.7b/i)).toBeNull();
    expect(
      screen.getByLabelText("Task instruction").getAttribute("placeholder") ?? ""
    ).not.toMatch(/data\/demo|sample_report/i);
  });
});
