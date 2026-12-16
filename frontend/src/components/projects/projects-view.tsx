"use client";

import { useState, type FormEvent } from "react";
import { useRouter } from "next/navigation";
import {
  Check,
  CircleAlert,
  FolderKanban,
  Loader2,
  MoreHorizontal,
  Pencil,
  Plus,
  Trash2,
} from "lucide-react";
import { toast } from "sonner";
import {
  AlertDialog,
  AlertDialogAction,
  AlertDialogCancel,
  AlertDialogContent,
  AlertDialogDescription,
  AlertDialogFooter,
  AlertDialogHeader,
  AlertDialogTitle,
} from "@/components/ui/alert-dialog";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import {
  Card,
  CardContent,
  CardFooter,
  CardHeader,
  CardTitle,
} from "@/components/ui/card";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuSeparator,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Textarea } from "@/components/ui/textarea";
import {
  createProject,
  deleteProject,
  setActiveProject,
  updateProject,
} from "@/lib/actions/projects";
import type { Project } from "@/lib/api/types";
import { formatDate } from "@/lib/format";
import { cn } from "@/lib/utils";

interface ProjectsViewProps {
  initialProjects: Project[];
  activeProjectId: string | null;
  loadError: string | null;
}

export function ProjectsView({
  initialProjects,
  activeProjectId,
  loadError,
}: ProjectsViewProps) {
  const router = useRouter();
  const [projects, setProjects] = useState(initialProjects);
  // The server layout resolves the active project; refresh brings the latest value.
  const activeId = activeProjectId;
  const [createOpen, setCreateOpen] = useState(false);
  const [editTarget, setEditTarget] = useState<Project | null>(null);
  const [deleteTarget, setDeleteTarget] = useState<Project | null>(null);
  const [deleting, setDeleting] = useState(false);
  const [activatingId, setActivatingId] = useState<string | null>(null);

  async function handleSetActive(project: Project) {
    setActivatingId(project.id);
    const result = await setActiveProject(project.id);
    setActivatingId(null);
    if (!result.ok) {
      toast.error(result.error);
      return;
    }
    toast.success(`Active project: ${project.name}`);
    router.refresh();
  }

  async function handleToggleArchive(project: Project) {
    const nextStatus = project.status === "active" ? "archived" : "active";
    const result = await updateProject(project.id, { status: nextStatus });
    if (!result.ok) {
      toast.error(result.error);
      return;
    }
    setProjects((previous) =>
      previous.map((item) => (item.id === project.id ? result.data : item)),
    );
    toast.success(nextStatus === "archived" ? "Project archived" : "Project restored");
    router.refresh();
  }

  async function handleDelete() {
    if (!deleteTarget) return;
    setDeleting(true);
    const removed = deleteTarget;
    const result = await deleteProject(removed.id);
    if (!result.ok) {
      setDeleting(false);
      toast.error(result.error);
      return;
    }

    const remaining = projects.filter((project) => project.id !== removed.id);
    setProjects(remaining);
    setDeleteTarget(null);

    if (activeId === removed.id) {
      const next = remaining[0] ?? null;
      await setActiveProject(next ? next.id : null);
    }

    setDeleting(false);
    toast.success(`Deleted "${removed.name}"`);
    router.refresh();
  }

  function handleCreated(project: Project) {
    setProjects((previous) => [project, ...previous]);
    setCreateOpen(false);
    toast.success(`Created "${project.name}"`);
    if (!activeId) {
      void handleSetActive(project);
    } else {
      router.refresh();
    }
  }

  function handleUpdated(project: Project) {
    setProjects((previous) =>
      previous.map((item) => (item.id === project.id ? project : item)),
    );
    setEditTarget(null);
    toast.success("Project updated");
    router.refresh();
  }

  return (
    <div className="space-y-8">
      <div className="flex flex-col gap-4 sm:flex-row sm:items-end sm:justify-between">
        <div>
          <div className="flex items-center gap-2.5">
            <h1 className="text-2xl font-semibold tracking-tight text-zinc-50">Projects</h1>
            {projects.length > 0 && (
              <Badge variant="secondary" className="bg-white/[0.06] text-zinc-300">
                {projects.length}
              </Badge>
            )}
          </div>
          <p className="mt-1.5 max-w-xl text-sm leading-relaxed text-muted-foreground">
            Workspaces for your footage, references and generated content. Pick an active project
            to use it across the engine.
          </p>
        </div>
        <Button
          onClick={() => setCreateOpen(true)}
          className="h-9 shrink-0 gap-1.5 bg-zinc-50 px-3.5 text-zinc-950 hover:bg-zinc-200"
        >
          <Plus className="size-4" /> New project
        </Button>
      </div>

      {loadError && (
        <div className="flex items-start gap-3 rounded-xl border border-red-400/20 bg-red-500/[0.07] px-4 py-3 text-sm">
          <CircleAlert className="mt-0.5 size-4 shrink-0 text-red-300" />
          <div className="space-y-1">
            <p className="font-medium text-red-100">Could not load projects</p>
            <p className="text-red-200/80">{loadError}</p>
            <p className="text-xs leading-relaxed text-red-200/60">
              Check that <code>BACKEND_URL</code> points to the FastAPI server and that{" "}
              <code>DATABASE_URL</code> is configured on the backend.
            </p>
          </div>
        </div>
      )}

      {!loadError && projects.length === 0 ? (
        <div className="relative overflow-hidden rounded-2xl border border-dashed border-white/[0.1] bg-card/50 px-6 py-16 text-center">
          <div className="pointer-events-none absolute left-1/2 top-0 h-40 w-[420px] -translate-x-1/2 rounded-full bg-violet-600/10 blur-3xl" />
          <div className="relative mx-auto flex max-w-sm flex-col items-center gap-4">
            <div className="grid size-12 place-items-center rounded-2xl border border-white/[0.08] bg-white/[0.03] text-violet-300">
              <FolderKanban className="size-5" />
            </div>
            <div className="space-y-1.5">
              <h2 className="text-base font-medium text-zinc-100">No projects yet</h2>
              <p className="text-sm leading-relaxed text-muted-foreground">
                Create your first project to organize footage, references and generated videos.
              </p>
            </div>
            <Button
              onClick={() => setCreateOpen(true)}
              variant="outline"
              className="h-9 gap-1.5 border-white/10 bg-white/[0.03]"
            >
              <Plus className="size-4" /> Create project
            </Button>
          </div>
        </div>
      ) : (
        <div className="grid gap-4 sm:grid-cols-2 xl:grid-cols-3">
          {projects.map((project) => {
            const isActive = project.id === activeId;
            const isArchived = project.status === "archived";
            return (
              <Card
                key={project.id}
                className={cn(
                  "group gap-0 border-0 bg-card py-0 ring-1 ring-white/[0.07] transition-colors hover:ring-white/[0.14]",
                  isActive && "ring-violet-400/40 hover:ring-violet-400/50",
                )}
              >
                <CardHeader className="flex flex-row items-start justify-between gap-3 px-5 pb-3 pt-5">
                  <div className="flex min-w-0 items-start gap-3">
                    <div className="grid size-9 shrink-0 place-items-center rounded-lg border border-white/[0.07] bg-white/[0.03] text-violet-300">
                      <FolderKanban className="size-4" />
                    </div>
                    <div className="min-w-0">
                      <CardTitle className="truncate text-[15px] font-medium text-zinc-100">
                        {project.name}
                      </CardTitle>
                      <p className="mt-1 text-xs text-zinc-500">
                        Created {formatDate(project.created_at)}
                      </p>
                    </div>
                  </div>
                  <DropdownMenu>
                    <DropdownMenuTrigger asChild>
                      <Button
                        variant="ghost"
                        size="icon-sm"
                        className="shrink-0 text-zinc-500 hover:text-zinc-100"
                        aria-label={`Actions for ${project.name}`}
                      >
                        <MoreHorizontal className="size-4" />
                      </Button>
                    </DropdownMenuTrigger>
                    <DropdownMenuContent align="end" className="w-44">
                      <DropdownMenuItem onSelect={() => setEditTarget(project)}>
                        <Pencil className="size-4" /> Edit details
                      </DropdownMenuItem>
                      <DropdownMenuItem onSelect={() => void handleToggleArchive(project)}>
                        <Check className="size-4" />
                        {isArchived ? "Restore project" : "Archive project"}
                      </DropdownMenuItem>
                      <DropdownMenuSeparator />
                      <DropdownMenuItem
                        variant="destructive"
                        onSelect={() => setDeleteTarget(project)}
                      >
                        <Trash2 className="size-4" /> Delete project
                      </DropdownMenuItem>
                    </DropdownMenuContent>
                  </DropdownMenu>
                </CardHeader>

                <CardContent className="flex-1 px-5 pb-4">
                  <p
                    className={cn(
                      "line-clamp-2 min-h-[2.5rem] text-sm leading-relaxed",
                      project.description ? "text-zinc-400" : "text-zinc-600",
                    )}
                  >
                    {project.description ?? "No description"}
                  </p>
                  <div className="mt-4 flex flex-wrap items-center gap-2">
                    {isActive && (
                      <Badge
                        variant="outline"
                        className="border-violet-400/25 bg-violet-500/10 text-violet-200"
                      >
                        <span className="size-1.5 rounded-full bg-violet-300" /> Active
                      </Badge>
                    )}
                    <Badge
                      variant="outline"
                      className={cn(
                        "border-white/[0.08]",
                        isArchived
                          ? "bg-white/[0.02] text-zinc-500"
                          : "bg-emerald-400/[0.07] text-emerald-300",
                      )}
                    >
                      {isArchived ? "Archived" : "Active workspace"}
                    </Badge>
                  </div>
                </CardContent>

                <CardFooter className="flex items-center justify-between border-t border-white/[0.06] bg-white/[0.015] px-5 py-3">
                  <Button
                    variant={isActive ? "ghost" : "outline"}
                    size="sm"
                    disabled={isActive || activatingId === project.id}
                    onClick={() => void handleSetActive(project)}
                    className={cn("gap-1.5", !isActive && "border-white/10 bg-white/[0.03]")}
                  >
                    {activatingId === project.id ? (
                      <Loader2 className="size-3.5 animate-spin" />
                    ) : isActive ? (
                      <Check className="size-3.5 text-violet-300" />
                    ) : null}
                    {isActive ? "Active project" : "Set active"}
                  </Button>
                </CardFooter>
              </Card>
            );
          })}
        </div>
      )}

      {createOpen && (
        <ProjectFormDialog
          mode="create"
          onClose={() => setCreateOpen(false)}
          onSaved={handleCreated}
        />
      )}
      {editTarget && (
        <ProjectFormDialog
          key={editTarget.id}
          mode="edit"
          project={editTarget}
          onClose={() => setEditTarget(null)}
          onSaved={handleUpdated}
        />
      )}

      <AlertDialog
        open={deleteTarget !== null}
        onOpenChange={(open) => {
          if (!open && !deleting) setDeleteTarget(null);
        }}
      >
        <AlertDialogContent>
          <AlertDialogHeader>
            <AlertDialogTitle>Delete this project?</AlertDialogTitle>
            <AlertDialogDescription>
              &ldquo;{deleteTarget?.name}&rdquo; and all of its footage, references, blueprints and
              generated content will be removed. This cannot be undone.
            </AlertDialogDescription>
          </AlertDialogHeader>
          <AlertDialogFooter>
            <AlertDialogCancel disabled={deleting}>Cancel</AlertDialogCancel>
            <AlertDialogAction
              variant="destructive"
              disabled={deleting}
              onClick={(event) => {
                event.preventDefault();
                void handleDelete();
              }}
            >
              {deleting ? (
                <Loader2 className="size-4 animate-spin" />
              ) : (
                <Trash2 className="size-4" />
              )}{" "}
              Delete project
            </AlertDialogAction>
          </AlertDialogFooter>
        </AlertDialogContent>
      </AlertDialog>
    </div>
  );
}

function ProjectFormDialog({
  mode,
  project,
  onClose,
  onSaved,
}: {
  mode: "create" | "edit";
  project?: Project;
  onClose: () => void;
  onSaved: (project: Project) => void;
}) {
  const [name, setName] = useState(project?.name ?? "");
  const [description, setDescription] = useState(project?.description ?? "");
  const [error, setError] = useState<string | null>(null);
  const [saving, setSaving] = useState(false);

  async function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setError(null);

    const trimmedName = name.trim();
    if (!trimmedName) {
      setError("Project name is required.");
      return;
    }
    if (trimmedName.length > 120) {
      setError("Project name must be 120 characters or fewer.");
      return;
    }

    setSaving(true);
    const result =
      mode === "create"
        ? await createProject({ name, description })
        : await updateProject(project!.id, { name, description });
    setSaving(false);

    if (!result.ok) {
      setError(result.error);
      return;
    }
    onSaved(result.data);
  }

  return (
    <Dialog
      open
      onOpenChange={(next) => {
        if (!next && !saving) onClose();
      }}
    >
      <DialogContent className="sm:max-w-md">
        <form onSubmit={handleSubmit} className="grid gap-4">
          <DialogHeader>
            <DialogTitle>{mode === "create" ? "New project" : "Edit project"}</DialogTitle>
            <DialogDescription>
              {mode === "create"
                ? "Give the workspace a name. You can change it later."
                : "Update the project name or description."}
            </DialogDescription>
          </DialogHeader>

          <div className="grid gap-4 py-1">
            <div className="grid gap-2">
              <Label htmlFor="project-name">Name</Label>
              <Input
                id="project-name"
                value={name}
                onChange={(event) => setName(event.target.value)}
                placeholder="e.g. Q1 YouTube Shorts"
                maxLength={120}
                autoFocus
                className="h-9 border-white/10 bg-white/[0.03]"
                disabled={saving}
              />
            </div>
            <div className="grid gap-2">
              <Label htmlFor="project-description">
                Description{" "}
                <span className="text-xs font-normal text-zinc-500">(optional)</span>
              </Label>
              <Textarea
                id="project-description"
                value={description}
                onChange={(event) => setDescription(event.target.value)}
                placeholder="What is this project for?"
                maxLength={2000}
                rows={3}
                className="resize-none border-white/10 bg-white/[0.03]"
                disabled={saving}
              />
            </div>
            {error && (
              <p
                role="alert"
                className="rounded-lg border border-red-400/20 bg-red-500/10 px-3 py-2 text-sm text-red-200"
              >
                {error}
              </p>
            )}
          </div>

          <DialogFooter>
            <Button
              type="button"
              variant="outline"
              onClick={onClose}
              disabled={saving}
            >
              Cancel
            </Button>
            <Button
              type="submit"
              disabled={saving}
              className="gap-1.5 bg-zinc-50 text-zinc-950 hover:bg-zinc-200"
            >
              {saving && <Loader2 className="size-4 animate-spin" />}
              {mode === "create" ? "Create project" : "Save changes"}
            </Button>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  );
}
