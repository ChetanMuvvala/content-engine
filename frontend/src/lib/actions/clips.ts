"use server";

import { revalidatePath } from "next/cache";
import { z } from "zod";
import type { ActionResult } from "@/lib/action-types";
import { BackendError, backendFetch } from "@/lib/api/server";
import type {
  ApproveSuggestedClipResponse,
  Job,
  SuggestClipsResponse,
  SuggestedClip,
} from "@/lib/api/types";
import { getSessionContext } from "@/lib/auth";

const uuidPattern =
  /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;

const idSchema = z.string().regex(uuidPattern, "Invalid id.");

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

function revalidateClips(): void {
  revalidatePath("/clips");
  revalidatePath("/footage");
  revalidatePath("/", "layout");
}

const unauthenticated: ActionResult<never> = {
  ok: false,
  error: "Your session has expired. Sign in again.",
  code: "unauthenticated",
};

export async function suggestClips(
  footageId: string,
): Promise<ActionResult<SuggestClipsResponse>> {
  const parsedId = idSchema.safeParse(footageId);
  if (!parsedId.success) {
    return { ok: false, error: firstIssue(parsedId.error), code: "validation_error" };
  }
  const token = await actionToken();
  if (!token) return unauthenticated;

  try {
    const data = await backendFetch<SuggestClipsResponse>(
      `/api/v1/footage/${parsedId.data}/suggest-clips`,
      { method: "POST", token },
    );
    revalidateClips();
    return { ok: true, data };
  } catch (error) {
    return { ok: false, error: toErrorMessage(error) };
  }
}

export async function approveSuggestedClip(
  clipId: string,
): Promise<ActionResult<ApproveSuggestedClipResponse>> {
  const parsedId = idSchema.safeParse(clipId);
  if (!parsedId.success) {
    return { ok: false, error: firstIssue(parsedId.error), code: "validation_error" };
  }
  const token = await actionToken();
  if (!token) return unauthenticated;

  try {
    const data = await backendFetch<ApproveSuggestedClipResponse>(
      `/api/v1/suggested-clips/${parsedId.data}/approve`,
      { method: "POST", token },
    );
    revalidateClips();
    return { ok: true, data };
  } catch (error) {
    return { ok: false, error: toErrorMessage(error) };
  }
}

export async function rejectSuggestedClip(
  clipId: string,
): Promise<ActionResult<SuggestedClip>> {
  const parsedId = idSchema.safeParse(clipId);
  if (!parsedId.success) {
    return { ok: false, error: firstIssue(parsedId.error), code: "validation_error" };
  }
  const token = await actionToken();
  if (!token) return unauthenticated;

  try {
    const data = await backendFetch<SuggestedClip>(
      `/api/v1/suggested-clips/${parsedId.data}/reject`,
      { method: "POST", token },
    );
    revalidateClips();
    return { ok: true, data };
  } catch (error) {
    return { ok: false, error: toErrorMessage(error) };
  }
}

export async function retryClipJob(jobId: string): Promise<ActionResult<Job>> {
  const parsedId = idSchema.safeParse(jobId);
  if (!parsedId.success) {
    return { ok: false, error: firstIssue(parsedId.error), code: "validation_error" };
  }
  const token = await actionToken();
  if (!token) return unauthenticated;

  try {
    const data = await backendFetch<Job>(`/api/v1/jobs/${parsedId.data}/retry`, {
      method: "POST",
      token,
    });
    revalidateClips();
    return { ok: true, data };
  } catch (error) {
    return { ok: false, error: toErrorMessage(error) };
  }
}
