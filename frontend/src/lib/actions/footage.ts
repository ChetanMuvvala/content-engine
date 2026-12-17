"use server";

import { revalidatePath } from "next/cache";
import { z } from "zod";
import type { ActionResult } from "@/lib/action-types";
import { BackendError, backendFetch } from "@/lib/api/server";
import type {
  CleanupApplyInput,
  CleanupApplyResponse,
  CleanupPlan,
  CompleteUploadResponse,
  DriveFolderAddResponse,
  DriveFolderBrowseResponse,
  DriveFolderListResponse,
  FootageAsset,
  FootageScene,
  FootageUpdateInput,
  Job,
  ScenesResponse,
  TranscriptResponse,
  UploadResponse,
} from "@/lib/api/types";
import { getSessionContext } from "@/lib/auth";

const uuidPattern =
  /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;

const idSchema = z.string().regex(uuidPattern, "Invalid id.");
const providerFolderIdSchema = z.string().trim().min(1).max(200);

const uploadSchema = z.object({
  projectId: idSchema,
  filename: z.string().trim().min(1, "A file name is required.").max(500),
  sizeBytes: z.number().int().positive("The file is empty."),
  mimeType: z.string().trim().max(120).optional(),
});

const updateSchema = z.object({
  title: z.string().trim().max(300).nullable().optional(),
  description: z.string().trim().max(4000).nullable().optional(),
  category: z.string().trim().max(60).nullable().optional(),
  tags: z.array(z.string().trim().max(50)).max(30).nullable().optional(),
});

const cleanupAudioSchema = z.object({
  denoise: z.boolean(),
  high_pass: z.boolean(),
  normalize: z.boolean(),
  noise_reduction_db: z.number().int().min(0).max(30),
  high_pass_hz: z.number().int().min(20).max(200),
  target_lufs: z.number().min(-24).max(-10),
  true_peak_db: z.number().min(-9).max(-0.5),
});

const cleanupApplySchema = z.object({
  cuts: z
    .array(
      z.object({
        start_seconds: z.number().min(0),
        end_seconds: z.number().positive(),
      }),
    )
    .max(200),
  audio: cleanupAudioSchema,
});

const driveFolderSchema = z.object({
  projectId: idSchema,
  folderId: providerFolderIdSchema,
  name: z.string().trim().min(1).max(500),
  path: z.string().trim().max(1000).nullable().optional(),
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

function revalidateFootage(): void {
  revalidatePath("/footage");
  revalidatePath("/", "layout");
}

const unauthenticated: ActionResult<never> = {
  ok: false,
  error: "Your session has expired. Sign in again.",
  code: "unauthenticated",
};

export async function createFootageUpload(input: {
  projectId: string;
  filename: string;
  sizeBytes: number;
  mimeType?: string;
}): Promise<ActionResult<UploadResponse>> {
  const parsed = uploadSchema.safeParse(input);
  if (!parsed.success) {
    return { ok: false, error: firstIssue(parsed.error), code: "validation_error" };
  }
  const token = await actionToken();
  if (!token) return unauthenticated;

  try {
    const data = await backendFetch<UploadResponse>(
      `/api/v1/projects/${parsed.data.projectId}/uploads`,
      {
        method: "POST",
        token,
        body: {
          filename: parsed.data.filename,
          size_bytes: parsed.data.sizeBytes,
          mime_type: parsed.data.mimeType || null,
        },
      },
    );
    revalidateFootage();
    return { ok: true, data };
  } catch (error) {
    return { ok: false, error: toErrorMessage(error) };
  }
}

export async function completeFootageUpload(
  footageId: string,
): Promise<ActionResult<CompleteUploadResponse>> {
  const parsedId = idSchema.safeParse(footageId);
  if (!parsedId.success) {
    return { ok: false, error: firstIssue(parsedId.error), code: "validation_error" };
  }
  const token = await actionToken();
  if (!token) return unauthenticated;

  try {
    const data = await backendFetch<CompleteUploadResponse>(
      `/api/v1/footage/${parsedId.data}/complete`,
      { method: "POST", token },
    );
    revalidateFootage();
    return { ok: true, data };
  } catch (error) {
    return { ok: false, error: toErrorMessage(error) };
  }
}

export async function reprocessFootage(
  footageId: string,
): Promise<ActionResult<CompleteUploadResponse>> {
  const parsedId = idSchema.safeParse(footageId);
  if (!parsedId.success) {
    return { ok: false, error: firstIssue(parsedId.error), code: "validation_error" };
  }
  const token = await actionToken();
  if (!token) return unauthenticated;

  try {
    const data = await backendFetch<CompleteUploadResponse>(
      `/api/v1/footage/${parsedId.data}/reprocess`,
      { method: "POST", token },
    );
    revalidateFootage();
    return { ok: true, data };
  } catch (error) {
    return { ok: false, error: toErrorMessage(error) };
  }
}

export async function deleteFootage(
  footageId: string,
): Promise<ActionResult<{ id: string }>> {
  const parsedId = idSchema.safeParse(footageId);
  if (!parsedId.success) {
    return { ok: false, error: firstIssue(parsedId.error), code: "validation_error" };
  }
  const token = await actionToken();
  if (!token) return unauthenticated;

  try {
    await backendFetch<void>(`/api/v1/footage/${parsedId.data}`, {
      method: "DELETE",
      token,
    });
    revalidateFootage();
    return { ok: true, data: { id: parsedId.data } };
  } catch (error) {
    return { ok: false, error: toErrorMessage(error) };
  }
}

export async function retryFootageJob(
  jobId: string,
): Promise<ActionResult<Job>> {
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
    revalidateFootage();
    return { ok: true, data };
  } catch (error) {
    return { ok: false, error: toErrorMessage(error) };
  }
}

export async function updateFootage(
  footageId: string,
  input: FootageUpdateInput,
): Promise<ActionResult<FootageAsset>> {
  const parsedId = idSchema.safeParse(footageId);
  if (!parsedId.success) {
    return { ok: false, error: firstIssue(parsedId.error), code: "validation_error" };
  }
  const parsed = updateSchema.safeParse(input);
  if (!parsed.success) {
    return { ok: false, error: firstIssue(parsed.error), code: "validation_error" };
  }
  const token = await actionToken();
  if (!token) return unauthenticated;

  try {
    const data = await backendFetch<FootageAsset>(
      `/api/v1/footage/${parsedId.data}`,
      { method: "PATCH", token, body: parsed.data },
    );
    revalidateFootage();
    return { ok: true, data };
  } catch (error) {
    return { ok: false, error: toErrorMessage(error) };
  }
}

export async function getFootageDetails(footageId: string): Promise<
  ActionResult<{
    asset: FootageAsset;
    scenes: FootageScene[];
    transcript: TranscriptResponse;
  }>
> {
  const parsedId = idSchema.safeParse(footageId);
  if (!parsedId.success) {
    return { ok: false, error: firstIssue(parsedId.error), code: "validation_error" };
  }
  const token = await actionToken();
  if (!token) return unauthenticated;

  try {
    const [asset, scenes, transcript] = await Promise.all([
      backendFetch<FootageAsset>(`/api/v1/footage/${parsedId.data}`, { token }),
      backendFetch<ScenesResponse>(`/api/v1/footage/${parsedId.data}/scenes`, { token }),
      backendFetch<TranscriptResponse>(`/api/v1/footage/${parsedId.data}/transcript`, {
        token,
      }),
    ]);
    return { ok: true, data: { asset, scenes: scenes.items, transcript } };
  } catch (error) {
    return { ok: false, error: toErrorMessage(error) };
  }
}

export async function getCleanupPlan(
  footageId: string,
): Promise<ActionResult<CleanupPlan>> {
  const parsedId = idSchema.safeParse(footageId);
  if (!parsedId.success) {
    return { ok: false, error: firstIssue(parsedId.error), code: "validation_error" };
  }
  const token = await actionToken();
  if (!token) return unauthenticated;

  try {
    const data = await backendFetch<CleanupPlan>(
      `/api/v1/footage/${parsedId.data}/cleanup/plan`,
      { method: "POST", token },
    );
    return { ok: true, data };
  } catch (error) {
    return { ok: false, error: toErrorMessage(error) };
  }
}

export async function applyCleanup(
  footageId: string,
  input: CleanupApplyInput,
): Promise<ActionResult<CleanupApplyResponse>> {
  const parsedId = idSchema.safeParse(footageId);
  if (!parsedId.success) {
    return { ok: false, error: firstIssue(parsedId.error), code: "validation_error" };
  }
  const parsed = cleanupApplySchema.safeParse(input);
  if (!parsed.success) {
    return { ok: false, error: firstIssue(parsed.error), code: "validation_error" };
  }
  const token = await actionToken();
  if (!token) return unauthenticated;

  try {
    const data = await backendFetch<CleanupApplyResponse>(
      `/api/v1/footage/${parsedId.data}/cleanup`,
      { method: "POST", token, body: parsed.data },
    );
    revalidateFootage();
    return { ok: true, data };
  } catch (error) {
    return { ok: false, error: toErrorMessage(error) };
  }
}

export async function getDriveAuthorizeUrl(): Promise<
  ActionResult<{ authorizeUrl: string }>
> {
  const token = await actionToken();
  if (!token) return unauthenticated;

  try {
    const data = await backendFetch<{ authorize_url: string }>(
      "/api/v1/integrations/google-drive/authorize",
      { token },
    );
    return { ok: true, data: { authorizeUrl: data.authorize_url } };
  } catch (error) {
    return { ok: false, error: toErrorMessage(error) };
  }
}

export async function disconnectGoogleDrive(): Promise<ActionResult<{ ok: true }>> {
  const token = await actionToken();
  if (!token) return unauthenticated;

  try {
    await backendFetch("/api/v1/integrations/google-drive", {
      method: "DELETE",
      token,
    });
    revalidateFootage();
    return { ok: true, data: { ok: true } };
  } catch (error) {
    return { ok: false, error: toErrorMessage(error) };
  }
}

export async function browseDriveFolders(
  parentId: string,
): Promise<ActionResult<DriveFolderBrowseResponse>> {
  const parsed = providerFolderIdSchema.safeParse(parentId);
  if (!parsed.success) {
    return { ok: false, error: firstIssue(parsed.error), code: "validation_error" };
  }
  const token = await actionToken();
  if (!token) return unauthenticated;

  try {
    const data = await backendFetch<DriveFolderBrowseResponse>(
      `/api/v1/integrations/google-drive/folders?parent_id=${encodeURIComponent(parsed.data)}`,
      { token },
    );
    return { ok: true, data };
  } catch (error) {
    return { ok: false, error: toErrorMessage(error) };
  }
}

export async function addDriveFolder(input: {
  projectId: string;
  folderId: string;
  name: string;
  path?: string | null;
}): Promise<ActionResult<DriveFolderAddResponse>> {
  const parsed = driveFolderSchema.safeParse(input);
  if (!parsed.success) {
    return { ok: false, error: firstIssue(parsed.error), code: "validation_error" };
  }
  const token = await actionToken();
  if (!token) return unauthenticated;

  try {
    const data = await backendFetch<DriveFolderAddResponse>(
      `/api/v1/projects/${parsed.data.projectId}/drive-folders`,
      {
        method: "POST",
        token,
        body: {
          folder_id: parsed.data.folderId,
          name: parsed.data.name,
          path: parsed.data.path || null,
        },
      },
    );
    revalidateFootage();
    return { ok: true, data };
  } catch (error) {
    return { ok: false, error: toErrorMessage(error) };
  }
}

export async function listDriveFolders(
  projectId: string,
): Promise<ActionResult<DriveFolderListResponse>> {
  const parsedId = idSchema.safeParse(projectId);
  if (!parsedId.success) {
    return { ok: false, error: firstIssue(parsedId.error), code: "validation_error" };
  }
  const token = await actionToken();
  if (!token) return unauthenticated;

  try {
    const data = await backendFetch<DriveFolderListResponse>(
      `/api/v1/projects/${parsedId.data}/drive-folders`,
      { token },
    );
    return { ok: true, data };
  } catch (error) {
    return { ok: false, error: toErrorMessage(error) };
  }
}

export async function syncDriveFolder(
  folderId: string,
): Promise<ActionResult<Job>> {
  const parsedId = idSchema.safeParse(folderId);
  if (!parsedId.success) {
    return { ok: false, error: firstIssue(parsedId.error), code: "validation_error" };
  }
  const token = await actionToken();
  if (!token) return unauthenticated;

  try {
    const data = await backendFetch<Job>(`/api/v1/drive-folders/${parsedId.data}/sync`, {
      method: "POST",
      token,
    });
    revalidateFootage();
    return { ok: true, data };
  } catch (error) {
    return { ok: false, error: toErrorMessage(error) };
  }
}

export async function removeDriveFolder(
  folderId: string,
): Promise<ActionResult<{ id: string }>> {
  const parsedId = idSchema.safeParse(folderId);
  if (!parsedId.success) {
    return { ok: false, error: firstIssue(parsedId.error), code: "validation_error" };
  }
  const token = await actionToken();
  if (!token) return unauthenticated;

  try {
    await backendFetch<void>(`/api/v1/drive-folders/${parsedId.data}`, {
      method: "DELETE",
      token,
    });
    revalidateFootage();
    return { ok: true, data: { id: parsedId.data } };
  } catch (error) {
    return { ok: false, error: toErrorMessage(error) };
  }
}
