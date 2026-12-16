"use server";

import { revalidatePath } from "next/cache";
import { z } from "zod";
import type { ActionResult } from "@/lib/action-types";
import { BackendError, backendFetch } from "@/lib/api/server";
import type {
  Creator,
  CreatorListResponse,
  CreatorSyncResponse,
  ImportVideoResponse,
  ResearchVideoSort,
  VideoListResponse,
  VideoReferenceResponse,
} from "@/lib/api/types";
import { getSessionContext } from "@/lib/auth";

const uuidPattern =
  /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;

const idSchema = z.string().regex(uuidPattern, "Invalid id.");

const addCreatorSchema = z.object({
  projectId: idSchema,
  account: z.string().trim().min(1, "Enter a channel handle, URL or name.").max(400),
});

const importVideoSchema = z.object({
  projectId: idSchema,
  url: z.string().trim().min(5, "Enter a YouTube video link.").max(500),
});

const videoReferenceSchema = z.object({
  projectId: idSchema,
  videoId: idSchema,
});

const researchStateSchema = z.object({
  projectId: idSchema,
  sort: z.enum(["outlier", "views", "date"]),
});

function toErrorMessage(error: unknown): string {
  if (error instanceof BackendError) {
    return error.message;
  }
  return "Something went wrong. Try again.";
}

function firstIssue(error: z.ZodError): string {
  return error.issues[0]?.message ?? "Invalid input.";
}

async function actionToken(): Promise<string | null> {
  const session = await getSessionContext();
  return session?.accessToken ?? null;
}

function revalidateResearch(): void {
  revalidatePath("/research");
  revalidatePath("/references");
  revalidatePath("/saved");
  revalidatePath("/", "layout");
}

const unauthenticated: ActionResult<never> = {
  ok: false,
  error: "Your session has expired. Sign in again.",
  code: "unauthenticated",
};

export async function addCreator(input: {
  projectId: string;
  account: string;
}): Promise<ActionResult<Creator>> {
  const parsed = addCreatorSchema.safeParse(input);
  if (!parsed.success) {
    return { ok: false, error: firstIssue(parsed.error), code: "validation_error" };
  }
  const token = await actionToken();
  if (!token) return unauthenticated;
  try {
    const data = await backendFetch<Creator>("/api/v1/research/creators", {
      method: "POST",
      token,
      body: {
        project_id: parsed.data.projectId,
        account: parsed.data.account,
      },
    });
    revalidateResearch();
    return { ok: true, data };
  } catch (error) {
    return { ok: false, error: toErrorMessage(error) };
  }
}

export async function syncCreator(
  creatorId: string,
): Promise<ActionResult<CreatorSyncResponse>> {
  const parsed = idSchema.safeParse(creatorId);
  if (!parsed.success) {
    return { ok: false, error: firstIssue(parsed.error), code: "validation_error" };
  }
  const token = await actionToken();
  if (!token) return unauthenticated;
  try {
    const data = await backendFetch<CreatorSyncResponse>(
      `/api/v1/research/creators/${parsed.data}/sync`,
      { method: "POST", token },
    );
    revalidateResearch();
    return { ok: true, data };
  } catch (error) {
    return { ok: false, error: toErrorMessage(error) };
  }
}

export async function deleteCreator(creatorId: string): Promise<ActionResult<{ id: string }>> {
  const parsed = idSchema.safeParse(creatorId);
  if (!parsed.success) {
    return { ok: false, error: firstIssue(parsed.error), code: "validation_error" };
  }
  const token = await actionToken();
  if (!token) return unauthenticated;
  try {
    await backendFetch<void>(`/api/v1/research/creators/${parsed.data}`, {
      method: "DELETE",
      token,
    });
    revalidateResearch();
    return { ok: true, data: { id: parsed.data } };
  } catch (error) {
    return { ok: false, error: toErrorMessage(error) };
  }
}

export async function importVideo(input: {
  projectId: string;
  url: string;
}): Promise<ActionResult<ImportVideoResponse>> {
  const parsed = importVideoSchema.safeParse(input);
  if (!parsed.success) {
    return { ok: false, error: firstIssue(parsed.error), code: "validation_error" };
  }
  const token = await actionToken();
  if (!token) return unauthenticated;
  try {
    const data = await backendFetch<ImportVideoResponse>("/api/v1/research/videos/import", {
      method: "POST",
      token,
      body: { project_id: parsed.data.projectId, url: parsed.data.url },
    });
    revalidateResearch();
    return { ok: true, data };
  } catch (error) {
    return { ok: false, error: toErrorMessage(error) };
  }
}

export async function createVideoReference(input: {
  projectId: string;
  videoId: string;
}): Promise<ActionResult<VideoReferenceResponse>> {
  const parsed = videoReferenceSchema.safeParse(input);
  if (!parsed.success) {
    return { ok: false, error: firstIssue(parsed.error), code: "validation_error" };
  }
  const token = await actionToken();
  if (!token) return unauthenticated;
  try {
    const data = await backendFetch<VideoReferenceResponse>(
      `/api/v1/research/videos/${parsed.data.videoId}/reference`,
      {
        method: "POST",
        token,
        body: { project_id: parsed.data.projectId },
      },
    );
    revalidateResearch();
    return { ok: true, data };
  } catch (error) {
    return { ok: false, error: toErrorMessage(error) };
  }
}

export async function getResearchState(input: {
  projectId: string;
  sort: ResearchVideoSort;
}): Promise<ActionResult<{ creators: CreatorListResponse; videos: VideoListResponse }>> {
  const parsed = researchStateSchema.safeParse(input);
  if (!parsed.success) {
    return { ok: false, error: firstIssue(parsed.error), code: "validation_error" };
  }
  const token = await actionToken();
  if (!token) return unauthenticated;
  try {
    const [creators, videos] = await Promise.all([
      backendFetch<CreatorListResponse>(
        `/api/v1/research/creators?project_id=${parsed.data.projectId}&limit=100`,
        { token },
      ),
      backendFetch<VideoListResponse>(
        `/api/v1/research/videos?project_id=${parsed.data.projectId}&sort=${parsed.data.sort}&limit=100`,
        { token },
      ),
    ]);
    return { ok: true, data: { creators, videos } };
  } catch (error) {
    return { ok: false, error: toErrorMessage(error) };
  }
}
