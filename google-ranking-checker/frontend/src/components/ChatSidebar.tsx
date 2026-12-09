"use client";

import type { RefObject } from "react";
import type { SessionCheckEntry } from "@/lib/types";

interface ChatSidebarProps {
  recentChats: SessionCheckEntry[];
  activeChatId: string | null;
  backendReachable: boolean | null;
  onNewChat: () => void;
  onSelectChat: (entry: SessionCheckEntry) => void;
  onOpenSettings: () => void;
  onOpenAbout: () => void;
  onCollapseDesktop?: () => void;
  onCloseMobile?: () => void;
  closeMobileButtonRef?: RefObject<HTMLButtonElement | null>;
}

export function BrandSearchIcon({ sizeClass = "h-7 w-7", iconClass = "h-4 w-4" }: { sizeClass?: string; iconClass?: string }) {
  return (
    <div
      className={`flex shrink-0 items-center justify-center rounded-lg bg-[var(--accent)] text-white ${sizeClass}`}
    >
      <svg
        aria-hidden="true"
        className={iconClass}
        viewBox="0 0 24 24"
        fill="none"
        stroke="currentColor"
        strokeWidth="2.2"
        strokeLinecap="round"
        strokeLinejoin="round"
      >
        <circle cx="11" cy="11" r="7" />
        <path d="m21 21-4.3-4.3" />
      </svg>
    </div>
  );
}

export function ChatSidebar({
  recentChats,
  activeChatId,
  backendReachable,
  onNewChat,
  onSelectChat,
  onOpenSettings,
  onOpenAbout,
  onCollapseDesktop,
  onCloseMobile,
  closeMobileButtonRef,
}: ChatSidebarProps) {
  return (
    <div className="flex h-full flex-col border-r border-[var(--border-subtle)] bg-[var(--bg-sidebar)] text-[var(--text-primary)]">
      {/* Top Row: Brand Logo + Name + Collapse Toggle */}
      <div className="flex items-center justify-between gap-2 px-4 pt-4 pb-3">
        <div className="flex min-w-0 items-center gap-2.5">
          <BrandSearchIcon sizeClass="h-7 w-7" iconClass="h-4 w-4" />
          <span className="truncate text-[14px] font-semibold tracking-tight text-[var(--text-primary)]">
            Bing Ranking Checker
          </span>
        </div>

        {onCloseMobile ? (
          <button
            ref={closeMobileButtonRef}
            type="button"
            onClick={onCloseMobile}
            aria-label="Close sidebar"
            className="rounded-md p-1 text-[var(--text-muted)] transition-colors hover:bg-[var(--bg-hover)] hover:text-[var(--text-primary)] focus:outline-none focus:ring-2 focus:ring-[#7047EB]/35"
          >
            <svg
              aria-hidden="true"
              className="h-4 w-4"
              viewBox="0 0 24 24"
              fill="none"
              stroke="currentColor"
              strokeWidth="2"
              strokeLinecap="round"
              strokeLinejoin="round"
            >
              <path d="m11 17-5-5 5-5" />
              <path d="m18 17-5-5 5-5" />
            </svg>
          </button>
        ) : onCollapseDesktop ? (
          <button
            type="button"
            onClick={onCollapseDesktop}
            aria-label="Collapse sidebar"
            title="Collapse sidebar"
            className="rounded-md p-1 text-[var(--text-muted)] transition-colors hover:bg-[var(--bg-hover)] hover:text-[var(--text-primary)] focus:outline-none focus:ring-2 focus:ring-[#7047EB]/35"
          >
            <svg
              aria-hidden="true"
              className="h-4 w-4"
              viewBox="0 0 24 24"
              fill="none"
              stroke="currentColor"
              strokeWidth="2"
              strokeLinecap="round"
              strokeLinejoin="round"
            >
              <path d="m11 17-5-5 5-5" />
              <path d="m18 17-5-5 5-5" />
            </svg>
          </button>
        ) : null}
      </div>

      {/* Primary Lavender Highlighted New Chat Button */}
      <div className="px-3 pt-1">
        <button
          type="button"
          onClick={() => {
            onNewChat();
            onCloseMobile?.();
          }}
          className="flex h-10 w-full items-center gap-2.5 rounded-xl bg-[var(--accent-tint)] px-3.5 text-[13px] font-semibold text-[var(--accent)] transition-colors hover:bg-[#E4DDFF] focus:outline-none focus:ring-2 focus:ring-[#7047EB]/35"
        >
          <svg
            aria-hidden="true"
            className="h-4 w-4 shrink-0"
            viewBox="0 0 24 24"
            fill="none"
            stroke="currentColor"
            strokeWidth="2"
            strokeLinecap="round"
            strokeLinejoin="round"
          >
            <path d="M21 15a2 2 0 0 1-2 2H7l-4 4V5a2 2 0 0 1 2-2h14a2 2 0 0 1 2 2z" />
            <path d="M12 7v6" />
            <path d="M9 10h6" />
          </svg>
          <span>New Chat</span>
        </button>
      </div>

      {/* Recent Chats Section */}
      <div className="mt-5 flex min-h-0 flex-1 flex-col px-3">
        <div className="flex items-center justify-between px-2">
          <p className="text-[12px] font-medium text-[var(--text-secondary)]">
            Recent Chats
          </p>
          <svg
            aria-hidden="true"
            className="h-3.5 w-3.5 text-[var(--text-muted)]"
            viewBox="0 0 24 24"
            fill="none"
            stroke="currentColor"
            strokeWidth="1.9"
            strokeLinecap="round"
            strokeLinejoin="round"
          >
            <circle cx="12" cy="12" r="9" />
            <path d="M12 7v5l3 2" />
          </svg>
        </div>

        <div className="mt-2 min-h-0 flex-1 overflow-y-auto">
          {recentChats.length === 0 ? (
            <p className="px-2 py-2 text-[12px] text-[var(--text-muted)]">
              No session chats yet.
            </p>
          ) : (
            <ul className="space-y-0.5">
              {recentChats.map((entry) => {
                const isSelected = entry.id === activeChatId;
                return (
                  <li key={entry.id}>
                    <button
                      type="button"
                      onClick={() => {
                        onSelectChat(entry);
                        onCloseMobile?.();
                      }}
                      className={`flex w-full items-center justify-between gap-2 rounded-lg px-2.5 py-2 text-left text-[13px] transition-colors ${
                        isSelected
                          ? "bg-[var(--bg-hover)] font-medium text-[var(--text-primary)]"
                          : "text-[var(--text-primary)] hover:bg-[var(--bg-hover)]"
                      }`}
                    >
                      <span className="flex min-w-0 items-center gap-2">
                        <svg
                          aria-hidden="true"
                          className="h-3.5 w-3.5 shrink-0 text-[var(--text-muted)]"
                          viewBox="0 0 24 24"
                          fill="none"
                          stroke="currentColor"
                          strokeWidth="1.8"
                          strokeLinecap="round"
                          strokeLinejoin="round"
                        >
                          <path d="M21 15a2 2 0 0 1-2 2H7l-4 4V5a2 2 0 0 1 2-2h14a2 2 0 0 1 2 2z" />
                          <path d="M8 9h8" />
                          <path d="M8 13h5" />
                        </svg>
                        <span className="truncate">{entry.title}</span>
                      </span>
                      <span className="shrink-0 text-[11px] text-[var(--text-muted)]">
                        {entry.dateLabel}
                      </span>
                    </button>
                  </li>
                );
              })}
            </ul>
          )}
        </div>
      </div>

      {/* Bottom Utility Links & API Status */}
      <div className="border-t border-[var(--border-subtle)] px-4 py-3.5">
        <div className="space-y-2 text-[13px] text-[var(--text-primary)]">
          <button
            type="button"
            onClick={() => {
              onOpenSettings();
              onCloseMobile?.();
            }}
            className="flex w-full items-center gap-2.5 rounded-md px-1 py-1 text-left transition-colors hover:bg-[var(--bg-hover)]"
          >
            <svg
              aria-hidden="true"
              className="h-4 w-4 text-[var(--text-secondary)]"
              viewBox="0 0 24 24"
              fill="none"
              stroke="currentColor"
              strokeWidth="1.8"
              strokeLinecap="round"
              strokeLinejoin="round"
            >
              <circle cx="12" cy="12" r="3" />
              <path d="M19.4 15a1.65 1.65 0 0 0 .33 1.82l.06.06a2 2 0 1 1-2.83 2.83l-.06-.06a1.65 1.65 0 0 0-1.82-.33 1.65 1.65 0 0 0-1 1.51V21a2 2 0 0 1-4 0v-.09A1.65 1.65 0 0 0 9 19.4a1.65 1.65 0 0 0-1.82.33l-.06.06a2 2 0 1 1-2.83-2.83l.06-.06a1.65 1.65 0 0 0 .33-1.82 1.65 1.65 0 0 0-1.51-1H3a2 2 0 0 1 0-4h.09A1.65 1.65 0 0 0 4.6 9a1.65 1.65 0 0 0-.33-1.82l-.06-.06a2 2 0 1 1 2.83-2.83l.06.06a1.65 1.65 0 0 0 1.82.33H9a1.65 1.65 0 0 0 1-1.51V3a2 2 0 0 1 4 0v.09a1.65 1.65 0 0 0 1 1.51 1.65 1.65 0 0 0 1.82-.33l.06-.06a2 2 0 1 1 2.83 2.83l-.06.06a1.65 1.65 0 0 0-.33 1.82V9c.26.6.77 1 1.51 1H21a2 2 0 0 1 0 4h-.09a1.65 1.65 0 0 0-1.51 1z" />
            </svg>
            <span>Settings</span>
          </button>

          <button
            type="button"
            onClick={() => {
              onOpenAbout();
              onCloseMobile?.();
            }}
            className="flex w-full items-center gap-2.5 rounded-md px-1 py-1 text-left transition-colors hover:bg-[var(--bg-hover)]"
          >
            <svg
              aria-hidden="true"
              className="h-4 w-4 text-[var(--text-secondary)]"
              viewBox="0 0 24 24"
              fill="none"
              stroke="currentColor"
              strokeWidth="1.8"
              strokeLinecap="round"
              strokeLinejoin="round"
            >
              <circle cx="12" cy="12" r="9" />
              <path d="M12 16v-4" />
              <path d="M12 8h.01" />
            </svg>
            <span>About</span>
          </button>

          <div className="flex items-center gap-2.5 px-1 pt-0.5 text-[12px] font-medium">
            <span
              className={`h-2 w-2 rounded-full ${
                backendReachable === true
                  ? "bg-emerald-500"
                  : backendReachable === false
                    ? "bg-red-500"
                    : "bg-gray-400"
              }`}
            />
            <span
              className={
                backendReachable === true
                  ? "text-emerald-600"
                  : backendReachable === false
                    ? "text-red-600"
                    : "text-[var(--text-muted)]"
              }
            >
              {backendReachable === true
                ? "API Online"
                : backendReachable === false
                  ? "API Offline"
                  : "Checking API"}
            </span>
          </div>
        </div>
      </div>
    </div>
  );
}
