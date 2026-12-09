"use client";

import { useCallback, useEffect, useState, type FormEvent } from "react";
import Link from "next/link";
import {
  AlertCircle,
  Archive,
  Check,
  ExternalLink,
  FolderKanban,
  Globe,
  Loader2,
  Pencil,
  Plus,
  RefreshCw,
  X,
} from "lucide-react";
import { ConfirmDialog } from "@/components/ConfirmDialog";
import {
  archiveProject,
  createProject,
  listProjects,
  ProjectApiError,
  updateProject,
  type ProjectFieldErrors,
  type ProjectRecord,
  type ProjectStatus,
} from "@/lib/projects";

function formatCreatedDate(isoValue: string): string {
  const date = new Date(isoValue);
  if (Number.isNaN(date.getTime())) {
    return isoValue;
  }
  return date.toLocaleDateString(undefined, {
    year: "numeric",
    month: "short",
    day: "numeric",
  });
}

export function ProjectsWorkspace() {
  const [projects, setProjects] = useState<ProjectRecord[]>([]);
  const [statusFilter, setStatusFilter] = useState<"all" | ProjectStatus>("all");
  const [isLoading, setIsLoading] = useState(true);
  const [loadError, setLoadError] = useState<string | null>(null);

  // Create project form state
  const [nameInput, setNameInput] = useState("");
  const [websiteUrlInput, setWebsiteUrlInput] = useState("");
  const [descriptionInput, setDescriptionInput] = useState("");
  const [isCreating, setIsCreating] = useState(false);
  const [formError, setFormError] = useState<string | null>(null);
  const [fieldErrors, setFieldErrors] = useState<ProjectFieldErrors>({});

  // Inline edit-name state
  const [editingId, setEditingId] = useState<string | null>(null);
  const [editNameInput, setEditNameInput] = useState("");
  const [editError, setEditError] = useState<string | null>(null);
  const [isSavingEdit, setIsSavingEdit] = useState(false);

  // Archive confirm dialog state
  const [archiveTarget, setArchiveTarget] = useState<ProjectRecord | null>(null);
  const [isArchiving, setIsArchiving] = useState(false);

  const loadAllProjects = useCallback(async (filter: "all" | ProjectStatus) => {
    setIsLoading(true);
    try {
      const items = await listProjects(filter === "all" ? undefined : filter);
      setProjects(items);
      setLoadError(null);
    } catch (err) {
      setLoadError(
        err instanceof Error ? err.message : "Failed to load projects."
      );
    } finally {
      setIsLoading(false);
    }
  }, []);

  useEffect(() => {
    void loadAllProjects(statusFilter);
  }, [loadAllProjects, statusFilter]);

  async function handleCreateSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setFormError(null);
    setFieldErrors({});
    setIsCreating(true);

    try {
      const created = await createProject({
        name: nameInput,
        website_url: websiteUrlInput,
        description: descriptionInput.trim() ? descriptionInput : null,
      });
      setNameInput("");
      setWebsiteUrlInput("");
      setDescriptionInput("");
      if (statusFilter === "archived") {
        setStatusFilter("all");
      } else {
        setProjects((prev) => [created, ...prev]);
      }
    } catch (err) {
      if (err instanceof ProjectApiError) {
        setFieldErrors(err.fieldErrors);
        setFormError(
          Object.keys(err.fieldErrors).length === 0 ? err.message : null
        );
      } else {
        setFormError(
          err instanceof Error ? err.message : "Failed to create project."
        );
      }
    } finally {
      setIsCreating(false);
    }
  }

  function startEditing(project: ProjectRecord) {
    setEditingId(project.project_id);
    setEditNameInput(project.name);
    setEditError(null);
  }

  function cancelEditing() {
    setEditingId(null);
    setEditNameInput("");
    setEditError(null);
  }

  async function handleSaveEdit(projectId: string) {
    setEditError(null);
    setIsSavingEdit(true);
    try {
      const updated = await updateProject(projectId, { name: editNameInput });
      setProjects((prev) =>
        prev.map((item) =>
          item.project_id === projectId ? updated : item
        )
      );
      setEditingId(null);
      setEditNameInput("");
    } catch (err) {
      if (err instanceof ProjectApiError && err.fieldErrors.name) {
        setEditError(err.fieldErrors.name);
      } else {
        setEditError(
          err instanceof Error ? err.message : "Failed to update project name."
        );
      }
    } finally {
      setIsSavingEdit(false);
    }
  }

  async function handleConfirmArchive() {
    if (!archiveTarget) return;
    setIsArchiving(true);
    try {
      await archiveProject(archiveTarget.project_id);
      setArchiveTarget(null);
      await loadAllProjects(statusFilter);
    } catch (err) {
      setLoadError(
        err instanceof Error ? err.message : "Failed to archive project."
      );
      setArchiveTarget(null);
    } finally {
      setIsArchiving(false);
    }
  }

  return (
    <div className="mx-auto max-w-6xl space-y-6">
      {/* Header */}
      <div className="flex flex-wrap items-center justify-between gap-4">
        <div>
          <h2 className="text-[20px] font-semibold text-[var(--text-primary)]">
            Projects
          </h2>
          <p className="mt-1 text-[13px] text-[var(--text-secondary)]">
            Organize each business website into an isolated local marketing project.
          </p>
        </div>

        <button
          type="button"
          onClick={() => void loadAllProjects(statusFilter)}
          disabled={isLoading}
          className="inline-flex items-center gap-1.5 rounded-[10px] border border-[var(--border-subtle)] bg-[var(--bg-surface)] px-3 py-1.5 text-[12px] font-medium text-[var(--text-primary)] transition-colors hover:bg-[var(--bg-surface-hover)] disabled:opacity-50"
        >
          <RefreshCw className={`h-3.5 w-3.5 ${isLoading ? "animate-spin" : ""}`} />
          Refresh
        </button>
      </div>

      {/* New Project Form */}
      <section className="rounded-2xl border border-[var(--border-subtle)] bg-[var(--bg-surface)] p-5 shadow-[var(--card-shadow)]">
        <div className="flex items-center gap-2">
          <Plus className="h-4 w-4 text-[var(--accent-bright)]" />
          <h3 className="text-[15px] font-semibold text-[var(--text-primary)]">
            New project
          </h3>
        </div>

        <form onSubmit={handleCreateSubmit} noValidate className="mt-4 space-y-4">
          <div className="grid grid-cols-1 gap-4 md:grid-cols-2">
            <div>
              <label
                htmlFor="project-name-input"
                className="block text-[12px] font-medium text-[var(--text-secondary)]"
              >
                Project name
              </label>
              <input
                id="project-name-input"
                type="text"
                value={nameInput}
                onChange={(e) => setNameInput(e.target.value)}
                placeholder="Acme Software"
                aria-invalid={Boolean(fieldErrors.name)}
                aria-describedby={fieldErrors.name ? "project-name-error" : undefined}
                className="mt-1.5 w-full rounded-[10px] border border-[var(--border-subtle)] bg-[var(--bg-surface-subtle)] px-3 py-2 text-[13px] text-[var(--text-primary)] placeholder:text-[var(--text-muted)] focus:border-[var(--accent-bright)] focus:outline-none"
              />
              {fieldErrors.name && (
                <p
                  id="project-name-error"
                  role="alert"
                  className="mt-1.5 text-[12px] text-[#EF4444]"
                >
                  {fieldErrors.name}
                </p>
              )}
            </div>

            <div>
              <label
                htmlFor="project-url-input"
                className="block text-[12px] font-medium text-[var(--text-secondary)]"
              >
                Website URL
              </label>
              <input
                id="project-url-input"
                type="url"
                value={websiteUrlInput}
                onChange={(e) => setWebsiteUrlInput(e.target.value)}
                placeholder="https://example.com"
                aria-invalid={Boolean(fieldErrors.website_url)}
                aria-describedby={
                  fieldErrors.website_url ? "project-url-error" : undefined
                }
                className="mt-1.5 w-full rounded-[10px] border border-[var(--border-subtle)] bg-[var(--bg-surface-subtle)] px-3 py-2 text-[13px] text-[var(--text-primary)] placeholder:text-[var(--text-muted)] focus:border-[var(--accent-bright)] focus:outline-none"
              />
              {fieldErrors.website_url && (
                <p
                  id="project-url-error"
                  role="alert"
                  className="mt-1.5 text-[12px] text-[#EF4444]"
                >
                  {fieldErrors.website_url}
                </p>
              )}
            </div>
          </div>

          <div>
            <label
              htmlFor="project-description-input"
              className="block text-[12px] font-medium text-[var(--text-secondary)]"
            >
              Description (optional)
            </label>
            <textarea
              id="project-description-input"
              rows={2}
              value={descriptionInput}
              onChange={(e) => setDescriptionInput(e.target.value)}
              placeholder="Brief notes about the business, target audience, or goals"
              aria-invalid={Boolean(fieldErrors.description)}
              aria-describedby={
                fieldErrors.description ? "project-description-error" : undefined
              }
              className="mt-1.5 w-full rounded-[10px] border border-[var(--border-subtle)] bg-[var(--bg-surface-subtle)] px-3 py-2 text-[13px] text-[var(--text-primary)] placeholder:text-[var(--text-muted)] focus:border-[var(--accent-bright)] focus:outline-none"
            />
            {fieldErrors.description && (
              <p
                id="project-description-error"
                role="alert"
                className="mt-1.5 text-[12px] text-[#EF4444]"
              >
                {fieldErrors.description}
              </p>
            )}
          </div>

          {formError && (
            <div
              role="alert"
              className="flex items-start gap-2 rounded-[10px] border border-[#EF4444]/30 bg-[#EF4444]/10 px-3 py-2 text-[12.5px] text-[#EF4444]"
            >
              <AlertCircle className="mt-0.5 h-4 w-4 shrink-0" />
              <span>{formError}</span>
            </div>
          )}

          <div className="flex justify-end">
            <button
              type="submit"
              disabled={isCreating}
              className="inline-flex items-center gap-2 rounded-[10px] bg-[#7047EB] px-4 py-2 text-[13px] font-medium text-white transition-colors hover:bg-[#5F37D6] disabled:opacity-50"
            >
              {isCreating ? (
                <>
                  <Loader2 className="h-3.5 w-3.5 animate-spin" />
                  Creating...
                </>
              ) : (
                <>
                  <Plus className="h-3.5 w-3.5" />
                  Create project
                </>
              )}
            </button>
          </div>
        </form>
      </section>

      {/* Projects List */}
      <section className="rounded-2xl border border-[var(--border-subtle)] bg-[var(--bg-surface)] p-5 shadow-[var(--card-shadow)]">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div className="flex items-center gap-2">
            <FolderKanban className="h-4 w-4 text-[var(--accent-bright)]" />
            <h3 className="text-[15px] font-semibold text-[var(--text-primary)]">
              Saved projects
            </h3>
            <span className="rounded-full border border-[var(--border-subtle)] bg-[var(--bg-surface-subtle)] px-2 py-0.5 text-[11px] text-[var(--text-secondary)]">
              {projects.length}
            </span>
          </div>

          <div className="inline-flex rounded-[10px] border border-[var(--border-subtle)] bg-[var(--bg-surface-subtle)] p-0.5 text-[12px]">
            {(["all", "active", "archived"] as const).map((tab) => (
              <button
                key={tab}
                type="button"
                onClick={() => setStatusFilter(tab)}
                className={`rounded-[8px] px-2.5 py-1 font-medium capitalize transition-colors ${
                  statusFilter === tab
                    ? "bg-[var(--bg-surface)] text-[var(--text-primary)] shadow-xs"
                    : "text-[var(--text-secondary)] hover:text-[var(--text-primary)]"
                }`}
              >
                {tab}
              </button>
            ))}
          </div>
        </div>

        {loadError && (
          <div
            role="alert"
            className="mt-4 flex items-start gap-2 rounded-[10px] border border-[#EF4444]/30 bg-[#EF4444]/10 px-3 py-2 text-[12.5px] text-[#EF4444]"
          >
            <AlertCircle className="mt-0.5 h-4 w-4 shrink-0" />
            <span>{loadError}</span>
          </div>
        )}

        {isLoading ? (
          <div className="mt-6 flex items-center justify-center gap-2 py-8 text-[13px] text-[var(--text-secondary)]">
            <Loader2 className="h-4 w-4 animate-spin" />
            Loading projects...
          </div>
        ) : projects.length === 0 ? (
          <p className="mt-4 rounded-[12px] border border-dashed border-[var(--border-strong)] bg-[var(--bg-surface-subtle)] px-4 py-8 text-center text-[13px] text-[var(--text-muted)]">
            No projects found. Create your first business website project above.
          </p>
        ) : (
          <div className="mt-4 space-y-3">
            {projects.map((project) => {
              const isEditing = editingId === project.project_id;
              return (
                <article
                  key={project.project_id}
                  className="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-subtle)] p-4 transition-colors hover:border-[var(--border-strong)]"
                >
                  <div className="flex flex-wrap items-start justify-between gap-3">
                    <div className="min-w-0 flex-1">
                      {isEditing ? (
                        <div className="space-y-2">
                          <div className="flex flex-wrap items-center gap-2">
                            <input
                              type="text"
                              aria-label={`Edit name for ${project.name}`}
                              value={editNameInput}
                              onChange={(e) => setEditNameInput(e.target.value)}
                              className="w-full max-w-sm rounded-[8px] border border-[var(--border-strong)] bg-[var(--bg-surface)] px-2.5 py-1.5 text-[13px] text-[var(--text-primary)] focus:border-[var(--accent-bright)] focus:outline-none"
                            />
                            <button
                              type="button"
                              onClick={() => void handleSaveEdit(project.project_id)}
                              disabled={isSavingEdit}
                              className="inline-flex items-center gap-1 rounded-[8px] bg-[#7047EB] px-2.5 py-1.5 text-[12px] font-medium text-white hover:bg-[#5F37D6] disabled:opacity-50"
                            >
                              <Check className="h-3.5 w-3.5" />
                              Save
                            </button>
                            <button
                              type="button"
                              onClick={cancelEditing}
                              disabled={isSavingEdit}
                              className="inline-flex items-center gap-1 rounded-[8px] border border-[var(--border-subtle)] bg-[var(--bg-surface)] px-2.5 py-1.5 text-[12px] font-medium text-[var(--text-secondary)] hover:text-[var(--text-primary)]"
                            >
                              <X className="h-3.5 w-3.5" />
                              Cancel
                            </button>
                          </div>
                          {editError && (
                            <p role="alert" className="text-[12px] text-[#EF4444]">
                              {editError}
                            </p>
                          )}
                        </div>
                      ) : (
                        <div className="flex flex-wrap items-center gap-2">
                          <Link
                            href={`/projects/${encodeURIComponent(project.project_id)}`}
                            className="text-[14.5px] font-semibold text-[var(--text-primary)] hover:text-[var(--accent-bright)] hover:underline"
                          >
                            {project.name}
                          </Link>
                          <span
                            className={`rounded-full border px-2 py-0.5 text-[10.5px] font-medium capitalize ${
                              project.status === "active"
                                ? "border-[#22C55E]/25 bg-[#22C55E]/10 text-[#22C55E]"
                                : "border-[var(--border-subtle)] bg-[var(--bg-surface)] text-[var(--text-muted)]"
                            }`}
                          >
                            {project.status}
                          </span>
                          {project.is_own_site && (
                            <span className="rounded-full border border-[#7047EB]/30 bg-[var(--accent-light)] px-2 py-0.5 text-[10.5px] font-medium text-[var(--accent-bright)]">
                              Own site
                            </span>
                          )}
                        </div>
                      )}

                      <div className="mt-1.5 flex flex-wrap items-center gap-x-4 gap-y-1 text-[12px] text-[var(--text-secondary)]">
                        <a
                          href={project.website_url}
                          target="_blank"
                          rel="noreferrer"
                          className="inline-flex items-center gap-1 break-all text-[var(--accent-bright)] hover:underline"
                        >
                          <Globe className="h-3.5 w-3.5 shrink-0" />
                          <span>{project.website_url}</span>
                          <ExternalLink className="h-3 w-3 shrink-0" />
                        </a>
                        <span>Created {formatCreatedDate(project.created_at)}</span>
                      </div>

                      {project.description && (
                        <p className="mt-2 text-[12.5px] leading-relaxed text-[var(--text-secondary)]">
                          {project.description}
                        </p>
                      )}
                    </div>

                    {!isEditing && (
                      <div className="flex items-center gap-2">
                        <Link
                          href={`/projects/${encodeURIComponent(project.project_id)}`}
                          className="inline-flex items-center gap-1.5 rounded-[8px] border border-[var(--border-subtle)] bg-[var(--bg-surface)] px-2.5 py-1.5 text-[12px] font-medium text-[var(--text-primary)] transition-colors hover:bg-[var(--bg-surface-hover)]"
                        >
                          Open
                        </Link>
                        <button
                          type="button"
                          onClick={() => startEditing(project)}
                          className="inline-flex items-center gap-1.5 rounded-[8px] border border-[var(--border-subtle)] bg-[var(--bg-surface)] px-2.5 py-1.5 text-[12px] font-medium text-[var(--text-primary)] transition-colors hover:bg-[var(--bg-surface-hover)]"
                        >
                          <Pencil className="h-3.5 w-3.5" />
                          Edit name
                        </button>
                        {project.status === "active" && (
                          <button
                            type="button"
                            onClick={() => setArchiveTarget(project)}
                            className="inline-flex items-center gap-1.5 rounded-[8px] border border-[#EF4444]/30 bg-[#EF4444]/10 px-2.5 py-1.5 text-[12px] font-medium text-[#EF4444] transition-colors hover:bg-[#EF4444]/20"
                          >
                            <Archive className="h-3.5 w-3.5" />
                            Archive
                          </button>
                        )}
                      </div>
                    )}
                  </div>
                </article>
              );
            })}
          </div>
        )}
      </section>

      <ConfirmDialog
        open={archiveTarget !== null}
        title="Archive project"
        description={
          archiveTarget
            ? `Archive "${archiveTarget.name}" (${archiveTarget.root_domain})? Its data remains preserved and its domain can be used by a new active project.`
            : ""
        }
        confirmLabel="Archive project"
        cancelLabel="Keep active"
        tone="danger"
        busy={isArchiving}
        onConfirm={() => void handleConfirmArchive()}
        onCancel={() => setArchiveTarget(null)}
      />
    </div>
  );
}
