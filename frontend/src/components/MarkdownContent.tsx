import type { ReactNode } from "react";

function renderInlineFormatting(text: string): ReactNode[] {
  const tokens = text.split(/(`[^`]+`|\*\*[^*]+\*\*)/g);
  return tokens.map((token, idx) => {
    if (token.startsWith("`") && token.endsWith("`") && token.length >= 2) {
      return (
        <code
          key={idx}
          className="rounded bg-[var(--bg-surface-subtle)] px-1.5 py-0.5 font-mono text-[12px] text-[var(--text-primary)]"
        >
          {token.slice(1, -1)}
        </code>
      );
    }
    if (token.startsWith("**") && token.endsWith("**") && token.length >= 4) {
      return (
        <strong key={idx} className="font-semibold">
          {token.slice(2, -2)}
        </strong>
      );
    }
    return <span key={idx}>{token}</span>;
  });
}

export function MarkdownContent({ content }: { content: string }) {
  const segments = content.split(/(```[\s\S]*?```)/g);

  return (
    <div className="space-y-2 text-[13px] leading-relaxed">
      {segments.map((segment, segIdx) => {
        if (segment.startsWith("```") && segment.endsWith("```")) {
          const inner = segment.slice(3, -3);
          const firstNewline = inner.indexOf("\n");
          const lang =
            firstNewline !== -1 ? inner.slice(0, firstNewline).trim() : "";
          const code =
            firstNewline !== -1 ? inner.slice(firstNewline + 1) : inner;

          return (
            <div
              key={segIdx}
              className="overflow-hidden rounded-[10px] border border-[var(--border-subtle)] bg-[var(--bg-surface-subtle)]"
            >
              {lang && (
                <div className="border-b border-[var(--border-subtle)] bg-[var(--bg-surface-elevated)] px-3 py-1 font-mono text-[11px] text-[var(--text-secondary)]">
                  {lang}
                </div>
              )}
              <pre className="overflow-x-auto p-3 font-mono text-[12px] leading-relaxed text-[var(--text-primary)]">
                <code>{code}</code>
              </pre>
            </div>
          );
        }

        const lines = segment.split(/\r?\n/);
        return (
          <div key={segIdx} className="space-y-1.5">
            {lines.map((line, lineIdx) => {
              const trimmed = line.trim();
              if (!trimmed) {
                return null;
              }
              if (trimmed.startsWith("### ")) {
                return (
                  <h4
                    key={lineIdx}
                    className="pt-1 text-[14px] font-semibold text-[var(--text-primary)]"
                  >
                    {renderInlineFormatting(trimmed.slice(4))}
                  </h4>
                );
              }
              if (trimmed.startsWith("## ")) {
                return (
                  <h3
                    key={lineIdx}
                    className="pt-1 text-[15px] font-semibold text-[var(--text-primary)]"
                  >
                    {renderInlineFormatting(trimmed.slice(3))}
                  </h3>
                );
              }
              if (trimmed.startsWith("# ")) {
                return (
                  <h2
                    key={lineIdx}
                    className="pt-1 text-[16px] font-semibold text-[var(--text-primary)]"
                  >
                    {renderInlineFormatting(trimmed.slice(2))}
                  </h2>
                );
              }
              if (trimmed.startsWith("- ") || trimmed.startsWith("* ")) {
                return (
                  <div key={lineIdx} className="flex items-start gap-2 pl-2">
                    <span className="mt-1.5 h-1.5 w-1.5 shrink-0 rounded-full bg-[#8B5CF6]" />
                    <span>{renderInlineFormatting(trimmed.slice(2))}</span>
                  </div>
                );
              }
              return (
                <p key={lineIdx} className="whitespace-pre-wrap break-words">
                  {renderInlineFormatting(line)}
                </p>
              );
            })}
          </div>
        );
      })}
    </div>
  );
}
