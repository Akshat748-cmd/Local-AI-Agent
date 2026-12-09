"use client";

import { useCallback, useEffect, useMemo, useState } from "react";
import { AlertTriangle, Check, Copy, Cpu, KeyRound, Loader2, Palette, RefreshCw } from "lucide-react";
import {
  analyzeCrawl,
  getCrawlBrandKit,
  getCrawlKeywords,
  getCrawlTech,
  type BrandColourItem,
  type BrandKit,
  type KeywordMap,
  type SiteKeyword,
  type TechReport,
} from "@/lib/crawls";

type AnalysisTab = "brand" | "tech" | "keywords";
type SortField = "score" | "pages_count" | "phrase";

const CATEGORY_LABELS: Record<string, string> = {
  cms: "CMS / builder",
  analytics: "Analytics",
  ads: "Ads & pixels",
  engagement: "Chat & engagement",
};

const INSIGHT_STYLES: Record<string, string> = {
  high: "border-[#EF4444]/30 bg-[#EF4444]/10 text-[#EF4444]",
  medium: "border-[#F59E0B]/30 bg-[#F59E0B]/10 text-[#F59E0B]",
  low: "border-[var(--border-subtle)] bg-[var(--bg-surface-subtle)] text-[var(--text-secondary)]",
  info: "border-[#22C55E]/25 bg-[#22C55E]/10 text-[#22C55E]",
};

const cardClass =
  "rounded-[10px] border border-[var(--border-subtle)] bg-[var(--bg-surface-subtle)] p-3";
const labelClass = "text-[11px] font-semibold uppercase text-[var(--text-secondary)]";

function googleFontHref(families: string[]): string | null {
  if (families.length === 0) return null;
  const params = families.map((f) => `family=${encodeURIComponent(f).replace(/%20/g, "+")}`).join("&");
  return `https://fonts.googleapis.com/css2?${params}&display=swap`;
}

function Swatch({ colour, onCopy, copied }: { colour: BrandColourItem; onCopy: (hex: string) => void; copied: boolean }) {
  return (
    <button
      type="button"
      onClick={() => onCopy(colour.hex)}
      title={`Copy ${colour.hex} • found in: ${colour.found_in.join(", ") || "—"}`}
      aria-label={`Copy colour ${colour.hex}`}
      className="flex w-[104px] flex-col overflow-hidden rounded-[10px] border border-[var(--border-subtle)] text-left transition-transform hover:-translate-y-0.5"
    >
      <span className="h-14 w-full" style={{ backgroundColor: colour.hex }} />
      <span className="flex items-center justify-between gap-1 bg-[var(--bg-surface)] px-2 py-1.5 text-[11.5px] font-medium text-[var(--text-primary)]">
        {colour.hex}
        {copied ? <Check className="h-3 w-3 text-[#22C55E]" /> : <Copy className="h-3 w-3 text-[var(--text-muted)]" />}
      </span>
    </button>
  );
}

export function CrawlAnalysisPanel({
  projectId,
  crawlId,
  crawlStatus,
}: {
  projectId: string;
  crawlId: string;
  crawlStatus: string;
}) {
  const [tab, setTab] = useState<AnalysisTab>("brand");
  const [brandKit, setBrandKit] = useState<BrandKit | null>(null);
  const [tech, setTech] = useState<TechReport | null>(null);
  const [keywords, setKeywords] = useState<KeywordMap | null>(null);
  const [isLoading, setIsLoading] = useState(false);
  const [isAnalyzing, setIsAnalyzing] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [copiedHex, setCopiedHex] = useState<string | null>(null);
  const [sortField, setSortField] = useState<SortField>("score");
  const [sortAsc, setSortAsc] = useState(false);

  const isFinished = crawlStatus !== "running" && crawlStatus !== "queued";

  const load = useCallback(async () => {
    setIsLoading(true);
    setError(null);
    try {
      const [kit, techReport, kw] = await Promise.all([
        getCrawlBrandKit(projectId, crawlId),
        getCrawlTech(projectId, crawlId),
        getCrawlKeywords(projectId, crawlId),
      ]);
      setBrandKit(kit);
      setTech(techReport);
      setKeywords(kw);
    } catch (err) {
      setBrandKit(null);
      setTech(null);
      setKeywords(null);
      setError(err instanceof Error ? err.message : "Analysis is not available yet.");
    } finally {
      setIsLoading(false);
    }
  }, [projectId, crawlId]);

  useEffect(() => {
    if (isFinished) void load();
  }, [isFinished, load]);

  async function handleAnalyze() {
    setIsAnalyzing(true);
    setError(null);
    try {
      const res = await analyzeCrawl(projectId, crawlId);
      setBrandKit(res.brand_kit);
      setTech(res.tech);
      setKeywords(res.keywords);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to analyze crawl.");
    } finally {
      setIsAnalyzing(false);
    }
  }

  function handleCopy(hex: string) {
    try {
      void navigator.clipboard?.writeText(hex);
    } catch {
      // Clipboard may be unavailable; still show feedback.
    }
    setCopiedHex(hex);
    setTimeout(() => setCopiedHex((cur) => (cur === hex ? null : cur)), 1500);
  }

  const googleFonts = useMemo(
    () => (brandKit?.fonts ?? []).filter((f) => f.google_font).map((f) => f.family),
    [brandKit]
  );
  const fontHref = googleFontHref(googleFonts);

  const sortedKeywords = useMemo(() => {
    const list = [...(keywords?.site_keywords ?? [])];
    list.sort((a: SiteKeyword, b: SiteKeyword) => {
      const dir = sortAsc ? 1 : -1;
      if (sortField === "phrase") return a.phrase.localeCompare(b.phrase) * dir;
      return ((a[sortField] as number) - (b[sortField] as number)) * dir;
    });
    return list;
  }, [keywords, sortField, sortAsc]);

  function toggleSort(field: SortField) {
    if (sortField === field) setSortAsc((v) => !v);
    else {
      setSortField(field);
      setSortAsc(field === "phrase");
    }
  }

  const techByCategory = useMemo(() => {
    const groups: Record<string, TechReport["detections"]> = {};
    for (const d of tech?.detections ?? []) {
      (groups[d.category] ??= []).push(d);
    }
    return groups;
  }, [tech]);

  const tabs: Array<{ id: AnalysisTab; label: string; icon: typeof Palette }> = [
    { id: "brand", label: "Brand kit", icon: Palette },
    { id: "tech", label: "Tech", icon: Cpu },
    { id: "keywords", label: "Keywords", icon: KeyRound },
  ];

  return (
    <section
      aria-label="Site analysis"
      className="rounded-2xl border border-[var(--border-subtle)] bg-[var(--bg-surface)] p-5 shadow-[var(--card-shadow)]"
    >
      {fontHref && <link rel="stylesheet" href={fontHref} />}
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div role="tablist" aria-label="Analysis views" className="inline-flex rounded-[10px] border border-[var(--border-subtle)] bg-[var(--bg-surface-subtle)] p-0.5 text-[12.5px]">
          {tabs.map(({ id, label, icon: Icon }) => (
            <button
              key={id}
              role="tab"
              type="button"
              aria-selected={tab === id}
              onClick={() => setTab(id)}
              className={`inline-flex items-center gap-1.5 rounded-[8px] px-3 py-1.5 font-medium transition-colors ${
                tab === id
                  ? "bg-[var(--bg-surface)] text-[var(--text-primary)] shadow-xs"
                  : "text-[var(--text-secondary)] hover:text-[var(--text-primary)]"
              }`}
            >
              <Icon className="h-3.5 w-3.5" />
              {label}
            </button>
          ))}
        </div>
        <button
          type="button"
          onClick={() => void handleAnalyze()}
          disabled={!isFinished || isAnalyzing}
          className="inline-flex items-center gap-1.5 rounded-[10px] border border-[var(--border-subtle)] px-3 py-1.5 text-[12px] font-medium text-[var(--text-primary)] hover:bg-[var(--bg-surface-hover)] disabled:opacity-40"
        >
          {isAnalyzing ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <RefreshCw className="h-3.5 w-3.5" />}
          Re-run analysis
        </button>
      </div>

      {!isFinished ? (
        <p className="mt-4 text-[12.5px] text-[var(--text-muted)]">Analysis appears when the crawl finishes.</p>
      ) : isLoading ? (
        <div className="mt-4 flex items-center gap-2 text-[13px] text-[var(--text-secondary)]">
          <Loader2 className="h-4 w-4 animate-spin" /> Loading analysis...
        </div>
      ) : error && !brandKit ? (
        <p className="mt-4 rounded-[10px] border border-dashed border-[var(--border-strong)] px-3 py-3 text-[12.5px] text-[var(--text-muted)]">
          {error} Use “Re-run analysis” to compute it for this crawl.
        </p>
      ) : (
        <div className="mt-4 text-[12.5px]">
          {tab === "brand" && brandKit && (
            <div className="space-y-4">
              <div className="grid grid-cols-1 gap-4 md:grid-cols-3">
                <div className={cardClass}>
                  <div className={labelClass}>Logo</div>
                  {brandKit.logo_url ? (
                    // eslint-disable-next-line @next/next/no-img-element
                    <img src={brandKit.logo_url} alt="Site logo" referrerPolicy="no-referrer" className="mt-2 h-14 max-w-full object-contain" />
                  ) : (
                    <p className="mt-2 text-[var(--text-muted)]">No logo detected</p>
                  )}
                </div>
                <div className={cardClass}>
                  <div className={labelClass}>Favicon</div>
                  <div className="mt-2 flex items-center gap-3">
                    {brandKit.favicon_url ? (
                      // eslint-disable-next-line @next/next/no-img-element
                      <img src={brandKit.favicon_url} alt="Favicon" referrerPolicy="no-referrer" className="h-8 w-8 object-contain" />
                    ) : (
                      <span className="text-[var(--text-muted)]">None</span>
                    )}
                    {brandKit.apple_touch_icon_url && (
                      // eslint-disable-next-line @next/next/no-img-element
                      <img src={brandKit.apple_touch_icon_url} alt="Apple touch icon" referrerPolicy="no-referrer" className="h-10 w-10 rounded-[8px] object-contain" />
                    )}
                  </div>
                </div>
                <div className={cardClass}>
                  <div className={labelClass}>Theme colour</div>
                  {brandKit.theme_color ? (
                    <div className="mt-2 flex items-center gap-2">
                      <span className="h-6 w-6 rounded-[6px] border border-[var(--border-subtle)]" style={{ backgroundColor: brandKit.theme_color }} />
                      <span className="font-medium text-[var(--text-primary)]">{brandKit.theme_color}</span>
                    </div>
                  ) : (
                    <p className="mt-2 text-[var(--text-muted)]">Not set</p>
                  )}
                </div>
              </div>

              <div>
                <div className={labelClass}>Brand colours (click to copy)</div>
                <div className="mt-2 flex flex-wrap gap-3">
                  {brandKit.brand_colours.length === 0 ? (
                    <p className="text-[var(--text-muted)]">No brand colours found in inline styles.</p>
                  ) : (
                    brandKit.brand_colours.map((c) => (
                      <Swatch key={c.hex} colour={c} onCopy={handleCopy} copied={copiedHex === c.hex} />
                    ))
                  )}
                </div>
              </div>
              {brandKit.neutral_colours.length > 0 && (
                <div>
                  <div className={labelClass}>Neutrals</div>
                  <div className="mt-2 flex flex-wrap gap-3">
                    {brandKit.neutral_colours.map((c) => (
                      <Swatch key={c.hex} colour={c} onCopy={handleCopy} copied={copiedHex === c.hex} />
                    ))}
                  </div>
                </div>
              )}

              <div>
                <div className={labelClass}>Fonts</div>
                <ul className="mt-2 space-y-1.5">
                  {brandKit.fonts.length === 0 && <li className="text-[var(--text-muted)]">No fonts found.</li>}
                  {brandKit.fonts.map((f) => (
                    <li key={f.family} className="flex items-baseline gap-3">
                      <span className="text-[18px] text-[var(--text-primary)]" style={{ fontFamily: `'${f.family}', sans-serif` }}>
                        {f.family}
                      </span>
                      <span className="text-[11px] text-[var(--text-secondary)]">
                        {f.google_font ? "Google Font" : "Self-hosted / system"} • used {f.count}×
                      </span>
                    </li>
                  ))}
                </ul>
              </div>
              <p className="text-[11.5px] text-[var(--text-muted)]">{brandKit.confidence_note}</p>
            </div>
          )}

          {tab === "tech" && tech && (
            <div className="grid grid-cols-1 gap-4 lg:grid-cols-[3fr_2fr]">
              <div className="space-y-3">
                {Object.keys(CATEGORY_LABELS).map((cat) => {
                  const items = techByCategory[cat] ?? [];
                  return (
                    <div key={cat} className={cardClass}>
                      <div className={labelClass}>{CATEGORY_LABELS[cat]}</div>
                      <div className="mt-2 flex flex-wrap gap-2">
                        {items.length === 0 ? (
                          <span className="text-[var(--text-muted)]">None detected</span>
                        ) : (
                          items.map((d) => (
                            <span
                              key={d.name}
                              title={`${d.evidence}${d.pages.length ? `\nFound on: ${d.pages.join(", ")}` : ""}`}
                              className="inline-flex cursor-help items-center gap-1 rounded-full border border-[var(--accent-bright)]/30 bg-[var(--accent-light)] px-2.5 py-1 text-[11.5px] font-medium text-[var(--accent-bright)]"
                            >
                              {d.name}
                              {d.ids.length > 0 && <span className="font-normal opacity-80">({d.ids.join(", ")})</span>}
                            </span>
                          ))
                        )}
                      </div>
                    </div>
                  );
                })}
                <p className="text-[11.5px] text-[var(--text-muted)]">{tech.note}</p>
              </div>
              <div className={cardClass}>
                <div className={labelClass}>Marketing insights</div>
                <ul className="mt-2 space-y-2">
                  {tech.insights.length === 0 && <li className="text-[var(--text-muted)]">No issues found.</li>}
                  {tech.insights.map((ins) => (
                    <li key={ins.text} className={`flex gap-2 rounded-[8px] border px-2.5 py-2 text-[12px] ${INSIGHT_STYLES[ins.level] ?? INSIGHT_STYLES.low}`}>
                      <AlertTriangle className="mt-0.5 h-3.5 w-3.5 shrink-0" />
                      <span>{ins.text}</span>
                    </li>
                  ))}
                </ul>
              </div>
            </div>
          )}

          {tab === "keywords" && keywords && (
            <div className="space-y-4">
              <div className="flex flex-wrap items-center gap-2">
                <span className="rounded-full border border-[#F59E0B]/40 bg-[#F59E0B]/10 px-2.5 py-0.5 text-[11px] font-medium text-[#F59E0B]" title={keywords.search_volume_note}>
                  Search volume: not connected yet
                </span>
                <span className="text-[11.5px] text-[var(--text-muted)]">Based on {keywords.pages_analyzed} pages</span>
              </div>

              {keywords.cannibalisation.length > 0 && (
                <div className="rounded-[10px] border border-[#F59E0B]/30 bg-[#F59E0B]/10 p-3 text-[12px] text-[#F59E0B]">
                  <div className="font-semibold">Keyword cannibalisation ({keywords.cannibalisation.length})</div>
                  <ul className="mt-1 space-y-1">
                    {keywords.cannibalisation.map((c) => (
                      <li key={c.keyword}>
                        “{c.keyword}” is the main keyword of {c.pages.length} pages: <span className="break-all opacity-90">{c.pages.join(", ")}</span>
                      </li>
                    ))}
                  </ul>
                </div>
              )}

              <div className="overflow-x-auto">
                <table className="w-full border-collapse text-left text-[12.5px]" aria-label="Site keywords">
                  <thead>
                    <tr className="border-b border-[var(--border-subtle)] text-[11px] uppercase tracking-wide text-[var(--text-secondary)]">
                      <th className="py-2 pr-3 font-medium">
                        <button type="button" onClick={() => toggleSort("phrase")}>Keyword</button>
                      </th>
                      <th className="py-2 pr-3 font-medium text-right">
                        <button type="button" onClick={() => toggleSort("score")}>Score</button>
                      </th>
                      <th className="py-2 pr-3 font-medium text-right">
                        <button type="button" onClick={() => toggleSort("pages_count")}>Pages</button>
                      </th>
                      <th className="py-2 font-medium">Found in</th>
                    </tr>
                  </thead>
                  <tbody>
                    {sortedKeywords.map((k) => (
                      <tr key={k.key} className="border-b border-[var(--border-subtle)]/70">
                        <td className="py-2 pr-3 font-medium text-[var(--text-primary)]">{k.phrase}</td>
                        <td className="py-2 pr-3 text-right text-[var(--text-secondary)]">{k.score.toFixed(1)}</td>
                        <td className="py-2 pr-3 text-right text-[var(--text-secondary)]" title={k.pages.join("\n")}>{k.pages_count}</td>
                        <td className="py-2 text-[var(--text-secondary)]">{k.found_in.join(", ")}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>

              <div>
                <div className={labelClass}>Topic clusters</div>
                <div className="mt-2 grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-4">
                  {keywords.topics.map((t) => (
                    <div key={t.name} className={cardClass}>
                      <div className="font-semibold text-[var(--text-primary)]">{t.name}</div>
                      <div className="mt-1 text-[11px] text-[var(--text-secondary)]">{t.pages_count} pages</div>
                      <div className="mt-2 flex flex-wrap gap-1">
                        {t.keywords.slice(0, 8).map((kw) => (
                          <span key={kw} className="rounded-full bg-[var(--bg-surface)] px-2 py-0.5 text-[11px] text-[var(--text-secondary)]">{kw}</span>
                        ))}
                      </div>
                    </div>
                  ))}
                </div>
              </div>

              {keywords.local_terms.length > 0 && (
                <div>
                  <div className={labelClass}>Local terms</div>
                  <div className="mt-2 flex flex-wrap gap-1.5">
                    {keywords.local_terms.map((l) => (
                      <span key={l.phrase} className="rounded-full border border-[var(--border-subtle)] px-2 py-0.5 text-[11.5px] text-[var(--text-primary)]">
                        {l.phrase} <span className="text-[var(--text-muted)]">({l.pages_count})</span>
                      </span>
                    ))}
                  </div>
                </div>
              )}

              <div className="overflow-x-auto">
                <div className={labelClass}>Primary keyword per page</div>
                <table className="mt-2 w-full border-collapse text-left text-[12.5px]" aria-label="Primary keyword per page">
                  <thead>
                    <tr className="border-b border-[var(--border-subtle)] text-[11px] uppercase tracking-wide text-[var(--text-secondary)]">
                      <th className="py-2 pr-3 font-medium">Page</th>
                      <th className="py-2 pr-3 font-medium">Primary keyword</th>
                      <th className="py-2 font-medium">Other top phrases</th>
                    </tr>
                  </thead>
                  <tbody>
                    {keywords.page_keywords.slice(0, 200).map((p) => (
                      <tr key={p.url} className="border-b border-[var(--border-subtle)]/70 align-top">
                        <td className="max-w-[280px] py-2 pr-3">
                          <div className="truncate font-medium text-[var(--text-primary)]">{p.title || p.url}</div>
                          <div className="truncate text-[11px] text-[var(--accent-bright)]">{p.url}</div>
                        </td>
                        <td className="py-2 pr-3 text-[var(--text-primary)]">{p.primary_keyword ?? "—"}</td>
                        <td className="py-2 text-[var(--text-secondary)]">{p.keywords.map((k) => k.phrase).join(", ")}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </div>
          )}
        </div>
      )}
    </section>
  );
}
