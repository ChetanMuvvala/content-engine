"use server";

import { revalidatePath } from "next/cache";
import { z } from "zod";
import type { ActionResult } from "@/lib/action-types";
import { BackendError, backendFetch } from "@/lib/api/server";
import type { SavedItem, SavedItemType } from "@/lib/api/types";
import { getSessionContext } from "@/lib/auth";

const uuidPattern =
  /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;

const idSchema = z.string().regex(uuidPattern, "Invalid id.");

const saveSchema = z.object({
  projectId: idSchema.optional(),
  itemType: z.enum([
    "reference_video",
    "outlier_video",
    "edit_blueprint",
    "content_idea",
    "editing_template",
  ]),
  title: z.string().trim().max(300).optional(),
  notes: z.string().trim().max(2000).optional(),
  referenceVideoId: idSchema.optional(),
  creatorVideoId: idSchema.optional(),
  editBlueprintId: idSchema.optional(),
  contentItemId: idSchema.optional(),
  data: z.record(z.string(), z.unknown()).optional(),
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

function revalidateSaved(): void {
  revalidatePath("/saved");
  revalidatePath("/research");
  revalidatePath("/", "layout");
}

const unauthenticated: ActionResult<never> = {
  ok: false,
  error: "Your session has expired. Sign in again.",
  code: "unauthenticated",
};

export async function saveItem(input: {
  projectId?: string;
  itemType: SavedItemType;
  title?: string;
  notes?: string;
  referenceVideoId?: string;
  creatorVideoId?: string;
  editBlueprintId?: string;
  contentItemId?: string;
  data?: Record<string, unknown>;
}): Promise<ActionResult<SavedItem>> {
  const parsed = saveSchema.safeParse(input);
  if (!parsed.success) {
    return { ok: false, error: firstIssue(parsed.error), code: "validation_error" };
  }
  const token = await actionToken();
  if (!token) return unauthenticated;
  try {
    const data = await backendFetch<SavedItem>("/api/v1/saved", {
      method: "POST",
      token,
      body: {
        project_id: parsed.data.projectId ?? null,
        item_type: parsed.data.itemType,
        title: parsed.data.title || null,
        notes: parsed.data.notes || null,
        reference_video_id: parsed.data.referenceVideoId ?? null,
        creator_video_id: parsed.data.creatorVideoId ?? null,
        edit_blueprint_id: parsed.data.editBlueprintId ?? null,
        content_item_id: parsed.data.contentItemId ?? null,
        data: parsed.data.data ?? {},
      },
    });
    revalidateSaved();
    return { ok: true, data };
  } catch (error) {
    return { ok: false, error: toErrorMessage(error) };
  }
}

export async function removeSaved(savedId: string): Promise<ActionResult<{ id: string }>> {
  const parsed = idSchema.safeParse(savedId);
  if (!parsed.success) {
    return { ok: false, error: firstIssue(parsed.error), code: "validation_error" };
  }
  const token = await actionToken();
  if (!token) return unauthenticated;
  try {
    await backendFetch<void>(`/api/v1/saved/${parsed.data}`, {
      method: "DELETE",
      token,
    });
    revalidateSaved();
    return { ok: true, data: { id: parsed.data } };
  } catch (error) {
    return { ok: false, error: toErrorMessage(error) };
  }
}
