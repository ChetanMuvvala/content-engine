"use server";

import { revalidatePath } from "next/cache";
import { z } from "zod";
import type { ActionResult } from "@/lib/action-types";
import { BackendError, backendFetch } from "@/lib/api/server";
import type {
  ContentItem,
  ContentListResponse,
  MatchContentResponse,
  RenderContentResponse,
  RenderListResponse,
  RenderRetryResponse,
  StudioTimelineEdits,
} from "@/lib/api/types";
import { getSessionContext } from "@/lib/auth";

const uuidPattern =
  /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;

const idSchema = z.string().regex(uuidPattern, "Invalid id.");

const createSchema = z.object({
  projectId: idSchema,
  blueprintId: idSchema.optional(),
  referenceVideoId: idSchema.optional(),
  title: z.string().trim().max(200).optional(),
});

const selectionSchema = z.object({
  segmentIndex: z.number().int().min(0),
  candidateId: z.string().trim().min(1).max(200).nullable(),
});

const hexSchema = z.string().regex(/^#[0-9A-Fa-f]{6}$/, "Use a hex color like #FFD400.");

const studioTransitionSchema = z.object({
  type: z.enum(["cut", "fade"]),
  durationSeconds: z.number().min(0).max(1),
});

const studioClipEditSchema = z
  .object({
    clipId: z.string().trim().min(1).max(60),
    sourceStartSeconds: z.number().min(0).nullable().optional(),
    sourceEndSeconds: z.number().min(0.05).nullable().optional(),
    volume: z.number().min(0).max(2).nullable().optional(),
    transitionOut: studioTransitionSchema.nullable().optional(),
  })
  .refine(
    (value) =>
      value.sourceStartSeconds !== undefined ||
      value.sourceEndSeconds !== undefined ||
      value.volume !== undefined ||
      value.transitionOut !== undefined,
    "Provide at least one change for the clip.",
  );

const studioCaptionSchema = z
  .object({
    startSeconds: z.number().min(0),
    endSeconds: z.number().min(0.05),
    text: z.string().trim().min(1, "Caption text is required.").max(240),
  })
  .refine((value) => value.endSeconds > value.startSeconds, {
    message: "Caption end must be after start.",
  });

const studioCaptionStyleSchema = z.object({
  preset: z.enum(["bold_block", "word_highlight", "minimal", "none"]).optional(),
  fontFamily: z.enum(["DejaVu Sans", "DejaVu Serif", "DejaVu Sans Mono"]).optional(),
  fontSize: z.number().int().min(8).max(300).optional(),
  fontWeight: z.number().int().min(100).max(900).optional(),
  color: hexSchema.optional(),
  strokeColor: hexSchema.optional(),
  strokeWidth: z.number().int().min(0).max(30).optional(),
  background: hexSchema.optional(),
  highlightColor: hexSchema.optional(),
  uppercase: z.boolean().optional(),
  maxWordsPerLine: z.number().int().min(1).max(12).optional(),
});

const studioEditsSchema = z.object({
  clipEdits: z.array(studioClipEditSchema).min(1).max(60).optional(),
  captions: z.array(studioCaptionSchema).max(100).optional(),
  captionStyle: studioCaptionStyleSchema.optional(),
});

const updateSchema = z.object({
  title: z.string().trim().min(1, "A title is required.").max(200).optional(),
  selections: z.array(selectionSchema).min(1).max(100).optional(),
  brandKitId: idSchema.nullable().optional(),
  timelineEdits: studioEditsSchema.optional(),
});

function serializeTimelineEdits(
  edits: StudioTimelineEdits,
): Record<string, unknown> {
  const payload: Record<string, unknown> = {};
  if (edits.clipEdits !== undefined) {
    payload.clip_edits = edits.clipEdits.map((item) => {
      const row: Record<string, unknown> = { clip_id: item.clipId };
      if (item.sourceStartSeconds !== undefined) {
        row.source_start_seconds = item.sourceStartSeconds;
      }
      if (item.sourceEndSeconds !== undefined) {
        row.source_end_seconds = item.sourceEndSeconds;
      }
      if (item.volume !== undefined) row.volume = item.volume;
      if (item.transitionOut !== undefined && item.transitionOut !== null) {
        row.transition_out = {
          type: item.transitionOut.type,
          duration_seconds: item.transitionOut.durationSeconds,
        };
      } else if (item.transitionOut === null) {
        row.transition_out = { type: "cut", duration_seconds: 0 };
      }
      return row;
    });
  }
  if (edits.captions !== undefined) {
    payload.captions = edits.captions.map((item) => ({
      start_seconds: item.startSeconds,
      end_seconds: item.endSeconds,
      text: item.text,
    }));
  }
  if (edits.captionStyle !== undefined) {
    const style: Record<string, unknown> = {};
    const mapping: Array<[keyof StudioTimelineEdits extends never ? never : string, unknown]> = [];
    void mapping;
    const source = edits.captionStyle;
    if (source.preset !== undefined) style.preset = source.preset;
    if (source.fontFamily !== undefined) style.font_family = source.fontFamily;
    if (source.fontSize !== undefined) style.font_size = source.fontSize;
    if (source.fontWeight !== undefined) style.font_weight = source.fontWeight;
    if (source.color !== undefined) style.color = source.color;
    if (source.strokeColor !== undefined) style.stroke_color = source.strokeColor;
    if (source.strokeWidth !== undefined) style.stroke_width = source.strokeWidth;
    if (source.background !== undefined) style.background = source.background;
    if (source.highlightColor !== undefined) style.highlight_color = source.highlightColor;
    if (source.uppercase !== undefined) style.uppercase = source.uppercase;
    if (source.maxWordsPerLine !== undefined) style.max_words_per_line = source.maxWordsPerLine;
    payload.caption_style = style;
  }
  return payload;
}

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

function revalidateContent(): void {
  revalidatePath("/content");
  revalidatePath("/", "layout");
}

const unauthenticated: ActionResult<never> = {
  ok: false,
  error: "Your session has expired. Sign in again.",
  code: "unauthenticated",
};

export async function createContent(input: {
  projectId: string;
  blueprintId?: string;
  referenceVideoId?: string;
  title?: string;
}): Promise<ActionResult<ContentItem>> {
  const parsed = createSchema.safeParse(input);
  if (!parsed.success) {
    return { ok: false, error: firstIssue(parsed.error), code: "validation_error" };
  }
  if (!parsed.data.blueprintId && !parsed.data.referenceVideoId) {
    return { ok: false, error: "Choose an analyzed reference.", code: "validation_error" };
  }
  const token = await actionToken();
  if (!token) return unauthenticated;

  try {
    const data = await backendFetch<ContentItem>("/api/v1/content", {
      method: "POST",
      token,
      body: {
        project_id: parsed.data.projectId,
        blueprint_id: parsed.data.blueprintId ?? null,
        reference_video_id: parsed.data.referenceVideoId ?? null,
        title: parsed.data.title || null,
      },
    });
    revalidateContent();
    return { ok: true, data };
  } catch (error) {
    return { ok: false, error: toErrorMessage(error) };
  }
}

export async function matchContent(
  contentId: string,
): Promise<ActionResult<MatchContentResponse>> {
  const parsedId = idSchema.safeParse(contentId);
  if (!parsedId.success) {
    return { ok: false, error: firstIssue(parsedId.error), code: "validation_error" };
  }
  const token = await actionToken();
  if (!token) return unauthenticated;
  try {
    const data = await backendFetch<MatchContentResponse>(
      `/api/v1/content/${parsedId.data}/match`,
      { method: "POST", token },
    );
    revalidateContent();
    return { ok: true, data };
  } catch (error) {
    return { ok: false, error: toErrorMessage(error) };
  }
}

export async function updateContent(
  contentId: string,
  input: {
    title?: string;
    selections?: Array<{ segmentIndex: number; candidateId: string | null }>;
    brandKitId?: string | null;
    timelineEdits?: StudioTimelineEdits;
  },
): Promise<ActionResult<ContentItem>> {
  const parsedId = idSchema.safeParse(contentId);
  if (!parsedId.success) {
    return { ok: false, error: firstIssue(parsedId.error), code: "validation_error" };
  }
  const parsed = updateSchema.safeParse(input);
  if (!parsed.success) {
    return { ok: false, error: firstIssue(parsed.error), code: "validation_error" };
  }
  const body: Record<string, unknown> = {};
  if (parsed.data.title !== undefined) body.title = parsed.data.title;
  if (parsed.data.selections !== undefined) {
    body.selections = parsed.data.selections.map((item) => ({
      segment_index: item.segmentIndex,
      candidate_id: item.candidateId,
    }));
  }
  if (parsed.data.brandKitId !== undefined) {
    body.brand_kit_id = parsed.data.brandKitId;
  }
  if (parsed.data.timelineEdits !== undefined) {
    body.timeline_edits = serializeTimelineEdits(parsed.data.timelineEdits);
  }
  if (Object.keys(body).length === 0) {
    return { ok: false, error: "Nothing to update.", code: "validation_error" };
  }
  const token = await actionToken();
  if (!token) return unauthenticated;
  try {
    const data = await backendFetch<ContentItem>(
      `/api/v1/content/${parsedId.data}`,
      { method: "PATCH", token, body },
    );
    revalidateContent();
    return { ok: true, data };
  } catch (error) {
    return { ok: false, error: toErrorMessage(error) };
  }
}

export async function deleteContent(
  contentId: string,
): Promise<ActionResult<{ id: string }>> {
  const parsedId = idSchema.safeParse(contentId);
  if (!parsedId.success) {
    return { ok: false, error: firstIssue(parsedId.error), code: "validation_error" };
  }
  const token = await actionToken();
  if (!token) return unauthenticated;
  try {
    await backendFetch<void>(`/api/v1/content/${parsedId.data}`, {
      method: "DELETE",
      token,
    });
    revalidateContent();
    return { ok: true, data: { id: parsedId.data } };
  } catch (error) {
    return { ok: false, error: toErrorMessage(error) };
  }
}

export async function renderContent(
  contentId: string,
  preview: boolean,
): Promise<ActionResult<RenderContentResponse>> {
  const parsedId = idSchema.safeParse(contentId);
  if (!parsedId.success) {
    return { ok: false, error: firstIssue(parsedId.error), code: "validation_error" };
  }
  const token = await actionToken();
  if (!token) return unauthenticated;
  try {
    const data = await backendFetch<RenderContentResponse>(
      `/api/v1/content/${parsedId.data}/render`,
      { method: "POST", token, body: { preview } },
    );
    revalidateContent();
    return { ok: true, data };
  } catch (error) {
    return { ok: false, error: toErrorMessage(error) };
  }
}

export async function retryRender(
  renderId: string,
): Promise<ActionResult<RenderRetryResponse>> {
  const parsedId = idSchema.safeParse(renderId);
  if (!parsedId.success) {
    return { ok: false, error: firstIssue(parsedId.error), code: "validation_error" };
  }
  const token = await actionToken();
  if (!token) return unauthenticated;
  try {
    const data = await backendFetch<RenderRetryResponse>(
      `/api/v1/renders/${parsedId.data}/retry`,
      { method: "POST", token },
    );
    revalidateContent();
    return { ok: true, data };
  } catch (error) {
    return { ok: false, error: toErrorMessage(error) };
  }
}

export async function getContent(
  contentId: string,
): Promise<ActionResult<ContentItem>> {
  const parsedId = idSchema.safeParse(contentId);
  if (!parsedId.success) {
    return { ok: false, error: firstIssue(parsedId.error), code: "validation_error" };
  }
  const token = await actionToken();
  if (!token) return unauthenticated;
  try {
    const data = await backendFetch<ContentItem>(
      `/api/v1/content/${parsedId.data}`,
      { token },
    );
    return { ok: true, data };
  } catch (error) {
    return { ok: false, error: toErrorMessage(error) };
  }
}

export async function listContent(
  projectId: string,
): Promise<ActionResult<ContentListResponse>> {
  const parsedId = idSchema.safeParse(projectId);
  if (!parsedId.success) {
    return { ok: false, error: firstIssue(parsedId.error), code: "validation_error" };
  }
  const token = await actionToken();
  if (!token) return unauthenticated;
  try {
    const data = await backendFetch<ContentListResponse>(
      `/api/v1/content?project_id=${parsedId.data}&limit=100`,
      { token },
    );
    return { ok: true, data };
  } catch (error) {
    return { ok: false, error: toErrorMessage(error) };
  }
}

export async function getRenderState(contentId: string): Promise<
  ActionResult<{ content: ContentItem; renders: RenderListResponse }>
> {
  const parsedId = idSchema.safeParse(contentId);
  if (!parsedId.success) {
    return { ok: false, error: firstIssue(parsedId.error), code: "validation_error" };
  }
  const token = await actionToken();
  if (!token) return unauthenticated;
  try {
    const [content, renders] = await Promise.all([
      backendFetch<ContentItem>(`/api/v1/content/${parsedId.data}`, { token }),
      backendFetch<RenderListResponse>(`/api/v1/content/${parsedId.data}/renders`, {
        token,
      }),
    ]);
    return { ok: true, data: { content, renders } };
  } catch (error) {
    return { ok: false, error: toErrorMessage(error) };
  }
}
