import { cookies } from "next/headers";
import Link from "next/link";
import { FolderKanban } from "lucide-react";
import { ContentView } from "@/components/content/content-view";
import { Button } from "@/components/ui/button";
import { BackendError, backendFetch, getBackendHealth } from "@/lib/api/server";
import type {
  BrandKit,
  BrandKitListResponse,
  ContentItem,
  ContentListResponse,
  FeaturesHealth,
  FootageAsset,
  FootageListResponse,
  ProjectListResponse,
  ReferenceListResponse,
  ReferenceVideo,
  Render,
  RenderListResponse,
  StyleListResponse,
  StyleSummary,
} from "@/lib/api/types";
import { requireSession } from "@/lib/auth";
import { ACTIVE_PROJECT_COOKIE } from "@/lib/constants";

export const metadata = { title: "Content" };

export default async function ContentPage({
  searchParams,
}: {
  searchParams?: Promise<{ id?: string; style?: string }>;
}) {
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
          <h1 className="text-2xl font-semibold tracking-tight text-zinc-50">Content</h1>
          <p className="mt-1.5 max-w-xl text-sm leading-relaxed text-muted-foreground">
            Content drafts belong to a project. Create a project first, then
            turn an analyzed reference into a draft with your own footage.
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
                Create a project to start creating short-form content.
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
  try {
    const data = await backendFetch<ReferenceListResponse>(
      `/api/v1/references?project_id=${activeProject.id}&limit=100`,
      { token },
    );
    references = data.items.filter((reference) => reference.latest_blueprint !== null);
  } catch {
    references = [];
  }

  let styles: StyleSummary[] = [];
  let stylesError: string | null = null;
  try {
    const data = await backendFetch<StyleListResponse>("/api/v1/styles", { token });
    styles = data.items;
  } catch (error) {
    stylesError =
      error instanceof BackendError ? error.message : "Could not load the style menu.";
  }

  let footage: FootageAsset[] = [];
  try {
    const data = await backendFetch<FootageListResponse>(
      `/api/v1/footage?project_id=${activeProject.id}&status=ready&limit=100`,
      { token },
    );
    footage = data.items.filter((asset) => asset.status === "ready");
  } catch {
    footage = [];
  }

  let items: ContentItem[] = [];
  let total = 0;
  let initialError: string | null = null;
  try {
    const data = await backendFetch<ContentListResponse>(
      `/api/v1/content?project_id=${activeProject.id}&limit=100`,
      { token },
    );
    items = data.items;
    total = data.total;
  } catch (error) {
    initialError =
      error instanceof BackendError ? error.message : "Could not load content items.";
  }

  const params = searchParams ? await searchParams : {};
  const listSelection = items.find((item) => item.id === params?.id) ?? items[0] ?? null;
  let selected: ContentItem | null = listSelection;
  let initialRenders: Render[] = [];
  if (listSelection) {
    try {
      const [detail, renders] = await Promise.all([
        backendFetch<ContentItem>(`/api/v1/content/${listSelection.id}`, { token }),
        backendFetch<RenderListResponse>(
          `/api/v1/content/${listSelection.id}/renders`,
          { token },
        ),
      ]);
      selected = detail;
      initialRenders = renders.items;
    } catch {
      // Keep the list item as a fallback; the client refreshes it on demand.
    }
  }

  let brandKits: BrandKit[] = [];
  try {
    const data = await backendFetch<BrandKitListResponse>("/api/v1/brand-kits", { token });
    brandKits = data.items;
  } catch {
    brandKits = [];
  }

  const health = await getBackendHealth();
  const features: FeaturesHealth | null = health?.checks.features ?? null;

  return (
    <ContentView
      projectId={activeProject.id}
      projectName={activeProject.name}
      analyzedReferences={references}
      initialItems={items}
      total={total}
      initialSelected={selected}
      initialRenders={initialRenders}
      features={features}
      brandKits={brandKits}
      initialError={initialError}
      styles={styles}
      stylesError={stylesError}
      footage={footage}
      initialStyleId={typeof params?.style === "string" ? params.style : null}
    />
  );
}
