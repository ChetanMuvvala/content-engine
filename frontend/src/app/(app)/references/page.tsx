import { cookies } from "next/headers";
import Link from "next/link";
import { FolderKanban } from "lucide-react";
import { ReferencesView } from "@/components/references/references-view";
import { Button } from "@/components/ui/button";
import { BackendError, backendFetch, getBackendHealth } from "@/lib/api/server";
import type {
  FeaturesHealth,
  ProjectListResponse,
  ReferenceListResponse,
  ReferenceVideo,
} from "@/lib/api/types";
import { requireSession } from "@/lib/auth";
import { ACTIVE_PROJECT_COOKIE } from "@/lib/constants";

export const metadata = { title: "References" };

export default async function ReferencesPage() {
  const session = await requireSession();
  const token = session.accessToken;

  let projects: ProjectListResponse["items"] = [];
  try {
    const data = await backendFetch<ProjectListResponse>("/api/v1/projects", { token });
    projects = data.items;
  } catch {
    // The page falls back to the empty project state below.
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
          <h1 className="text-2xl font-semibold tracking-tight text-zinc-50">References</h1>
          <p className="mt-1.5 max-w-xl text-sm leading-relaxed text-muted-foreground">
            Reference videos belong to a project. Create a project first, then
            upload a reference video to analyze its edit.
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
                Create a project to start analyzing reference videos.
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

  let references: ReferenceVideo[] = [];
  let total = 0;
  let initialError: string | null = null;
  try {
    const data = await backendFetch<ReferenceListResponse>(
      `/api/v1/references?project_id=${activeProject.id}&limit=100`,
      { token },
    );
    references = data.items;
    total = data.total;
  } catch (error) {
    initialError =
      error instanceof BackendError ? error.message : "Could not load reference videos.";
  }

  const health = await getBackendHealth();
  const features: FeaturesHealth | null = health?.checks.features ?? null;

  return (
    <ReferencesView
      projectId={activeProject.id}
      projectName={activeProject.name}
      references={references}
      total={total}
      features={features}
      initialError={initialError}
    />
  );
}
