"use client";

import Link from "next/link";
import { useEffect, useState } from "react";
import { Activity, MessageSquare } from "lucide-react";
import { ActivityFeed } from "@/components/ActivityFeed";
import { fetchConversations, type ConversationSummary } from "@/lib/chat";

export default function ActivityPage() {
  const [tab, setTab] = useState<"activity" | "chats">("activity");
  const [conversations, setConversations] = useState<ConversationSummary[]>([]);
  const [chatsError, setChatsError] = useState<string | null>(null);
  const [chatsLoading, setChatsLoading] = useState(false);

  useEffect(() => {
    if (tab !== "chats") return;
    setChatsLoading(true);
    void fetchConversations()
      .then((list) => {
        setConversations(list);
        setChatsError(null);
      })
      .catch((err) => {
        setChatsError(
          err instanceof Error ? err.message : "Failed to load conversations."
        );
      })
      .finally(() => setChatsLoading(false));
  }, [tab]);

  return (
    <div className="space-y-5">
      <div className="inline-flex rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface)] p-1">
        <button
          type="button"
          onClick={() => setTab("activity")}
          className={`inline-flex items-center gap-1.5 rounded-lg px-3.5 py-1.5 text-[12px] font-medium transition-colors ${
            tab === "activity"
              ? "bg-[#7047EB] text-white"
              : "text-[var(--text-secondary)] hover:text-[var(--text-primary)]"
          }`}
        >
          <Activity className="h-3.5 w-3.5" />
          <span>Task Activity</span>
        </button>
        <button
          type="button"
          onClick={() => setTab("chats")}
          className={`inline-flex items-center gap-1.5 rounded-lg px-3.5 py-1.5 text-[12px] font-medium transition-colors ${
            tab === "chats"
              ? "bg-[#7047EB] text-white"
              : "text-[var(--text-secondary)] hover:text-[var(--text-primary)]"
          }`}
        >
          <MessageSquare className="h-3.5 w-3.5" />
          <span>Saved Chats</span>
        </button>
      </div>

      {tab === "activity" ? (
        <ActivityFeed />
      ) : (
        <div className="space-y-3">
          {chatsError ? (
            <div
              role="alert"
              className="rounded-2xl border border-[#EF4444]/30 bg-[#EF4444]/10 p-4 text-[13px] font-medium text-[#EF4444]"
            >
              {chatsError}
            </div>
          ) : chatsLoading ? (
            <div className="rounded-2xl border border-[var(--border-subtle)] bg-[var(--bg-surface)] p-8 text-center text-[12px] text-[var(--text-secondary)]">
              Loading persisted chat history from SQLite...
            </div>
          ) : conversations.length === 0 ? (
            <div className="rounded-2xl border border-dashed border-[var(--border-strong)] bg-[var(--bg-surface)] p-8 text-center text-[12px] text-[var(--text-secondary)]">
              No saved chat conversations yet.
            </div>
          ) : (
            <div className="grid gap-3 sm:grid-cols-2">
              {conversations.map((conv) => (
                <Link
                  key={conv.conversation_id}
                  href={`/chat?conversationId=${encodeURIComponent(conv.conversation_id)}`}
                  className="rounded-2xl border border-[var(--border-subtle)] bg-[var(--bg-surface)] p-4 shadow-[var(--card-shadow)] transition-colors hover:border-[var(--border-accent)] hover:bg-[var(--bg-surface-elevated)]"
                >
                  <div className="flex items-start justify-between gap-2">
                    <p className="truncate text-[14px] font-semibold text-[var(--text-primary)]">
                      {conv.title}
                    </p>
                    <span className="shrink-0 rounded-full bg-[var(--accent-light)] px-2 py-0.5 text-[10px] font-medium text-[var(--accent-bright)]">
                      {conv.message_count} msgs
                    </span>
                  </div>
                  <p className="mt-1.5 text-[11px] text-[var(--text-muted)]">
                    Updated {new Date(conv.updated_at).toLocaleString()}
                  </p>
                </Link>
              ))}
            </div>
          )}
        </div>
      )}
    </div>
  );
}
