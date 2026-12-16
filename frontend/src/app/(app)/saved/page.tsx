import { cookies } from "next/headers";
import Link from "next/link";
import { FolderKanban } from "lucide-react";
import { SavedView } from "@/components/saved/saved-view";
import { Button } from "@/components/ui/button";
import { BackendError, backendFetch } from "@/lib/api/server";
import type { ProjectListResponse, SavedListResponse, SavedItem } from "@/lib/api/types";
import { requireSession } from "@/lib/auth";
import { ACTIVE_PROJECT_COOKIE } from "@/lib/constants";

export const metadata = { title: "Saved" };

export default async function SavedPage() {
  const session = await requireSession();
  const token = session.accessToken;

  let projects: ProjectListResponse["items"] = [];
  try {
    const data = await backendFetch<ProjectListResponse>("/api/v1/projects", { token });
    projects = data.items;
  } catch {
    // Fall through to the empty project state.
  }

  const cookieStore = await cookies();
  const storedProjectId = cookieStore.get(ACTIVE_PROJECT_COOKIE)?.value;
  const activeProject =
    projects.find((project) => project.id === storedProjectId) ??
    projects[0] ??
    null;

  if (!activeProject) {
    return (
      <div className="space-y-6">
        <div>
          <h1 className="text-2xl font-semibold tracking-tight text-zinc-50">Saved</h1>
          <p className="mt-1.5 max-w-xl text-sm leading-relaxed text-muted-foreground">
            Saved items belong to a project. Create a project first to keep
            outlier videos, blueprints and ideas in one place.
          </p>
        </div>
        <div className="relative overflow-hidden rounded-2xl border border-dashed border-white/[0.1] bg-card/50 px-6 py-14 text-center">
          <div className="mx-auto flex max-w-sm flex-col items-center gap-4">
            <div className="grid size-12 place-items-center rounded-2xl border border-white/[0.08] bg-white/[0.03] text-violet-300">
              <FolderKanban className="size-5" />
            </div>
            <div className="space-y-1.5">
              <h2 className="text-base font-medium text-zinc-100">No project selected</h2>
              <p className="text-sm leading-relaxed text-muted-foreground">
                Create a project to start saving items.
              </p>
            </div>
            <Button
              asChild
              className="h-9 gap-1.5 bg-zinc-50 px-3.5 text-zinc-950 hover:bg-zinc-200"
            >
              <Link href="/projects">Go to Projects</Link>
            </Button>
          </div>
        </div>
      </div>
    );
  }

  let items: SavedItem[] = [];
  let total = 0;
  let initialError: string | null = null;
  try {
    const data = await backendFetch<SavedListResponse>(
      `/api/v1/saved?project_id=${activeProject.id}&limit=100`,
      { token },
    );
    items = data.items;
    total = data.total;
  } catch (error) {
    initialError =
      error instanceof BackendError ? error.message : "Could not load saved items.";
  }

  return (
    <SavedView
      projectId={activeProject.id}
      projectName={activeProject.name}
      initialItems={items}
      initialTotal={total}
      initialError={initialError}
    />
  );
}
