"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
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
  ArrowRight,
  Bot,
  CheckCircle2,
  FileText,
  Folder,
  Globe,
  Layers,
  ListTodo,
  Loader2,
  MessageSquare,
  Paperclip,
  Plus,
  Send,
  User,
  Wrench,
  X,
  Zap,
} from "lucide-react";
import { AgentBrandIcon } from "@/components/AgentBrandIcon";
import {
  CONVERSATIONS_UPDATED_EVENT,
  NEW_CHAT_EVENT,
} from "@/components/DashboardShell";
import { MarkdownContent } from "@/components/MarkdownContent";
import { sendChatMessage, type ChatMessage } from "@/lib/chat";
import { fetchSystemStatus, type SystemStatusResponse } from "@/lib/health";
import { createTaskPlan, type TaskDetailResponse } from "@/lib/tasks";
import {
  browseWorkspaceDir,
  previewWorkspaceFile,
  type WorkspaceReadResponse,
} from "@/lib/workspace";
import type { WorkspaceEntry } from "@/lib/tasks";

interface FeatureCardItem {
  title: string;
  description: string;
  href: string;
  featured?: boolean;
  icon: "chat" | "website" | "documents" | "workspaces" | "tools";
}

const FEATURE_CARDS: FeatureCardItem[] = [
  {
    title: "Chat",
    description: "Ask anything, get local AI assistance",
    href: "/chat",
    icon: "chat",
  },
  {
    title: "Website Analyzer",
    description: "Analyze any website, get detailed insights",
    href: "/website-analyzer",
    featured: true,
    icon: "website",
  },
  {
    title: "Documents",
    description: "Summarize, analyze and work with files",
    href: "/files",
    icon: "documents",
  },
  {
    title: "Workspaces",
    description: "Organize tasks, projects and results",
    href: "/tasks",
    icon: "workspaces",
  },
  {
    title: "Tools",
    description: "Use powerful, secure tools",
    href: "/tools",
    icon: "tools",
  },
];

const SUGGESTED_PROMPTS = [
  {
    label: "Analyze a website and give me a summary",
    prompt: "Analyze a website and give me a summary: ",
    icon: "website" as const,
    mode: "chat" as const,
  },
  {
    label: "Summarize this document",
    prompt: "Summarize this document and extract the key takeaways:",
    icon: "documents" as const,
    mode: "chat" as const,
  },
  {
    label: "Create a project workspace",
    prompt: "Help me organize a structured project workspace for ",
    icon: "workspaces" as const,
    mode: "chat" as const,
  },
  {
    label: "Plan a multi-step task",
    prompt: "List files in the workspace and summarize key findings",
    icon: "plan" as const,
    mode: "plan" as const,
  },
];

function FeatureIcon({ kind }: { kind: FeatureCardItem["icon"] }) {
  const cls = "h-4 w-4 xl:h-[18px] xl:w-[18px] text-[#A78BFA]";
  switch (kind) {
    case "chat":
      return <MessageSquare className={cls} />;
    case "website":
      return <Globe className={cls} />;
    case "documents":
      return <FileText className={cls} />;
    case "workspaces":
      return <Layers className={cls} />;
    case "tools":
      return <Wrench className={cls} />;
  }
}

export function OverviewDashboard() {
  const router = useRouter();
  const [sysStatus, setSysStatus] = useState<SystemStatusResponse | null>(null);
  const [input, setInput] = useState("");
  const [composerMode, setComposerMode] = useState<"chat" | "plan">("chat");
  const [messages, setMessages] = useState<ChatMessage[]>([]);
  const [conversationId, setConversationId] = useState<string | null>(null);
  const [createdPlan, setCreatedPlan] = useState<TaskDetailResponse | null>(null);
  const [isSending, setIsSending] = useState(false);
  const [errorMessage, setErrorMessage] = useState<string | null>(null);

  // Real scoped workspace file attachment picker
  const [filePickerOpen, setFilePickerOpen] = useState(false);
  const [workspaceEntries, setWorkspaceEntries] = useState<WorkspaceEntry[]>([]);
  const [workspacePath, setWorkspacePath] = useState(".");
  const [isLoadingFiles, setIsLoadingFiles] = useState(false);
  const [attachedFile, setAttachedFile] = useState<WorkspaceReadResponse | null>(
    null
  );

  const sendingRef = useRef(false);
  const textareaRef = useRef<HTMLTextAreaElement | null>(null);
  const messagesEndRef = useRef<HTMLDivElement | null>(null);

  useEffect(() => {
    let mounted = true;
    void fetchSystemStatus()
      .then((data) => {
        if (mounted) setSysStatus(data);
      })
      .catch(() => {
        if (mounted) setSysStatus(null);
      });
    return () => {
      mounted = false;
    };
  }, []);

  const resetToWelcome = useCallback(() => {
    if (sendingRef.current) return;
    setMessages([]);
    setConversationId(null);
    setCreatedPlan(null);
    setAttachedFile(null);
    setErrorMessage(null);
    setInput("");
    setComposerMode("chat");
    setFilePickerOpen(false);
    textareaRef.current?.focus();
  }, []);

  useEffect(() => {
    const onNewChat = () => resetToWelcome();
    window.addEventListener(NEW_CHAT_EVENT, onNewChat);
    return () => window.removeEventListener(NEW_CHAT_EVENT, onNewChat);
  }, [resetToWelcome]);

  useEffect(() => {
    messagesEndRef.current?.scrollIntoView?.({ behavior: "smooth" });
  }, [messages, isSending]);

  const loadWorkspaceFiles = async (dirPath: string) => {
    setIsLoadingFiles(true);
    setErrorMessage(null);
    try {
      const res = await browseWorkspaceDir(dirPath);
      setWorkspaceEntries(res.entries);
      setWorkspacePath(res.resolved_relative_path || ".");
    } catch (err) {
      setErrorMessage(
        err instanceof Error
          ? err.message
          : "Unable to list workspace files."
      );
    } finally {
      setIsLoadingFiles(false);
    }
  };

  const handleToggleFilePicker = () => {
    const next = !filePickerOpen;
    setFilePickerOpen(next);
    if (next) {
      void loadWorkspaceFiles(".");
    }
  };

  const handleSelectWorkspaceFile = async (relativePath: string) => {
    setIsLoadingFiles(true);
    setErrorMessage(null);
    try {
      const file = await previewWorkspaceFile(relativePath);
      setAttachedFile(file);
      setFilePickerOpen(false);
      textareaRef.current?.focus();
    } catch (err) {
      setErrorMessage(
        err instanceof Error ? err.message : "Unable to read workspace file."
      );
    } finally {
      setIsLoadingFiles(false);
    }
  };

  const handlePromptChipClick = (
    promptText: string,
    mode: "chat" | "plan"
  ) => {
    setComposerMode(mode);
    setInput(promptText);
    setErrorMessage(null);
    textareaRef.current?.focus();
  };

  const submitMessage = useCallback(async () => {
    const trimmed = input.trim();
    if (!trimmed && !attachedFile) {
      setErrorMessage("Please enter a message before sending.");
      return;
    }
    if (sendingRef.current) return;

    sendingRef.current = true;
    setIsSending(true);
    setErrorMessage(null);

    const composedPrompt = attachedFile
      ? `${trimmed || "Analyze this file:"}\n\n[Attached Workspace File: ${attachedFile.relative_path}]\n\`\`\`\n${attachedFile.content}\n\`\`\``
      : trimmed;

    if (composerMode === "plan") {
      try {
        const detail = await createTaskPlan(composedPrompt);
        setCreatedPlan(detail);
        setInput("");
        setAttachedFile(null);
        window.dispatchEvent(new CustomEvent(CONVERSATIONS_UPDATED_EVENT));
      } catch (err) {
        setErrorMessage(
          err instanceof Error ? err.message : "Failed to generate task plan."
        );
      } finally {
        sendingRef.current = false;
        setIsSending(false);
      }
      return;
    }

    const userMsg: ChatMessage = {
      id: `user-${Date.now()}-${Math.random().toString(36).slice(2, 7)}`,
      role: "user",
      content: composedPrompt,
      createdAt: new Date().toISOString(),
    };
    setMessages((prev) => [...prev, userMsg]);
    setInput("");
    setAttachedFile(null);
    setCreatedPlan(null);

    try {
      const result = await sendChatMessage(composedPrompt, conversationId);
      setConversationId(result.conversation_id);
      const assistantMsg: ChatMessage = {
        id: `assistant-${Date.now()}-${Math.random().toString(36).slice(2, 7)}`,
        role: "assistant",
        content: result.response,
        model: result.model,
        durationMs: result.duration_ms,
        createdAt: new Date().toISOString(),
      };
      setMessages((prev) => [...prev, assistantMsg]);
      window.dispatchEvent(new CustomEvent(CONVERSATIONS_UPDATED_EVENT));
    } catch (err) {
      setErrorMessage(
        err instanceof Error
          ? err.message
          : "Failed to get response from local model."
      );
    } finally {
      sendingRef.current = false;
      setIsSending(false);
    }
  }, [attachedFile, composerMode, conversationId, input]);

  const handleSubmit = (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    void submitMessage();
  };

  const handleKeyDown = (event: KeyboardEvent<HTMLTextAreaElement>) => {
    if (event.key === "Enter" && !event.shiftKey) {
      event.preventDefault();
      void submitMessage();
    }
  };

  const hasActiveChat = messages.length > 0;
  const activeModelName = sysStatus?.ollama.model ?? null;

  return (
    <div className="relative flex min-h-0 flex-1 flex-col justify-between overflow-hidden">
      {/* Subtle Ambient Purple Wave / Aurora Glow */}
      <div
        className="pointer-events-none absolute inset-x-0 top-0 h-64 overflow-hidden"
        aria-hidden="true"
      >
        <div className="absolute top-[-110px] left-1/2 h-[280px] w-[700px] -translate-x-1/2 rounded-full bg-[radial-gradient(ellipse_at_center,rgba(124,58,237,0.22)_0%,rgba(112,71,235,0.08)_45%,transparent_75%)] blur-2xl" />
        <svg
          viewBox="0 0 1200 220"
          fill="none"
          preserveAspectRatio="none"
          className="absolute inset-x-0 top-0 h-48 w-full opacity-40"
        >
          <defs>
            <linearGradient
              id="welcome-wave-stroke"
              x1="0"
              y1="0"
              x2="1200"
              y2="0"
              gradientUnits="userSpaceOnUse"
            >
              <stop offset="0%" stopColor="#6D28D9" stopOpacity="0" />
              <stop offset="30%" stopColor="#8B5CF6" stopOpacity="0.45" />
              <stop offset="55%" stopColor="#A78BFA" stopOpacity="0.6" />
              <stop offset="80%" stopColor="#7C3AED" stopOpacity="0.35" />
              <stop offset="100%" stopColor="#6D28D9" stopOpacity="0" />
            </linearGradient>
          </defs>
          <path
            d="M0 120 C 260 40, 460 180, 700 110 C 920 45, 1060 155, 1200 95"
            stroke="url(#welcome-wave-stroke)"
            strokeWidth="1.5"
          />
          <path
            d="M0 145 C 290 75, 510 195, 760 125 C 960 65, 1090 165, 1200 115"
            stroke="url(#welcome-wave-stroke)"
            strokeWidth="1"
            opacity="0.65"
          />
        </svg>
      </div>

      {/* Center Content: Either Compact Single-Viewport Welcome Screen OR Scrollable Chat Transcript */}
      {!hasActiveChat ? (
        <div className="relative z-10 mx-auto flex min-h-0 w-full max-w-5xl flex-1 flex-col items-center justify-center px-4 py-[clamp(0.5rem,1.5vh,1.5rem)] sm:px-6 lg:px-7">
          {/* Hero Icon & Heading */}
          <div className="flex shrink-0 flex-col items-center text-center">
            <AgentBrandIcon size="hero" />

            <h1 className="mt-[clamp(0.625rem,1.6vh,1.25rem)] text-[clamp(1.375rem,2.8vh+0.65rem,2.125rem)] font-semibold leading-tight tracking-tight text-[var(--text-primary)]">
              How can I help you today?
            </h1>

            <p className="mt-[clamp(0.25rem,0.7vh,0.5rem)] flex flex-wrap items-center justify-center gap-x-2 gap-y-0.5 text-[clamp(0.75rem,1.35vh,0.875rem)]">
              <span className="font-medium text-[#A78BFA]">Local AI Agent</span>
              <span className="text-[var(--text-muted)]">|</span>
              <span className="text-[var(--text-secondary)]">
                Private • Secure • On Your Machine
              </span>
            </p>
          </div>

          {/* 5 Feature Cards */}
          <div className="mt-[clamp(0.875rem,2.6vh,2rem)] grid w-full shrink-0 grid-cols-2 gap-2.5 sm:grid-cols-3 lg:grid-cols-5 lg:gap-3">
            {FEATURE_CARDS.map((card) => (
              <Link
                key={card.title}
                href={card.href}
                className={`group relative flex flex-col justify-between rounded-[14px] border p-[clamp(0.75rem,1.55vh,1.15rem)] transition-all duration-150 ${
                  card.featured
                    ? "border-[#7047EB]/60 bg-gradient-to-b from-[#7047EB]/16 via-[var(--bg-surface)] to-[var(--bg-surface)] shadow-[0_0_24px_rgba(112,71,235,0.18)] hover:border-[#8B5CF6] hover:shadow-[0_0_30px_rgba(139,92,246,0.28)]"
                    : "border-[var(--border-subtle)] bg-[var(--bg-surface)]/90 shadow-[var(--card-shadow)] hover:border-[var(--border-accent)] hover:bg-[var(--bg-surface-elevated)]"
                }`}
              >
                <div>
                  <div className="flex h-8 w-8 items-center justify-center rounded-[10px] border border-[#7047EB]/30 bg-[#7047EB]/15 xl:h-9 xl:w-9">
                    <FeatureIcon kind={card.icon} />
                  </div>
                  <h2 className="mt-[clamp(0.5rem,1.2vh,0.875rem)] text-[clamp(0.8125rem,1.4vh,0.9375rem)] font-semibold tracking-tight text-[var(--text-primary)]">
                    {card.title}
                  </h2>
                  <p className="mt-1 line-clamp-2 text-[clamp(0.7rem,1.15vh,0.75rem)] leading-snug text-[var(--text-secondary)]">
                    {card.description}
                  </p>
                </div>

                <div className="mt-[clamp(0.5rem,1.2vh,0.875rem)] flex items-center text-[var(--text-secondary)] transition-transform duration-150 group-hover:translate-x-1 group-hover:text-[var(--text-primary)]">
                  <ArrowRight className="h-3.5 w-3.5 xl:h-4 xl:w-4" />
                </div>
              </Link>
            ))}
          </div>

          {/* Suggested Prompts */}
          <div className="mt-[clamp(0.75rem,2.1vh,1.625rem)] w-full max-w-5xl shrink-0">
            <div className="flex items-center gap-1.5 text-[11.5px] font-medium text-[var(--text-secondary)]">
              <Zap className="h-3.5 w-3.5 text-[#A78BFA]" />
              <span>Try asking</span>
            </div>

            <div className="no-scrollbar mt-2 flex flex-nowrap items-center gap-2 overflow-x-auto pb-0.5">
              {SUGGESTED_PROMPTS.map((item) => (
                <button
                  key={item.label}
                  type="button"
                  onClick={() => handlePromptChipClick(item.prompt, item.mode)}
                  className="inline-flex shrink-0 items-center gap-1.5 whitespace-nowrap rounded-[10px] border border-[var(--border-subtle)] bg-[var(--bg-surface)]/90 px-3 py-1.5 text-[11.5px] font-medium text-[var(--text-secondary)] transition-colors hover:border-[var(--border-accent)] hover:bg-[var(--bg-surface-elevated)] hover:text-[var(--text-primary)]"
                >
                  {item.icon === "website" && (
                    <Globe className="h-3.5 w-3.5 shrink-0 text-[#A78BFA]" />
                  )}
                  {item.icon === "documents" && (
                    <FileText className="h-3.5 w-3.5 shrink-0 text-[#A78BFA]" />
                  )}
                  {item.icon === "workspaces" && (
                    <Layers className="h-3.5 w-3.5 shrink-0 text-[#A78BFA]" />
                  )}
                  {item.icon === "plan" && (
                    <ListTodo className="h-3.5 w-3.5 shrink-0 text-[#A78BFA]" />
                  )}
                  <span>{item.label}</span>
                </button>
              ))}
            </div>
          </div>
        </div>
      ) : (
        /* Active Chat Transcript View (Internal Scrollable Region) */
        <div className="relative z-10 mx-auto flex min-h-0 w-full max-w-4xl flex-1 flex-col px-4 pt-3 pb-2 sm:px-6">
          <div className="mb-3 flex shrink-0 flex-wrap items-center justify-between gap-2 border-b border-[var(--border-subtle)] pb-2.5">
            <div className="flex items-center gap-2">
              <Bot className="h-4 w-4 text-[#A78BFA]" />
              <span className="text-[13px] font-semibold text-[var(--text-primary)]">
                Local Ollama Conversation
              </span>
              {activeModelName && (
                <span className="rounded-full border border-[var(--border-subtle)] bg-[var(--bg-surface)] px-2.5 py-0.5 font-mono text-[11px] text-[var(--text-secondary)]">
                  {activeModelName}
                </span>
              )}
            </div>
            <div className="flex items-center gap-2">
              {conversationId && (
                <Link
                  href={`/chat?conversationId=${encodeURIComponent(conversationId)}`}
                  className="rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface)] px-2.5 py-1 text-[11px] font-medium text-[var(--text-secondary)] hover:text-[var(--text-primary)]"
                >
                  Open in Chat view
                </Link>
              )}
              <button
                type="button"
                onClick={resetToWelcome}
                disabled={isSending}
                className="rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface)] px-2.5 py-1 text-[11px] font-medium text-[var(--text-secondary)] hover:text-[var(--text-primary)] disabled:opacity-50"
              >
                New Chat
              </button>
            </div>
          </div>

          <div className="min-h-0 flex-1 space-y-4 overflow-y-auto pr-1">
            {messages.map((msg) => (
              <div
                key={msg.id}
                className={`flex items-start gap-3 ${
                  msg.role === "user" ? "justify-end" : "justify-start"
                }`}
              >
                {msg.role === "assistant" && (
                  <div className="mt-0.5 flex h-8 w-8 shrink-0 items-center justify-center rounded-[10px] border border-[#7047EB]/30 bg-[#7047EB]/15 text-[#A78BFA]">
                    <Bot className="h-4 w-4" />
                  </div>
                )}

                <div
                  className={`max-w-[80%] rounded-2xl px-4 py-3 text-[13px] leading-relaxed ${
                    msg.role === "user"
                      ? "bg-[var(--user-bubble-bg)] text-[var(--user-bubble-text)]"
                      : "border border-[var(--border-subtle)] bg-[var(--bg-surface)] text-[var(--text-primary)]"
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
                        <span className="font-mono text-[#A78BFA]">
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
                <div className="mt-0.5 flex h-8 w-8 shrink-0 items-center justify-center rounded-[10px] border border-[#7047EB]/30 bg-[#7047EB]/15 text-[#A78BFA]">
                  <Bot className="h-4 w-4" />
                </div>
                <div className="inline-flex items-center gap-2 rounded-2xl border border-[var(--border-subtle)] bg-[var(--bg-surface)] px-4 py-3 text-[12px] font-medium text-[var(--text-secondary)]">
                  <Loader2 className="h-4 w-4 animate-spin text-[#A78BFA]" />
                  <span>
                    {activeModelName
                      ? `Generating response from ${activeModelName}...`
                      : "Generating response from local model..."}
                  </span>
                </div>
              </div>
            )}

            <div ref={messagesEndRef} />
          </div>
        </div>
      )}

      {/* Bottom Composer Dock */}
      <div className="relative z-20 mx-auto w-full max-w-4xl shrink-0 px-4 pt-1 pb-[clamp(0.75rem,1.8vh,1.35rem)] sm:px-6">
        {createdPlan && (
          <div className="mb-2.5 flex flex-wrap items-center justify-between gap-3 rounded-2xl border border-[#7047EB]/40 bg-[#7047EB]/12 p-3">
            <div className="flex items-start gap-2.5">
              <CheckCircle2 className="mt-0.5 h-4 w-4 shrink-0 text-[#A78BFA]" />
              <div>
                <p className="text-[13px] font-semibold text-[var(--text-primary)]">
                  Plan created: {createdPlan.plan.objective}
                </p>
                <p className="mt-0.5 text-[11px] text-[var(--text-secondary)]">
                  Status: {createdPlan.plan.status} ·{" "}
                  {createdPlan.plan.steps.length} steps ·{" "}
                  {createdPlan.plan.risk_classification.toUpperCase()} risk
                </p>
              </div>
            </div>
            <div className="flex items-center gap-2">
              <Link
                href="/approvals"
                className="rounded-[10px] bg-[#7047EB] px-3 py-1.5 text-[12px] font-medium text-white hover:bg-[#5F37D6]"
              >
                Review &amp; Approve
              </Link>
              <Link
                href="/tasks"
                className="rounded-[10px] border border-[var(--border-subtle)] bg-[var(--bg-surface)] px-3 py-1.5 text-[12px] font-medium text-[var(--text-primary)] hover:bg-[var(--bg-surface-hover)]"
              >
                View in Workspaces
              </Link>
            </div>
          </div>
        )}

        {errorMessage && (
          <div
            role="alert"
            className="mb-2.5 flex items-center gap-2 rounded-xl border border-[#EF4444]/30 bg-[#EF4444]/10 px-3.5 py-2 text-[12px] font-medium text-[#EF4444]"
          >
            <AlertCircle className="h-4 w-4 shrink-0" />
            <span className="flex-1">{errorMessage}</span>
          </div>
        )}

        {/* Scoped Workspace File Picker Popover */}
        {filePickerOpen && (
          <div className="mb-2.5 rounded-2xl border border-[var(--border-strong)] bg-[var(--bg-surface)] p-3 shadow-[var(--card-shadow)]">
            <div className="flex items-center justify-between border-b border-[var(--border-subtle)] pb-2">
              <div className="flex items-center gap-2 text-[12px] font-semibold text-[var(--text-primary)]">
                <Folder className="h-4 w-4 text-[#A78BFA]" />
                <span>Attach Scoped Workspace File</span>
                <span className="font-mono text-[11px] font-normal text-[var(--text-muted)]">
                  ({workspacePath})
                </span>
              </div>
              <button
                type="button"
                onClick={() => setFilePickerOpen(false)}
                className="rounded p-1 text-[var(--text-muted)] hover:text-[var(--text-primary)]"
                aria-label="Close file picker"
              >
                <X className="h-3.5 w-3.5" />
              </button>
            </div>
            <div className="mt-2 max-h-36 overflow-y-auto">
              {isLoadingFiles ? (
                <p className="py-3 text-center text-[12px] text-[var(--text-muted)]">
                  Loading workspace files...
                </p>
              ) : workspaceEntries.length === 0 ? (
                <p className="py-3 text-center text-[12px] text-[var(--text-muted)]">
                  No files found in this directory.
                </p>
              ) : (
                <div className="space-y-1">
                  {workspacePath !== "." && (
                    <button
                      type="button"
                      onClick={() => {
                        const parts = workspacePath.split("/").filter(Boolean);
                        parts.pop();
                        void loadWorkspaceFiles(
                          parts.length > 0 ? parts.join("/") : "."
                        );
                      }}
                      className="flex w-full items-center gap-2 rounded-lg px-2.5 py-1.5 text-left text-[12px] text-[var(--text-secondary)] hover:bg-[var(--bg-surface-hover)]"
                    >
                      <span>.. (Parent directory)</span>
                    </button>
                  )}
                  {workspaceEntries.map((entry) => (
                    <button
                      key={entry.relative_path}
                      type="button"
                      onClick={() =>
                        entry.entry_type === "directory"
                          ? void loadWorkspaceFiles(entry.relative_path)
                          : void handleSelectWorkspaceFile(entry.relative_path)
                      }
                      className="flex w-full items-center justify-between rounded-lg px-2.5 py-1.5 text-left text-[12px] text-[var(--text-primary)] hover:bg-[var(--bg-surface-hover)]"
                    >
                      <span className="flex items-center gap-2 truncate font-mono">
                        {entry.entry_type === "directory" ? (
                          <Folder className="h-3.5 w-3.5 text-[#F59E0B]" />
                        ) : (
                          <FileText className="h-3.5 w-3.5 text-[#A78BFA]" />
                        )}
                        <span className="truncate">{entry.name}</span>
                      </span>
                      <span className="text-[11px] text-[var(--text-muted)]">
                        {entry.entry_type === "directory"
                          ? "dir"
                          : `${entry.size_bytes ?? 0} B`}
                      </span>
                    </button>
                  ))}
                </div>
              )}
            </div>
          </div>
        )}

        {/* Large Rounded Chat Composer */}
        <form
          onSubmit={handleSubmit}
          className="rounded-[18px] border border-[var(--border-strong)] bg-[var(--bg-surface-elevated)]/95 px-3.5 py-2.5 shadow-[var(--composer-shadow)] transition-colors focus-within:border-[#7047EB]/70"
        >
          {attachedFile && (
            <div className="mb-2 flex items-center justify-between gap-2 rounded-xl border border-[#7047EB]/35 bg-[#7047EB]/12 px-3 py-1 text-[12px]">
              <span className="flex items-center gap-2 truncate font-mono text-[var(--text-primary)]">
                <FileText className="h-3.5 w-3.5 shrink-0 text-[#A78BFA]" />
                <span className="truncate">{attachedFile.relative_path}</span>
                <span className="text-[11px] text-[var(--text-muted)]">
                  ({attachedFile.line_count} lines)
                </span>
              </span>
              <button
                type="button"
                onClick={() => setAttachedFile(null)}
                aria-label="Remove attached file"
                className="rounded p-0.5 text-[var(--text-muted)] hover:text-[var(--text-primary)]"
              >
                <X className="h-3.5 w-3.5" />
              </button>
            </div>
          )}

          <textarea
            ref={textareaRef}
            value={input}
            onChange={(event) => {
              setInput(event.target.value);
              if (errorMessage) setErrorMessage(null);
            }}
            onKeyDown={handleKeyDown}
            rows={1}
            disabled={isSending}
            aria-label="Chat message"
            placeholder={
              composerMode === "plan"
                ? "Describe a task to generate an approval-gated plan..."
                : "Type your message..."
            }
            className="max-h-32 min-h-[38px] w-full resize-none bg-transparent px-1.5 py-1 text-[13.5px] text-[var(--text-primary)] placeholder:text-[var(--text-muted)] focus:outline-none disabled:opacity-60"
          />

          <div className="mt-1.5 flex items-center justify-between gap-2">
            <div className="flex items-center gap-1.5">
              <button
                type="button"
                onClick={resetToWelcome}
                title="New chat"
                aria-label="New chat"
                className="flex h-7.5 w-7.5 items-center justify-center rounded-full border border-[var(--border-subtle)] bg-[var(--bg-surface)] text-[var(--text-secondary)] transition-colors hover:border-[var(--border-strong)] hover:text-[var(--text-primary)]"
              >
                <Plus className="h-3.5 w-3.5" />
              </button>

              <button
                type="button"
                onClick={handleToggleFilePicker}
                title="Attach scoped workspace file"
                aria-label="Attach workspace file"
                className={`flex h-7.5 w-7.5 items-center justify-center rounded-full border transition-colors ${
                  filePickerOpen || attachedFile
                    ? "border-[#7047EB]/60 bg-[#7047EB]/15 text-[#A78BFA]"
                    : "border-[var(--border-subtle)] bg-[var(--bg-surface)] text-[var(--text-secondary)] hover:border-[var(--border-strong)] hover:text-[var(--text-primary)]"
                }`}
              >
                <Paperclip className="h-3.5 w-3.5" />
              </button>

              <button
                type="button"
                onClick={() => router.push("/website-analyzer")}
                title="Open Website Analyzer"
                aria-label="Open Website Analyzer"
                className="flex h-7.5 w-7.5 items-center justify-center rounded-full border border-[var(--border-subtle)] bg-[var(--bg-surface)] text-[var(--text-secondary)] transition-colors hover:border-[var(--border-strong)] hover:text-[var(--text-primary)]"
              >
                <Globe className="h-3.5 w-3.5" />
              </button>

              <button
                type="button"
                onClick={() =>
                  setComposerMode((prev) => (prev === "chat" ? "plan" : "chat"))
                }
                title={
                  composerMode === "plan"
                    ? "Switch to Chat mode"
                    : "Switch to Task Plan mode"
                }
                aria-label="Toggle task planning mode"
                aria-pressed={composerMode === "plan"}
                className={`inline-flex h-7.5 items-center gap-1.5 rounded-full border px-2.5 text-[11px] font-medium transition-colors ${
                  composerMode === "plan"
                    ? "border-[#7047EB]/60 bg-[#7047EB]/15 text-[#A78BFA]"
                    : "border-[var(--border-subtle)] bg-[var(--bg-surface)] text-[var(--text-secondary)] hover:border-[var(--border-strong)] hover:text-[var(--text-primary)]"
                }`}
              >
                <Wrench className="h-3.5 w-3.5" />
                {composerMode === "plan" && <span>Plan Mode</span>}
              </button>
            </div>

            <button
              type="submit"
              disabled={isSending || (!input.trim() && !attachedFile)}
              aria-label="Send message"
              className="flex h-8 w-8 items-center justify-center rounded-[10px] bg-gradient-to-br from-[#8B5CF6] to-[#7047EB] text-white shadow-[0_4px_14px_rgba(112,71,235,0.45)] transition-all hover:brightness-110 disabled:cursor-not-allowed disabled:opacity-45"
            >
              {isSending ? (
                <Loader2 className="h-3.5 w-3.5 animate-spin" />
              ) : (
                <Send className="h-3.5 w-3.5" />
              )}
            </button>
          </div>
        </form>
      </div>
    </div>
  );
}
