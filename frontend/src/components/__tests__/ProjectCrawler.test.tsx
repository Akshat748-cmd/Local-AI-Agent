import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { ProjectDetailWorkspace } from "@/components/ProjectDetailWorkspace";

describe("ProjectDetailWorkspace Crawler UI", () => {
  afterEach(() => {
    vi.restoreAllMocks();
  });

  it("starts a crawl, renders the live progress panel, and renders the pages table and detail panel", async () => {
    const project = {
      project_id: "proj-1",
      name: "Acme Software",
      website_url: "https://acme.example/",
      root_domain: "acme.example",
      description: "Cloud analytics",
      is_own_site: false,
      status: "active",
      created_at: "2026-12-01T10:00:00Z",
      updated_at: "2026-12-01T10:00:00Z",
    };

    let currentProject = { ...project };

    const completedCrawl = {
      crawl_id: "crawl-1",
      project_id: "proj-1",
      seed_url: "https://acme.example/",
      root_domain: "acme.example",
      status: "completed",
      max_pages: 25,
      max_depth: 3,
      crawl_mode: "full",
      current_concurrency: 8,
      use_sitemap: true,
      sitemap_found: true,
      urls_discovered: 4,
      pages_crawled: 2,
      pages_failed: 1,
      pages_skipped: 1,
      pages_unchanged: 0,
      total_bytes_fetched: 4096,
      timings: {
        total_seconds: 1.5,
        wait_seconds: 0.0,
        fetch_seconds: 1.1,
        parse_seconds: 0.3,
        db_write_seconds: 0.05,
        pages_per_minute: 80.0,
        throttle_events: 0,
        http_429_count: 0,
        http_503_count: 0,
      },
      summary: {
        emails: [
          {
            value: "hello@acme.example",
            label: "Contact",
            source_url: "https://acme.example/contact",
          },
        ],
        phones: [],
        addresses: [],
        social_profiles: [
          {
            platform: "linkedin",
            url: "https://www.linkedin.com/company/acme",
            source_url: "https://acme.example/",
          },
        ],
        important_pages: {
          home: [
            {
              page_type: "home",
              url: "https://acme.example/",
              title: "Acme Home",
            },
          ],
        },
        logo_url: "https://acme.example/logo.png",
      },
      error: null,
      started_at: "2026-12-09T10:00:00Z",
      completed_at: "2026-12-09T10:00:05Z",
    };

    const pagesList = [
      {
        page_id: "page-1",
        crawl_id: "crawl-1",
        project_id: "proj-1",
        requested_url: "https://acme.example/",
        canonical_url: "https://acme.example/",
        final_url: "https://acme.example/",
        depth: 0,
        discovery_source: "seed",
        http_status: 200,
        fetch_status: "success",
        error: null,
        page_title: "Acme Home",
        meta_description: "Acme desc",
        word_count: 142,
        language: "en",
        fetched_at: "2026-12-09T10:00:01Z",
      },
    ];

    const pageDetail = {
      ...pagesList[0],
      page_text: "Acme builds local-first marketing automation.",
      extracted_data: null,
      seo_metrics: null,
      content_hash: "abc123",
    };

    let crawlsState: typeof completedCrawl[] = [];

    const fetchSpy = vi.spyOn(globalThis, "fetch").mockImplementation((input, init) => {
      const url = String(input);
      const method = init?.method ?? "GET";

      if (url.endsWith("/api/projects/proj-1") && method === "GET") {
        return Promise.resolve(new Response(JSON.stringify(currentProject), { status: 200 }));
      }
      if (url.endsWith("/api/projects/proj-1") && method === "PATCH") {
        const body = JSON.parse(String(init?.body ?? "{}"));
        currentProject = { ...currentProject, ...body };
        return Promise.resolve(new Response(JSON.stringify(currentProject), { status: 200 }));
      }
      if (url.endsWith("/api/projects/proj-1/crawls") && method === "GET") {
        return Promise.resolve(
          new Response(JSON.stringify({ crawls: crawlsState }), { status: 200 })
        );
      }
      if (url.endsWith("/api/projects/proj-1/crawls") && method === "POST") {
        crawlsState = [completedCrawl];
        return Promise.resolve(
          new Response(JSON.stringify(completedCrawl), { status: 202 })
        );
      }
      if (url.includes("/api/projects/proj-1/crawls/crawl-1/pages") && method === "GET") {
        return Promise.resolve(
          new Response(
            JSON.stringify({ pages: pagesList, total: pagesList.length }),
            { status: 200 }
          )
        );
      }
      if (url.endsWith("/api/projects/proj-1/pages/page-1") && method === "GET") {
        return Promise.resolve(
          new Response(JSON.stringify(pageDetail), { status: 200 })
        );
      }
      return Promise.resolve(new Response("{}", { status: 404 }));
    });

    render(<ProjectDetailWorkspace projectId="proj-1" />);

    expect(await screen.findByText("Acme Software")).toBeTruthy();

    // Toggle Own site on project
    const ownSiteCheckbox = screen.getByLabelText(/Own site/i);
    fireEvent.click(ownSiteCheckbox);
    await waitFor(() => {
      expect(fetchSpy).toHaveBeenCalledWith(
        expect.stringContaining("/api/projects/proj-1"),
        expect.objectContaining({
          method: "PATCH",
          body: JSON.stringify({ is_own_site: true }),
        })
      );
    });

    // Setting max pages > 50 displays large crawl warning
    const maxPagesInput = screen.getByLabelText(/Max pages/i);
    fireEvent.change(maxPagesInput, { target: { value: "100" } });
    expect(screen.getByText("Large crawls can take several minutes")).toBeTruthy();
    fireEvent.change(maxPagesInput, { target: { value: "25" } });

    // Select Changed pages only crawl mode
    const modeSelect = screen.getByLabelText("Crawl mode");
    fireEvent.change(modeSelect, { target: { value: "changed_only" } });

    // Start crawl
    fireEvent.click(screen.getByRole("button", { name: /Crawl website/i }));

    // Progress panel renders counters, concurrency, speed, timings breakdown, and summary
    expect(await screen.findByText("2 / 25")).toBeTruthy();
    expect(screen.getByText("8 workers")).toBeTruthy();
    expect(screen.getByText("80.0 pages/min")).toBeTruthy();
    expect(screen.getByText("Timings breakdown")).toBeTruthy();
    expect(screen.getByText(/hello@acme\.example/)).toBeTruthy();
    expect(screen.getByText("https://acme.example/logo.png")).toBeTruthy();

    // Pages table renders crawled page
    expect(await screen.findByText("Acme Home")).toBeTruthy();
    expect(screen.getByText("142")).toBeTruthy();

    // Click page row -> opens page detail panel
    fireEvent.click(screen.getByText("Acme Home"));
    expect(
      await screen.findByText("Acme builds local-first marketing automation.")
    ).toBeTruthy();

    await waitFor(() => {
      expect(fetchSpy).toHaveBeenCalledWith(
        expect.stringContaining("/api/projects/proj-1/crawls"),
        expect.objectContaining({
          method: "POST",
          body: JSON.stringify({ max_pages: 25, max_depth: 3, mode: "changed_only" }),
        })
      );
    });
  });
});
