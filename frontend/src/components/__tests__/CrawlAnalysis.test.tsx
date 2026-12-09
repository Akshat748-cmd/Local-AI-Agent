import { fireEvent, render, screen, within } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { CrawlAnalysisPanel } from "@/components/CrawlAnalysisPanel";

const brandKit = {
  logo_url: "https://acme.example/logo.svg",
  favicon_url: "https://acme.example/favicon.png",
  apple_touch_icon_url: null,
  theme_color: "#0a66c2",
  brand_colours: [
    { hex: "#0a66c2", count: 12, score: 27, found_in: ["style_block", "theme_color"] },
    { hex: "#e85d24", count: 4, score: 4, found_in: ["style_attr"] },
  ],
  neutral_colours: [{ hex: "#222222", count: 9, score: 9, found_in: ["style_block"] }],
  fonts: [
    { family: "Poppins", count: 5, google_font: true },
    { family: "Inter", count: 2, google_font: false },
  ],
  pages_analyzed: 10,
  pages_with_inline_styles: 8,
  confidence_note: "Colours and fonts came from inline <style> blocks only; external CSS files were not read.",
};

const tech = {
  detections: [
    { name: "WordPress", category: "cms", evidence: "WordPress 6.4", evidence_source: "meta_generator", pages: ["https://acme.example/"], ids: [] },
    { name: "Google Analytics 4", category: "analytics", evidence: "gtag/js?id=G-TEST12345", evidence_source: "script_src", pages: ["https://acme.example/"], ids: ["G-TEST12345"] },
  ],
  insights: [{ level: "high", text: "No Meta Pixel: Instagram/Facebook ads cannot retarget website visitors or track conversions." }],
  pages_analyzed: 10,
  note: "Detected from page HTML only.",
};

const keywords = {
  site_keywords: [
    { phrase: "dental implants", key: "dental implant", score: 100, pages_count: 3, pages: [], found_in: ["title", "h1"], search_volume: null },
    { phrase: "teeth whitening", key: "teeth whitening", score: 80, pages_count: 5, pages: [], found_in: ["title"], search_volume: null },
  ],
  page_keywords: [
    { url: "https://acme.example/implants", title: "Dental Implants", keywords: [{ phrase: "implant cost", score: 2, search_volume: null }], primary_keyword: "dental implants" },
  ],
  topics: [{ name: "dental implants", keywords: ["dental implants", "implant cost"], pages_count: 3, pages: [] }],
  local_terms: [{ phrase: "dentist jaipur", place: "jaipur", pages_count: 2 }],
  cannibalisation: [{ keyword: "dental implants", pages: ["https://acme.example/a", "https://acme.example/b"] }],
  pages_analyzed: 10,
  search_volume_connected: false,
  search_volume_note: "Search volume not connected.",
};

describe("CrawlAnalysisPanel", () => {
  afterEach(() => vi.restoreAllMocks());

  it("renders colour swatches, tech chips and the sortable keyword table", async () => {
    vi.spyOn(globalThis, "fetch").mockImplementation((input) => {
      const url = String(input);
      const body = url.endsWith("/brand-kit") ? brandKit : url.endsWith("/tech") ? tech : url.endsWith("/keywords") ? keywords : {};
      return Promise.resolve(new Response(JSON.stringify(body), { status: 200 }));
    });

    render(<CrawlAnalysisPanel projectId="p1" crawlId="c1" crawlStatus="completed" />);

    // Brand kit
    expect(await screen.findByRole("button", { name: "Copy colour #0a66c2" })).toBeTruthy();
    expect(screen.getByRole("button", { name: "Copy colour #e85d24" })).toBeTruthy();
    expect(screen.getByText("Poppins")).toBeTruthy();
    expect(screen.getByAltText("Site logo")).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "Copy colour #0a66c2" }));

    // Tech
    fireEvent.click(screen.getByRole("tab", { name: /Tech/ }));
    expect(screen.getByText("WordPress")).toBeTruthy();
    expect(screen.getByText("Google Analytics 4")).toBeTruthy();
    expect(screen.getByText("(G-TEST12345)")).toBeTruthy();
    expect(screen.getByText(/No Meta Pixel/)).toBeTruthy();

    // Keywords
    fireEvent.click(screen.getByRole("tab", { name: /Keywords/ }));
    expect(screen.getByText("Search volume: not connected yet")).toBeTruthy();
    const table = screen.getByRole("table", { name: "Site keywords" });
    let rows = within(table).getAllByRole("row");
    expect(rows[1].textContent).toContain("dental implants");
    fireEvent.click(within(table).getByRole("button", { name: "Pages" }));
    rows = within(table).getAllByRole("row");
    expect(rows[1].textContent).toContain("teeth whitening");
    expect(screen.getByText(/Keyword cannibalisation/)).toBeTruthy();
    expect(screen.getByText(/dentist jaipur/)).toBeTruthy();
  });

  it("waits while the crawl is running", () => {
    const spy = vi.spyOn(globalThis, "fetch");
    render(<CrawlAnalysisPanel projectId="p1" crawlId="c1" crawlStatus="running" />);
    expect(screen.getByText("Analysis appears when the crawl finishes.")).toBeTruthy();
    expect(spy).not.toHaveBeenCalled();
  });
});
