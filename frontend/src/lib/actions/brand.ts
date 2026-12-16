"use server";

import { revalidatePath } from "next/cache";
import { z } from "zod";
import type { ActionResult } from "@/lib/action-types";
import { BackendError, backendFetch } from "@/lib/api/server";
import type {
  BrandAsset,
  BrandAssetKind,
  BrandAssetUploadResponse,
  BrandCaptionStyle,
  BrandColors,
  BrandDefaultFormat,
  BrandEditingStyle,
  BrandFonts,
  BrandIntroOutro,
  BrandKit,
  BrandKitListResponse,
  BrandOverlaySlot,
  BrandTextPosition,
} from "@/lib/api/types";
import { getSessionContext } from "@/lib/auth";

const uuidPattern =
  /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;
const idSchema = z.string().regex(uuidPattern, "Invalid id.");
const hexSchema = z.string().regex(/^#[0-9A-Fa-f]{6}$/, "Use a hex color like #FFD400.");

const positionSchema = z.object({
  x: z.number().min(0).max(1),
  y: z.number().min(0).max(1),
  anchor: z.enum([
    "center",
    "top",
    "bottom",
    "top_left",
    "top_right",
    "bottom_left",
    "bottom_right",
  ]),
});

const overlaySchema = z.object({
  enabled: z.boolean(),
  asset_id: idSchema.nullable(),
  position: positionSchema,
  width: z.number().min(0.02).max(0.9),
  opacity: z.number().min(0.05).max(1),
});

const captionStyleSchema = z.object({
  preset: z.enum(["bold_block", "word_highlight", "minimal", "none"]),
  font_family: z.enum(["DejaVu Sans", "DejaVu Serif", "DejaVu Sans Mono"]),
  font_size: z.number().int().min(8).max(200),
  font_weight: z.number().int().min(100).max(900),
  color: hexSchema,
  stroke_color: hexSchema,
  stroke_width: z.number().int().min(0).max(20),
  background: hexSchema,
  uppercase: z.boolean(),
  max_words_per_line: z.number().int().min(1).max(8),
  highlight_color: hexSchema,
});

const colorsSchema = z.object({
  primary: hexSchema,
  secondary: hexSchema,
  background: hexSchema,
  text: hexSchema,
  highlight: hexSchema,
});

const fontsSchema = z.object({
  heading: z.enum(["DejaVu Sans", "DejaVu Serif", "DejaVu Sans Mono"]),
  body: z.enum(["DejaVu Sans", "DejaVu Serif", "DejaVu Sans Mono"]),
  caption: z.enum(["DejaVu Sans", "DejaVu Serif", "DejaVu Sans Mono"]),
});

const introOutroSchema = z.object({
  intro_asset_id: idSchema.nullable(),
  outro_asset_id: idSchema.nullable(),
  use_intro: z.boolean(),
  use_outro: z.boolean(),
});

const formatSchema = z.object({
  aspect_ratio: z.enum(["9:16", "16:9", "1:1", "4:5"]),
  fps: z.number().min(15).max(60),
  background: hexSchema,
});

const editingStyleSchema = z.object({
  default_transition: z.enum(["cut", "fade"]),
  transition_duration: z.number().min(0).max(1),
});

const nameSchema = z.string().trim().min(1, "A brand kit name is required.").max(120);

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

function revalidateBrand(): void {
  revalidatePath("/brand-kit");
  revalidatePath("/content");
  revalidatePath("/", "layout");
}

const unauthenticated: ActionResult<never> = {
  ok: false,
  error: "Your session has expired. Sign in again.",
  code: "unauthenticated",
};

export interface BrandKitInput {
  name?: string;
  isDefault?: boolean;
  projectId?: string | null;
  colors?: BrandColors;
  fonts?: BrandFonts;
  captionStyle?: BrandCaptionStyle;
  textPosition?: BrandTextPosition;
  logo?: BrandOverlaySlot;
  watermark?: BrandOverlaySlot;
  introOutro?: BrandIntroOutro;
  defaultFormat?: BrandDefaultFormat;
  editingStyle?: BrandEditingStyle;
}

function buildKitBody(input: BrandKitInput): Record<string, unknown> {
  const body: Record<string, unknown> = {};
  if (input.name !== undefined) body.name = input.name;
  if (input.isDefault !== undefined) body.is_default = input.isDefault;
  if (input.projectId !== undefined) body.project_id = input.projectId;
  if (input.colors !== undefined) body.colors = colorsSchema.parse(input.colors);
  if (input.fonts !== undefined) body.fonts = fontsSchema.parse(input.fonts);
  if (input.captionStyle !== undefined) {
    body.caption_style = captionStyleSchema.parse(input.captionStyle);
  }
  if (input.textPosition !== undefined) {
    body.text_position = positionSchema.parse(input.textPosition);
  }
  if (input.logo !== undefined) body.logo = overlaySchema.parse(input.logo);
  if (input.watermark !== undefined) body.watermark = overlaySchema.parse(input.watermark);
  if (input.introOutro !== undefined) {
    body.intro_outro = introOutroSchema.parse(input.introOutro);
  }
  if (input.defaultFormat !== undefined) {
    body.default_format = formatSchema.parse(input.defaultFormat);
  }
  if (input.editingStyle !== undefined) {
    body.editing_style = editingStyleSchema.parse(input.editingStyle);
  }
  return body;
}

export async function listBrandKits(): Promise<ActionResult<BrandKitListResponse>> {
  const token = await actionToken();
  if (!token) return unauthenticated;
  try {
    const data = await backendFetch<BrandKitListResponse>("/api/v1/brand-kits", { token });
    return { ok: true, data };
  } catch (error) {
    return { ok: false, error: toErrorMessage(error) };
  }
}

export async function createBrandKit(
  input: BrandKitInput,
): Promise<ActionResult<BrandKit>> {
  const parsedName = nameSchema.safeParse(input.name ?? "");
  if (!parsedName.success) {
    return { ok: false, error: firstIssue(parsedName.error), code: "validation_error" };
  }
  let body: Record<string, unknown>;
  try {
    body = { ...buildKitBody(input), name: parsedName.data };
  } catch (error) {
    return {
      ok: false,
      error: error instanceof z.ZodError ? firstIssue(error) : "Invalid brand kit input.",
      code: "validation_error",
    };
  }
  const token = await actionToken();
  if (!token) return unauthenticated;
  try {
    const data = await backendFetch<BrandKit>("/api/v1/brand-kits", {
      method: "POST",
      token,
      body,
    });
    revalidateBrand();
    return { ok: true, data };
  } catch (error) {
    return { ok: false, error: toErrorMessage(error) };
  }
}

export async function updateBrandKit(
  kitId: string,
  input: BrandKitInput,
): Promise<ActionResult<BrandKit>> {
  const parsedId = idSchema.safeParse(kitId);
  if (!parsedId.success) {
    return { ok: false, error: firstIssue(parsedId.error), code: "validation_error" };
  }
  let body: Record<string, unknown>;
  try {
    body = buildKitBody(input);
    if (input.name !== undefined) body.name = nameSchema.parse(input.name);
  } catch (error) {
    return {
      ok: false,
      error: error instanceof z.ZodError ? firstIssue(error) : "Invalid brand kit input.",
      code: "validation_error",
    };
  }
  if (Object.keys(body).length === 0) {
    return { ok: false, error: "Nothing to update.", code: "validation_error" };
  }
  const token = await actionToken();
  if (!token) return unauthenticated;
  try {
    const data = await backendFetch<BrandKit>(`/api/v1/brand-kits/${parsedId.data}`, {
      method: "PATCH",
      token,
      body,
    });
    revalidateBrand();
    return { ok: true, data };
  } catch (error) {
    return { ok: false, error: toErrorMessage(error) };
  }
}

export async function deleteBrandKit(
  kitId: string,
): Promise<ActionResult<{ id: string }>> {
  const parsedId = idSchema.safeParse(kitId);
  if (!parsedId.success) {
    return { ok: false, error: firstIssue(parsedId.error), code: "validation_error" };
  }
  const token = await actionToken();
  if (!token) return unauthenticated;
  try {
    await backendFetch<void>(`/api/v1/brand-kits/${parsedId.data}`, {
      method: "DELETE",
      token,
    });
    revalidateBrand();
    return { ok: true, data: { id: parsedId.data } };
  } catch (error) {
    return { ok: false, error: toErrorMessage(error) };
  }
}

const assetUploadSchema = z.object({
  kind: z.enum(["logo", "watermark", "intro", "outro"]),
  filename: z.string().trim().min(1).max(255),
  sizeBytes: z.number().int().positive("The file is empty."),
  mimeType: z.string().trim().max(120).optional(),
});

export async function createBrandAssetUpload(
  kitId: string,
  input: {
    kind: Exclude<BrandAssetKind, "font">;
    filename: string;
    sizeBytes: number;
    mimeType?: string;
  },
): Promise<ActionResult<BrandAssetUploadResponse>> {
  const parsedId = idSchema.safeParse(kitId);
  if (!parsedId.success) {
    return { ok: false, error: firstIssue(parsedId.error), code: "validation_error" };
  }
  const parsed = assetUploadSchema.safeParse(input);
  if (!parsed.success) {
    return { ok: false, error: firstIssue(parsed.error), code: "validation_error" };
  }
  const token = await actionToken();
  if (!token) return unauthenticated;
  try {
    const data = await backendFetch<BrandAssetUploadResponse>(
      `/api/v1/brand-kits/${parsedId.data}/assets`,
      {
        method: "POST",
        token,
        body: {
          kind: parsed.data.kind,
          filename: parsed.data.filename,
          size_bytes: parsed.data.sizeBytes,
          mime_type: parsed.data.mimeType || null,
        },
      },
    );
    revalidateBrand();
    return { ok: true, data };
  } catch (error) {
    return { ok: false, error: toErrorMessage(error) };
  }
}

export async function completeBrandAssetUpload(
  kitId: string,
  assetId: string,
): Promise<ActionResult<BrandAsset>> {
  const parsedKit = idSchema.safeParse(kitId);
  const parsedAsset = idSchema.safeParse(assetId);
  if (!parsedKit.success || !parsedAsset.success) {
    return { ok: false, error: "Invalid id.", code: "validation_error" };
  }
  const token = await actionToken();
  if (!token) return unauthenticated;
  try {
    const data = await backendFetch<BrandAsset>(
      `/api/v1/brand-kits/${parsedKit.data}/assets/${parsedAsset.data}/complete`,
      { method: "POST", token },
    );
    revalidateBrand();
    return { ok: true, data };
  } catch (error) {
    return { ok: false, error: toErrorMessage(error) };
  }
}

export async function deleteBrandAsset(
  kitId: string,
  assetId: string,
): Promise<ActionResult<{ id: string }>> {
  const parsedKit = idSchema.safeParse(kitId);
  const parsedAsset = idSchema.safeParse(assetId);
  if (!parsedKit.success || !parsedAsset.success) {
    return { ok: false, error: "Invalid id.", code: "validation_error" };
  }
  const token = await actionToken();
  if (!token) return unauthenticated;
  try {
    await backendFetch<void>(
      `/api/v1/brand-kits/${parsedKit.data}/assets/${parsedAsset.data}`,
      { method: "DELETE", token },
    );
    revalidateBrand();
    return { ok: true, data: { id: parsedAsset.data } };
  } catch (error) {
    return { ok: false, error: toErrorMessage(error) };
  }
}
