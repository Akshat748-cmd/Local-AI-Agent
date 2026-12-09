import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { WebsiteAnalyzerWorkspace } from "@/components/WebsiteAnalyzerWorkspace";

describe("WebsiteAnalyzerWorkspace MVP Flow", () => {
  afterEach(() => {
    vi.restoreAllMocks();
  });

  it("enforces URL plan -> approval -> execution -> structured 9-section report", async () => {
    const basePlan = {
      task_id: "t-web-1",
      plan_version: 1,
      plan_hash: "hash-web-1",
      user_instruction: "Analyze website URL: https://example.com",
      objective: "Fetch and analyze website: https://example.com",
      steps: [
        {
          step_number: 1,
          title: "Fetch public website HTML",
          description: "Fetch URL",
          tool_name: "web.fetch_page",
          arguments: { url: "https://example.com" },
          risk_level: "medium" as const,
        },
      ],
      required_tools: [],
      missing_information: [],
      clarification_questions: [],
      risk_classification: "medium" as const,
      status: "AWAITING_APPROVAL" as const,
      approval_status: "PENDING" as const,
      created_at: "2026-12-01T12:00:00Z",
      updated_at: "2026-12-01T12:00:00Z",
      decision_comment: null,
    };

    const reportPayload = {
      analysis_id: "an-1",
      task_id: "t-web-1",
      requested_url: "https://example.com",
      final_url: "https://example.com",
      http_status: 200,
      model_used: "qwen3:1.7b",
      extraction_completeness: "complete" as const,
      ai_analysis_status: "completed" as const,
      ai_error: null,
      analysis_partial: false,
      truncation_disclosure: "Single-page fetch analysis only.",
      created_at: "2026-12-01T12:01:00Z",
      extracted_data: {
        requested_url: "https://example.com",
        final_url: "https://example.com",
        http_status: 200,
        page_title: "Example Domain",
        meta_description: null,
        meta_keywords: [],
        canonical_url: null,
        og_title: null,
        og_description: null,
        headings: { h1: ["Example Domain"], h2: [], h3: [] },
        readable_text: "This domain is for use in illustrative examples.",
        navigation_links: [],
        internal_links: [],
        external_links: [],
        image_alts: [],
        technology_indicators: [],
        extraction_truncated: false,
        raw_char_count: 46,
        extracted_at: "2026-12-01T12:01:00Z",
        content_length: 1200,
        untrusted_data_notice: "Untrusted external data",
      },
      seo_metrics: {
        seo_title: "Example Domain",
        meta_description: null,
        canonical_url: null,
        h1_headings: ["Example Domain"],
        h2_headings: [],
        h3_headings: [],
        h1_count: 1,
        h2_count: 0,
        h3_count: 0,
        missing_title: false,
        missing_description: true,
        missing_h1: false,
        multiple_h1: false,
        image_alt_count: 0,
      },
      ai_analysis: {
        website_identity: {
          website_name: {
            finding: "Example Domain",
            evidence: "Example Domain",
            confidence: "high" as const,
            basis: "observed" as const,
          },
          organization_or_brand: null,
          website_category: null,
          primary_purpose: null,
          target_audience: null,
        },
        products_and_services: {
          products: [],
          services: [],
          main_offerings: [],
          pricing_info: [],
        },
        company_information: {
          about: null,
          contact_info: [],
          address: [],
          social_links: [],
        },
        website_structure: {
          main_navigation: [],
          important_internal_pages: [],
          main_content_sections: [],
        },
        seo_observations: [],
        technology_and_integrations: {
          confirmed_evidence: [],
          possible_indicators: [],
        },
        overall_analysis: {
          short_summary: {
            finding: "Minimal illustrative domain page.",
            evidence: "illustrative examples",
            confidence: "high" as const,
            basis: "observed" as const,
          },
          main_strengths: [],
          missing_or_unclear: [],
          key_observations: [],
        },
        scope_disclosure: "Single-page fetch analysis only.",
      },
    };

    vi.spyOn(globalThis, "fetch").mockImplementation((input, init) => {
      const url = String(input);
      if (url.endsWith("/api/website-analyzer/analyses")) {
        return Promise.resolve(new Response(JSON.stringify({ analyses: [] }), { status: 200 }));
      }
      if (url.endsWith("/api/website-analyzer/plan") && init?.method === "POST") {
        return Promise.resolve(
          new Response(
            JSON.stringify({ plan: basePlan, events: [], execution_eligible: false }),
            { status: 201 }
          )
        );
      }
      if (url.endsWith("/api/tasks/t-web-1/approve")) {
        return Promise.resolve(
          new Response(
            JSON.stringify({
              plan: { ...basePlan, status: "APPROVED", approval_status: "APPROVED" },
              events: [],
              execution_eligible: true,
            }),
            { status: 200 }
          )
        );
      }
      if (url.endsWith("/api/website-analyzer/tasks/t-web-1/execute")) {
        return Promise.resolve(
          new Response(
            JSON.stringify({
              task_detail: {
                plan: { ...basePlan, status: "COMPLETED", approval_status: "APPROVED" },
                events: [],
                execution_eligible: false,
              },
              report: reportPayload,
            }),
            { status: 200 }
          )
        );
      }
      return Promise.resolve(new Response("{}", { status: 404 }));
    });

    render(<WebsiteAnalyzerWorkspace />);

    fireEvent.change(screen.getByLabelText("Website URL"), {
      target: { value: "https://example.com" },
    });
    fireEvent.click(screen.getByRole("button", { name: /Analyze Website/i }));

    const approveBtn = await screen.findByRole("button", { name: /Approve v1/i });
    expect(screen.queryByRole("button", { name: /Execute Approved Task/i })).toBeNull();
    fireEvent.click(approveBtn);

    const execBtn = await screen.findByRole("button", { name: /Execute Approved Task/i });
    fireEvent.click(execBtn);

    expect(await screen.findByText("1. Overview")).toBeTruthy();
    expect(screen.getByText("5. SEO Analysis (Measured HTML Facts + Observations)")).toBeTruthy();
    expect(screen.getByText("6. Technologies and Integrations")).toBeTruthy();
    expect(screen.getByText("9. Sources and Evidence (Raw Extracted Facts)")).toBeTruthy();
    expect(screen.getByText("Minimal illustrative domain page.")).toBeTruthy();
  });
});
