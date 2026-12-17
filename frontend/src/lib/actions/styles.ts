"use server";

import { revalidatePath } from "next/cache";
import { z } from "zod";
import type { ActionResult } from "@/lib/action-types";
import { BackendError, backendFetch } from "@/lib/api/server";
import type {
  StyleEdit,
  StyleEditJobResponse,
  StyleEditListResponse,
  StylePreview,
  StylePreviewJobResponse,
  StyleRecipe,
  StyleSong,
  StyleSongUploadResponse,
} from "@/lib/api/types";
import { getSessionContext } from "@/lib/auth";

const uuidPattern =
  /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;
const styleIdPattern = /^[a-z0-9-]+$/;

const styleIdSchema = z.string().regex(styleIdPattern, "Invalid style.");
const idSchema = z.string().regex(uuidPattern, "Invalid id.");

const songCreateSchema = z.object({
  filename: z.string().min(1, "Choose a song file.").max(255),
  sizeBytes: z.number().int().positive("The song file is empty."),
  mimeType: z.string().max(120).optional(),
});

const previewExtraSchema = z
  .object({
    songId: idSchema.optional(),
    options: z.record(z.string(), z.string().max(80)).optional(),
  })
  .optional();

const editExtraSchema = z
  .object({
    songId: idSchema.optional(),
    options: z.record(z.string(), z.string().max(80)).optional(),
    cutDeadSpace: z.boolean().optional(),
  })
  .optional();

function toErrorMessage(error: unknown): string {
  if (error instanceof BackendError) return error.message;
  return "Something went wrong. Try again.";
}

function firstIssue(error: z.ZodError): string {
  return error.issues[0]?.message ?? "Invalid input.";
}

async function actionToken(): Promise<string | null> {
  const session = await getSessionContext();
  return session?.accessToken ?? null;
}

const unauthenticated: ActionResult<never> = {
  ok: false,
  error: "Your session has expired. Sign in again.",
  code: "unauthenticated",
};

export async function createStylePreview(
  styleId: string,
  footageId: string,
  extra?: { songId?: string; options?: Record<string, string> },
): Promise<ActionResult<StylePreviewJobResponse>> {
  const parsedStyle = styleIdSchema.safeParse(styleId);
  if (!parsedStyle.success) {
    return { ok: false, error: firstIssue(parsedStyle.error), code: "validation_error" };
  }
  const parsedFootage = idSchema.safeParse(footageId);
  if (!parsedFootage.success) {
    return { ok: false, error: firstIssue(parsedFootage.error), code: "validation_error" };
  }
  const parsedExtra = previewExtraSchema.safeParse(extra);
  if (!parsedExtra.success) {
    return { ok: false, error: firstIssue(parsedExtra.error), code: "validation_error" };
  }
  const token = await actionToken();
  if (!token) return unauthenticated;

  const body: Record<string, unknown> = { footage_id: parsedFootage.data };
  if (parsedExtra.data?.songId) body.song_id = parsedExtra.data.songId;
  if (parsedExtra.data?.options && Object.keys(parsedExtra.data.options).length > 0) {
    body.options = parsedExtra.data.options;
  }

  try {
    const data = await backendFetch<StylePreviewJobResponse>(
      `/api/v1/styles/${parsedStyle.data}/previews`,
      {
        method: "POST",
        token,
        body,
      },
    );
    revalidatePath("/content");
    return { ok: true, data };
  } catch (error) {
    return { ok: false, error: toErrorMessage(error) };
  }
}

export async function getStylePreview(
  previewId: string,
): Promise<ActionResult<StylePreview>> {
  const parsed = idSchema.safeParse(previewId);
  if (!parsed.success) {
    return { ok: false, error: firstIssue(parsed.error), code: "validation_error" };
  }
  const token = await actionToken();
  if (!token) return unauthenticated;

  try {
    const data = await backendFetch<StylePreview>(
      `/api/v1/style-previews/${parsed.data}`,
      { token },
    );
    return { ok: true, data };
  } catch (error) {
    return { ok: false, error: toErrorMessage(error) };
  }
}

export async function createStyleEdit(
  styleId: string,
  footageId: string,
  extra?: {
    songId?: string;
    options?: Record<string, string>;
    cutDeadSpace?: boolean;
  },
): Promise<ActionResult<StyleEditJobResponse>> {
  const parsedStyle = styleIdSchema.safeParse(styleId);
  if (!parsedStyle.success) {
    return { ok: false, error: firstIssue(parsedStyle.error), code: "validation_error" };
  }
  const parsedFootage = idSchema.safeParse(footageId);
  if (!parsedFootage.success) {
    return { ok: false, error: firstIssue(parsedFootage.error), code: "validation_error" };
  }
  const parsedExtra = editExtraSchema.safeParse(extra);
  if (!parsedExtra.success) {
    return { ok: false, error: firstIssue(parsedExtra.error), code: "validation_error" };
  }
  const token = await actionToken();
  if (!token) return unauthenticated;

  const body: Record<string, unknown> = {
    footage_id: parsedFootage.data,
    cut_dead_space: parsedExtra.data?.cutDeadSpace ?? true,
  };
  if (parsedExtra.data?.songId) body.song_id = parsedExtra.data.songId;
  if (parsedExtra.data?.options && Object.keys(parsedExtra.data.options).length > 0) {
    body.options = parsedExtra.data.options;
  }

  try {
    const data = await backendFetch<StyleEditJobResponse>(
      `/api/v1/styles/${parsedStyle.data}/edits`,
      {
        method: "POST",
        token,
        body,
      },
    );
    revalidatePath("/content");
    return { ok: true, data };
  } catch (error) {
    return { ok: false, error: toErrorMessage(error) };
  }
}

export async function getStyleEdit(
  editId: string,
): Promise<ActionResult<StyleEdit>> {
  const parsed = idSchema.safeParse(editId);
  if (!parsed.success) {
    return { ok: false, error: firstIssue(parsed.error), code: "validation_error" };
  }
  const token = await actionToken();
  if (!token) return unauthenticated;

  try {
    const data = await backendFetch<StyleEdit>(
      `/api/v1/style-edits/${parsed.data}`,
      { token },
    );
    return { ok: true, data };
  } catch (error) {
    return { ok: false, error: toErrorMessage(error) };
  }
}

export async function listStyleEdits(
  projectId: string,
  limit = 10,
): Promise<ActionResult<StyleEditListResponse>> {
  const parsed = idSchema.safeParse(projectId);
  if (!parsed.success) {
    return { ok: false, error: firstIssue(parsed.error), code: "validation_error" };
  }
  const token = await actionToken();
  if (!token) return unauthenticated;

  try {
    const data = await backendFetch<StyleEditListResponse>(
      `/api/v1/style-edits?project_id=${encodeURIComponent(parsed.data)}&limit=${limit}`,
      { token },
    );
    return { ok: true, data };
  } catch (error) {
    return { ok: false, error: toErrorMessage(error) };
  }
}

export async function createStyleSong(input: {
  filename: string;
  sizeBytes: number;
  mimeType?: string;
}): Promise<ActionResult<StyleSongUploadResponse>> {
  const parsed = songCreateSchema.safeParse(input);
  if (!parsed.success) {
    return { ok: false, error: firstIssue(parsed.error), code: "validation_error" };
  }
  const token = await actionToken();
  if (!token) return unauthenticated;

  try {
    const data = await backendFetch<StyleSongUploadResponse>(
      "/api/v1/style-songs",
      {
        method: "POST",
        token,
        body: {
          filename: parsed.data.filename,
          size_bytes: parsed.data.sizeBytes,
          mime_type: parsed.data.mimeType ?? null,
        },
      },
    );
    return { ok: true, data };
  } catch (error) {
    return { ok: false, error: toErrorMessage(error) };
  }
}

export async function completeStyleSong(
  songId: string,
): Promise<ActionResult<StyleSong>> {
  const parsed = idSchema.safeParse(songId);
  if (!parsed.success) {
    return { ok: false, error: firstIssue(parsed.error), code: "validation_error" };
  }
  const token = await actionToken();
  if (!token) return unauthenticated;

  try {
    const data = await backendFetch<StyleSong>(
      `/api/v1/style-songs/${parsed.data}/complete`,
      { method: "POST", token },
    );
    return { ok: true, data };
  } catch (error) {
    return { ok: false, error: toErrorMessage(error) };
  }
}

export async function getStyleSong(
  songId: string,
): Promise<ActionResult<StyleSong>> {
  const parsed = idSchema.safeParse(songId);
  if (!parsed.success) {
    return { ok: false, error: firstIssue(parsed.error), code: "validation_error" };
  }
  const token = await actionToken();
  if (!token) return unauthenticated;

  try {
    const data = await backendFetch<StyleSong>(
      `/api/v1/style-songs/${parsed.data}`,
      { token },
    );
    return { ok: true, data };
  } catch (error) {
    return { ok: false, error: toErrorMessage(error) };
  }
}


export async function getStyleRecipe(
  blueprintId: string,
): Promise<ActionResult<StyleRecipe>> {
  const parsed = idSchema.safeParse(blueprintId);
  if (!parsed.success) {
    return { ok: false, error: firstIssue(parsed.error), code: "validation_error" };
  }
  const token = await actionToken();
  if (!token) return unauthenticated;

  try {
    const data = await backendFetch<StyleRecipe>(
      `/api/v1/edit-blueprints/${parsed.data}/style-recipe`,
      { token },
    );
    return { ok: true, data };
  } catch (error) {
    return { ok: false, error: toErrorMessage(error) };
  }
}
