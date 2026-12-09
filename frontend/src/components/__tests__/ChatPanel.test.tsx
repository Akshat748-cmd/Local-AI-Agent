import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { ChatPanel } from "@/components/ChatPanel";

function mockStatusOk() {
  return new Response(
    JSON.stringify({
      reachable: true,
      model: "qwen3:1.7b",
      model_available: true,
      status: "ready",
      detail: "Connected to local Ollama (qwen3:1.7b).",
    }),
    { status: 200, headers: { "Content-Type": "application/json" } }
  );
}

function mockEmptyConversations() {
  return new Response(JSON.stringify({ conversations: [] }), {
    status: 200,
    headers: { "Content-Type": "application/json" },
  });
}

describe("ChatPanel", () => {
  afterEach(() => {
    vi.restoreAllMocks();
  });

  it("shows loading state, prevents duplicate submissions, and renders real response", async () => {
    let resolveChat!: (res: Response) => void;
    const chatPromise = new Promise<Response>((resolve) => {
      resolveChat = resolve;
    });

    const fetchMock = vi
      .spyOn(globalThis, "fetch")
      .mockImplementation((input) => {
        const url = String(input);
        if (url.endsWith("/api/chat/status")) {
          return Promise.resolve(mockStatusOk());
        }
        if (url.endsWith("/api/conversations")) {
          return Promise.resolve(mockEmptyConversations());
        }
        if (url.endsWith("/api/chat")) {
          return chatPromise;
        }
        throw new Error(`Unexpected URL: ${url}`);
      });

    render(<ChatPanel />);

    await waitFor(() => {
      expect(screen.getByText("Connected")).toBeTruthy();
    });

    const textarea = screen.getByLabelText("Chat message") as HTMLTextAreaElement;
    const sendButton = screen.getByLabelText("Send message") as HTMLButtonElement;

    fireEvent.change(textarea, { target: { value: "Hello Qwen3" } });
    fireEvent.click(sendButton);

    expect(
      await screen.findByText(/Generating response from qwen3:1\.7b/i)
    ).toBeTruthy();
    expect(sendButton.disabled).toBe(true);

    fireEvent.keyDown(textarea, { key: "Enter", shiftKey: false });
    const chatCallsWhilePending = fetchMock.mock.calls.filter(([url]) =>
      String(url).endsWith("/api/chat")
    );
    expect(chatCallsWhilePending).toHaveLength(1);

    resolveChat(
      new Response(
        JSON.stringify({
          conversation_id: "conv-1",
          response: "Hello! Running locally via Ollama.",
          model: "qwen3:1.7b",
          status: "completed",
          duration_ms: 420,
        }),
        { status: 200, headers: { "Content-Type": "application/json" } }
      )
    );

    expect(
      await screen.findByText("Hello! Running locally via Ollama.")
    ).toBeTruthy();
    expect(screen.getByText("Hello Qwen3")).toBeTruthy();
    expect(screen.getByText("0.42s")).toBeTruthy();
  });

  it("displays clear error message without fabricating an assistant response", async () => {
    vi.spyOn(globalThis, "fetch").mockImplementation((input) => {
      const url = String(input);
      if (url.endsWith("/api/chat/status")) {
        return Promise.resolve(mockStatusOk());
      }
      if (url.endsWith("/api/conversations")) {
        return Promise.resolve(mockEmptyConversations());
      }
      if (url.endsWith("/api/chat")) {
        return Promise.resolve(
          new Response(
            JSON.stringify({ detail: "Local Ollama service is unavailable." }),
            { status: 503, headers: { "Content-Type": "application/json" } }
          )
        );
      }
      throw new Error(`Unexpected URL: ${url}`);
    });

    render(<ChatPanel />);

    await waitFor(() => {
      expect(screen.getByText("Connected")).toBeTruthy();
    });

    const textarea = screen.getByLabelText("Chat message");
    fireEvent.change(textarea, { target: { value: "Test error path" } });
    fireEvent.keyDown(textarea, { key: "Enter", shiftKey: false });

    const alert = await screen.findByRole("alert");
    expect(alert.textContent).toContain("Local Ollama service is unavailable.");
    expect(screen.getByText("Test error path")).toBeTruthy();
    expect(screen.queryByText("completed")).toBeNull();
  });

  it("allows Shift+Enter newline without submitting", async () => {
    const fetchMock = vi
      .spyOn(globalThis, "fetch")
      .mockImplementation((input) => {
        const url = String(input);
        if (url.endsWith("/api/chat/status")) {
          return Promise.resolve(mockStatusOk());
        }
        if (url.endsWith("/api/conversations")) {
          return Promise.resolve(mockEmptyConversations());
        }
        throw new Error(`Unexpected URL: ${url}`);
      });

    render(<ChatPanel />);

    await waitFor(() => {
      expect(screen.getByText("Connected")).toBeTruthy();
    });

    const textarea = screen.getByLabelText("Chat message");
    fireEvent.change(textarea, { target: { value: "Line 1" } });
    fireEvent.keyDown(textarea, { key: "Enter", shiftKey: true });

    const chatCalls = fetchMock.mock.calls.filter(([url]) =>
      String(url).endsWith("/api/chat")
    );
    expect(chatCalls).toHaveLength(0);
  });

  it("loads persisted conversation history from SQLite backend on mount", async () => {
    vi.spyOn(globalThis, "fetch").mockImplementation((input) => {
      const url = String(input);
      if (url.endsWith("/api/chat/status")) {
        return Promise.resolve(mockStatusOk());
      }
      if (url.endsWith("/api/conversations")) {
        return Promise.resolve(
          new Response(
            JSON.stringify({
              conversations: [
                {
                  conversation_id: "conv-saved-1",
                  title: "Saved topic",
                  message_count: 2,
                  created_at: "2026-12-01T10:00:00Z",
                  updated_at: "2026-12-01T10:00:05Z",
                },
              ],
            }),
            { status: 200 }
          )
        );
      }
      if (url.endsWith("/api/conversations/conv-saved-1/messages")) {
        return Promise.resolve(
          new Response(
            JSON.stringify({
              conversation_id: "conv-saved-1",
              messages: [
                {
                  message_id: "m1",
                  conversation_id: "conv-saved-1",
                  role: "user",
                  content: "Saved prompt",
                  model: null,
                  duration_ms: null,
                  created_at: "2026-12-01T10:00:00Z",
                },
                {
                  message_id: "m2",
                  conversation_id: "conv-saved-1",
                  role: "assistant",
                  content: "Saved reply from Ollama",
                  model: "qwen3:1.7b",
                  duration_ms: 300,
                  created_at: "2026-12-01T10:00:05Z",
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

    expect(await screen.findByText("Saved prompt")).toBeTruthy();
    expect(screen.getByText("Saved reply from Ollama")).toBeTruthy();
    expect(screen.getByLabelText("Conversation history")).toBeTruthy();
  });
});
