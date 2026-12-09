"use client";

import { useState } from "react";
import { getScreenshotPublicUrl } from "@/lib/api";
import type { RankCheckResponse, ScreenshotEvidence } from "@/lib/types";

interface RankResultCardProps {
  result: RankCheckResponse;
  matchedTitle?: string | null;
  locationNotice?: string | null;
  searchEngine?: string | null;
  searchUrl?: string | null;
  screenshots?: ScreenshotEvidence[];
  completedAt?: string | null;
  termsNotice?: string | null;
}

const STATUS_BADGE_MAP = {
  success: {
    label: "Success",
    className: "border-emerald-200 bg-emerald-50 text-emerald-700",
  },
  not_found: {
    label: "Not found",
    className:
      "border-[var(--border-subtle)] bg-[var(--bg-surface)] text-[var(--text-secondary)]",
  },
  blocked: {
    label: "Blocked",
    className: "border-amber-200 bg-amber-50 text-amber-700",
  },
} as const;

export function RankResultCard({
  result,
  matchedTitle,
  locationNotice,
  searchEngine,
  searchUrl,
  screenshots,
  completedAt,
  termsNotice,
}: RankResultCardProps) {
  const badge = STATUS_BADGE_MAP[result.status];
  const totalMatchedOccurrences = result.page_summaries.reduce(
    (sum, page) => sum + page.matched_indices.length,
    0
  );
  const hasMultipleMatches = totalMatchedOccurrences > 1;

  const orderedScreenshots = screenshots
    ? [...screenshots].sort((a, b) => {
        if (a.kind === "match_viewport" && b.kind !== "match_viewport") return -1;
        if (b.kind === "match_viewport" && a.kind !== "match_viewport") return 1;
        return a.page_number - b.page_number;
      })
    : [];

  const [selectedShotName, setSelectedShotName] = useState<string | null>(
    orderedScreenshots[0]?.filename ?? null
  );
  const activeShot =
    orderedScreenshots.find((s) => s.filename === selectedShotName) ??
    orderedScreenshots[0] ??
    null;

  const headline = result.matched
    ? result.absolute_position_known && result.absolute_position !== null
      ? hasMultipleMatches
        ? `First Match: Organic Rank #${result.absolute_position}`
        : `Organic Rank #${result.absolute_position}`
      : hasMultipleMatches
        ? `First Match on Page ${result.matched_page} · Position ${result.position_on_page} within page`
        : `Match on Page ${result.matched_page} · Position ${result.position_on_page} within page`
    : result.status === "blocked"
      ? "Check Incomplete — Search Blocked or Verification Gate"
      : "Not Found in Captured Results";

  const formattedTime = completedAt
    ? new Date(completedAt).toLocaleString([], {
        hour: "2-digit",
        minute: "2-digit",
        second: "2-digit",
      })
    : null;

  return (
    <section
      aria-live="polite"
      aria-label="Ranking Check Result"
      className="mt-2 rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface)] p-3.5 text-[var(--text-primary)]"
    >
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="flex flex-wrap items-center gap-2">
          <span
            data-testid="rank-status-badge"
            className={`inline-flex items-center rounded-md border px-2 py-0.5 text-[11px] font-semibold ${badge.className}`}
          >
            {badge.label}
          </span>
          <h3 className="text-[15px] font-semibold tracking-tight text-[var(--text-primary)]">
            {headline}
          </h3>
          {hasMultipleMatches ? (
            <span className="rounded-md bg-[var(--accent-tint)] px-2 py-0.5 text-[11px] font-medium text-[var(--accent)]">
              {totalMatchedOccurrences} matches found
            </span>
          ) : null}
        </div>
        <span className="text-[11px] text-[var(--text-muted)]">
          {searchEngine ? `${searchEngine} (mkt=en-IN, cc=IN)` : result.location}
          {formattedTime ? ` · ${formattedTime}` : ""}
        </span>
      </div>

      <dl className="mt-2.5 flex flex-wrap items-center gap-x-4 gap-y-1 text-[12px]">
        <div className="flex items-center gap-1">
          <dt className="text-[var(--text-muted)]">
            {hasMultipleMatches ? "First Absolute:" : "Absolute:"}
          </dt>
          <dd className="font-semibold">
            {result.absolute_position_known && result.absolute_position !== null
              ? `#${result.absolute_position}`
              : "Unknown"}
          </dd>
        </div>
        <div className="flex items-center gap-1">
          <dt className="text-[var(--text-muted)]">
            {hasMultipleMatches ? "First Page Pos:" : "Page Pos:"}
          </dt>
          <dd className="font-semibold">
            {result.matched && result.matched_page !== null && result.position_on_page !== null
              ? `Page ${result.matched_page} (#${result.position_on_page})`
              : "—"}
          </dd>
        </div>
        <div className="flex items-center gap-1">
          <dt className="text-[var(--text-muted)]">Host:</dt>
          <dd className="font-mono text-[11px] text-[var(--text-secondary)]">
            {result.normalized_target_host}
          </dd>
        </div>
      </dl>

      {matchedTitle ? (
        <p className="mt-2 text-[12.5px] font-medium text-[var(--text-primary)]">
          <span className="font-medium text-[var(--text-muted)]">
            Matched Result Title:{" "}
          </span>
          {matchedTitle}
        </p>
      ) : null}

      {result.matching_url ? (
        <p className="mt-1.5 break-all text-[12px]">
          <span className="font-medium text-[var(--text-muted)]">
            {hasMultipleMatches ? "First Matching URL: " : "Matching URL: "}
          </span>
          <span className="font-mono text-[var(--accent)]">
            {result.matching_url}
          </span>
        </p>
      ) : (
        <p className="mt-2 text-[12px] text-[var(--text-secondary)]">
          {result.explanation}
        </p>
      )}

      {searchUrl ? (
        <p className="mt-1 truncate text-[11px] text-[var(--text-muted)]" title={searchUrl}>
          Bing Query URL: <span className="font-mono">{searchUrl}</span>
        </p>
      ) : null}

      {locationNotice ? (
        <p className="mt-1.5 rounded-md border border-[var(--border-subtle)] bg-[var(--bg-assistant)] px-2.5 py-1 text-[11px] text-[var(--text-secondary)]">
          {locationNotice}
        </p>
      ) : null}

      {result.page_summaries.length > 0 ? (
        <ul className="mt-2 flex flex-wrap gap-1.5">
          {result.page_summaries.map((page) => (
            <li
              key={page.page_number}
              className="inline-flex items-center gap-1 rounded-md border border-[var(--border-subtle)] bg-[var(--bg-assistant)] px-2 py-0.5 text-[11px] text-[var(--text-secondary)]"
            >
              <span className="font-medium text-[var(--text-primary)]">
                P{page.page_number}
              </span>
              {page.matched_indices.length > 0 ? (
                <span className="font-medium text-emerald-700">
                  {page.matched_indices.length === 1
                    ? `Pos #${page.matched_indices[0]}`
                    : `Page positions: ${page.matched_indices.map((i) => `#${i}`).join(", ")}`}
                  {page.start_position !== null
                    ? page.matched_indices.length === 1
                      ? ` (Abs #${page.start_position + page.matched_indices[0] - 1})`
                      : ` (Absolute positions: ${page.matched_indices
                          .map((i) => `#${page.start_position! + i - 1}`)
                          .join(", ")})`
                    : " (Abs unknown)"}
                </span>
              ) : page.status === "blocked" ? (
                <span className="text-amber-700">Blocked</span>
              ) : (
                <span>{page.url_count} URLs</span>
              )}
            </li>
          ))}
        </ul>
      ) : null}

      {result.matched && !result.absolute_position_known ? (
        <p role="status" className="mt-2 text-[11px] font-medium text-amber-700">
          Absolute rank is unknown because earlier page(s) were blocked or omitted. Exact position on Page {result.matched_page} is #{result.position_on_page}.
        </p>
      ) : null}

      {/* Captured Local Chrome Screenshot Evidence */}
      {activeShot ? (
        <div className="mt-3 rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-assistant)] p-2.5">
          <div className="mb-2 flex flex-wrap items-center justify-between gap-2">
            <div className="flex flex-wrap items-center gap-1.5">
              <span className="text-[11px] font-semibold text-[var(--text-secondary)]">
                Screenshot Evidence
              </span>
              {orderedScreenshots.map((shot) => {
                const isSelected = shot.filename === activeShot.filename;
                return (
                  <button
                    key={shot.filename}
                    type="button"
                    onClick={() => setSelectedShotName(shot.filename)}
                    className={`rounded px-2 py-0.5 text-[11px] font-medium transition-colors ${
                      isSelected
                        ? "bg-[var(--accent)] text-white"
                        : "bg-[var(--bg-surface)] text-[var(--text-secondary)] hover:bg-[var(--bg-hover)]"
                    }`}
                  >
                    {shot.filename}
                  </button>
                );
              })}
            </div>

            <a
              href={getScreenshotPublicUrl(activeShot.url)}
              target="_blank"
              rel="noopener noreferrer"
              className="inline-flex items-center gap-1 rounded-md border border-[var(--border-subtle)] bg-[var(--bg-surface)] px-2.5 py-0.5 text-[11px] font-medium text-[var(--accent)] hover:bg-[var(--accent-tint)]"
            >
              Open screenshot
            </a>
          </div>

          <a
            href={getScreenshotPublicUrl(activeShot.url)}
            target="_blank"
            rel="noopener noreferrer"
            className="block overflow-hidden rounded border border-[var(--border-subtle)] bg-white"
          >
            <img
              src={getScreenshotPublicUrl(activeShot.url)}
              alt={`Microsoft Bing search results screenshot (${activeShot.filename})`}
              className="max-h-56 w-full object-cover object-top"
            />
          </a>
        </div>
      ) : null}

      <p className="mt-2 border-t border-[var(--border-subtle)] pt-1.5 text-[11px] text-[var(--text-muted)]">
        {termsNotice || result.manual_capture_disclaimer}
      </p>
    </section>
  );
}
