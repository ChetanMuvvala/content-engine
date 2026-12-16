import { cookies } from "next/headers";
import Link from "next/link";
import { FolderKanban } from "lucide-react";
import { ClipsView } from "@/components/clips/clips-view";
import { Button } from "@/components/ui/button";
import { BackendError, backendFetch, getBackendHealth } from "@/lib/api/server";
import type {
  FeaturesHealth,
  FootageAsset,
  FootageListResponse,
  ProjectListResponse,
  SuggestedClip,
  SuggestedClipListResponse,
} from "@/lib/api/types";
import { requireSession } from "@/lib/auth";
import { ACTIVE_PROJECT_COOKIE } from "@/lib/constants";

export const metadata = { title: "Repurpose" };

export default async function ClipsPage() {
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
          <h1 className="text-2xl font-semibold tracking-tight text-zinc-50">Repurpose</h1>
          <p className="mt-1.5 max-w-xl text-sm leading-relaxed text-muted-foreground">
            Long-form videos belong to a project. Create a project first, then add
            footage to turn it into short clips.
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
                Create a project to start finding short clips in long-form videos.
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

  let assets: FootageAsset[] = [];
  let clips: SuggestedClip[] = [];
  let initialError: string | null = null;
  try {
    const [footageData, clipData] = await Promise.all([
      backendFetch<FootageListResponse>(
        `/api/v1/footage?project_id=${activeProject.id}&limit=100`,
        { token },
      ),
      backendFetch<SuggestedClipListResponse>(
        `/api/v1/suggested-clips?project_id=${activeProject.id}&limit=200`,
        { token },
      ),
    ]);
    assets = footageData.items;
    clips = clipData.items;
  } catch (error) {
    initialError =
      error instanceof BackendError ? error.message : "Could not load clip suggestions.";
  }

  const health = await getBackendHealth();
  const features: FeaturesHealth | null = health?.checks.features ?? null;

  return (
    <ClipsView
      projectName={activeProject.name}
      assets={assets}
      clips={clips}
      features={features}
      initialError={initialError}
    />
  );
}
