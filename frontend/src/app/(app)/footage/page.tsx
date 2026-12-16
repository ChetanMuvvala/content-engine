import { cookies } from "next/headers";
import Link from "next/link";
import { FolderKanban } from "lucide-react";
import { FootageView } from "@/components/footage/footage-view";
import { Button } from "@/components/ui/button";
import { BackendError, backendFetch, getBackendHealth } from "@/lib/api/server";
import type {
  DriveFolder,
  DriveFolderListResponse,
  FeaturesHealth,
  FootageAsset,
  FootageListResponse,
  IntegrationListResponse,
  ProjectListResponse,
  SearchResponse,
} from "@/lib/api/types";
import { requireSession } from "@/lib/auth";
import { ACTIVE_PROJECT_COOKIE } from "@/lib/constants";

export const metadata = { title: "Footage" };

const ORIENTATIONS = ["portrait", "landscape", "square"];

interface FootageSearchParams {
  q?: string;
  orientation?: string;
  drive?: string;
}

export default async function FootagePage({
  searchParams,
}: {
  searchParams: Promise<FootageSearchParams>;
}) {
  const session = await requireSession();
  const params = await searchParams;
  const token = session.accessToken;
  const q = (params.q ?? "").trim().slice(0, 200);
  const orientation = ORIENTATIONS.includes(params.orientation ?? "")
    ? (params.orientation as string)
    : "";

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
          <h1 className="text-2xl font-semibold tracking-tight text-zinc-50">Footage</h1>
          <p className="mt-1.5 max-w-xl text-sm leading-relaxed text-muted-foreground">
            Footage belongs to a project. Create a project first, then upload clips
            or import them from Google Drive.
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
                Create a project to start a footage library.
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
  let total = 0;
  let initialError: string | null = null;
  let searchSemantic: boolean | null = null;

  const listQuery = new URLSearchParams({ project_id: activeProject.id });
  if (orientation) listQuery.set("orientation", orientation);

  if (q) {
    const searchQuery = new URLSearchParams({
      project_id: activeProject.id,
      q,
    });
    if (orientation) searchQuery.set("orientation", orientation);
    try {
      const res = await backendFetch<SearchResponse>(
        `/api/v1/footage/search?${searchQuery.toString()}`,
        { token },
      );
      assets = res.items;
      total = res.total;
      searchSemantic = res.semantic;
    } catch (error) {
      // Semantic search can be disabled on the backend; fall back to text matching.
      if (error instanceof BackendError && error.status === 503) {
        try {
          const fallbackQuery = new URLSearchParams(listQuery);
          fallbackQuery.set("q", q);
          const res = await backendFetch<FootageListResponse>(
            `/api/v1/footage?${fallbackQuery.toString()}`,
            { token },
          );
          assets = res.items;
          total = res.total;
          searchSemantic = false;
        } catch (fallbackError) {
          initialError =
            fallbackError instanceof BackendError
              ? fallbackError.message
              : "Could not load footage.";
        }
      } else {
        initialError =
          error instanceof BackendError ? error.message : "Could not load footage.";
      }
    }
  } else {
    try {
      const res = await backendFetch<FootageListResponse>(
        `/api/v1/footage?${listQuery.toString()}`,
        { token },
      );
      assets = res.items;
      total = res.total;
    } catch (error) {
      initialError =
        error instanceof BackendError ? error.message : "Could not load footage.";
    }
  }

  const health = await getBackendHealth();
  const features: FeaturesHealth | null = health?.checks.features ?? null;

  let integrations: IntegrationListResponse["items"] = [];
  let folders: DriveFolder[] = [];
  let driveError: string | null = null;
  try {
    const [integrationData, folderData] = await Promise.all([
      backendFetch<IntegrationListResponse>("/api/v1/integrations", { token }),
      backendFetch<DriveFolderListResponse>(
        `/api/v1/projects/${activeProject.id}/drive-folders`,
        { token },
      ),
    ]);
    integrations = integrationData.items;
    folders = folderData.items;
  } catch (error) {
    driveError =
      error instanceof BackendError ? error.message : "Could not load Drive settings.";
  }
  const driveIntegration = integrations.find(
    (item) => item.provider === "google_drive",
  );
  const flash =
    params.drive === "connected"
      ? "Google Drive connected."
      : params.drive === "error"
        ? "Google Drive connection failed. Try again."
        : null;

  return (
    <FootageView
      projectId={activeProject.id}
      projectName={activeProject.name}
      assets={assets}
      total={total}
      query={{ q, orientation }}
      searchSemantic={searchSemantic}
      initialError={initialError}
      features={features}
      drive={{
        configured: features?.google_drive.status === "configured",
        configuredDetail: features?.google_drive.detail ?? null,
        connected: driveIntegration?.status === "connected",
        accountLabel: driveIntegration?.account_label ?? null,
        folders,
        error: driveError,
      }}
      flash={flash}
    />
  );
}
