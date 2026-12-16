import { cookies } from "next/headers";
import { ProjectsView } from "@/components/projects/projects-view";
import { BackendError, backendFetch } from "@/lib/api/server";
import type { Project, ProjectListResponse } from "@/lib/api/types";
import { requireSession } from "@/lib/auth";
import { ACTIVE_PROJECT_COOKIE } from "@/lib/constants";

export const metadata = { title: "Projects" };

export default async function ProjectsPage() {
  const session = await requireSession();

  let projects: Project[] = [];
  let loadError: string | null = null;

  try {
    const data = await backendFetch<ProjectListResponse>("/api/v1/projects", {
      token: session.accessToken,
    });
    projects = data.items;
  } catch (error) {
    loadError =
      error instanceof BackendError ? error.message : "Could not load projects.";
  }

  const cookieStore = await cookies();
  const storedProjectId = cookieStore.get(ACTIVE_PROJECT_COOKIE)?.value;
  const activeProjectId =
    projects.find((project) => project.id === storedProjectId)?.id ??
    projects[0]?.id ??
    null;

  return (
    <ProjectsView
      initialProjects={projects}
      activeProjectId={activeProjectId}
      loadError={loadError}
    />
  );
}
