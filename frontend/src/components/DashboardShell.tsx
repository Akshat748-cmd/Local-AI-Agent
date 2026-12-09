"use client";

import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import {
  useCallback,
  useEffect,
  useRef,
  useState,
  type ReactNode,
} from "react";
import {
  Bell,
  ChevronDown,
  ChevronRight,
  Cpu,
  Database,
  FolderCheck,
  HelpCircle,
  Lock,
  Menu,
  Moon,
  Plus,
  Server,
  ShieldCheck,
  Sun,
  X,
} from "lucide-react";
import { AgentBrandIcon } from "@/components/AgentBrandIcon";
import { SidebarNav } from "@/components/SidebarNav";
import { useTheme } from "@/components/ThemeProvider";
import {
  fetchConversations,
  type ConversationSummary,
} from "@/lib/chat";
import { fetchSystemStatus, type SystemStatusResponse } from "@/lib/health";
import { ROUTE_META, SETTINGS_NAV_ITEM } from "@/lib/navigation";
import {
  fetchDashboardSummary,
  type DashboardSummaryResponse,
} from "@/lib/tasks";

interface DashboardShellProps {
  children: ReactNode;
}

export const NEW_CHAT_EVENT = "local-ai:new-chat";
export const CONVERSATIONS_UPDATED_EVENT = "local-ai:conversations-updated";
export const SELECT_CONVERSATION_EVENT = "local-ai:select-conversation";

function formatRelativeDate(iso: string): string {
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) {
    return "";
  }
  const now = new Date();
  const startOfToday = new Date(
    now.getFullYear(),
    now.getMonth(),
    now.getDate()
  );
  const startOfTarget = new Date(
    date.getFullYear(),
    date.getMonth(),
    date.getDate()
  );
  const diffDays = Math.round(
    (startOfToday.getTime() - startOfTarget.getTime()) / (1000 * 60 * 60 * 24)
  );
  if (diffDays === 0) return "Today";
  if (diffDays === 1) return "Yesterday";
  return date.toLocaleDateString(undefined, { month: "short", day: "numeric" });
}

export function DashboardShell({ children }: DashboardShellProps) {
  const [mobileMenuOpen, setMobileMenuOpen] = useState(false);
  const [sysStatus, setSysStatus] = useState<SystemStatusResponse | null>(null);
  const [statusError, setStatusError] = useState(false);
  const [conversations, setConversations] = useState<ConversationSummary[]>([]);
  const [conversationsLoaded, setConversationsLoaded] = useState(false);
  const [conversationsError, setConversationsError] = useState(false);
  const [summary, setSummary] = useState<DashboardSummaryResponse | null>(null);

  const [modelPopoverOpen, setModelPopoverOpen] = useState(false);
  const [notificationsOpen, setNotificationsOpen] = useState(false);
  const [helpOpen, setHelpOpen] = useState(false);

  const modelPopoverRef = useRef<HTMLDivElement | null>(null);
  const notificationsRef = useRef<HTMLDivElement | null>(null);

  const pathname = usePathname();
  const router = useRouter();
  const { theme, toggleTheme } = useTheme();

  const isHomePage = pathname === "/";
  const currentMeta = ROUTE_META.find((item) =>
    pathname.startsWith(item.match)
  );

  const loadShellData = useCallback(async () => {
    const [statusResult, convResult, summaryResult] = await Promise.allSettled([
      fetchSystemStatus(),
      fetchConversations(),
      fetchDashboardSummary(),
    ]);

    if (statusResult.status === "fulfilled") {
      setSysStatus(statusResult.value);
      setStatusError(false);
    } else {
      setSysStatus(null);
      setStatusError(true);
    }

    if (convResult.status === "fulfilled") {
      setConversations(convResult.value);
      setConversationsError(false);
      setConversationsLoaded(true);
    } else {
      setConversations([]);
      setConversationsError(true);
      setConversationsLoaded(true);
    }

    if (summaryResult.status === "fulfilled") {
      setSummary(summaryResult.value);
    } else {
      setSummary(null);
    }
  }, []);

  useEffect(() => {
    void loadShellData();
  }, [loadShellData, pathname]);

  useEffect(() => {
    const handleConversationsUpdated = () => {
      void fetchConversations()
        .then((list) => {
          setConversations(list);
          setConversationsError(false);
          setConversationsLoaded(true);
        })
        .catch(() => {
          setConversationsError(true);
        });
      void fetchDashboardSummary()
        .then((data) => setSummary(data))
        .catch(() => {});
    };

    window.addEventListener(
      CONVERSATIONS_UPDATED_EVENT,
      handleConversationsUpdated
    );
    return () => {
      window.removeEventListener(
        CONVERSATIONS_UPDATED_EVENT,
        handleConversationsUpdated
      );
    };
  }, []);

  const handleNewChat = useCallback(() => {
    setMobileMenuOpen(false);
    if (pathname === "/" || pathname.startsWith("/chat")) {
      window.dispatchEvent(new CustomEvent(NEW_CHAT_EVENT));
    } else {
      router.push("/");
    }
  }, [pathname, router]);

  useEffect(() => {
    const handleKeyDown = (event: KeyboardEvent) => {
      if ((event.ctrlKey || event.metaKey) && event.key.toLowerCase() === "k") {
        event.preventDefault();
        handleNewChat();
      }
    };
    window.addEventListener("keydown", handleKeyDown);
    return () => window.removeEventListener("keydown", handleKeyDown);
  }, [handleNewChat]);

  useEffect(() => {
    const handleClickOutside = (event: MouseEvent) => {
      if (
        modelPopoverRef.current &&
        !modelPopoverRef.current.contains(event.target as Node)
      ) {
        setModelPopoverOpen(false);
      }
      if (
        notificationsRef.current &&
        !notificationsRef.current.contains(event.target as Node)
      ) {
        setNotificationsOpen(false);
      }
    };
    document.addEventListener("mousedown", handleClickOutside);
    return () => document.removeEventListener("mousedown", handleClickOutside);
  }, []);

  const handleOpenConversation = (conversationId: string) => {
    setMobileMenuOpen(false);
    if (pathname.startsWith("/chat")) {
      window.dispatchEvent(
        new CustomEvent(SELECT_CONVERSATION_EVENT, {
          detail: { conversationId },
        })
      );
      window.history.replaceState(
        null,
        "",
        `/chat?conversationId=${encodeURIComponent(conversationId)}`
      );
    } else {
      router.push(`/chat?conversationId=${encodeURIComponent(conversationId)}`);
    }
  };

  const backendConnected = sysStatus !== null && !statusError;
  const ollamaReady = sysStatus?.ollama.status === "ready";
  const pendingCount = summary?.pending_approvals ?? 0;

  const topPillText = sysStatus
    ? `Ollama • ${sysStatus.ollama.model}`
    : statusError
      ? "Disconnected"
      : "Checking...";

  const statusDotColor =
    backendConnected && ollamaReady
      ? "bg-[#22C55E]"
      : backendConnected
        ? "bg-[#F59E0B]"
        : statusError
          ? "bg-[#EF4444]"
          : "bg-[#6F6D84]";

  return (
    <div
      className={`bg-[var(--bg-app)] text-[var(--text-primary)] ${
        isHomePage ? "h-dvh overflow-hidden" : "min-h-dvh"
      }`}
    >
      {mobileMenuOpen && (
        <div
          className="fixed inset-0 z-40 bg-black/50 backdrop-blur-[2px] lg:hidden"
          onClick={() => setMobileMenuOpen(false)}
          aria-hidden="true"
        />
      )}

      {/* Left Sidebar (244px on desktop) */}
      <aside
        className={`fixed inset-y-0 left-0 z-50 flex h-dvh w-[244px] flex-col border-r border-[var(--border-subtle)] bg-[var(--bg-sidebar)] transition-transform duration-150 lg:translate-x-0 ${
          mobileMenuOpen ? "translate-x-0" : "-translate-x-full"
        }`}
      >
        {/* Top Branding */}
        <div className="flex shrink-0 items-center justify-between px-3.5 pt-3 pb-2">
          <Link
            href="/"
            onClick={() => setMobileMenuOpen(false)}
            className="flex min-w-0 items-center gap-2 rounded-xl p-1 transition-colors hover:bg-[var(--bg-surface-hover)]"
          >
            <AgentBrandIcon size="sm" />
            <div className="min-w-0">
              <div className="flex items-center gap-1">
                <span className="truncate text-[13.5px] font-semibold tracking-tight text-[var(--text-primary)]">
                  Local AI Agent
                </span>
                <ChevronDown className="h-3.5 w-3.5 shrink-0 text-[var(--text-muted)]" />
              </div>
              <p className="text-[10.5px] text-[var(--text-secondary)]">
                Local • Private
              </p>
            </div>
          </Link>

          <button
            type="button"
            onClick={() => setMobileMenuOpen(false)}
            className="rounded-lg p-1.5 text-[var(--text-secondary)] hover:bg-[var(--bg-surface-hover)] hover:text-[var(--text-primary)] lg:hidden"
            aria-label="Close navigation menu"
          >
            <X className="h-5 w-5" />
          </button>
        </div>

        {/* + New Chat CTA */}
        <div className="shrink-0 px-3 pb-2.5">
          <button
            type="button"
            onClick={handleNewChat}
            className="flex w-full items-center justify-between rounded-[11px] bg-gradient-to-r from-[#7C3AED] via-[#7047EB] to-[#6366F1] px-3 py-2 text-[12.5px] font-medium text-white shadow-[0_4px_16px_rgba(112,71,235,0.38),inset_0_1px_0_rgba(255,255,255,0.2)] transition-all hover:brightness-110 active:scale-[0.99]"
          >
            <span className="flex items-center gap-2">
              <Plus className="h-3.5 w-3.5" />
              <span>New Chat</span>
            </span>
            <kbd className="rounded-md bg-black/25 px-1.5 py-0.5 font-sans text-[10px] font-medium text-white/90">
              Ctrl K
            </kbd>
          </button>
        </div>

        {/* Navigation + Scrollable Recent Chats */}
        <div className="flex min-h-0 flex-1 flex-col px-2.5 py-0.5">
          <div className="shrink-0">
            <SidebarNav onNavigate={() => setMobileMenuOpen(false)} />
          </div>

          <div className="mt-3.5 flex min-h-0 flex-1 flex-col px-1">
            <p className="shrink-0 px-1.5 text-[11px] font-medium text-[var(--text-muted)]">
              Recent Chats
            </p>

            <div className="mt-1.5 min-h-0 flex-1 space-y-0.5 overflow-y-auto pr-0.5">
              {!conversationsLoaded ? (
                <p className="px-1.5 py-1.5 text-[11.5px] text-[var(--text-muted)]">
                  Loading chats...
                </p>
              ) : conversationsError ? (
                <p className="px-1.5 py-1.5 text-[11.5px] text-[var(--text-muted)]">
                  Disconnected
                </p>
              ) : conversations.length === 0 ? (
                <p className="px-1.5 py-1.5 text-[11.5px] text-[var(--text-muted)]">
                  No recent chats yet
                </p>
              ) : (
                conversations.map((conv) => (
                  <button
                    key={conv.conversation_id}
                    type="button"
                    onClick={() => handleOpenConversation(conv.conversation_id)}
                    className="group flex w-full items-center justify-between gap-2 rounded-[8px] px-2 py-1.5 text-left text-[12px] text-[var(--text-secondary)] transition-colors hover:bg-[var(--bg-surface-hover)] hover:text-[var(--text-primary)]"
                  >
                    <span className="min-w-0 flex-1 truncate">{conv.title}</span>
                    <span className="shrink-0 text-[10px] text-[var(--text-muted)]">
                      {formatRelativeDate(conv.updated_at)}
                    </span>
                  </button>
                ))
              )}
            </div>
          </div>
        </div>

        {/* Bottom Settings, Help & Support, Profile Footer */}
        <div className="shrink-0 border-t border-[var(--border-subtle)] px-2.5 py-2.5">
          <div className="space-y-0.5">
            <SidebarNav
              items={[SETTINGS_NAV_ITEM]}
              onNavigate={() => setMobileMenuOpen(false)}
            />

            <button
              type="button"
              onClick={() => {
                setMobileMenuOpen(false);
                setHelpOpen(true);
              }}
              className="group flex w-full items-center gap-2.5 rounded-[9px] border border-transparent px-2.5 py-1.5 text-[12.5px] font-medium text-[var(--text-secondary)] transition-colors hover:bg-[var(--bg-surface-hover)] hover:text-[var(--text-primary)]"
            >
              <HelpCircle className="h-4 w-4 shrink-0 text-[var(--text-muted)] group-hover:text-[var(--text-primary)]" />
              <span className="flex-1 text-left">Help &amp; Support</span>
            </button>
          </div>

          <Link
            href="/settings"
            onClick={() => setMobileMenuOpen(false)}
            className="mt-1.5 flex items-center gap-2.5 rounded-[10px] px-2 py-1.5 transition-colors hover:bg-[var(--bg-surface-hover)]"
          >
            <div className="flex h-7 w-7 shrink-0 items-center justify-center rounded-full bg-gradient-to-br from-[#8B5CF6] to-[#7047EB] text-[11px] font-semibold text-white shadow-[0_2px_10px_rgba(112,71,235,0.35)]">
              L
            </div>
            <div className="min-w-0 flex-1">
              <p className="truncate text-[12px] font-semibold text-[var(--text-primary)]">
                Local Workspace
              </p>
              <p className="truncate text-[10.5px] text-[var(--text-muted)]">
                {backendConnected ? "127.0.0.1 • Connected" : "Local Agent"}
              </p>
            </div>
            <ChevronRight className="h-3.5 w-3.5 shrink-0 text-[var(--text-muted)]" />
          </Link>
        </div>
      </aside>

      {/* Main Content Area */}
      <div
        className={`flex min-w-0 flex-col lg:pl-[244px] ${
          isHomePage ? "h-dvh overflow-hidden" : "min-h-dvh"
        }`}
      >
        {/* Top Navigation Bar */}
        <header className="sticky top-0 z-30 flex h-13 shrink-0 items-center justify-between gap-4 border-b border-[var(--border-subtle)] bg-[var(--bg-app)]/85 px-4 backdrop-blur-md sm:px-6 lg:px-7">
          <div className="flex min-w-0 items-center gap-3">
            <button
              type="button"
              onClick={() => setMobileMenuOpen(true)}
              className="rounded-lg p-2 text-[var(--text-secondary)] hover:bg-[var(--bg-surface-hover)] hover:text-[var(--text-primary)] lg:hidden"
              aria-label="Open navigation menu"
            >
              <Menu className="h-5 w-5" />
            </button>

            {!isHomePage && currentMeta && (
              <div className="min-w-0">
                <h1 className="truncate text-[16px] font-semibold tracking-tight text-[var(--text-primary)] sm:text-[18px]">
                  {currentMeta.label}
                </h1>
                <p className="hidden truncate text-[11px] text-[var(--text-muted)] sm:block">
                  {currentMeta.description}
                </p>
              </div>
            )}
          </div>

          {/* Right Controls: Ollama Model Pill, Notifications, Theme Toggle */}
          <div className="flex shrink-0 items-center gap-2.5">
            {/* Active Ollama Model & Connection Status */}
            <div className="relative" ref={modelPopoverRef}>
              <button
                type="button"
                onClick={() => {
                  setModelPopoverOpen((prev) => !prev);
                  setNotificationsOpen(false);
                }}
                aria-expanded={modelPopoverOpen}
                aria-label="Local Ollama model and connection status"
                className="inline-flex items-center gap-2 rounded-full border border-[var(--border-subtle)] bg-[var(--bg-surface)] px-3.5 py-1.5 text-[12px] font-medium text-[var(--text-primary)] transition-colors hover:border-[var(--border-strong)] hover:bg-[var(--bg-surface-elevated)]"
              >
                <span
                  className={`h-2 w-2 shrink-0 rounded-full ${statusDotColor}`}
                />
                <span className="max-w-[170px] truncate font-mono text-[12px]">
                  {topPillText}
                </span>
                <ChevronDown className="h-3.5 w-3.5 text-[var(--text-muted)]" />
              </button>

              {modelPopoverOpen && (
                <div className="absolute right-0 mt-2 w-72 rounded-2xl border border-[var(--border-strong)] bg-[var(--bg-surface)] p-4 shadow-[var(--card-shadow)]">
                  <div className="flex items-center justify-between border-b border-[var(--border-subtle)] pb-2.5">
                    <span className="text-[12px] font-semibold text-[var(--text-primary)]">
                      Local Runtime Status
                    </span>
                    <span
                      className={`text-[11px] font-medium ${
                        backendConnected && ollamaReady
                          ? "text-[#22C55E]"
                          : backendConnected
                            ? "text-[#F59E0B]"
                            : "text-[#EF4444]"
                      }`}
                    >
                      {backendConnected && ollamaReady
                        ? "Connected"
                        : backendConnected
                          ? "Attention"
                          : "Disconnected"}
                    </span>
                  </div>

                  <div className="mt-3 space-y-2.5 text-[12px]">
                    <div className="flex items-center justify-between gap-2">
                      <span className="flex items-center gap-1.5 text-[var(--text-secondary)]">
                        <Server className="h-3.5 w-3.5 text-[var(--accent-bright)]" />
                        Backend
                      </span>
                      <span className="font-mono text-[11px] text-[var(--text-primary)]">
                        {sysStatus
                          ? `${sysStatus.backend.host}:${sysStatus.backend.port}`
                          : "Disconnected"}
                      </span>
                    </div>

                    <div className="flex items-center justify-between gap-2">
                      <span className="flex items-center gap-1.5 text-[var(--text-secondary)]">
                        <Cpu className="h-3.5 w-3.5 text-[var(--accent-bright)]" />
                        Ollama Model
                      </span>
                      <span className="truncate font-mono text-[11px] text-[var(--text-primary)]">
                        {sysStatus ? sysStatus.ollama.model : "Unavailable"}
                      </span>
                    </div>

                    <div className="flex items-center justify-between gap-2">
                      <span className="flex items-center gap-1.5 text-[var(--text-secondary)]">
                        <Database className="h-3.5 w-3.5 text-[var(--accent-bright)]" />
                        SQLite
                      </span>
                      <span className="text-[11px] text-[var(--text-primary)]">
                        {sysStatus
                          ? sysStatus.database.status === "ok"
                            ? sysStatus.database.wal_mode
                              ? "WAL Ready"
                              : "Ready"
                            : "Error"
                          : "Unavailable"}
                      </span>
                    </div>

                    <div className="flex items-center justify-between gap-2">
                      <span className="flex items-center gap-1.5 text-[var(--text-secondary)]">
                        <FolderCheck className="h-3.5 w-3.5 text-[var(--accent-bright)]" />
                        Workspace
                      </span>
                      <span className="text-[11px] text-[var(--text-primary)]">
                        {sysStatus ? sysStatus.workspace.status : "Unavailable"}
                      </span>
                    </div>
                  </div>

                  <div className="mt-3 border-t border-[var(--border-subtle)] pt-2.5">
                    <Link
                      href="/settings"
                      onClick={() => setModelPopoverOpen(false)}
                      className="flex items-center justify-between rounded-lg px-2 py-1.5 text-[12px] font-medium text-[var(--accent-bright)] hover:bg-[var(--bg-surface-hover)]"
                    >
                      <span>Open System Settings</span>
                      <ChevronRight className="h-3.5 w-3.5" />
                    </Link>
                  </div>
                </div>
              )}
            </div>

            {/* Notifications */}
            <div className="relative" ref={notificationsRef}>
              <button
                type="button"
                onClick={() => {
                  setNotificationsOpen((prev) => !prev);
                  setModelPopoverOpen(false);
                }}
                aria-expanded={notificationsOpen}
                aria-label="Notifications"
                className="relative flex h-9 w-9 items-center justify-center rounded-full border border-[var(--border-subtle)] bg-[var(--bg-surface)] text-[var(--text-secondary)] transition-colors hover:border-[var(--border-strong)] hover:bg-[var(--bg-surface-elevated)] hover:text-[var(--text-primary)]"
              >
                <Bell className="h-4 w-4" />
                {pendingCount > 0 && (
                  <span
                    className="absolute top-1.5 right-1.5 h-2 w-2 rounded-full bg-[#8B5CF6]"
                    aria-label={`${pendingCount} pending approvals`}
                  />
                )}
              </button>

              {notificationsOpen && (
                <div className="absolute right-0 mt-2 w-80 rounded-2xl border border-[var(--border-strong)] bg-[var(--bg-surface)] p-4 shadow-[var(--card-shadow)]">
                  <div className="flex items-center justify-between border-b border-[var(--border-subtle)] pb-2.5">
                    <span className="text-[12px] font-semibold text-[var(--text-primary)]">
                      Notifications
                    </span>
                    <span className="text-[11px] text-[var(--text-muted)]">
                      SQLite Activity
                    </span>
                  </div>

                  {pendingCount > 0 && (
                    <Link
                      href="/approvals"
                      onClick={() => setNotificationsOpen(false)}
                      className="mt-3 flex items-center justify-between rounded-xl border border-[var(--border-accent)] bg-[var(--accent-light)] px-3 py-2 text-[12px] font-medium text-[var(--accent-bright)]"
                    >
                      <span>
                        {pendingCount} plan{pendingCount === 1 ? "" : "s"}{" "}
                        awaiting approval
                      </span>
                      <ChevronRight className="h-3.5 w-3.5" />
                    </Link>
                  )}

                  <div className="mt-3 max-h-60 space-y-2 overflow-y-auto">
                    {!summary ? (
                      <p className="py-3 text-center text-[12px] text-[var(--text-muted)]">
                        {statusError
                          ? "Backend disconnected"
                          : "Loading notifications..."}
                      </p>
                    ) : summary.recent_activity.length === 0 ? (
                      <p className="py-3 text-center text-[12px] text-[var(--text-muted)]">
                        No recent lifecycle events.
                      </p>
                    ) : (
                      summary.recent_activity.slice(0, 5).map((ev) => (
                        <div
                          key={ev.event_id}
                          className="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-subtle)] p-2.5 text-[11px]"
                        >
                          <div className="flex items-center justify-between gap-2">
                            <span className="font-mono font-semibold text-[var(--accent-bright)]">
                              {ev.event_type}
                            </span>
                            <span className="text-[10px] text-[var(--text-muted)]">
                              {new Date(ev.timestamp).toLocaleTimeString()}
                            </span>
                          </div>
                          <p className="mt-1 line-clamp-2 text-[var(--text-secondary)]">
                            {ev.detail}
                          </p>
                        </div>
                      ))
                    )}
                  </div>

                  <div className="mt-3 border-t border-[var(--border-subtle)] pt-2">
                    <Link
                      href="/activity"
                      onClick={() => setNotificationsOpen(false)}
                      className="flex items-center justify-between rounded-lg px-2 py-1.5 text-[12px] font-medium text-[var(--text-secondary)] hover:bg-[var(--bg-surface-hover)] hover:text-[var(--text-primary)]"
                    >
                      <span>View full history</span>
                      <ChevronRight className="h-3.5 w-3.5" />
                    </Link>
                  </div>
                </div>
              )}
            </div>

            {/* Theme Toggle */}
            <button
              type="button"
              onClick={toggleTheme}
              aria-label={`Switch to ${theme === "dark" ? "light" : "dark"} theme`}
              className="flex h-9 w-9 items-center justify-center rounded-full border border-[var(--border-subtle)] bg-[var(--bg-surface)] text-[var(--text-secondary)] transition-colors hover:border-[var(--border-strong)] hover:bg-[var(--bg-surface-elevated)] hover:text-[var(--text-primary)]"
            >
              {theme === "dark" ? (
                <Sun className="h-4 w-4" />
              ) : (
                <Moon className="h-4 w-4" />
              )}
            </button>
          </div>
        </header>

        {/* Main Workspace Container */}
        <main
          className={
            isHomePage
              ? "relative flex min-h-0 flex-1 flex-col overflow-hidden"
              : "mx-auto w-full min-w-0 max-w-6xl flex-1 p-5 sm:p-7 lg:p-8"
          }
        >
          {children}
        </main>
      </div>

      {/* Help & Support Modal */}
      {helpOpen && (
        <div
          className="fixed inset-0 z-50 flex items-center justify-center bg-black/60 p-4 backdrop-blur-xs"
          role="dialog"
          aria-modal="true"
          aria-labelledby="help-modal-title"
        >
          <div className="w-full max-w-lg rounded-2xl border border-[var(--border-strong)] bg-[var(--bg-surface)] p-6 shadow-[var(--card-shadow)]">
            <div className="flex items-center justify-between border-b border-[var(--border-subtle)] pb-3">
              <div className="flex items-center gap-2.5">
                <AgentBrandIcon size="sm" />
                <h2
                  id="help-modal-title"
                  className="text-[16px] font-semibold text-[var(--text-primary)]"
                >
                  Help &amp; Local Agent Guide
                </h2>
              </div>
              <button
                type="button"
                onClick={() => setHelpOpen(false)}
                className="rounded-lg p-1 text-[var(--text-muted)] hover:bg-[var(--bg-surface-hover)] hover:text-[var(--text-primary)]"
                aria-label="Close help dialog"
              >
                <X className="h-4 w-4" />
              </button>
            </div>

            <div className="mt-4 space-y-4 text-[13px] text-[var(--text-secondary)]">
              <div className="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-subtle)] p-3.5">
                <div className="flex items-center gap-2 font-semibold text-[var(--text-primary)]">
                  <Lock className="h-4 w-4 text-[var(--accent-bright)]" />
                  <span>Private &amp; Local-Only Architecture</span>
                </div>
                <p className="mt-1 text-[12px] leading-relaxed">
                  All chats, task plans, website analyses, and documents stay on
                  your local machine (`127.0.0.1`) using local Ollama inference
                  and SQLite WAL persistence.
                </p>
              </div>

              <div className="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-subtle)] p-3.5">
                <div className="flex items-center gap-2 font-semibold text-[var(--text-primary)]">
                  <ShieldCheck className="h-4 w-4 text-[var(--accent-bright)]" />
                  <span>Approval-Gated Tool Execution</span>
                </div>
                <p className="mt-1 text-[12px] leading-relaxed">
                  Tools such as Website Analyzer (`web.fetch_page`) and workspace
                  tasks always require explicit human approval bound to the
                  exact plan version and arguments before executing.
                </p>
              </div>

              <div className="grid grid-cols-2 gap-2 text-[12px]">
                <div className="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-subtle)] p-3">
                  <p className="font-semibold text-[var(--text-primary)]">
                    Ctrl + K
                  </p>
                  <p className="mt-0.5 text-[11px] text-[var(--text-muted)]">
                    Start a New Chat
                  </p>
                </div>
                <div className="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-subtle)] p-3">
                  <p className="font-semibold text-[var(--text-primary)]">
                    Enter / Shift+Enter
                  </p>
                  <p className="mt-0.5 text-[11px] text-[var(--text-muted)]">
                    Send message / New line
                  </p>
                </div>
              </div>
            </div>

            <div className="mt-5 flex justify-end gap-2">
              <Link
                href="/settings"
                onClick={() => setHelpOpen(false)}
                className="rounded-[10px] border border-[var(--border-subtle)] px-3.5 py-2 text-[12px] font-medium text-[var(--text-primary)] hover:bg-[var(--bg-surface-hover)]"
              >
                System Settings
              </Link>
              <button
                type="button"
                onClick={() => setHelpOpen(false)}
                className="rounded-[10px] bg-[#7047EB] px-4 py-2 text-[12px] font-medium text-white hover:bg-[#5F37D6]"
              >
                Got it
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
