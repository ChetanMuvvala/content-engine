import { cookies } from "next/headers";
import { BarChart3 } from "lucide-react";
import { InsightsView } from "@/components/insights/insights-view";
import { BackendError, backendFetch, getBackendHealth } from "@/lib/api/server";
import type {
  CommentListResponse,
  ContentListResponse,
  InsightsResponse,
  IntegrationListResponse,
  PublicationListResponse,
} from "@/lib/api/types";
import { requireSession } from "@/lib/auth";
import { ACTIVE_PROJECT_COOKIE } from "@/lib/constants";

export const metadata = { title: "Insights" };

export default async function InsightsPage({
  searchParams,
}: {
  searchParams?: Promise<{ youtube?: string }>;
}) {
  const session = await requireSession();
  const token = session.accessToken;
  const params = searchParams ? await searchParams : {};

  const cookieStore = await cookies();
  const storedProjectId = cookieStore.get(ACTIVE_PROJECT_COOKIE)?.value;

  let projects: Array<{ id: string; name: string }> = [];
  try {
    const data = await backendFetch<{ items: Array<{ id: string; name: string }> }>(
      "/api/v1/projects",
      { token },
    );
    projects = data.items;
  } catch {
    projects = [];
  }
  const activeProject =
    projects.find((project) => project.id === storedProjectId) ?? projects[0] ?? null;
  const projectId = activeProject?.id ?? null;

  const projectQuery = projectId ? `?project_id=${projectId}` : "";
  const listQuery = projectId
    ? `?project_id=${projectId}&limit=100`
    : "?limit=100";

  async function safe<T>(promise: Promise<T>, fallback: T): Promise<T> {
    try {
      return await promise;
    } catch {
      return fallback;
    }
  }

  let initialError: string | null = null;
  let insights: InsightsResponse | null = null;
  try {
    insights = await backendFetch<InsightsResponse>(`/api/v1/insights${projectQuery}`, {
      token,
    });
  } catch (error) {
    initialError =
      error instanceof BackendError ? error.message : "Could not load insights.";
  }

  const [publications, comments, content, integrations, health] = await Promise.all([
      safe<PublicationListResponse>(
        backendFetch<PublicationListResponse>(`/api/v1/publishing${listQuery}`, { token }),
        { items: [], total: 0 },
      ),
      safe<CommentListResponse>(
        backendFetch<CommentListResponse>(`/api/v1/comments${listQuery}`, { token }),
        { items: [], total: 0 },
      ),
      safe<ContentListResponse>(
        backendFetch<ContentListResponse>(`/api/v1/content?limit=100`, { token }),
        { items: [], total: 0 },
      ),
      safe<IntegrationListResponse>(
        backendFetch<IntegrationListResponse>("/api/v1/integrations", { token }),
        { items: [] },
      ),
      getBackendHealth(),
    ]);

  const youtubeIntegration =
    integrations.items.find(
      (item) => item.provider === "youtube" && item.status === "connected",
    ) ?? null;
  const features = health?.checks.features ?? null;

  return (
    <div className="space-y-5">
      <div className="flex items-start gap-3">
        <div className="grid size-10 shrink-0 place-items-center rounded-xl border border-violet-400/20 bg-violet-500/10 text-violet-300">
          <BarChart3 className="size-5" />
        </div>
        <div className="min-w-0">
          <h1 className="text-2xl font-semibold tracking-tight text-zinc-50">Insights</h1>
          <p className="mt-1 max-w-2xl text-sm leading-relaxed text-muted-foreground">
            Performance tracking, publishing and comments. Publish rendered videos to YouTube,
            track engagement by platform, and see the templates and hooks that perform best.
            {activeProject ? ` Showing ${activeProject.name}.` : " Showing all projects."}
          </p>
        </div>
      </div>
      <InsightsView
        projectId={projectId}
        projectName={activeProject?.name ?? null}
        contentItems={content.items}
        initialInsights={insights}
        initialPublications={publications.items}
        initialComments={comments.items}
        initialYouTube={youtubeIntegration}
        publishConfigured={
          features?.youtube_publishing
            ? features.youtube_publishing.status === "configured"
            : true
        }
        apiKeyConfigured={
          features?.youtube ? features.youtube.status === "configured" : false
        }
        connectionResult={params.youtube ?? null}
        initialError={initialError}
      />
    </div>
  );
}
