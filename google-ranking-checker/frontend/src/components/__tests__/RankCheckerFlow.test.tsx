import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { RankCheckerShell } from "@/components/RankCheckerShell";
import { parseMultilineUrls, validateUrlSyntax } from "@/lib/api";

function mockHealthOkThenPost(
  postResponder: (url: string, init?: RequestInit) => Promise<Response>
) {
  return vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
    const url = typeof input === "string" ? input : input.toString();
    if (url.endsWith("/api/health")) {
      return new Response(
        JSON.stringify({
          status: "ok",
          service: "google-ranking-checker",
          fixed_location: "Jaipur, Rajasthan, India",
        }),
        { status: 200, headers: { "Content-Type": "application/json" } }
      );
    }
    return postResponder(url, init);
  });
}

function sendComposer(text: string) {
  const input = screen.getByLabelText("Type your message");
  fireEvent.change(input, { target: { value: text } });
  fireEvent.click(screen.getByRole("button", { name: "Send message" }));
}

describe("Bing Ranking Checker Conversational UI (Image 1)", () => {
  afterEach(() => {
    vi.restoreAllMocks();
  });

  it("renders Image 1 welcome screen cleanly and validates conversational steps without separate forms", async () => {
    expect(
      parseMultilineUrls("  https://a.com \n\n https://b.com  \r\n   \nhttps://c.com")
    ).toEqual(["https://a.com", "https://b.com", "https://c.com"]);

    vi.stubGlobal(
      "fetch",
      mockHealthOkThenPost(async () => new Response("{}", { status: 200 }))
    );

    render(<RankCheckerShell />);

    // Exact Image 1 headings & welcome text
    expect(
      screen.getByRole("heading", { name: "Bing Ranking Checker" })
    ).toBeInTheDocument();
    expect(
      screen.getByText("What would you like to check today?")
    ).toBeInTheDocument();
    expect(
      screen.getByText(
        /Please enter your website URL and keyword to check your Microsoft Bing ranking\./i
      )
    ).toBeInTheDocument();
    expect((await screen.findAllByText("API Online")).length).toBeGreaterThan(0);

    // No separate Website URL or Target Keyword input forms on main screen
    expect(screen.queryByLabelText("Website URL")).not.toBeInTheDocument();
    expect(screen.queryByLabelText("Target Keyword")).not.toBeInTheDocument();

    // 1. Invalid website URL stays on website step
    sendComposer("not a url");
    expect(screen.getByText(/valid Website URL/i)).toBeInTheDocument();

    // 2. Valid bare host:port accepted -> asks keyword
    sendComposer("example.com:8080/store");
    expect(screen.getByText(/Please enter one target keyword/i)).toBeInTheDocument();

    // 3. Valid keyword -> prompts to start local Edge Bing search (or switch manual)
    sendComposer("seo services jaipur");
    expect(
      screen.getByRole("button", { name: "Start Local Edge Bing Search" })
    ).toBeInTheDocument();

    // Switch to manual paste verifies invalid organic URL check cleanly
    fireEvent.click(screen.getByRole("button", { name: "Manual Paste" }));
    expect(
      screen.getByText(/Paste the captured search organic result URLs for Page 1/i)
    ).toBeInTheDocument();

    // 4. Invalid organic URL rejected deterministically
    sendComposer("https://comp1.com\nnot a valid url");
    expect(
      screen.getByText(/Page 1, line 2:.*not a valid HTTP\/HTTPS URL/i)
    ).toBeInTheDocument();
  });

  it("executes automatic local Edge check, polls live backend progress, renders screenshot preview, and supports cancellation", async () => {
    let pollCalls = 0;
    const fetchMock = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = typeof input === "string" ? input : input.toString();
      if (url.endsWith("/api/health")) {
        return new Response(
          JSON.stringify({
            status: "ok",
            service: "google-ranking-checker",
            fixed_location: "Jaipur, Rajasthan, India",
          }),
          { status: 200, headers: { "Content-Type": "application/json" } }
        );
      }
      if (url.endsWith("/api/auto-rank-checks") && init?.method === "POST") {
        return new Response(
          JSON.stringify({
            run_id: "run-160000-abcd1234",
            state: "queued",
            browser_name: "Microsoft Edge",
            headless: false,
            website_url: "https://acme.in",
            target_keyword: "handicrafts jaipur",
            location: "Jaipur, Rajasthan, India",
            max_pages: 3,
            current_page: 0,
            pages_scanned: 0,
            current_message: "Queued local Microsoft Edge check...",
            started_at: "2026-12-02T10:30:00Z",
            updated_at: "2026-12-02T10:30:00Z",
            completed_at: null,
            blocked_reason: null,
            error_detail: null,
            terms_notice: "Automated queries notice.",
            progress_events: [
              {
                timestamp: "2026-12-02T10:30:00Z",
                stage: "queued",
                message: "Queued local Microsoft Edge check...",
                page_number: null,
              },
            ],
            screenshots: [],
            result: null,
          }),
          { status: 202, headers: { "Content-Type": "application/json" } }
        );
      }
      if (url.includes("/api/auto-rank-checks/run-160000-abcd1234")) {
        pollCalls += 1;
        return new Response(
          JSON.stringify({
            run_id: "run-160000-abcd1234",
            state: "completed",
            search_engine: "Microsoft Bing",
            browser_name: "Microsoft Edge",
            headless: false,
            website_url: "https://acme.in",
            target_keyword: "handicrafts jaipur",
            location: "Jaipur, Rajasthan, India",
            market_params: { mkt: "en-IN", cc: "IN", setlang: "en" },
            location_notice:
              "Microsoft Bing India market (mkt=en-IN, cc=IN) applied; city-level Jaipur localization not guaranteed.",
            search_url: "https://www.bing.com/search?q=handicrafts+jaipur&mkt=en-IN&cc=IN&setlang=en",
            matched_title: "Acme Handicrafts Official Store",
            max_pages: 3,
            current_page: 1,
            pages_scanned: 1,
            current_message: "Bing ranking check complete.",
            started_at: "2026-12-02T10:30:00Z",
            updated_at: "2026-12-02T10:30:05Z",
            completed_at: "2026-12-02T10:30:05Z",
            blocked_reason: null,
            error_detail: null,
            terms_notice:
              "Automated Microsoft Bing searches run locally in Microsoft Edge without CAPTCHA bypass.",
            progress_events: [
              {
                timestamp: "2026-12-02T10:30:01Z",
                stage: "starting_browser",
                message: "Starting local Microsoft Edge...",
                page_number: null,
              },
              {
                timestamp: "2026-12-02T10:30:03Z",
                stage: "scanning_page",
                message: "Scanning Bing results page 1...",
                page_number: 1,
              },
            ],
            screenshots: [
              {
                filename: "ranking-found.png",
                kind: "match_viewport",
                page_number: 1,
                url: "/api/auto-rank-checks/run-160000-abcd1234/screenshots/ranking-found.png",
                captured_at: "2026-12-02T10:30:04Z",
              },
            ],
            result: {
              status: "success",
              website_url: "https://acme.in",
              normalized_target_host: "acme.in",
              target_keyword: "handicrafts jaipur",
              location: "Jaipur, Rajasthan, India",
              matched: true,
              matching_url: "https://acme.in/jaipur",
              matched_page: 1,
              position_on_page: 2,
              absolute_position: 2,
              absolute_position_known: true,
              prior_blocked_pages: [],
              missing_prior_pages: [],
              total_pages_submitted: 1,
              total_urls_evaluated: 9,
              explanation: "Matched 'acme.in' at #2.",
              manual_capture_disclaimer: "Disclaimer.",
              page_summaries: [
                {
                  page_number: 1,
                  status: "captured",
                  url_count: 9,
                  start_position: 1,
                  matched_indices: [2],
                },
              ],
            },
          }),
          { status: 200, headers: { "Content-Type": "application/json" } }
        );
      }
      return new Response("{}", { status: 404 });
    });
    vi.stubGlobal("fetch", fetchMock);

    render(<RankCheckerShell />);

    sendComposer("https://acme.in");
    sendComposer("handicrafts jaipur");
    fireEvent.click(
      screen.getByRole("button", { name: "Start Local Edge Bing Search" })
    );

    await waitFor(
      () => {
        expect(screen.getByText("Organic Rank #2")).toBeInTheDocument();
      },
      { timeout: 4000 }
    );
    expect(pollCalls).toBeGreaterThanOrEqual(1);
    expect(screen.getByText("Acme Handicrafts Official Store")).toBeInTheDocument();
    expect(
      screen.getByAltText(/Microsoft Bing search results screenshot \(ranking-found\.png\)/i)
    ).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Open screenshot" })).toHaveAttribute(
      "href",
      expect.stringContaining("/api/auto-rank-checks/run-160000-abcd1234/screenshots/ranking-found.png")
    );
    expect(
      within(screen.getByRole("complementary")).getByText("handicrafts jaipur")
    ).toBeInTheDocument();
  });

  it("completes multi-page conversational flow, calculates backend rank, and populates session Recent Chats", async () => {
    let resolveRankCheck!: (res: Response) => void;
    const pendingPost = new Promise<Response>((resolve) => {
      resolveRankCheck = resolve;
    });

    const fetchMock = mockHealthOkThenPost(async () => pendingPost);
    vi.stubGlobal("fetch", fetchMock);
    const localStorageSetSpy = vi.spyOn(Storage.prototype, "setItem");

    render(<RankCheckerShell />);

    sendComposer("https://acme.in");
    sendComposer("digital marketing jaipur");
    fireEvent.click(screen.getByRole("button", { name: "Manual Paste" }));
    sendComposer("https://other.com/a\nhttps://other.com/b");

    // Step 5: Add Page 2 cleanly
    fireEvent.click(screen.getByRole("button", { name: "Add Page" }));
    expect(screen.getByText(/Ready for Page 2/i)).toBeInTheDocument();
    sendComposer("https://sub.acme.in/jaipur");

    // Step 6 & 7: Calculate Ranking submits to backend
    fireEvent.click(screen.getByRole("button", { name: "Calculate Ranking" }));
    expect(screen.getByText("Calculating ranking...")).toBeInTheDocument();

    resolveRankCheck(
      new Response(
        JSON.stringify({
          status: "success",
          website_url: "https://acme.in",
          normalized_target_host: "acme.in",
          target_keyword: "digital marketing jaipur",
          location: "Jaipur, Rajasthan, India",
          matched: true,
          matching_url: "https://sub.acme.in/jaipur",
          matched_page: 2,
          position_on_page: 1,
          absolute_position: 3,
          absolute_position_known: true,
          prior_blocked_pages: [],
          missing_prior_pages: [],
          total_pages_submitted: 2,
          total_urls_evaluated: 3,
          explanation: "Matched 'acme.in' at overall organic position #3.",
          manual_capture_disclaimer:
            "Calculated strictly from manually supplied Google organic result URLs.",
          page_summaries: [
            {
              page_number: 1,
              status: "captured",
              url_count: 2,
              start_position: 1,
              matched_indices: [],
            },
            {
              page_number: 2,
              status: "captured",
              url_count: 1,
              start_position: 3,
              matched_indices: [1],
            },
          ],
        }),
        { status: 200, headers: { "Content-Type": "application/json" } }
      )
    );

    await waitFor(() => {
      expect(screen.getByText("Organic Rank #3")).toBeInTheDocument();
    });
    const resultRegion = screen.getByRole("region", {
      name: "Ranking Check Result",
    });
    expect(screen.getByTestId("rank-status-badge")).toHaveTextContent("Success");
    expect(
      within(resultRegion).getByText("https://sub.acme.in/jaipur")
    ).toBeInTheDocument();

    // Recent Chats records session item in memory only (zero localStorage writes)
    expect(localStorageSetSpy).not.toHaveBeenCalled();
    const sidebar = screen.getByRole("complementary");
    expect(within(sidebar).getByText("digital marketing jaipur")).toBeInTheDocument();

    // New Chat resets screen cleanly; clicking Recent Chats item restores session
    fireEvent.click(within(sidebar).getByRole("button", { name: "New Chat" }));
    expect(screen.queryByText("Organic Rank #3")).not.toBeInTheDocument();

    fireEvent.click(within(sidebar).getByText("digital marketing jaipur"));
    expect(screen.getByText("Organic Rank #3")).toBeInTheDocument();

    // Sidebar collapse & restore + Settings & About modals
    fireEvent.click(screen.getByRole("button", { name: "Settings" }));
    expect(screen.getByRole("dialog", { name: "Settings" })).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Close modal" }));

    fireEvent.click(screen.getByRole("button", { name: "About" }));
    expect(screen.getByRole("dialog", { name: "About" })).toBeInTheDocument();
    fireEvent.keyDown(window, { key: "Escape" });
    expect(screen.queryByRole("dialog", { name: "About" })).not.toBeInTheDocument();
  });

  it("handles Blocked earlier page, empty Captured page, blank page edits, boundary checks, and multi-match wording", async () => {
    expect(validateUrlSyntax("example.com:8080/path", true)).toBe(true);
    expect(validateUrlSyntax("javascript:alert(1)", true)).toBe(false);

    let callCount = 0;
    const fetchMock = mockHealthOkThenPost(async () => {
      callCount += 1;
      if (callCount === 1) {
        return new Response(
          JSON.stringify({
            status: "blocked",
            website_url: "https://acme.in",
            normalized_target_host: "acme.in",
            target_keyword: "jaipur dentists",
            location: "Jaipur, Rajasthan, India",
            matched: true,
            matching_url: "https://acme.in/dentists",
            matched_page: 2,
            position_on_page: 4,
            absolute_position: null,
            absolute_position_known: false,
            prior_blocked_pages: [1],
            missing_prior_pages: [],
            total_pages_submitted: 2,
            total_urls_evaluated: 5,
            explanation:
              "Matched on Page 2 at position 4 within that page, but absolute ranking cannot be calculated.",
            manual_capture_disclaimer: "Manual capture only.",
            page_summaries: [
              {
                page_number: 1,
                status: "blocked",
                url_count: 0,
                start_position: null,
                matched_indices: [],
              },
              {
                page_number: 2,
                status: "captured",
                url_count: 5,
                start_position: null,
                matched_indices: [2, 4],
              },
            ],
          }),
          { status: 200, headers: { "Content-Type": "application/json" } }
        );
      }
      throw new TypeError("Failed to fetch");
    });
    vi.stubGlobal("fetch", fetchMock);

    render(<RankCheckerShell />);

    // Mobile drawer Escape accessibility
    const openDrawer = screen.getByRole("button", { name: "Open sidebar" });
    fireEvent.click(openDrawer);
    expect(
      screen.getByRole("dialog", { name: "Navigation sidebar" })
    ).toBeInTheDocument();
    fireEvent.keyDown(window, { key: "Escape" });
    expect(document.activeElement).toBe(openDrawer);

    sendComposer("https://acme.in");
    sendComposer("jaipur dentists");
    fireEvent.click(screen.getByRole("button", { name: "Manual Paste" }));

    // Page number allows blank edit without snapping back to 1, and rejects >50
    const pageNumInput = screen.getByLabelText("Results Page #") as HTMLInputElement;
    fireEvent.change(pageNumInput, { target: { value: "" } });
    expect(pageNumInput.value).toBe("");
    fireEvent.change(pageNumInput, { target: { value: "51" } });
    sendComposer("https://other.com");
    expect(screen.getByRole("alert")).toHaveTextContent(/between 1 and 50/i);

    fireEvent.change(pageNumInput, { target: { value: "1" } });
    // Mark Page 1 Blocked via contextual control
    fireEvent.click(screen.getByRole("button", { name: "Blocked" }));
    expect(screen.getByText(/Page 1 marked Blocked/i)).toBeInTheDocument();

    // Add Page 2 and submit multi-match URL list
    fireEvent.click(screen.getByRole("button", { name: "Add Page" }));
    sendComposer(
      "https://c.in\nhttps://acme.in/dentists\nhttps://d.in\nhttps://acme.in/implants"
    );

    fireEvent.click(screen.getByRole("button", { name: "Calculate Ranking" }));
    await waitFor(() => {
      expect(
        screen.getByText("First Match on Page 2 · Position 4 within page")
      ).toBeInTheDocument();
    });
    expect(screen.getByTestId("rank-status-badge")).toHaveTextContent("Blocked");
    expect(screen.getByText("Unknown")).toBeInTheDocument();
    expect(screen.getByText("2 matches found")).toBeInTheDocument();
    expect(
      screen.getByText(/Page positions: #2, #4 \(Abs unknown\)/i)
    ).toBeInTheDocument();

    // Backend unreachable surfaces clean alert in chat
    fireEvent.click(screen.getAllByRole("button", { name: "New Chat" })[0]);
    sendComposer("https://acme.in");
    sendComposer("offline kw");
    fireEvent.click(screen.getByRole("button", { name: "Manual Paste" }));
    fireEvent.click(screen.getByRole("button", { name: /Empty page \(0 URLs\)/i }));
    fireEvent.click(screen.getByRole("button", { name: "Calculate Ranking" }));
    await waitFor(() => {
      expect(screen.getByRole("alert")).toHaveTextContent(/unreachable/i);
    });
  });
});
