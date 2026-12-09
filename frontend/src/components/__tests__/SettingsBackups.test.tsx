import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { SettingsView } from "@/components/SettingsView";

describe("SettingsView Database Backups Card", () => {
  afterEach(() => {
    vi.restoreAllMocks();
  });

  it("renders database backup status, list, and triggers Backup now", async () => {
    let backupsState = {
      enabled: true,
      backup_dir: "./data/backups",
      interval_days: 7,
      keep_count: 8,
      copy_dir: null,
      is_running: false,
      last_backup_at: "2026-12-08T10:00:00Z",
      last_backup_file: "agent-20261208-100000.db",
      last_backup_size_mb: 0.25,
      last_status: "ok",
      last_error: null,
      next_scheduled_backup_at: "2026-12-15T10:00:00Z",
      backups: [
        {
          filename: "agent-20261208-100000.db",
          created_at: "2026-12-08T10:00:00Z",
          size_bytes: 262144,
          size_mb: 0.25,
        },
      ],
    };

    const newBackup = {
      filename: "agent-20261209-150000.db",
      created_at: "2026-12-09T15:00:00Z",
      size_bytes: 270000,
      size_mb: 0.26,
    };

    const fetchSpy = vi.spyOn(globalThis, "fetch").mockImplementation((input, init) => {
      const url = String(input);
      const method = init?.method ?? "GET";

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
                path: "./data/agent.db",
                wal_mode: true,
                foreign_keys: true,
                detail: "SQLite ok",
              },
              workspace: {
                status: "ok",
                workspace_root: ".",
                notes_subdir: "data/notes",
                detail: "Workspace ok",
              },
              timestamp: "2026-12-09T15:00:00Z",
            }),
            { status: 200 }
          )
        );
      }

      if (url.endsWith("/api/tools")) {
        return Promise.resolve(
          new Response(JSON.stringify({ tools: [] }), { status: 200 })
        );
      }

      if (url.endsWith("/api/backups") && method === "GET") {
        return Promise.resolve(
          new Response(JSON.stringify(backupsState), { status: 200 })
        );
      }

      if (url.endsWith("/api/backups") && method === "POST") {
        backupsState = {
          ...backupsState,
          last_backup_at: newBackup.created_at,
          last_backup_file: newBackup.filename,
          last_backup_size_mb: newBackup.size_mb,
          backups: [newBackup, ...backupsState.backups],
        };
        return Promise.resolve(
          new Response(
            JSON.stringify({
              status: "ok",
              backup: newBackup,
              copy_warning: null,
            }),
            { status: 201 }
          )
        );
      }

      return Promise.resolve(new Response("{}", { status: 404 }));
    });

    render(<SettingsView />);

    expect(await screen.findByText("Database backups")).toBeTruthy();
    expect(await screen.findByText("agent-20261208-100000.db")).toBeTruthy();

    fireEvent.click(screen.getByRole("button", { name: /Backup now/i }));

    expect(await screen.findByText("agent-20261209-150000.db")).toBeTruthy();
    await waitFor(() => {
      expect(fetchSpy).toHaveBeenCalledWith(
        expect.stringContaining("/api/backups"),
        expect.objectContaining({ method: "POST" })
      );
    });
  });
});
