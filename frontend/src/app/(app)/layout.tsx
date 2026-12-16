import { cookies } from "next/headers";
import { redirect } from "next/navigation";
import { SetupRequired } from "@/components/setup-required";
import { AppShell, type ApiStatus } from "@/components/shell/app-shell";
import { backendFetch, getBackendHealth } from "@/lib/api/server";
import type { ProjectListResponse } from "@/lib/api/types";
import { getSessionContext } from "@/lib/auth";
import { ACTIVE_PROJECT_COOKIE } from "@/lib/constants";
import { isSupabaseConfigured } from "@/lib/supabase/config";

// The dashboard reads the session and user data on every request.
export const dynamic = "force-dynamic";

export default async function AppLayout({
  children,
}: {
  children: React.ReactNode;
}) {
  if (!isSupabaseConfigured()) {
    return <SetupRequired />;
  }

  const session = await getSessionContext();
  if (!session) {
    redirect("/login");
  }

  let projects: ProjectListResponse["items"] = [];
  try {
    const data = await backendFetch<ProjectListResponse>("/api/v1/projects", {
      token: session.accessToken,
    });
    projects = data.items;
  } catch {
    // The header shows API status; the Projects page shows the detailed error.
    projects = [];
  }

  const health = await getBackendHealth();
  let apiStatus: ApiStatus = "offline";
  if (health) {
    apiStatus = health.status === "ok" ? "online" : "degraded";
  }

  const cookieStore = await cookies();
  const storedProjectId = cookieStore.get(ACTIVE_PROJECT_COOKIE)?.value;
  const activeProjectId =
    projects.find((project) => project.id === storedProjectId)?.id ??
    projects[0]?.id ??
    null;

  return (
    <AppShell
      user={{ email: session.email }}
      projects={projects.map((project) => ({
        id: project.id,
        name: project.name,
        status: project.status,
      }))}
      activeProjectId={activeProjectId}
      apiStatus={apiStatus}
    >
      {children}
    </AppShell>
  );
}
