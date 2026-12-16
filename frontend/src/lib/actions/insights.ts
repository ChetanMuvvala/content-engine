"use server";

import { revalidatePath } from "next/cache";
import { z } from "zod";
import type { ActionResult } from "@/lib/action-types";
import { BackendError, backendFetch } from "@/lib/api/server";
import type {
  Comment,
  CommentListResponse,
  CommentSyncResponse,
  ConnectResponse,
  InsightsResponse,
  InsightsState,
  PerformanceSnapshot,
  PerformanceSyncResponse,
  Publication,
  PublicationListResponse,
  PublicationScheduleResponse,
} from "@/lib/api/types";
import { getSessionContext } from "@/lib/auth";

const uuidPattern =
  /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;
const idSchema = z.string().regex(uuidPattern, "Invalid id.");

const optionalMetric = z.number().int().min(0).nullable();

const manualSnapshotSchema = z.object({
  contentItemId: idSchema,
  platform: z.enum(["youtube", "instagram", "tiktok", "other"]),
  url: z.string().trim().max(500).optional(),
  views: optionalMetric,
  likes: optionalMetric,
  comments: optionalMetric,
  shares: optionalMetric,
  saves: optionalMetric,
});

const scheduleSchema = z.object({
  contentItemId: idSchema,
  title: z.string().trim().min(1, "Enter a title.").max(100),
  description: z.string().trim().max(5000),
  privacy: z.enum(["private", "unlisted", "public"]),
  scheduledFor: z.string().datetime({ offset: true }).optional(),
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

function revalidateInsights(): void {
  revalidatePath("/insights");
  revalidatePath("/content");
  revalidatePath("/", "layout");
}

const unauthenticated: ActionResult<never> = {
  ok: false,
  error: "Your session has expired. Sign in again.",
  code: "unauthenticated",
};

function projectQuery(projectId: string | null, extra = ""): string {
  const params = new URLSearchParams();
  if (projectId) params.set("project_id", projectId);
  if (extra) params.set("limit", extra);
  const query = params.toString();
  return query ? `?${query}` : "";
}

export async function getInsightsState(
  projectId: string | null,
): Promise<ActionResult<InsightsState>> {
  const token = await actionToken();
  if (!token) return unauthenticated;
  try {
    const query = projectId ? `?project_id=${projectId}` : "";
    const listQuery = projectQuery(projectId, "100");
    const [insights, publications, comments] = await Promise.all([
      backendFetch<InsightsResponse>(`/api/v1/insights${query}`, { token }),
      backendFetch<PublicationListResponse>(`/api/v1/publishing${listQuery}`, { token }),
      backendFetch<CommentListResponse>(`/api/v1/comments${listQuery}`, { token }),
    ]);
    return {
      ok: true,
      data: {
        insights,
        publications: publications.items,
        comments: comments.items,
      },
    };
  } catch (error) {
    return { ok: false, error: toErrorMessage(error) };
  }
}

export async function connectYouTube(): Promise<ActionResult<ConnectResponse>> {
  const token = await actionToken();
  if (!token) return unauthenticated;
  try {
    const data = await backendFetch<ConnectResponse>(
      "/api/v1/integrations/youtube/connect",
      { method: "POST", token },
    );
    return { ok: true, data };
  } catch (error) {
    return { ok: false, error: toErrorMessage(error) };
  }
}

export async function disconnectYouTube(): Promise<ActionResult<{ message: string }>> {
  const token = await actionToken();
  if (!token) return unauthenticated;
  try {
    await backendFetch("/api/v1/integrations/youtube", { method: "DELETE", token });
    revalidateInsights();
    return { ok: true, data: { message: "YouTube disconnected." } };
  } catch (error) {
    return { ok: false, error: toErrorMessage(error) };
  }
}

export async function syncPerformance(): Promise<ActionResult<PerformanceSyncResponse>> {
  const token = await actionToken();
  if (!token) return unauthenticated;
  try {
    const data = await backendFetch<PerformanceSyncResponse>(
      "/api/v1/performance/sync",
      { method: "POST", token, body: { platform: "youtube" } },
    );
    revalidateInsights();
    return { ok: true, data };
  } catch (error) {
    return { ok: false, error: toErrorMessage(error) };
  }
}

export async function syncComments(): Promise<ActionResult<CommentSyncResponse>> {
  const token = await actionToken();
  if (!token) return unauthenticated;
  try {
    const data = await backendFetch<CommentSyncResponse>(
      "/api/v1/comments/sync",
      { method: "POST", token, body: {} },
    );
    revalidateInsights();
    return { ok: true, data };
  } catch (error) {
    return { ok: false, error: toErrorMessage(error) };
  }
}

export async function addManualSnapshot(input: {
  contentItemId: string;
  platform: "youtube" | "instagram" | "tiktok" | "other";
  url?: string;
  views: number | null;
  likes: number | null;
  comments: number | null;
  shares: number | null;
  saves: number | null;
}): Promise<ActionResult<PerformanceSnapshot>> {
  const parsed = manualSnapshotSchema.safeParse(input);
  if (!parsed.success) {
    return { ok: false, error: firstIssue(parsed.error), code: "validation_error" };
  }
  const data = parsed.data;
  if (
    [data.views, data.likes, data.comments, data.shares, data.saves].every(
      (value) => value === null,
    )
  ) {
    return {
      ok: false,
      error: "Enter at least one metric (views, likes, comments, shares or saves).",
      code: "validation_error",
    };
  }
  const token = await actionToken();
  if (!token) return unauthenticated;
  try {
    const snapshot = await backendFetch<PerformanceSnapshot>(
      "/api/v1/performance/snapshots",
      {
        method: "POST",
        token,
        body: {
          content_item_id: data.contentItemId,
          platform: data.platform,
          url: data.url ? data.url : null,
          views: data.views,
          likes: data.likes,
          comments: data.comments,
          shares: data.shares,
          saves: data.saves,
        },
      },
    );
    revalidateInsights();
    return { ok: true, data: snapshot };
  } catch (error) {
    return { ok: false, error: toErrorMessage(error) };
  }
}

export async function schedulePublication(input: {
  contentItemId: string;
  title: string;
  description: string;
  privacy: "private" | "unlisted" | "public";
  scheduledFor?: string;
}): Promise<ActionResult<PublicationScheduleResponse>> {
  const parsed = scheduleSchema.safeParse(input);
  if (!parsed.success) {
    return { ok: false, error: firstIssue(parsed.error), code: "validation_error" };
  }
  const token = await actionToken();
  if (!token) return unauthenticated;
  try {
    const data = await backendFetch<PublicationScheduleResponse>(
      "/api/v1/publishing/youtube/schedule",
      {
        method: "POST",
        token,
        body: {
          content_item_id: parsed.data.contentItemId,
          platform: "youtube",
          title: parsed.data.title,
          description: parsed.data.description,
          privacy: parsed.data.privacy,
          scheduled_for: parsed.data.scheduledFor,
        },
      },
    );
    revalidateInsights();
    return { ok: true, data };
  } catch (error) {
    return { ok: false, error: toErrorMessage(error) };
  }
}

export async function cancelPublication(
  publicationId: string,
): Promise<ActionResult<Publication>> {
  const parsed = idSchema.safeParse(publicationId);
  if (!parsed.success) {
    return { ok: false, error: "Invalid publication id.", code: "validation_error" };
  }
  const token = await actionToken();
  if (!token) return unauthenticated;
  try {
    const data = await backendFetch<Publication>(
      `/api/v1/publishing/${parsed.data}/cancel`,
      { method: "POST", token },
    );
    revalidateInsights();
    return { ok: true, data };
  } catch (error) {
    return { ok: false, error: toErrorMessage(error) };
  }
}

export async function replyToComment(
  commentId: string,
  text: string,
): Promise<ActionResult<Comment>> {
  if (!idSchema.safeParse(commentId).success) {
    return { ok: false, error: "Invalid comment id.", code: "validation_error" };
  }
  const cleaned = text.trim();
  if (!cleaned) {
    return { ok: false, error: "Write a reply first.", code: "validation_error" };
  }
  if (cleaned.length > 2000) {
    return { ok: false, error: "Keep the reply under 2000 characters.", code: "validation_error" };
  }
  const token = await actionToken();
  if (!token) return unauthenticated;
  try {
    const data = await backendFetch<Comment>(
      `/api/v1/comments/${commentId}/reply`,
      { method: "POST", token, body: { text: cleaned } },
    );
    revalidateInsights();
    return { ok: true, data };
  } catch (error) {
    return { ok: false, error: toErrorMessage(error) };
  }
}

export async function ignoreComment(commentId: string): Promise<ActionResult<Comment>> {
  if (!idSchema.safeParse(commentId).success) {
    return { ok: false, error: "Invalid comment id.", code: "validation_error" };
  }
  const token = await actionToken();
  if (!token) return unauthenticated;
  try {
    const data = await backendFetch<Comment>(
      `/api/v1/comments/${commentId}/ignore`,
      { method: "POST", token },
    );
    revalidateInsights();
    return { ok: true, data };
  } catch (error) {
    return { ok: false, error: toErrorMessage(error) };
  }
}
