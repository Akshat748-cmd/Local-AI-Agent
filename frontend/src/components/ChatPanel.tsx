"use client";

import {
  useCallback,
  useEffect,
  useRef,
  useState,
  type FormEvent,
  type KeyboardEvent,
} from "react";
import {
  AlertCircle,
  Bot,
  Loader2,
  MessageSquare,
  Plus,
  RefreshCw,
  RotateCcw,
  Send,
  User,
} from "lucide-react";
import {
  CONVERSATIONS_UPDATED_EVENT,
  NEW_CHAT_EVENT,
  SELECT_CONVERSATION_EVENT,
} from "@/components/DashboardShell";
import { MarkdownContent } from "@/components/MarkdownContent";
import {
  fetchChatStatus,
  fetchConversationMessages,
  fetchConversations,
  sendChatMessage,
  type ChatMessage,
  type ChatStatusResponse,
  type ConversationSummary,
} from "@/lib/chat";

type StatusLoadState =
  | { state: "loading" }
  | { state: "loaded"; data: ChatStatusResponse }
  | { state: "error"; message: string };

export function ChatPanel() {
  const [messages, setMessages] = useState<ChatMessage[]>([]);
  const [conversations, setConversations] = useState<ConversationSummary[]>([]);
  const [conversationId, setConversationId] = useState<string | null>(null);
  const [isHistoryLoading, setIsHistoryLoading] = useState(true);
  const [input, setInput] = useState("");
  const [isSending, setIsSending] = useState(false);
  const [errorMessage, setErrorMessage] = useState<string | null>(null);
  const [modelStatus, setModelStatus] = useState<StatusLoadState>({
    state: "loading",
  });

  const sendingRef = useRef(false);
  const messagesEndRef = useRef<HTMLDivElement | null>(null);

  const loadStatus = useCallback(async () => {
    setModelStatus({ state: "loading" });
    try {
      const data = await fetchChatStatus();
      setModelStatus({ state: "loaded", data });
    } catch (err) {
      const message =
        err instanceof Error ? err.message : "Backend chat status unavailable.";
      setModelStatus({ state: "error", message });
    }
  }, []);

  const loadHistory = useCallback(async () => {
    setIsHistoryLoading(true);
    try {
      const list = await fetchConversations();
      setConversations(list);
      const requestedId =
        typeof window !== "undefined"
          ? new URLSearchParams(window.location.search).get("conversationId")
          : null;
      const target =
        (requestedId &&
          list.find((item) => item.conversation_id === requestedId)) ||
        list[0];
      if (target) {
        const msgs = await fetchConversationMessages(target.conversation_id);
        setConversationId(target.conversation_id);
        setMessages(msgs);
      }
    } catch (err) {
      setErrorMessage(
        err instanceof Error ? err.message : "Failed to load conversation history."
      );
    } finally {
      setIsHistoryLoading(false);
    }
  }, []);

  useEffect(() => {
    void loadStatus();
    void loadHistory();
  }, [loadStatus, loadHistory]);

  useEffect(() => {
    const onNewChat = () => {
      if (sendingRef.current) return;
      setMessages([]);
      setConversationId(null);
      setErrorMessage(null);
    };
    const onSelectConversation = (event: Event) => {
      const custom = event as CustomEvent<{ conversationId?: string }>;
      const targetId = custom.detail?.conversationId;
      if (!targetId || sendingRef.current) return;
      setErrorMessage(null);
      void fetchConversationMessages(targetId)
        .then((msgs) => {
          setConversationId(targetId);
          setMessages(msgs);
        })
        .catch((err) => {
          setErrorMessage(
            err instanceof Error ? err.message : "Failed to load conversation."
          );
        });
    };

    window.addEventListener(NEW_CHAT_EVENT, onNewChat);
    window.addEventListener(SELECT_CONVERSATION_EVENT, onSelectConversation);
    return () => {
      window.removeEventListener(NEW_CHAT_EVENT, onNewChat);
      window.removeEventListener(
        SELECT_CONVERSATION_EVENT,
        onSelectConversation
      );
    };
  }, []);

  useEffect(() => {
    messagesEndRef.current?.scrollIntoView?.({ behavior: "smooth" });
  }, [messages, isSending]);

  const submitPrompt = useCallback(async () => {
    const trimmed = input.trim();
    if (!trimmed) {
      setErrorMessage("Please enter a message before sending.");
      return;
    }
    if (sendingRef.current) {
      return;
    }

    sendingRef.current = true;
    setIsSending(true);
    setErrorMessage(null);

    const userMessage: ChatMessage = {
      id: `user-${Date.now()}-${Math.random().toString(36).slice(2, 7)}`,
      role: "user",
      content: trimmed,
      createdAt: new Date().toISOString(),
    };

    setMessages((prev) => [...prev, userMessage]);
    setInput("");

    try {
      const result = await sendChatMessage(trimmed, conversationId);
      setConversationId(result.conversation_id);
      const assistantMessage: ChatMessage = {
        id: `assistant-${Date.now()}-${Math.random().toString(36).slice(2, 7)}`,
        role: "assistant",
        content: result.response,
        model: result.model,
        durationMs: result.duration_ms,
        createdAt: new Date().toISOString(),
      };
      setMessages((prev) => [...prev, assistantMessage]);
      if (typeof window !== "undefined") {
        window.dispatchEvent(new CustomEvent(CONVERSATIONS_UPDATED_EVENT));
      }
      try {
        const list = await fetchConversations();
        setConversations(list);
      } catch {
        // Ignore background conversation list refresh errors.
      }
    } catch (err) {
      const message =
        err instanceof Error
          ? err.message
          : "Failed to get response from local model.";
      setErrorMessage(message);
    } finally {
      sendingRef.current = false;
      setIsSending(false);
    }
  }, [conversationId, input]);

  const handleSubmit = (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    void submitPrompt();
  };

  const handleKeyDown = (event: KeyboardEvent<HTMLTextAreaElement>) => {
    if (event.key === "Enter" && !event.shiftKey) {
      event.preventDefault();
      void submitPrompt();
    }
  };

  const handleSelectConversation = async (selectedId: string) => {
    if (sendingRef.current || !selectedId) {
      return;
    }
    setErrorMessage(null);
    try {
      const msgs = await fetchConversationMessages(selectedId);
      setConversationId(selectedId);
      setMessages(msgs);
    } catch (err) {
      setErrorMessage(
        err instanceof Error ? err.message : "Failed to load conversation."
      );
    }
  };

  const handleResetChat = () => {
    if (sendingRef.current) {
      return;
    }
    setMessages([]);
    setConversationId(null);
    setErrorMessage(null);
  };

  const statusBadge = (() => {
    if (modelStatus.state === "loading") {
      return {
        label: "Checking model...",
        classes:
          "border-[var(--border-subtle)] bg-[var(--bg-surface-subtle)] text-[var(--text-secondary)]",
        modelName: "Checking...",
        detail: "Checking local backend and Ollama availability...",
      };
    }
    if (modelStatus.state === "error") {
      return {
        label: "Backend Offline",
        classes: "border-[#EF4444]/25 bg-[#EF4444]/10 text-[#EF4444]",
        modelName: "Unavailable",
        detail: modelStatus.message,
      };
    }
    const { data } = modelStatus;
    if (data.status === "ready") {
      return {
        label: "Connected",
        classes: "border-[#22C55E]/25 bg-[#22C55E]/10 text-[#22C55E]",
        modelName: data.model,
        detail: data.detail,
      };
    }
    if (data.status === "model_missing") {
      return {
        label: "Model Missing",
        classes: "border-[#F59E0B]/25 bg-[#F59E0B]/10 text-[#F59E0B]",
        modelName: data.model,
        detail: data.detail,
      };
    }
    if (data.status === "error") {
      return {
        label: "Ollama Error",
        classes: "border-[#EF4444]/25 bg-[#EF4444]/10 text-[#EF4444]",
        modelName: data.model,
        detail: data.detail,
      };
    }
    return {
      label: "Ollama Unavailable",
      classes: "border-[#EF4444]/25 bg-[#EF4444]/10 text-[#EF4444]",
      modelName: data.model,
      detail: data.detail,
    };
  })();

  return (
    <div className="flex h-[calc(100dvh-7.5rem)] min-h-[440px] overflow-hidden rounded-2xl border border-[var(--border-subtle)] bg-[var(--bg-surface)] shadow-[var(--card-shadow)]">
      {/* Desktop Conversation Sidebar */}
      <aside className="hidden w-64 shrink-0 flex-col border-r border-[var(--border-subtle)] bg-[var(--bg-surface-subtle)] md:flex">
        <div className="flex items-center justify-between border-b border-[var(--border-subtle)] px-4 py-3">
          <span className="text-[12px] font-semibold uppercase tracking-wide text-[var(--text-secondary)]">
            Conversations
          </span>
          <button
            type="button"
            onClick={handleResetChat}
            disabled={isSending}
            className="inline-flex items-center gap-1 rounded-lg bg-[#7047EB] px-2.5 py-1 text-[11px] font-medium text-white transition-colors hover:bg-[#5F37D6] disabled:opacity-50"
          >
            <Plus className="h-3 w-3" />
            <span>New</span>
          </button>
        </div>

        <div className="flex-1 space-y-1 overflow-y-auto p-2.5">
          {conversations.length === 0 ? (
            <p className="px-2 py-6 text-center text-[12px] text-[var(--text-muted)]">
              No saved sessions yet.
            </p>
          ) : (
            conversations.map((conv) => {
              const active = conv.conversation_id === conversationId;
              return (
                <button
                  key={conv.conversation_id}
                  type="button"
                  onClick={() => void handleSelectConversation(conv.conversation_id)}
                  disabled={isSending}
                  className={`flex w-full items-start gap-2 rounded-[10px] border px-2.5 py-2 text-left transition-colors ${
                    active
                      ? "border-[var(--border-accent)] bg-[var(--accent-light)] text-[var(--accent-bright)]"
                      : "border-transparent text-[var(--text-primary)] hover:bg-[var(--bg-surface-hover)]"
                  }`}
                >
                  <MessageSquare className="mt-0.5 h-3.5 w-3.5 shrink-0" />
                  <div className="min-w-0 flex-1">
                    <p className="truncate text-[12px] font-medium">
                      {conv.title}
                    </p>
                    <p className="text-[11px] text-[var(--text-muted)]">
                      {conv.message_count} messages
                    </p>
                  </div>
                </button>
              );
            })
          )}
        </div>
      </aside>

      {/* Main Conversation Column */}
      <div className="flex min-w-0 flex-1 flex-col">
        {/* Header bar with model & connection status */}
        <div className="flex flex-wrap items-center justify-between gap-3 border-b border-[var(--border-subtle)] bg-[var(--bg-surface)] px-4 py-3 sm:px-5">
          <div className="flex items-center gap-3">
            <div className="flex h-9 w-9 items-center justify-center rounded-[10px] border border-[#7047EB]/30 bg-[var(--accent-light)] text-[var(--accent-bright)]">
              <Bot className="h-5 w-5" />
            </div>
            <div>
              <div className="flex flex-wrap items-center gap-2">
                <span className="text-[14px] font-semibold text-[var(--text-primary)]">
                  Model:{" "}
                  <span className="font-mono">{statusBadge.modelName}</span>
                </span>
                <span
                  className={`inline-flex items-center rounded-full border px-2.5 py-0.5 text-[11px] font-medium ${statusBadge.classes}`}
                >
                  {statusBadge.label}
                </span>
              </div>
              <p className="mt-0.5 text-[12px] text-[var(--text-secondary)]">
                {statusBadge.detail}
              </p>
            </div>
          </div>

          <div className="flex flex-wrap items-center gap-2">
            {conversations.length > 0 && (
              <select
                aria-label="Conversation history"
                value={conversationId ?? ""}
                onChange={(e) => void handleSelectConversation(e.target.value)}
                disabled={isSending}
                className="max-w-[200px] rounded-[10px] border border-[var(--border-subtle)] bg-[var(--bg-surface-subtle)] px-2.5 py-1.5 text-[12px] text-[var(--text-primary)] focus:border-[#7047EB] focus:outline-none disabled:opacity-50 md:hidden"
              >
                {!conversationId && (
                  <option value="">New conversation...</option>
                )}
                {conversations.map((conv) => (
                  <option key={conv.conversation_id} value={conv.conversation_id}>
                    {conv.title} ({conv.message_count})
                  </option>
                ))}
              </select>
            )}

            <button
              type="button"
              onClick={() => void loadStatus()}
              disabled={modelStatus.state === "loading"}
              className="inline-flex items-center gap-1.5 rounded-[10px] border border-[var(--border-subtle)] bg-[var(--bg-surface-subtle)] px-2.5 py-1.5 text-[12px] font-medium text-[var(--text-primary)] hover:bg-[var(--bg-surface-hover)] disabled:opacity-50"
              aria-label="Refresh model status"
            >
              <RefreshCw
                className={`h-3.5 w-3.5 text-[var(--text-secondary)] ${
                  modelStatus.state === "loading" ? "animate-spin" : ""
                }`}
              />
              <span>Refresh</span>
            </button>

            <button
              type="button"
              onClick={handleResetChat}
              disabled={isSending || (messages.length === 0 && !conversationId)}
              className="inline-flex items-center gap-1.5 rounded-[10px] border border-[var(--border-subtle)] bg-[var(--bg-surface-subtle)] px-2.5 py-1.5 text-[12px] font-medium text-[var(--text-primary)] hover:bg-[var(--bg-surface-hover)] disabled:opacity-50"
            >
              <RotateCcw className="h-3.5 w-3.5 text-[var(--text-secondary)]" />
              <span>New Chat</span>
            </button>
          </div>
        </div>

        {/* Scrollable conversation transcript */}
        <div className="flex-1 space-y-4 overflow-y-auto bg-[var(--bg-app)] p-4 sm:p-6">
          {isHistoryLoading && messages.length === 0 && !isSending && (
            <div className="mx-auto mt-12 max-w-md rounded-2xl border border-[var(--border-subtle)] bg-[var(--bg-surface)] p-6 text-center text-[12px] text-[var(--text-secondary)]">
              Loading persisted conversation history...
            </div>
          )}

          {!isHistoryLoading && messages.length === 0 && !isSending && (
            <div className="mx-auto mt-12 max-w-md rounded-2xl border border-dashed border-[var(--border-strong)] bg-[var(--bg-surface)] p-6 text-center">
              <div className="mx-auto flex h-10 w-10 items-center justify-center rounded-xl border border-[#7047EB]/30 bg-[var(--accent-light)] text-[var(--accent-bright)]">
                <Bot className="h-5 w-5" />
              </div>
              <p className="mt-3 text-[14px] font-semibold text-[var(--text-primary)]">
                Local Ollama Chat Ready
              </p>
              <p className="mt-1.5 text-[12px] leading-relaxed text-[var(--text-secondary)]">
                Send a prompt below to chat with{" "}
                <span className="font-mono text-[var(--text-primary)]">
                  {statusBadge.modelName}
                </span>{" "}
                using bounded multi-turn context. For tool execution, create a
                task plan in Workspaces.
              </p>
            </div>
          )}

          {messages.map((msg) => (
            <div
              key={msg.id}
              className={`flex items-start gap-3 ${
                msg.role === "user" ? "justify-end" : "justify-start"
              }`}
            >
              {msg.role === "assistant" && (
                <div className="mt-0.5 flex h-8 w-8 shrink-0 items-center justify-center rounded-[10px] border border-[#7047EB]/30 bg-[var(--accent-light)] text-[var(--accent-bright)]">
                  <Bot className="h-4 w-4" />
                </div>
              )}

              <div
                className={`max-w-[78%] rounded-2xl px-4 py-3 text-[13px] leading-relaxed ${
                  msg.role === "user"
                    ? "bg-[var(--user-bubble-bg)] text-[var(--user-bubble-text)]"
                    : "border border-[var(--border-subtle)] bg-[var(--bg-surface)] text-[var(--text-primary)] shadow-[var(--card-shadow)]"
                }`}
              >
                {msg.role === "assistant" ? (
                  <MarkdownContent content={msg.content} />
                ) : (
                  <p className="whitespace-pre-wrap break-words">
                    {msg.content}
                  </p>
                )}

                {msg.role === "assistant" && (
                  <div className="mt-2 flex flex-wrap items-center gap-2 border-t border-[var(--border-subtle)] pt-1.5 text-[11px] text-[var(--text-muted)]">
                    {msg.model && (
                      <span className="font-mono text-[var(--accent-bright)]">
                        {msg.model}
                      </span>
                    )}
                    {typeof msg.durationMs === "number" && (
                      <span>{(msg.durationMs / 1000).toFixed(2)}s</span>
                    )}
                  </div>
                )}
              </div>

              {msg.role === "user" && (
                <div className="mt-0.5 flex h-8 w-8 shrink-0 items-center justify-center rounded-[10px] bg-[#7047EB] text-white">
                  <User className="h-4 w-4" />
                </div>
              )}
            </div>
          ))}

          {isSending && (
            <div
              className="flex items-start gap-3"
              role="status"
              aria-live="polite"
            >
              <div className="mt-0.5 flex h-8 w-8 shrink-0 items-center justify-center rounded-[10px] border border-[#7047EB]/30 bg-[var(--accent-light)] text-[var(--accent-bright)]">
                <Bot className="h-4 w-4" />
              </div>
              <div className="inline-flex items-center gap-2 rounded-2xl border border-[var(--border-subtle)] bg-[var(--bg-surface)] px-4 py-3 text-[12px] font-medium text-[var(--text-secondary)]">
                <Loader2 className="h-4 w-4 animate-spin text-[var(--accent-bright)]" />
                <span>
                  Generating response from {statusBadge.modelName}...
                </span>
              </div>
            </div>
          )}

          <div ref={messagesEndRef} />
        </div>

        {/* Error display */}
        {errorMessage && (
          <div
            role="alert"
            className="flex items-center gap-2 border-t border-[#EF4444]/30 bg-[#EF4444]/10 px-4 py-2.5 text-[12px] font-medium text-[#EF4444] sm:px-5"
          >
            <AlertCircle className="h-4 w-4 shrink-0" />
            <span className="flex-1">{errorMessage}</span>
          </div>
        )}

        {/* Composer */}
        <form
          onSubmit={handleSubmit}
          className="border-t border-[var(--border-subtle)] bg-[var(--bg-surface)] p-3.5 sm:p-4"
        >
          <div className="flex items-end gap-2.5">
            <textarea
              value={input}
              onChange={(event) => {
                setInput(event.target.value);
                if (errorMessage) {
                  setErrorMessage(null);
                }
              }}
              onKeyDown={handleKeyDown}
              rows={2}
              disabled={isSending}
              placeholder={
                modelStatus.state === "loaded"
                  ? `Message local ${modelStatus.data.model}... (Enter to send, Shift+Enter for newline)`
                  : "Message your configured local model... (Enter to send, Shift+Enter for newline)"
              }
              aria-label="Chat message"
              className="max-h-40 min-h-[44px] flex-1 resize-y rounded-[14px] border border-[var(--border-subtle)] bg-[var(--bg-surface-subtle)] px-3.5 py-2.5 text-[13px] text-[var(--text-primary)] placeholder:text-[var(--text-muted)] focus:border-[#7047EB] focus:outline-none disabled:opacity-60"
            />
            <button
              type="submit"
              disabled={isSending || !input.trim()}
              aria-label="Send message"
              className="inline-flex h-11 shrink-0 items-center gap-2 rounded-[12px] bg-gradient-to-br from-[#8B5CF6] to-[#7047EB] px-4 text-[13px] font-medium text-white shadow-[0_4px_14px_rgba(112,71,235,0.35)] transition-all hover:brightness-110 disabled:cursor-not-allowed disabled:opacity-45"
            >
              {isSending ? (
                <Loader2 className="h-4 w-4 animate-spin" />
              ) : (
                <Send className="h-4 w-4" />
              )}
              <span>{isSending ? "Sending" : "Send"}</span>
            </button>
          </div>
        </form>
      </div>
    </div>
  );
}
