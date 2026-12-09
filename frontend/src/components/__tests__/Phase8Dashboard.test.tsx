import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { FilesBrowser } from "@/components/FilesBrowser";
import { OverviewDashboard } from "@/components/OverviewDashboard";
import { SettingsView } from "@/components/SettingsView";
import { ToolsWorkspace } from "@/components/ToolsWorkspace";

vi.mock("next/navigation", () => ({
  useRouter: () => ({ push: vi.fn() }),
  usePathname: () => "/",
}));

describe("Phase 8 Dashboard Views", () => {
  afterEach(() => {
    vi.restoreAllMocks();
  });

  it("OverviewDashboard renders centered welcome UI, feature card links, suggested prompts, and sends real chat + plan", async () => {
    const sysPayload = {
      backend: {
        status: "ok",
        app_name: "Local AI Agent",
        version: "0.1.0",
        environment: "development",
        host: "127.0.0.1",
        port: 8000,
      },
      ollama: {
        reachable: true,
        model: "qwen3:1.7b",
        model_available: true,
        status: "ready",
        detail: "Ollama is reachable and model is available.",
      },
      database: {
        status: "ok",
        path: "D:\\Local Ai Agents\\data\\agent.db",
        wal_mode: true,
        foreign_keys: true,
        detail: "SQLite database connected and operational.",
      },
      workspace: {
        status: "ok",
        workspace_root: "D:\\Local Ai Agents",
        notes_subdir: "data/notes",
        detail: "Scoped workspace directory is accessible.",
      },
      timestamp: "2026-12-01T10:00:00Z",
    };

    vi.spyOn(globalThis, "fetch").mockImplementation((input, init) => {
      const url = String(input);
      if (url.endsWith("/api/system/status")) {
        return Promise.resolve(
          new Response(JSON.stringify(sysPayload), { status: 200 })
        );
      }
      if (url.endsWith("/api/chat") && init?.method === "POST") {
        return Promise.resolve(
          new Response(
            JSON.stringify({
              conversation_id: "conv-home-1",
              response: "Local Ollama welcome reply.",
              model: "qwen3:1.7b",
              status: "completed",
              duration_ms: 210,
            }),
            { status: 200 }
          )
        );
      }
      if (url.endsWith("/api/tasks/plan") && init?.method === "POST") {
        return Promise.resolve(
          new Response(
            JSON.stringify({
              plan: {
                task_id: "t-new",
                plan_version: 1,
                plan_hash: "h2",
                user_instruction: "Analyze workspace docs",
                objective: "Analyze workspace directory",
                steps: [],
                required_tools: [],
                missing_information: [],
                clarification_questions: [],
                risk_classification: "medium",
                status: "AWAITING_APPROVAL",
                approval_status: "PENDING",
                created_at: "2026-12-01T09:05:00Z",
                updated_at: "2026-12-01T09:05:00Z",
                decision_comment: null,
              },
              events: [],
              execution_eligible: false,
            }),
            { status: 201 }
          )
        );
      }
      return Promise.resolve(new Response("{}", { status: 404 }));
    });

    render(<OverviewDashboard />);

    expect(
      await screen.findByText("How can I help you today?")
    ).toBeTruthy();

    // Feature cards navigate to actual functional workspaces
    expect(
      screen.getByRole("link", { name: /Website Analyzer/i }).getAttribute("href")
    ).toBe("/website-analyzer");
    expect(
      screen.getByRole("link", { name: /Documents/i }).getAttribute("href")
    ).toBe("/files");
    expect(
      screen.getByRole("link", { name: /Workspaces/i }).getAttribute("href")
    ).toBe("/tasks");
    expect(
      screen.getByRole("link", { name: /Tools/i }).getAttribute("href")
    ).toBe("/tools");

    // Suggested prompt fills composer and toggles plan mode if selected
    fireEvent.click(screen.getByRole("button", { name: /Plan a multi-step task/i }));
    const input = screen.getByLabelText("Chat message") as HTMLTextAreaElement;
    expect(input.value).toContain("List files in the workspace");

    // Create task plan via composer Plan Mode
    fireEvent.click(screen.getByRole("button", { name: /Send message/i }));
    expect(
      await screen.findByText(/Plan created: Analyze workspace directory/i)
    ).toBeTruthy();

    // Switch back to Chat Mode and send real chat message
    fireEvent.click(
      screen.getByRole("button", { name: /Toggle task planning mode/i })
    );
    fireEvent.change(input, { target: { value: "Hello from home" } });
    fireEvent.click(screen.getByRole("button", { name: /Send message/i }));

    expect(
      await screen.findByText("Local Ollama welcome reply.")
    ).toBeTruthy();
  });

  it("FilesBrowser lists scoped entries, previews a safe file, and displays blocked errors", async () => {
    vi.spyOn(globalThis, "fetch").mockImplementation((input) => {
      const url = String(input);
      if (url.includes("/api/workspace/list")) {
        return Promise.resolve(
          new Response(
            JSON.stringify({
              resolved_relative_path: "data/notes",
              entries: [
                {
                  name: "meeting_notes.txt",
                  relative_path: "data/notes/meeting_notes.txt",
                  entry_type: "file",
                  size_bytes: 120,
                },
              ],
              total_returned: 1,
              truncated: false,
              operation_mode: "read_only",
            }),
            { status: 200 }
          )
        );
      }
      if (url.includes("/api/workspace/read")) {
        return Promise.resolve(
          new Response(
            JSON.stringify({
              relative_path: "data/notes/meeting_notes.txt",
              content: "Real user note line",
              size_bytes: 19,
              line_count: 1,
              modified_at: "2026-12-01T10:00:00Z",
              extension: ".txt",
              operation_mode: "read_only",
              untrusted_data_notice: "Untrusted local data",
            }),
            { status: 200 }
          )
        );
      }
      return Promise.resolve(new Response("{}", { status: 404 }));
    });

    render(<FilesBrowser />);
    const fileBtn = await screen.findByRole("button", {
      name: /meeting_notes\.txt/i,
    });
    fireEvent.click(fileBtn);

    expect(await screen.findByText(/Real user note line/)).toBeTruthy();
    expect(screen.getByText(/Untrusted Local Data/i)).toBeTruthy();
  });

  it("SettingsView and ToolsWorkspace display live backend tools and keep restricted tools disabled", async () => {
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
                environment: "development",
                host: "127.0.0.1",
                port: 8000,
              },
              ollama: {
                reachable: true,
                model: "qwen3:1.7b",
                model_available: true,
                status: "ready",
                detail: "Connected",
              },
              database: {
                status: "ok",
                path: "D:\\Local Ai Agents\\data\\agent.db",
                wal_mode: true,
                foreign_keys: true,
                detail: "SQLite ok",
              },
              workspace: {
                status: "ok",
                workspace_root: "D:\\Local Ai Agents",
                notes_subdir: "data/notes",
                detail: "Workspace ok",
              },
              timestamp: "2026-12-01T10:00:00Z",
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
      if (url.endsWith("/api/tools")) {
        return Promise.resolve(
          new Response(
            JSON.stringify({
              tools: [
                {
                  name: "web.fetch_page",
                  description: "Fetch page",
                  risk_level: "medium",
                  operation_mode: "read_only",
                  executable: true,
                  parameters_hint: "url",
                },
                {
                  name: "workspace.write_file",
                  description: "Write file",
                  risk_level: "high",
                  operation_mode: "write",
                  executable: false,
                  parameters_hint: "path",
                },
                {
                  name: "system.run_command",
                  description: "Run cmd",
                  risk_level: "high",
                  operation_mode: "write",
                  executable: false,
                  parameters_hint: "cmd",
                },
              ],
            }),
            { status: 200 }
          )
        );
      }
      return Promise.resolve(new Response("{}", { status: 404 }));
    });

    const { unmount } = render(<SettingsView />);

    await waitFor(() => {
      expect(screen.getByText("web.fetch_page")).toBeTruthy();
    });
    expect(screen.getByText(/workspace\.write_file — Disabled/)).toBeTruthy();
    expect(screen.getByText(/system\.run_command — Disabled/)).toBeTruthy();
    expect(screen.queryByRole("switch")).toBeNull();
    unmount();

    render(<ToolsWorkspace />);
    await waitFor(() => {
      expect(screen.getByText("web.fetch_page")).toBeTruthy();
    });
    expect(screen.getByText("workspace.write_file")).toBeTruthy();
  });
});
