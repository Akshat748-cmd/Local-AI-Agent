import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { ProjectDetailWorkspace } from "@/components/ProjectDetailWorkspace";

const project = {
  project_id: "proj-q",
  name: "Quality Co",
  website_url: "https://quality.example/",
  root_domain: "quality.example",
  description: null,
  is_own_site: true,
  status: "active",
  created_at: "2026-12-01T10:00:00Z",
  updated_at: "2026-12-01T10:00:00Z",
};

const crawl = {
  crawl_id: "crawl-q",
  project_id: "proj-q",
  seed_url: "https://quality.example/",
  root_domain: "quality.example",
  status: "completed",
  max_pages: 300,
  max_depth: 3,
  crawl_mode: "full",
  current_concurrency: 8,
  use_sitemap: true,
  sitemap_found: true,
  urls_discovered: 320,
  pages_crawled: 250,
  pages_failed: 0,
  pages_skipped: 0,
  pages_unchanged: 0,
  total_bytes_fetched: 4096,
  timings: {
    total_seconds: 40,
    wait_seconds: 0,
    fetch_seconds: 260,
    parse_seconds: 40,
    db_write_seconds: 0.7,
    pages_per_minute: 375,
    throttle_events: 0,
    http_429_count: 0,
    http_503_count: 0,
    workers: 8,
    post_process_seconds: 3.2,
  },
  summary: {
    emails: [],
    phones: [],
    addresses: [],
    social_profiles: [],
    important_pages: {},
    logo_url: null,
  },
  links_summary: {
    internal_links_total: 900,
    external_links_total: 40,
    targets_checked: 12,
    broken_links_count: 1,
    broken_links: [
      {
        url: "https://quality.example/old-page",
        http_status: 404,
        error: null,
        source_pages: ["https://quality.example/blog"],
      },
    ],
    orphan_pages_count: 1,
    orphan_pages: ["https://quality.example/lonely"],
    top_linked_pages: [
      { url: "https://quality.example/services", title: "Services", inlinks: 42 },
    ],
    pages_without_internal_links: ["https://quality.example/thanks"],
    coverage_note: "Based on 250 crawled pages.",
  },
  error: null,
  started_at: "2026-12-09T10:00:00Z",
  completed_at: "2026-12-09T10:00:40Z",
};

function makePage(i: number) {
  return {
    page_id: `page-${i}`,
    crawl_id: "crawl-q",
    project_id: "proj-q",
    requested_url: `https://quality.example/p${i}`,
    canonical_url: `https://quality.example/p${i}`,
    final_url: null,
    depth: 1,
    discovery_source: "sitemap",
    http_status: 200,
    fetch_status: "success",
    error: null,
    page_title: `Quality page ${i}`,
    meta_description: null,
    word_count: 500,
    main_word_count: 320,
    inlinks_count: 3,
    outlinks_count: 2,
    noindex: i === 0,
    nofollow: false,
    canonical_url_declared: null,
    language: "en",
    fetched_at: "2026-12-09T10:00:01Z",
  };
}

describe("ProjectDetailWorkspace crawl data quality UI", () => {
  afterEach(() => {
    vi.restoreAllMocks();
  });

  it("shows links summary, worker-second timings, pagination, search, exports and main-content toggle", async () => {
    const pageRequests: string[] = [];
    const detail = {
      ...makePage(0),
      page_text: "Menu Home Services Contact\nFull raw text with navigation",
      main_text: "Clean main content about quality work",
      extracted_data: null,
      seo_metrics: null,
      content_hash: "h",
      robots_meta: "noindex, follow",
      images: [
        {
          src: "https://quality.example/img/case.jpg",
          alt: "Case study screen",
          width: 800,
          height: 600,
          in_main_content: true,
          is_logo: false,
          source_page_type: "case_studies",
        },
      ],
    };

    vi.spyOn(globalThis, "fetch").mockImplementation((input, init) => {
      const url = String(input);
      const method = init?.method ?? "GET";
      if (url.endsWith("/api/projects/proj-q") && method === "GET") {
        return Promise.resolve(new Response(JSON.stringify(project), { status: 200 }));
      }
      if (url.endsWith("/api/projects/proj-q/crawls") && method === "GET") {
        return Promise.resolve(new Response(JSON.stringify({ crawls: [crawl] }), { status: 200 }));
      }
      if (url.includes("/api/projects/proj-q/crawls/crawl-q/pages")) {
        pageRequests.push(url);
        const params = new URL(url).searchParams;
        const offset = Number(params.get("offset") ?? "0");
        const q = params.get("q");
        if (q) {
          return Promise.resolve(
            new Response(JSON.stringify({ pages: [makePage(7)], total: 1 }), { status: 200 })
          );
        }
        const count = offset === 0 ? 100 : 50;
        const pages = Array.from({ length: count }, (_, k) => makePage(offset + k));
        return Promise.resolve(
          new Response(JSON.stringify({ pages, total: 150, limit: 100, offset }), { status: 200 })
        );
      }
      if (url.endsWith("/api/projects/proj-q/pages/page-0")) {
        return Promise.resolve(new Response(JSON.stringify(detail), { status: 200 }));
      }
      return Promise.resolve(new Response("{}", { status: 404 }));
    });

    render(<ProjectDetailWorkspace projectId="proj-q" />);
    expect(await screen.findByText("Quality Co")).toBeTruthy();

    // Timings are labelled as worker-seconds
    expect(await screen.findByText(/worker-seconds \(summed across 8 workers\)/)).toBeTruthy();
    expect(screen.getByText("Total (wall-clock):")).toBeTruthy();

    // Links section
    const linksSection = screen.getByRole("region", { name: "Links" });
    expect(within(linksSection).getByText("https://quality.example/old-page")).toBeTruthy();
    expect(within(linksSection).getByText("404")).toBeTruthy();
    expect(within(linksSection).getByText("https://quality.example/lonely")).toBeTruthy();
    expect(within(linksSection).getByText("Services")).toBeTruthy();

    // Pagination
    expect(await screen.findByText(/Page 1 of 2/)).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "Next page" }));
    expect(await screen.findByText(/Page 2 of 2/)).toBeTruthy();
    expect(pageRequests.some((u) => u.includes("offset=100"))).toBe(true);

    // Export links
    const csvLinks = screen.getAllByText("csv") as HTMLAnchorElement[];
    expect(csvLinks[0].getAttribute("href")).toContain(
      "/api/projects/proj-q/crawls/crawl-q/export?format=csv&what=pages"
    );

    // Search (debounced) resets to the first page
    fireEvent.change(screen.getByLabelText("Search pages by URL or title"), {
      target: { value: "p7" },
    });
    await waitFor(() => {
      expect(pageRequests.some((u) => u.includes("q=p7") && u.includes("offset=0"))).toBe(true);
    });
    expect(await screen.findByText("Quality page 7")).toBeTruthy();

    // Page detail: main content by default, toggle to full text, images
    fireEvent.change(screen.getByLabelText("Search pages by URL or title"), {
      target: { value: "" },
    });
    fireEvent.click(await screen.findByText("Quality page 0"));
    expect(await screen.findByText("Clean main content about quality work")).toBeTruthy();
    expect(screen.getByAltText("Case study screen")).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "Full text" }));
    expect(screen.getByText(/Full raw text with navigation/)).toBeTruthy();
  });
});
