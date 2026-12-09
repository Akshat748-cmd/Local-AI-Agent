"use client";

import {
  useCallback,
  useEffect,
  useRef,
  useState,
  type FormEvent,
  type KeyboardEvent as ReactKeyboardEvent,
} from "react";
import { BrandSearchIcon, ChatSidebar } from "@/components/ChatSidebar";
import { RankResultCard } from "@/components/RankResultCard";
import {
  cancelAutoRankRun,
  fetchBackendHealth,
  getAutoRankRunStatus,
  parseMultilineUrls,
  startAutoRankCheck,
  submitRankCheck,
  validateUrlSyntax,
} from "@/lib/api";
import {
  FIXED_LOCATION,
  type AutoRankRunStatus,
  type ChatMessage,
  type ConversationStep,
  type PageStatus,
  type RankCheckResponse,
  type SerpPageFormDraft,
  type SessionCheckEntry,
} from "@/lib/types";

const MAX_SERP_PAGES = 20;
const MAX_PAGE_NUMBER = 50;
const MAX_URLS_PER_PAGE = 100;
const MAX_KEYWORD_LENGTH = 200;

function createInitialMessages(): ChatMessage[] {
  return [
    {
      id: "msg-welcome",
      role: "assistant",
      text: "Hi! \u{1F44B}\nPlease enter your website URL and keyword to check your Microsoft Bing ranking.",
    },
  ];
}

function createDraftPage(pageNumber = 1, suffix = "init"): SerpPageFormDraft {
  return {
    id: `page-${pageNumber}-${suffix}`,
    pageNumber,
    status: "captured",
    rawUrlsText: "",
  };
}

function formatMessageId(prefix: string): string {
  return `${prefix}-${Date.now()}-${Math.random().toString(36).slice(2, 6)}`;
}

export function RankCheckerShell() {
  const [sidebarCollapsed, setSidebarCollapsed] = useState(false);
  const [mobileMenuOpen, setMobileMenuOpen] = useState(false);
  const openMobileButtonRef = useRef<HTMLButtonElement | null>(null);
  const closeMobileButtonRef = useRef<HTMLButtonElement | null>(null);
  const wasMobileOpenRef = useRef(false);

  const [infoModal, setInfoModal] = useState<"settings" | "about" | null>(null);
  const [plusMenuOpen, setPlusMenuOpen] = useState(false);

  const [step, setStep] = useState<ConversationStep>("awaiting_website");
  const [messages, setMessages] = useState<ChatMessage[]>(() =>
    createInitialMessages()
  );
  const [composerText, setComposerText] = useState("");
  const composerRef = useRef<HTMLTextAreaElement | null>(null);
  const threadEndRef = useRef<HTMLDivElement | null>(null);

  const [websiteUrl, setWebsiteUrl] = useState("");
  const [targetKeyword, setTargetKeyword] = useState("");
  const [autoMaxPages, setAutoMaxPages] = useState<number>(3);
  const [activeRun, setActiveRun] = useState<AutoRankRunStatus | null>(null);

  // Manual fallback state (preserved alongside automatic Chrome mode)
  const [pages, setPages] = useState<SerpPageFormDraft[]>(() => [
    createDraftPage(1),
  ]);
  const [activePageIndex, setActivePageIndex] = useState(0);

  // Session-memory only (zero localStorage / DB)
  const [recentChats, setRecentChats] = useState<SessionCheckEntry[]>([]);
  const [activeChatId, setActiveChatId] = useState<string | null>(null);
  const [backendReachable, setBackendReachable] = useState<boolean | null>(null);

  useEffect(() => {
    let active = true;
    fetchBackendHealth()
      .then(() => {
        if (active) setBackendReachable(true);
      })
      .catch(() => {
        if (active) setBackendReachable(false);
      });
    return () => {
      active = false;
    };
  }, []);

  const closeMobileDrawer = useCallback(() => {
    setMobileMenuOpen(false);
  }, []);

  useEffect(() => {
    if (mobileMenuOpen) {
      wasMobileOpenRef.current = true;
      closeMobileButtonRef.current?.focus();
      const onKey = (event: KeyboardEvent) => {
        if (event.key === "Escape") {
          event.preventDefault();
          closeMobileDrawer();
        }
      };
      window.addEventListener("keydown", onKey);
      return () => window.removeEventListener("keydown", onKey);
    } else if (wasMobileOpenRef.current) {
      wasMobileOpenRef.current = false;
      openMobileButtonRef.current?.focus();
    }
    return undefined;
  }, [mobileMenuOpen, closeMobileDrawer]);

  useEffect(() => {
    if (!infoModal && !plusMenuOpen) return undefined;
    const onKey = (event: KeyboardEvent) => {
      if (event.key === "Escape") {
        setInfoModal(null);
        setPlusMenuOpen(false);
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [infoModal, plusMenuOpen]);

  useEffect(() => {
    if (typeof threadEndRef.current?.scrollIntoView === "function") {
      threadEndRef.current.scrollIntoView({ behavior: "smooth", block: "end" });
    }
  }, [messages.length, activeRun?.progress_events.length, step]);

  const appendMessages = useCallback((...newItems: ChatMessage[]) => {
    setMessages((prev) => [...prev, ...newItems]);
  }, []);

  // Poll real backend progress for active local Chrome run
  useEffect(() => {
    if (step !== "auto_running" || !activeRun) return undefined;
    if (activeRun.state !== "queued" && activeRun.state !== "running") {
      return undefined;
    }

    let cancelled = false;
    const timer = window.setInterval(async () => {
      try {
        const latest = await getAutoRankRunStatus(activeRun.run_id);
        if (cancelled) return;
        setActiveRun(latest);

        if (latest.state === "completed" || latest.state === "blocked") {
          window.clearInterval(timer);
          setActiveRun(null);

          if (latest.result) {
            const headlineText =
              latest.state === "blocked"
                ? `Microsoft Bing restricted automated scanning for "${latest.target_keyword}". (${latest.blocked_reason || "Blocked"})`
                : `Here is the live ${latest.browser_name} Bing ranking result for "${latest.target_keyword}":`;
            const resMsg: ChatMessage = {
              id: formatMessageId("res"),
              role: "assistant",
              text: headlineText,
              result: latest.result,
              matchedTitle: latest.matched_title,
              locationNotice: latest.location_notice,
              searchEngine: latest.search_engine,
              searchUrl: latest.search_url,
              screenshots: latest.screenshots,
              completedAt: latest.completed_at,
              termsNotice: latest.terms_notice,
            };

            setMessages((prev) => {
              const updated = [...prev, resMsg];
              const entry: SessionCheckEntry = {
                id: latest.run_id,
                title: latest.target_keyword,
                dateLabel: "Today",
                checkedAt: new Date().toLocaleTimeString([], {
                  hour: "2-digit",
                  minute: "2-digit",
                }),
                websiteUrl: latest.website_url,
                targetKeyword: latest.target_keyword,
                pages: [],
                result: latest.result!,
                messages: updated,
              };
              setRecentChats((hist) => [entry, ...hist].slice(0, 20));
              setActiveChatId(entry.id);
              return updated;
            });
            setStep("completed");
          } else {
            appendMessages({
              id: formatMessageId("blk"),
              role: "assistant",
              isError: true,
              text:
                latest.blocked_reason ||
                "Microsoft Bing blocked automated scanning before organic results could be read.",
              screenshots: latest.screenshots,
              completedAt: latest.completed_at,
              termsNotice: latest.terms_notice,
            });
            setStep("ready_to_search");
          }
        } else if (latest.state === "cancelled" || latest.state === "error") {
          window.clearInterval(timer);
          setActiveRun(null);
          appendMessages({
            id: formatMessageId("err"),
            role: "assistant",
            isError: latest.state === "error",
            text:
              latest.error_detail ||
              (latest.state === "cancelled"
                ? "Automatic local Microsoft Edge check was cancelled."
                : "Automatic browser retrieval failed."),
          });
          setStep("ready_to_search");
        }
      } catch (err) {
        if (cancelled) return;
        window.clearInterval(timer);
        setActiveRun(null);
        appendMessages({
          id: formatMessageId("err"),
          role: "assistant",
          isError: true,
          text:
            err instanceof Error
              ? err.message
              : "Lost connection to local ranking backend.",
        });
        setStep("ready_to_search");
      }
    }, 650);

    return () => {
      cancelled = true;
      window.clearInterval(timer);
    };
  }, [activeRun, appendMessages, step]);

  const handleNewChat = useCallback(() => {
    setStep("awaiting_website");
    setMessages(createInitialMessages());
    setComposerText("");
    setWebsiteUrl("");
    setTargetKeyword("");
    setActiveRun(null);
    setPages([createDraftPage(1)]);
    setActivePageIndex(0);
    setActiveChatId(null);
    setPlusMenuOpen(false);
    composerRef.current?.focus();
  }, []);

  const handleSelectChat = useCallback((entry: SessionCheckEntry) => {
    setWebsiteUrl(entry.websiteUrl);
    setTargetKeyword(entry.targetKeyword);
    setPages(entry.pages.length > 0 ? entry.pages.map((p) => ({ ...p })) : [createDraftPage(1)]);
    setActivePageIndex(Math.max(0, entry.pages.length - 1));
    setMessages(entry.messages.map((m) => ({ ...m })));
    setActiveRun(null);
    setStep("completed");
    setActiveChatId(entry.id);
    setComposerText("");
    setPlusMenuOpen(false);
  }, []);

  const handleStartAutoChromeCheck = useCallback(async () => {
    if (!websiteUrl || !targetKeyword || step === "auto_running") return;

    const confirmMsg: ChatMessage = {
      id: formatMessageId("usr"),
      role: "user",
      text: `Check ranking automatically in Microsoft Edge (up to ${autoMaxPages} page${autoMaxPages === 1 ? "" : "s"})`,
    };
    appendMessages(confirmMsg);
    setStep("auto_running");

    try {
      const started = await startAutoRankCheck({
        website_url: websiteUrl,
        target_keyword: targetKeyword,
        location: FIXED_LOCATION,
        max_pages: autoMaxPages,
      });
      setBackendReachable(true);
      setActiveRun(started);
    } catch (err) {
      const msg =
        err instanceof Error
          ? err.message
          : "Unable to start local Microsoft Edge retrieval.";
      if (msg.toLowerCase().includes("unreachable")) {
        setBackendReachable(false);
      }
      appendMessages({
        id: formatMessageId("err"),
        role: "assistant",
        isError: true,
        text: msg,
      });
      setStep("ready_to_search");
    }
  }, [appendMessages, autoMaxPages, step, targetKeyword, websiteUrl]);

  const handleCancelAutoCheck = useCallback(async () => {
    if (!activeRun) return;
    try {
      const updated = await cancelAutoRankRun(activeRun.run_id);
      setActiveRun(updated);
    } catch (err) {
      appendMessages({
        id: formatMessageId("err"),
        role: "assistant",
        isError: true,
        text:
          err instanceof Error ? err.message : "Failed to cancel active run.",
      });
    }
  }, [activeRun, appendMessages]);

  const handleSwitchToManualMode = useCallback(() => {
    setPages([createDraftPage(1)]);
    setActivePageIndex(0);
    appendMessages({
      id: formatMessageId("ask"),
      role: "assistant",
      text: `Switched to manual mode for ${websiteUrl} ("${targetKeyword}"). Paste the captured search organic result URLs for Page 1 (one per line).`,
    });
    setStep("awaiting_urls");
    setPlusMenuOpen(false);
    composerRef.current?.focus();
  }, [appendMessages, targetKeyword, websiteUrl]);

  const executeManualRankCalculation = useCallback(
    async (
      finalWebsite: string,
      finalKeyword: string,
      finalPages: SerpPageFormDraft[],
      existingTranscript?: ChatMessage[]
    ) => {
      const payloadPages: Array<{
        page_number: number;
        status: PageStatus;
        result_urls: string[];
      }> = [];
      const seenPageNumbers = new Set<number>();

      for (const p of finalPages) {
        if (
          p.pageNumber === null ||
          !Number.isInteger(p.pageNumber) ||
          p.pageNumber < 1 ||
          p.pageNumber > MAX_PAGE_NUMBER
        ) {
          appendMessages({
            id: formatMessageId("err"),
            role: "assistant",
            isError: true,
            text: `All results pages must have an integer page number between 1 and ${MAX_PAGE_NUMBER}.`,
          });
          setStep("awaiting_urls");
          return;
        }
        if (seenPageNumbers.has(p.pageNumber)) {
          appendMessages({
            id: formatMessageId("err"),
            role: "assistant",
            isError: true,
            text: `Duplicate Results Page #${p.pageNumber}. Each page must have a unique page number.`,
          });
          setStep("awaiting_urls");
          return;
        }
        seenPageNumbers.add(p.pageNumber);
        const urls = p.status === "blocked" ? [] : parseMultilineUrls(p.rawUrlsText);
        payloadPages.push({
          page_number: p.pageNumber,
          status: p.status,
          result_urls: urls,
        });
      }

      setStep("submitting");
      try {
        const response: RankCheckResponse = await submitRankCheck({
          website_url: finalWebsite,
          target_keyword: finalKeyword,
          location: FIXED_LOCATION,
          pages: payloadPages,
        });

        setBackendReachable(true);
        const resultMsg: ChatMessage = {
          id: formatMessageId("res"),
          role: "assistant",
          text: `Here is the deterministic Google ranking result for "${finalKeyword}" in ${FIXED_LOCATION}:`,
          result: response,
        };
        const fullTranscript = existingTranscript
          ? [...existingTranscript, resultMsg]
          : [...messages, resultMsg];

        setMessages(fullTranscript);
        setStep("completed");

        const entry: SessionCheckEntry = {
          id: formatMessageId("chat"),
          title: finalKeyword,
          dateLabel: "Today",
          checkedAt: new Date().toLocaleTimeString([], {
            hour: "2-digit",
            minute: "2-digit",
          }),
          websiteUrl: finalWebsite,
          targetKeyword: finalKeyword,
          pages: finalPages.map((p) => ({ ...p })),
          result: response,
          messages: fullTranscript,
        };
        setRecentChats((prev) => [entry, ...prev].slice(0, 20));
        setActiveChatId(entry.id);
      } catch (err) {
        const msgText =
          err instanceof Error ? err.message : "Failed to compute ranking.";
        if (msgText.toLowerCase().includes("unreachable")) {
          setBackendReachable(false);
        }
        appendMessages({
          id: formatMessageId("err"),
          role: "assistant",
          isError: true,
          text: msgText,
        });
        setStep("confirm_or_add_page");
      }
    },
    [appendMessages, messages]
  );

  const handleAddPageStep = useCallback(() => {
    if (pages.length >= MAX_SERP_PAGES) {
      appendMessages({
        id: formatMessageId("err"),
        role: "assistant",
        isError: true,
        text: `A maximum of ${MAX_SERP_PAGES} SERP result pages can be submitted per check.`,
      });
      return;
    }
    const highest = pages.reduce((max, item) => {
      const val = item.pageNumber ?? 0;
      return val > max ? val : max;
    }, 0);
    const nextNum = Math.min(MAX_PAGE_NUMBER, Math.max(1, highest + 1));
    const added = createDraftPage(nextNum, `${Date.now()}-${pages.length + 1}`);
    const nextPages = [...pages, added];
    setPages(nextPages);
    setActivePageIndex(nextPages.length - 1);
    setStep("awaiting_urls");
    setPlusMenuOpen(false);
    appendMessages({
      id: formatMessageId("ask"),
      role: "assistant",
      text: `Ready for Page ${nextNum}. Paste the manually captured organic result URLs for Page ${nextNum} (one per line), or mark Page ${nextNum} as Blocked.`,
    });
    composerRef.current?.focus();
  }, [appendMessages, pages]);

  const activePage = pages[activePageIndex] ?? pages[0];

  const handleSetActivePageStatus = useCallback(
    (status: PageStatus) => {
      setPages((prev) =>
        prev.map((p, idx) => (idx === activePageIndex ? { ...p, status } : p))
      );
    },
    [activePageIndex]
  );

  const handleSetActivePageNumber = useCallback(
    (pageNumber: number | null) => {
      setPages((prev) =>
        prev.map((p, idx) =>
          idx === activePageIndex ? { ...p, pageNumber } : p
        )
      );
    },
    [activePageIndex]
  );

  const handleMarkPageBlockedAction = useCallback(() => {
    const pNum = activePage.pageNumber ?? activePageIndex + 1;
    const nextPages = pages.map((p, idx) =>
      idx === activePageIndex
        ? { ...p, status: "blocked" as PageStatus, rawUrlsText: "" }
        : p
    );
    setPages(nextPages);
    appendMessages(
      {
        id: formatMessageId("usr"),
        role: "user",
        text: `Page ${pNum}: Blocked (no organic URLs available)`,
      },
      {
        id: formatMessageId("ask"),
        role: "assistant",
        text: `Page ${pNum} marked Blocked. Add another results page or click Calculate Ranking when ready.`,
      }
    );
    setStep("confirm_or_add_page");
    setPlusMenuOpen(false);
  }, [activePage.pageNumber, activePageIndex, appendMessages, pages]);

  const handleUseEmptyCapturedPage = useCallback(() => {
    const pNum = activePage.pageNumber ?? activePageIndex + 1;
    const nextPages = pages.map((p, idx) =>
      idx === activePageIndex
        ? { ...p, status: "captured" as PageStatus, rawUrlsText: "" }
        : p
    );
    setPages(nextPages);
    appendMessages(
      {
        id: formatMessageId("usr"),
        role: "user",
        text: `Page ${pNum}: Captured (0 organic results)`,
      },
      {
        id: formatMessageId("ask"),
        role: "assistant",
        text: `Saved Page ${pNum} as empty captured (0 URLs). Add another page or calculate ranking now.`,
      }
    );
    setStep("confirm_or_add_page");
  }, [activePage.pageNumber, activePageIndex, appendMessages, pages]);

  const handleComposerSubmit = useCallback(
    async (rawInput: string) => {
      const trimmed = rawInput.trim();
      if (!trimmed || step === "submitting" || step === "auto_running") return;

      const userBubble: ChatMessage = {
        id: formatMessageId("usr"),
        role: "user",
        text: trimmed,
      };

      if (step === "awaiting_website" || step === "completed") {
        if (step === "completed") {
          setTargetKeyword("");
          setPages([createDraftPage(1)]);
          setActivePageIndex(0);
          setActiveChatId(null);
        }

        if (!validateUrlSyntax(trimmed, true)) {
          appendMessages(userBubble, {
            id: formatMessageId("err"),
            role: "assistant",
            isError: true,
            text: "Please enter a valid Website URL (e.g. https://example.com or example.com:8080, without spaces or credentials).",
          });
          if (step === "completed") setStep("awaiting_website");
          setComposerText("");
          return;
        }

        setWebsiteUrl(trimmed);
        appendMessages(userBubble, {
          id: formatMessageId("ask"),
          role: "assistant",
          text: `Target website set to ${trimmed} (${FIXED_LOCATION}).\nPlease enter one target keyword to check.`,
        });
        setStep("awaiting_keyword");
        setComposerText("");
        return;
      }

      if (step === "awaiting_keyword") {
        const cleanedKeyword = trimmed.replace(/\s+/g, " ");
        if (!cleanedKeyword || cleanedKeyword.length > MAX_KEYWORD_LENGTH) {
          appendMessages(userBubble, {
            id: formatMessageId("err"),
            role: "assistant",
            isError: true,
            text: `Target keyword must be between 1 and ${MAX_KEYWORD_LENGTH} characters.`,
          });
          setComposerText("");
          return;
        }

        setTargetKeyword(cleanedKeyword);
        appendMessages(userBubble, {
          id: formatMessageId("ask"),
          role: "assistant",
          text: `Ready to check "${cleanedKeyword}" for ${websiteUrl} on Microsoft Bing.\nBing India market parameters (mkt=en-IN, cc=IN, setlang=en) will be used (city-level Jaipur localization is not guaranteed).\nClick Start Local Edge Bing Search below (or send "start") to launch Microsoft Edge and scan Bing results automatically.`,
        });
        setStep("ready_to_search");
        setComposerText("");
        return;
      }

      if (step === "ready_to_search") {
        const lower = trimmed.toLowerCase();
        setComposerText("");
        if (lower.includes("manual")) {
          appendMessages(userBubble);
          handleSwitchToManualMode();
          return;
        }
        if (
          lower === "start" ||
          lower === "yes" ||
          lower === "y" ||
          lower.includes("search") ||
          lower.includes("check") ||
          lower.includes("run")
        ) {
          await handleStartAutoChromeCheck();
          return;
        }
        appendMessages(userBubble, {
          id: formatMessageId("ask"),
          role: "assistant",
          text: 'Click "Start Local Edge Bing Search" below (or send "start"), or choose Manual Paste.',
        });
        return;
      }

      if (step === "awaiting_urls") {
        const currentPageNum = activePage.pageNumber;
        if (
          currentPageNum === null ||
          !Number.isInteger(currentPageNum) ||
          currentPageNum < 1 ||
          currentPageNum > MAX_PAGE_NUMBER
        ) {
          appendMessages(userBubble, {
            id: formatMessageId("err"),
            role: "assistant",
            isError: true,
            text: `Page number must be an integer between 1 and ${MAX_PAGE_NUMBER}. Please fix Page # above the composer before sending.`,
          });
          return;
        }

        const lower = trimmed.toLowerCase();
        if (lower === "blocked" || lower === "/blocked") {
          setComposerText("");
          handleMarkPageBlockedAction();
          return;
        }

        const lines = parseMultilineUrls(trimmed);
        if (lines.length > MAX_URLS_PER_PAGE) {
          appendMessages(userBubble, {
            id: formatMessageId("err"),
            role: "assistant",
            isError: true,
            text: `Page ${currentPageNum}: at most ${MAX_URLS_PER_PAGE} organic result URLs are allowed per page (${lines.length} supplied).`,
          });
          return;
        }

        for (let i = 0; i < lines.length; i += 1) {
          if (!validateUrlSyntax(lines[i], false)) {
            appendMessages(userBubble, {
              id: formatMessageId("err"),
              role: "assistant",
              isError: true,
              text: `Page ${currentPageNum}, line ${i + 1}: "${lines[i]}" is not a valid HTTP/HTTPS URL.`,
            });
            return;
          }
        }

        setPages((prev) =>
          prev.map((p, idx) =>
            idx === activePageIndex
              ? { ...p, status: "captured" as PageStatus, rawUrlsText: trimmed }
              : p
          )
        );
        setComposerText("");
        appendMessages(userBubble, {
          id: formatMessageId("ask"),
          role: "assistant",
          text: `Saved Page ${currentPageNum} (${lines.length} Captured URL${lines.length === 1 ? "" : "s"}). Add another page or click Calculate Ranking.`,
        });
        setStep("confirm_or_add_page");
        return;
      }

      if (step === "confirm_or_add_page") {
        const lower = trimmed.toLowerCase();
        setComposerText("");
        if (lower.includes("add") || lower.startsWith("page")) {
          appendMessages(userBubble);
          handleAddPageStep();
          return;
        }
        if (
          lower === "yes" ||
          lower === "y" ||
          lower.includes("calc") ||
          lower.includes("check") ||
          lower.includes("ready") ||
          lower.includes("run")
        ) {
          const nextTranscript = [...messages, userBubble];
          setMessages(nextTranscript);
          await executeManualRankCalculation(
            websiteUrl,
            targetKeyword,
            pages,
            nextTranscript
          );
          return;
        }
        appendMessages(userBubble, {
          id: formatMessageId("ask"),
          role: "assistant",
          text: "Use Calculate Ranking to compute the position now, or Add Page to enter another search results page.",
        });
      }
    },
    [
      activePage.pageNumber,
      activePageIndex,
      appendMessages,
      executeManualRankCalculation,
      handleAddPageStep,
      handleMarkPageBlockedAction,
      handleStartAutoChromeCheck,
      handleSwitchToManualMode,
      messages,
      pages,
      step,
      targetKeyword,
      websiteUrl,
    ]
  );

  const handleFormSubmit = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    await handleComposerSubmit(composerText);
  };

  const handleComposerKeyDown = (
    event: ReactKeyboardEvent<HTMLTextAreaElement>
  ) => {
    if (event.key === "Enter" && !event.shiftKey) {
      event.preventDefault();
      void handleComposerSubmit(composerText);
    }
  };

  const handleManualCalculateClick = async () => {
    if (step === "submitting") return;
    const confirmBubble: ChatMessage = {
      id: formatMessageId("usr"),
      role: "user",
      text: "Calculate ranking",
    };
    const nextTranscript = [...messages, confirmBubble];
    setMessages(nextTranscript);
    await executeManualRankCalculation(
      websiteUrl,
      targetKeyword,
      pages,
      nextTranscript
    );
  };

  return (
    <div className="flex min-h-dvh bg-[var(--bg-canvas)] text-[var(--text-primary)] lg:h-dvh lg:overflow-hidden">
      {/* Desktop Fixed Left Sidebar (280px, collapsible) */}
      {!sidebarCollapsed ? (
        <aside className="hidden w-[280px] shrink-0 lg:block">
          <ChatSidebar
            recentChats={recentChats}
            activeChatId={activeChatId}
            backendReachable={backendReachable}
            onNewChat={handleNewChat}
            onSelectChat={handleSelectChat}
            onOpenSettings={() => setInfoModal("settings")}
            onOpenAbout={() => setInfoModal("about")}
            onCollapseDesktop={() => setSidebarCollapsed(true)}
          />
        </aside>
      ) : null}

      {/* Mobile Sidebar Drawer */}
      {mobileMenuOpen ? (
        <div
          role="dialog"
          aria-modal="true"
          aria-label="Navigation sidebar"
          className="fixed inset-0 z-50 flex lg:hidden"
        >
          <div
            aria-hidden="true"
            className="fixed inset-0 bg-black/35"
            onClick={closeMobileDrawer}
          />
          <aside className="relative z-10 h-full w-[280px] max-w-[85vw]">
            <ChatSidebar
              recentChats={recentChats}
              activeChatId={activeChatId}
              backendReachable={backendReachable}
              onNewChat={handleNewChat}
              onSelectChat={handleSelectChat}
              onOpenSettings={() => setInfoModal("settings")}
              onOpenAbout={() => setInfoModal("about")}
              onCloseMobile={closeMobileDrawer}
              closeMobileButtonRef={closeMobileButtonRef}
            />
          </aside>
        </div>
      ) : null}

      {/* Main Chat Area */}
      <div className="flex min-w-0 flex-1 flex-col bg-[var(--bg-canvas)]">
        {/* Compact Top Bar */}
        <header className="flex shrink-0 items-center justify-between px-4 pt-3.5 pb-1 sm:px-6">
          <div className="flex items-center gap-2">
            <button
              ref={openMobileButtonRef}
              type="button"
              onClick={() => setMobileMenuOpen(true)}
              aria-label="Open sidebar"
              aria-expanded={mobileMenuOpen}
              className="rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface)] p-1.5 text-[var(--text-secondary)] hover:bg-[var(--bg-hover)] focus:outline-none focus:ring-2 focus:ring-[#7047EB]/35 lg:hidden"
            >
              <svg
                aria-hidden="true"
                className="h-4 w-4"
                viewBox="0 0 24 24"
                fill="none"
                stroke="currentColor"
                strokeWidth="2"
              >
                <path d="M4 6h16M4 12h16M4 18h16" />
              </svg>
            </button>

            {sidebarCollapsed ? (
              <button
                type="button"
                onClick={() => setSidebarCollapsed(false)}
                aria-label="Expand sidebar"
                title="Expand sidebar"
                className="hidden items-center gap-1.5 rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface)] px-2.5 py-1 text-[12px] font-medium text-[var(--text-secondary)] hover:bg-[var(--bg-hover)] lg:inline-flex"
              >
                <svg
                  aria-hidden="true"
                  className="h-3.5 w-3.5"
                  viewBox="0 0 24 24"
                  fill="none"
                  stroke="currentColor"
                  strokeWidth="2"
                  strokeLinecap="round"
                  strokeLinejoin="round"
                >
                  <path d="m13 17 5-5-5-5" />
                  <path d="m6 17 5-5-5-5" />
                </svg>
                <span>Sidebar</span>
              </button>
            ) : null}
          </div>

          <span
            className={`inline-flex items-center gap-1.5 rounded-full border px-3 py-1 text-[12px] font-medium ${
              backendReachable === true
                ? "border-emerald-200 bg-emerald-50 text-emerald-700"
                : backendReachable === false
                  ? "border-red-200 bg-red-50 text-red-700"
                  : "border-[var(--border-subtle)] bg-[var(--bg-surface-subtle)] text-[var(--text-muted)]"
            }`}
          >
            <span
              className={`h-2 w-2 rounded-full ${
                backendReachable === true
                  ? "bg-emerald-500"
                  : backendReachable === false
                    ? "bg-red-500"
                    : "bg-gray-400"
              }`}
            />
            <span>
              {backendReachable === true
                ? "API Online"
                : backendReachable === false
                  ? "API Offline"
                  : "Checking API"}
            </span>
          </span>
        </header>

        {/* Scrollable Chat Thread */}
        <main className="min-h-0 flex-1 overflow-y-auto px-4 pt-4 pb-3 sm:px-8">
          <div className="mx-auto flex w-full max-w-[740px] flex-col">
            <div className="mt-4 mb-8 flex flex-col items-center text-center">
              <BrandSearchIcon sizeClass="h-13 w-13 rounded-2xl" iconClass="h-7 w-7" />
              <h1 className="mt-3.5 text-[28px] font-bold tracking-tight text-[var(--text-primary)]">
                Bing Ranking Checker
              </h1>
              <p className="mt-1 text-[15px] text-[var(--text-secondary)]">
                What would you like to check today?
              </p>
            </div>

            <div className="space-y-4">
              {messages.map((msg) => {
                if (msg.role === "user") {
                  return (
                    <div key={msg.id} className="flex justify-end">
                      <div className="max-w-[82%] whitespace-pre-wrap break-words rounded-2xl bg-[var(--accent)] px-4 py-2.5 text-[13.5px] leading-relaxed text-white">
                        {msg.text}
                      </div>
                    </div>
                  );
                }

                return (
                  <div key={msg.id} className="flex items-start gap-3">
                    <BrandSearchIcon
                      sizeClass="mt-0.5 h-8 w-8 rounded-full"
                      iconClass="h-4 w-4"
                    />
                    <div
                      role={msg.isError ? "alert" : undefined}
                      className={`max-w-[88%] rounded-2xl px-4 py-3 text-[13.5px] leading-relaxed ${
                        msg.isError
                          ? "border border-red-200 bg-red-50 text-red-700"
                          : "bg-[var(--bg-assistant)] text-[var(--text-primary)]"
                      }`}
                    >
                      <p className="whitespace-pre-line">{msg.text}</p>
                      {msg.result ? (
                        <RankResultCard
                          result={msg.result}
                          matchedTitle={msg.matchedTitle}
                          locationNotice={msg.locationNotice}
                          searchEngine={msg.searchEngine}
                          searchUrl={msg.searchUrl}
                          screenshots={msg.screenshots}
                          completedAt={msg.completedAt}
                          termsNotice={msg.termsNotice}
                        />
                      ) : null}
                    </div>
                  </div>
                );
              })}

              {/* Real-Time Backend Chrome Progress Events */}
              {step === "auto_running" && activeRun ? (
                <div className="flex items-start gap-3">
                  <BrandSearchIcon
                    sizeClass="mt-0.5 h-8 w-8 rounded-full"
                    iconClass="h-4 w-4"
                  />
                  <div
                    role="status"
                    aria-live="polite"
                    className="w-full max-w-[88%] rounded-2xl bg-[var(--bg-assistant)] px-4 py-3 text-[13px] text-[var(--text-primary)]"
                  >
                    <div className="flex items-center justify-between gap-2">
                      <span className="font-semibold text-[var(--accent)]">
                        {activeRun.current_message}
                      </span>
                      <button
                        type="button"
                        onClick={handleCancelAutoCheck}
                        className="rounded-md border border-[var(--border-subtle)] bg-[var(--bg-surface)] px-2.5 py-0.5 text-[11px] font-medium text-[var(--text-secondary)] hover:bg-red-50 hover:text-red-600"
                      >
                        Cancel
                      </button>
                    </div>
                    <ul className="mt-2 space-y-1 text-[12px] text-[var(--text-secondary)]">
                      {activeRun.progress_events.map((ev, idx) => (
                        <li key={`${ev.stage}-${idx}`} className="flex items-center gap-2">
                          <span className="h-1.5 w-1.5 shrink-0 rounded-full bg-[var(--accent)]" />
                          <span>{ev.message}</span>
                        </li>
                      ))}
                    </ul>
                  </div>
                </div>
              ) : null}

              {step === "submitting" ? (
                <div className="flex items-start gap-3">
                  <BrandSearchIcon
                    sizeClass="mt-0.5 h-8 w-8 rounded-full"
                    iconClass="h-4 w-4"
                  />
                  <div className="rounded-2xl bg-[var(--bg-assistant)] px-4 py-3 text-[13px] text-[var(--text-secondary)]">
                    Calculating ranking...
                  </div>
                </div>
              ) : null}

              <div ref={threadEndRef} />
            </div>
          </div>
        </main>

        {/* Bottom Fixed ChatGPT-style Composer */}
        <footer className="shrink-0 bg-[var(--bg-canvas)] px-4 pt-1 pb-5 sm:px-8">
          <div className="mx-auto w-full max-w-[740px]">
            {/* Contextual Bar for Launching Auto Edge Bing Search */}
            {step === "ready_to_search" ? (
              <div className="mb-2 flex flex-wrap items-center justify-between gap-2 rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-assistant)] px-3 py-2 text-[12px]">
                <div className="flex flex-wrap items-center gap-2">
                  <span className="font-medium text-[var(--text-secondary)]">
                    Bing India (mkt=en-IN, cc=IN)
                  </span>
                  <span className="text-[var(--border-strong)]">|</span>
                  <label
                    htmlFor="auto-max-pages-select"
                    className="text-[var(--text-muted)]"
                  >
                    Max Pages
                  </label>
                  <select
                    id="auto-max-pages-select"
                    value={autoMaxPages}
                    onChange={(e) => setAutoMaxPages(Number(e.target.value))}
                    className="h-6 rounded border border-[var(--border-subtle)] bg-[var(--bg-surface)] px-1.5 text-[12px] font-medium text-[var(--text-primary)] focus:border-[var(--accent)] focus:outline-none"
                  >
                    <option value={1}>1</option>
                    <option value={2}>2</option>
                    <option value={3}>3</option>
                    <option value={5}>5</option>
                  </select>
                </div>

                <div className="flex flex-wrap items-center gap-2">
                  <button
                    type="button"
                    onClick={handleSwitchToManualMode}
                    className="rounded-md border border-[var(--border-subtle)] bg-[var(--bg-surface)] px-2.5 py-1 text-[11px] font-medium text-[var(--text-secondary)] hover:bg-[var(--bg-hover)]"
                  >
                    Manual Paste
                  </button>
                  <button
                    type="button"
                    onClick={handleStartAutoChromeCheck}
                    className="rounded-md bg-[var(--accent)] px-3 py-1 text-[11px] font-semibold text-white hover:bg-[var(--accent-hover)]"
                  >
                    Start Local Edge Bing Search
                  </button>
                </div>
              </div>
            ) : null}

            {/* Compact Contextual Controls for Manual Paste Fallback */}
            {step === "awaiting_urls" || step === "confirm_or_add_page" ? (
              <div className="mb-2 flex flex-wrap items-center justify-between gap-2 rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-assistant)] px-3 py-1.5 text-[12px]">
                <div className="flex flex-wrap items-center gap-2">
                  <span className="font-medium text-[var(--text-secondary)]">
                    {FIXED_LOCATION}
                  </span>
                  <span className="text-[var(--border-strong)]">|</span>
                  <label
                    htmlFor="composer-page-number"
                    className="text-[var(--text-muted)]"
                  >
                    Page #
                  </label>
                  <input
                    id="composer-page-number"
                    aria-label="Results Page #"
                    type="number"
                    min={1}
                    max={50}
                    value={activePage.pageNumber ?? ""}
                    disabled={step !== "awaiting_urls"}
                    onChange={(e) => {
                      const raw = e.target.value.trim();
                      if (!raw) {
                        handleSetActivePageNumber(null);
                        return;
                      }
                      if (/^-?\d+$/.test(raw)) {
                        const parsed = Number.parseInt(raw, 10);
                        if (Number.isFinite(parsed)) {
                          handleSetActivePageNumber(parsed);
                        }
                      }
                    }}
                    className="h-6 w-12 rounded border border-[var(--border-subtle)] bg-[var(--bg-surface)] px-1.5 text-center text-[12px] font-medium text-[var(--text-primary)] focus:border-[var(--accent)] focus:outline-none disabled:opacity-60"
                  />

                  <div
                    role="group"
                    aria-label={`Page ${activePage.pageNumber ?? activePageIndex + 1} capture status`}
                    className="inline-flex rounded-md border border-[var(--border-subtle)] bg-[var(--bg-surface)] p-0.5"
                  >
                    <button
                      type="button"
                      aria-pressed={activePage.status === "captured"}
                      onClick={() => handleSetActivePageStatus("captured")}
                      className={`rounded px-2 py-0.5 text-[11px] font-medium transition-colors ${
                        activePage.status === "captured"
                          ? "bg-[var(--accent-tint)] text-[var(--accent)]"
                          : "text-[var(--text-muted)] hover:text-[var(--text-primary)]"
                      }`}
                    >
                      Captured
                    </button>
                    <button
                      type="button"
                      aria-pressed={activePage.status === "blocked"}
                      onClick={handleMarkPageBlockedAction}
                      className={`rounded px-2 py-0.5 text-[11px] font-medium transition-colors ${
                        activePage.status === "blocked"
                          ? "bg-amber-500 text-white"
                          : "text-[var(--text-muted)] hover:text-[var(--text-primary)]"
                      }`}
                    >
                      Blocked
                    </button>
                  </div>
                </div>

                <div className="flex flex-wrap items-center gap-1.5">
                  {step === "awaiting_urls" ? (
                    <button
                      type="button"
                      onClick={handleUseEmptyCapturedPage}
                      className="rounded-md border border-[var(--border-subtle)] bg-[var(--bg-surface)] px-2.5 py-0.5 text-[11px] font-medium text-[var(--text-secondary)] hover:bg-[var(--bg-hover)]"
                    >
                      Empty page (0 URLs)
                    </button>
                  ) : null}

                  <button
                    type="button"
                    onClick={handleAddPageStep}
                    disabled={pages.length >= MAX_SERP_PAGES}
                    aria-label="Add Page"
                    className="rounded-md border border-[var(--border-subtle)] bg-[var(--bg-surface)] px-2.5 py-0.5 text-[11px] font-medium text-[var(--text-secondary)] hover:bg-[var(--bg-hover)] disabled:opacity-45"
                  >
                    + Add Page
                  </button>

                  {step === "confirm_or_add_page" ? (
                    <button
                      type="button"
                      onClick={handleManualCalculateClick}
                      className="rounded-md bg-[var(--accent)] px-3 py-0.5 text-[11px] font-semibold text-white hover:bg-[var(--accent-hover)]"
                    >
                      Calculate Ranking
                    </button>
                  ) : null}
                </div>
              </div>
            ) : null}

            {/* Plus Quick Actions Popover */}
            {plusMenuOpen ? (
              <div
                role="menu"
                aria-label="Composer actions"
                className="mb-2 inline-flex flex-wrap gap-1.5 rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface)] p-1.5 shadow-[0_6px_18px_rgba(17,24,39,0.08)]"
              >
                <button
                  type="button"
                  onClick={handleNewChat}
                  className="rounded-lg px-2.5 py-1 text-[12px] font-medium text-[var(--text-secondary)] hover:bg-[var(--bg-hover)]"
                >
                  Start New Check
                </button>
                {step === "ready_to_search" ? (
                  <button
                    type="button"
                    onClick={handleSwitchToManualMode}
                    className="rounded-lg px-2.5 py-1 text-[12px] font-medium text-[var(--text-secondary)] hover:bg-[var(--bg-hover)]"
                  >
                    Switch to Manual Paste
                  </button>
                ) : null}
                {step === "awaiting_urls" || step === "confirm_or_add_page" ? (
                  <>
                    <button
                      type="button"
                      onClick={handleAddPageStep}
                      disabled={pages.length >= MAX_SERP_PAGES}
                      className="rounded-lg px-2.5 py-1 text-[12px] font-medium text-[var(--text-secondary)] hover:bg-[var(--bg-hover)] disabled:opacity-45"
                    >
                      Add Results Page
                    </button>
                    <button
                      type="button"
                      onClick={handleMarkPageBlockedAction}
                      className="rounded-lg px-2.5 py-1 text-[12px] font-medium text-amber-700 hover:bg-amber-50"
                    >
                      Mark Current Page Blocked
                    </button>
                  </>
                ) : null}
              </div>
            ) : null}

            {/* Fixed ChatGPT-Style Rounded Composer */}
            <form
              onSubmit={handleFormSubmit}
              noValidate
              className="flex items-end gap-2.5 rounded-2xl border border-[var(--border-subtle)] bg-[var(--bg-surface)] px-3 py-2 shadow-[0_2px_10px_rgba(17,24,39,0.05)]"
            >
              <button
                type="button"
                aria-label="Quick actions"
                aria-expanded={plusMenuOpen}
                onClick={() => setPlusMenuOpen((prev) => !prev)}
                className="flex h-8 w-8 shrink-0 items-center justify-center rounded-full bg-[var(--bg-surface-subtle)] text-[var(--text-secondary)] transition-colors hover:bg-[var(--bg-hover)] hover:text-[var(--text-primary)]"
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
                  <path d="M12 5v14M5 12h14" />
                </svg>
              </button>

              <label htmlFor="chat-composer-input" className="sr-only">
                Type your message
              </label>
              <textarea
                id="chat-composer-input"
                ref={composerRef}
                rows={1}
                value={composerText}
                disabled={step === "submitting" || step === "auto_running"}
                onChange={(e) => setComposerText(e.target.value)}
                onKeyDown={handleComposerKeyDown}
                placeholder="Type your message..."
                className="max-h-28 min-h-[32px] flex-1 resize-none border-0 bg-transparent py-1.5 text-[14px] text-[var(--text-primary)] placeholder:text-[var(--text-muted)] focus:outline-none disabled:opacity-60"
              />

              <button
                type="button"
                aria-label="Format pasted results"
                title="Focus message box"
                onClick={() => composerRef.current?.focus()}
                className="flex h-8 w-8 shrink-0 items-center justify-center rounded-full text-[var(--text-muted)] transition-colors hover:bg-[var(--bg-hover)] hover:text-[var(--text-primary)]"
              >
                <svg
                  aria-hidden="true"
                  className="h-4 w-4"
                  viewBox="0 0 24 24"
                  fill="none"
                  stroke="currentColor"
                  strokeWidth="1.9"
                  strokeLinecap="round"
                  strokeLinejoin="round"
                >
                  <path d="m21.44 11.05-9.19 9.19a6 6 0 0 1-8.49-8.49l8.57-8.57A4 4 0 1 1 18 8.84l-8.59 8.57a2 2 0 0 1-2.83-2.83l8.49-8.48" />
                </svg>
              </button>

              <button
                type="submit"
                aria-label="Send message"
                disabled={step === "submitting" || step === "auto_running"}
                className="flex h-9 w-9 shrink-0 items-center justify-center rounded-full bg-[var(--accent)] text-white transition-colors hover:bg-[var(--accent-hover)] focus:outline-none focus:ring-2 focus:ring-[#7047EB]/35 disabled:opacity-55"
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
                  <path d="m22 2-7 20-4-9-9-4Z" />
                  <path d="M22 2 11 13" />
                </svg>
              </button>
            </form>
          </div>
        </footer>
      </div>

      {/* Settings / About Modal */}
      {infoModal ? (
        <div
          role="dialog"
          aria-modal="true"
          aria-label={infoModal === "settings" ? "Settings" : "About"}
          className="fixed inset-0 z-50 flex items-center justify-center bg-black/30 p-4"
          onClick={() => setInfoModal(null)}
        >
          <div
            className="w-full max-w-md rounded-2xl border border-[var(--border-subtle)] bg-[var(--bg-surface)] p-5 shadow-lg"
            onClick={(e) => e.stopPropagation()}
          >
            <div className="flex items-center justify-between border-b border-[var(--border-subtle)] pb-3">
              <h2 className="text-[15px] font-semibold text-[var(--text-primary)]">
                {infoModal === "settings"
                  ? "Settings"
                  : "About Bing Ranking Checker"}
              </h2>
              <button
                type="button"
                onClick={() => setInfoModal(null)}
                aria-label="Close modal"
                className="rounded-md px-2 py-1 text-[12px] text-[var(--text-muted)] hover:bg-[var(--bg-hover)]"
              >
                Close
              </button>
            </div>
            {infoModal === "settings" ? (
              <div className="mt-3 space-y-2 text-[13px] text-[var(--text-secondary)]">
                <p>
                  <strong className="text-[var(--text-primary)]">
                    Search Engine & Market:
                  </strong>{" "}
                  Microsoft Bing (mkt=en-IN, cc=IN, setlang=en). Requested context: {FIXED_LOCATION} (city-level override not guaranteed by Bing URL parameters).
                </p>
                <p>
                  <strong className="text-[var(--text-primary)]">
                    Automation Engine:
                  </strong>{" "}
                  Local installed Microsoft Edge (headed mode, no stealth plugins, proxies, or CAPTCHA bypass).
                </p>
                <p>
                  <strong className="text-[var(--text-primary)]">
                    Matching Mode:
                  </strong>{" "}
                  Normalized hostname & subdomain matching (lookalikes rejected).
                </p>
              </div>
            ) : (
              <div className="mt-3 space-y-2 text-[13px] text-[var(--text-secondary)]">
                <p>
                  Isolated local-first Microsoft Bing organic ranking checker running inside your locally installed Microsoft Edge browser.
                </p>
                <p>
                  Uses Bing India market parameters (mkt=en-IN, cc=IN, setlang=en) without CAPTCHA bypass, proxies, stealth plugins, or third-party SERP APIs.
                </p>
              </div>
            )}
          </div>
        </div>
      ) : null}
    </div>
  );
}
