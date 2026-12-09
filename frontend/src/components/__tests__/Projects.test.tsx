import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { ProjectsWorkspace } from "@/components/ProjectsWorkspace";

describe("ProjectsWorkspace", () => {
  afterEach(() => {
    vi.restoreAllMocks();
  });

  it("renders projects list, shows field validation errors, creates a project, edits name, and archives", async () => {
    const initialProjects = [
      {
        project_id: "proj-1",
        name: "Acme Software",
        website_url: "https://acme.example/",
        root_domain: "acme.example",
        description: "B2B analytics",
        status: "active",
        created_at: "2026-12-01T10:00:00Z",
        updated_at: "2026-12-01T10:00:00Z",
      },
    ];

    const createdProject = {
      project_id: "proj-2",
      name: "Nova Labs",
      website_url: "https://novalabs.example/",
      root_domain: "novalabs.example",
      description: "AI developer tools",
      status: "active",
      created_at: "2026-12-09T12:00:00Z",
      updated_at: "2026-12-09T12:00:00Z",
    };

    const updatedProject = {
      ...createdProject,
      name: "Nova Labs AI",
      updated_at: "2026-12-09T12:05:00Z",
    };

    let postAttempt = 0;
    let projectsState = [...initialProjects];

    const fetchSpy = vi.spyOn(globalThis, "fetch").mockImplementation((input, init) => {
      const url = String(input);
      const method = init?.method ?? "GET";

      if (url.endsWith("/api/projects") && method === "GET") {
        return Promise.resolve(
          new Response(JSON.stringify({ projects: projectsState }), { status: 200 })
        );
      }

      if (url.endsWith("/api/projects") && method === "POST") {
        postAttempt += 1;
        if (postAttempt === 1) {
          return Promise.resolve(
            new Response(
              JSON.stringify({
                detail: [
                  {
                    loc: ["body", "name"],
                    msg: "Value error, Project name cannot be empty.",
                  },
                  {
                    loc: ["body", "website_url"],
                    msg: "Value error, Blocked local or internal hostname 'localhost' for project website_url.",
                  },
                ],
              }),
              { status: 422 }
            )
          );
        }
        projectsState = [createdProject, ...projectsState];
        return Promise.resolve(
          new Response(JSON.stringify(createdProject), { status: 201 })
        );
      }

      if (url.endsWith("/api/projects/proj-2") && method === "PATCH") {
        projectsState = projectsState.map((p) =>
          p.project_id === "proj-2" ? updatedProject : p
        );
        return Promise.resolve(
          new Response(JSON.stringify(updatedProject), { status: 200 })
        );
      }

      if (url.endsWith("/api/projects/proj-2") && method === "DELETE") {
        projectsState = projectsState.map((p) =>
          p.project_id === "proj-2" ? { ...p, status: "archived" } : p
        );
        return Promise.resolve(new Response(null, { status: 204 }));
      }

      return Promise.resolve(new Response("{}", { status: 404 }));
    });

    render(<ProjectsWorkspace />);

    // Renders initial project list
    expect(await screen.findByText("Acme Software")).toBeTruthy();
    expect(screen.getByText("https://acme.example/")).toBeTruthy();
    expect(screen.getByText("active", { selector: "span" })).toBeTruthy();

    // Submit invalid input -> renders field-level API validation errors
    fireEvent.change(screen.getByLabelText("Website URL"), {
      target: { value: "http://localhost" },
    });
    fireEvent.click(screen.getByRole("button", { name: /Create project/i }));

    expect(
      await screen.findByText("Project name cannot be empty.")
    ).toBeTruthy();
    expect(
      screen.getByText(
        "Blocked local or internal hostname 'localhost' for project website_url."
      )
    ).toBeTruthy();

    // Fill valid fields and submit -> creates project and renders it
    fireEvent.change(screen.getByLabelText("Project name"), {
      target: { value: "Nova Labs" },
    });
    fireEvent.change(screen.getByLabelText("Website URL"), {
      target: { value: "https://novalabs.example" },
    });
    fireEvent.change(screen.getByLabelText("Description (optional)"), {
      target: { value: "AI developer tools" },
    });
    fireEvent.click(screen.getByRole("button", { name: /Create project/i }));

    expect(await screen.findByText("Nova Labs")).toBeTruthy();
    expect(screen.getByText("https://novalabs.example/")).toBeTruthy();

    // Edit project name
    const editButtons = screen.getAllByRole("button", { name: /Edit name/i });
    fireEvent.click(editButtons[0]);
    const editInput = screen.getByLabelText("Edit name for Nova Labs");
    fireEvent.change(editInput, { target: { value: "Nova Labs AI" } });
    fireEvent.click(screen.getByRole("button", { name: /^Save$/i }));

    expect(await screen.findByText("Nova Labs AI")).toBeTruthy();

    // Archive via ConfirmDialog
    const archiveButtons = screen.getAllByRole("button", { name: /^Archive$/i });
    fireEvent.click(archiveButtons[0]);
    expect(await screen.findByRole("dialog")).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: /Archive project/i }));

    await waitFor(() => {
      expect(screen.getByText("archived", { selector: "span" })).toBeTruthy();
    });
    expect(fetchSpy).toHaveBeenCalledWith(
      expect.stringContaining("/api/projects/proj-2"),
      expect.objectContaining({ method: "DELETE" })
    );
  });
});
