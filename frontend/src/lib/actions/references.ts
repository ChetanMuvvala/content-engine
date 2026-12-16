"use server";

import { revalidatePath } from "next/cache";
import { z } from "zod";
import type { ActionResult } from "@/lib/action-types";
import { BackendError, backendFetch } from "@/lib/api/server";
import type {
  AnalyzeReferenceResponse,
  CompleteReferenceUploadResponse,
  EditBlueprint,
  Job,
  ReferenceUploadResponse,
} from "@/lib/api/types";
import { getSessionContext } from "@/lib/auth";

const uuidPattern =
  /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;

const idSchema = z.string().regex(uuidPattern, "Invalid id.");

const uploadSchema = z.object({
  projectId: idSchema,
  filename: z.string().trim().min(1, "A file name is required.").max(500),
  sizeBytes: z.number().int().positive("The file is empty."),
  mimeType: z.string().trim().max(120).optional(),
  title: z.string().trim().max(300).optional(),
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

function revalidateReferences(): void {
  revalidatePath("/references");
  revalidatePath("/", "layout");
}

const unauthenticated: ActionResult<never> = {
  ok: false,
  error: "Your session has expired. Sign in again.",
  code: "unauthenticated",
};

export async function createReferenceUpload(input: {
  projectId: string;
  filename: string;
  sizeBytes: number;
  mimeType?: string;
  title?: string;
}): Promise<ActionResult<ReferenceUploadResponse>> {
  const parsed = uploadSchema.safeParse(input);
  if (!parsed.success) {
    return { ok: false, error: firstIssue(parsed.error), code: "validation_error" };
  }
  const token = await actionToken();
  if (!token) return unauthenticated;

  try {
    const data = await backendFetch<ReferenceUploadResponse>("/api/v1/references/uploads", {
      method: "POST",
      token,
      body: {
        project_id: parsed.data.projectId,
        filename: parsed.data.filename,
        size_bytes: parsed.data.sizeBytes,
        mime_type: parsed.data.mimeType || null,
        title: parsed.data.title || null,
      },
    });
    revalidateReferences();
    return { ok: true, data };
  } catch (error) {
    return { ok: false, error: toErrorMessage(error) };
  }
}

export async function completeReferenceUpload(
  referenceId: string,
): Promise<ActionResult<CompleteReferenceUploadResponse>> {
  const parsedId = idSchema.safeParse(referenceId);
  if (!parsedId.success) {
    return { ok: false, error: firstIssue(parsedId.error), code: "validation_error" };
  }
  const token = await actionToken();
  if (!token) return unauthenticated;

  try {
    const data = await backendFetch<CompleteReferenceUploadResponse>(
      `/api/v1/references/${parsedId.data}/complete`,
      { method: "POST", token },
    );
    revalidateReferences();
    return { ok: true, data };
  } catch (error) {
    return { ok: false, error: toErrorMessage(error) };
  }
}

export async function analyzeReference(
  referenceId: string,
): Promise<ActionResult<AnalyzeReferenceResponse>> {
  const parsedId = idSchema.safeParse(referenceId);
  if (!parsedId.success) {
    return { ok: false, error: firstIssue(parsedId.error), code: "validation_error" };
  }
  const token = await actionToken();
  if (!token) return unauthenticated;

  try {
    const data = await backendFetch<AnalyzeReferenceResponse>(
      `/api/v1/references/${parsedId.data}/analyze`,
      { method: "POST", token },
    );
    revalidateReferences();
    return { ok: true, data };
  } catch (error) {
    return { ok: false, error: toErrorMessage(error) };
  }
}

export async function deleteReference(
  referenceId: string,
): Promise<ActionResult<{ id: string }>> {
  const parsedId = idSchema.safeParse(referenceId);
  if (!parsedId.success) {
    return { ok: false, error: firstIssue(parsedId.error), code: "validation_error" };
  }
  const token = await actionToken();
  if (!token) return unauthenticated;

  try {
    await backendFetch<void>(`/api/v1/references/${parsedId.data}`, {
      method: "DELETE",
      token,
    });
    revalidateReferences();
    return { ok: true, data: { id: parsedId.data } };
  } catch (error) {
    return { ok: false, error: toErrorMessage(error) };
  }
}

export async function retryReferenceJob(jobId: string): Promise<ActionResult<Job>> {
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
    revalidateReferences();
    return { ok: true, data };
  } catch (error) {
    return { ok: false, error: toErrorMessage(error) };
  }
}

export async function getReferenceBlueprint(
  referenceId: string,
  version?: number,
): Promise<ActionResult<EditBlueprint>> {
  const parsedId = idSchema.safeParse(referenceId);
  if (!parsedId.success) {
    return { ok: false, error: firstIssue(parsedId.error), code: "validation_error" };
  }
  const token = await actionToken();
  if (!token) return unauthenticated;

  try {
    const query = version !== undefined ? `?version=${version}` : "";
    const data = await backendFetch<EditBlueprint>(
      `/api/v1/references/${parsedId.data}/blueprint${query}`,
      { token },
    );
    return { ok: true, data };
  } catch (error) {
    return { ok: false, error: toErrorMessage(error) };
  }
}

export async function updateBlueprint(
  blueprintId: string,
  input: { name?: string; isTemplate?: boolean },
): Promise<ActionResult<EditBlueprint>> {
  const parsedId = idSchema.safeParse(blueprintId);
  if (!parsedId.success) {
    return { ok: false, error: firstIssue(parsedId.error), code: "validation_error" };
  }
  const body: Record<string, unknown> = {};
  if (input.name !== undefined) {
    const name = input.name.trim();
    if (!name || name.length > 120) {
      return { ok: false, error: "Use a name between 1 and 120 characters.", code: "validation_error" };
    }
    body.name = name;
  }
  if (input.isTemplate !== undefined) {
    body.is_template = input.isTemplate;
  }
  if (Object.keys(body).length === 0) {
    return { ok: false, error: "Nothing to update.", code: "validation_error" };
  }
  const token = await actionToken();
  if (!token) return unauthenticated;

  try {
    const data = await backendFetch<EditBlueprint>(`/api/v1/blueprints/${parsedId.data}`, {
      method: "PATCH",
      token,
      body,
    });
    revalidateReferences();
    return { ok: true, data };
  } catch (error) {
    return { ok: false, error: toErrorMessage(error) };
  }
}
