import { cookies } from "next/headers";
import Link from "next/link";
import { FolderKanban } from "lucide-react";
import { ResearchView } from "@/components/research/research-view";
import { Button } from "@/components/ui/button";
import { BackendError, backendFetch, getBackendHealth } from "@/lib/api/server";
import type {
  CreatorListResponse,
  FeaturesHealth,
  ProjectListResponse,
  ResearchVideoSort,
  VideoListResponse,
} from "@/lib/api/types";
import { requireSession } from "@/lib/auth";
import { ACTIVE_PROJECT_COOKIE } from "@/lib/constants";

export const metadata = { title: "Research" };

function parseSort(value: string | undefined): ResearchVideoSort {
  if (value === "views" || value === "date") return value;
  return "outlier";
}

export default async function ResearchPage({
  searchParams,
}: {
  searchParams?: Promise<{ sort?: string }>;
}) {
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
          <h1 className="text-2xl font-semibold tracking-tight text-zinc-50">Research</h1>
          <p className="mt-1.5 max-w-xl text-sm leading-relaxed text-muted-foreground">
            Creators and outlier videos belong to a project. Create a project
            first to track creators and find outlier videos.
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
                Create a project to start researching creators.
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

  const params = searchParams ? await searchParams : {};
  const sort = parseSort(params?.sort);

  let initialCreators: CreatorListResponse = { items: [], total: 0 };
  let initialVideos: VideoListResponse = {
    items: [],
    total: 0,
    stats: { creators: 0, videos: 0, outliers: 0, above_average: 0 },
  };
  let initialError: string | null = null;
  try {
    const [creators, videos] = await Promise.all([
      backendFetch<CreatorListResponse>(
        `/api/v1/research/creators?project_id=${activeProject.id}&limit=100`,
        { token },
      ),
      backendFetch<VideoListResponse>(
        `/api/v1/research/videos?project_id=${activeProject.id}&sort=${sort}&limit=100`,
        { token },
      ),
    ]);
    initialCreators = creators;
    initialVideos = videos;
  } catch (error) {
    initialError =
      error instanceof BackendError ? error.message : "Could not load research data.";
  }

  const health = await getBackendHealth();
  const features: FeaturesHealth | null = health?.checks.features ?? null;

  return (
    <ResearchView
      projectId={activeProject.id}
      projectName={activeProject.name}
      initialSort={sort}
      initialCreators={initialCreators.items}
      initialCreatorsTotal={initialCreators.total}
      initialVideos={initialVideos.items}
      initialStats={initialVideos.stats}
      initialTotal={initialVideos.total}
      features={features}
      initialError={initialError}
    />
  );
}
