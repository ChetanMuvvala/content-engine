"use server";

import { revalidatePath } from "next/cache";
import { cookies } from "next/headers";
import { z } from "zod";
import type { ActionResult } from "@/lib/action-types";
import { BackendError, backendFetch } from "@/lib/api/server";
import type {
  Project,
  ProjectCreateInput,
  ProjectUpdateInput,
} from "@/lib/api/types";
import { getSessionContext } from "@/lib/auth";
import { ACTIVE_PROJECT_COOKIE } from "@/lib/constants";

const uuidPattern =
  /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;

const idSchema = z.string().regex(uuidPattern, "Invalid project id.");

const createSchema = z.object({
  name: z
    .string()
    .trim()
    .min(1, "Project name is required.")
    .max(120, "Project name must be 120 characters or fewer."),
  description: z
    .string()
    .trim()
    .max(2000, "Description must be 2000 characters or fewer.")
    .optional()
    .nullable(),
});

const updateSchema = z
  .object({
    name: z
      .string()
      .trim()
      .min(1, "Project name is required.")
      .max(120, "Project name must be 120 characters or fewer.")
      .optional(),
    description: z
      .string()
      .trim()
      .max(2000, "Description must be 2000 characters or fewer.")
      .optional()
      .nullable(),
    status: z.enum(["active", "archived"]).optional(),
  })
  .refine(
    (value) =>
      value.name !== undefined ||
      value.description !== undefined ||
      value.status !== undefined,
    { message: "Nothing to update." },
  );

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

function revalidateAll(): void {
  revalidatePath("/", "layout");
}

export async function createProject(
  input: ProjectCreateInput,
): Promise<ActionResult<Project>> {
  const parsed = createSchema.safeParse(input);
  if (!parsed.success) {
    return { ok: false, error: firstIssue(parsed.error), code: "validation_error" };
  }

  const token = await actionToken();
  if (!token) {
    return { ok: false, error: "Your session has expired. Sign in again.", code: "unauthenticated" };
  }

  try {
    const project = await backendFetch<Project>("/api/v1/projects", {
      method: "POST",
      token,
      body: {
        name: parsed.data.name,
        description: parsed.data.description || null,
      },
    });
    revalidateAll();
    return { ok: true, data: project };
  } catch (error) {
    return { ok: false, error: toErrorMessage(error) };
  }
}

export async function updateProject(
  projectId: string,
  input: ProjectUpdateInput,
): Promise<ActionResult<Project>> {
  const parsedId = idSchema.safeParse(projectId);
  if (!parsedId.success) {
    return { ok: false, error: firstIssue(parsedId.error), code: "validation_error" };
  }
  const parsed = updateSchema.safeParse(input);
  if (!parsed.success) {
    return { ok: false, error: firstIssue(parsed.error), code: "validation_error" };
  }

  const token = await actionToken();
  if (!token) {
    return { ok: false, error: "Your session has expired. Sign in again.", code: "unauthenticated" };
  }

  const body: ProjectUpdateInput = {};
  if (parsed.data.name !== undefined) body.name = parsed.data.name;
  if (parsed.data.description !== undefined) {
    body.description = parsed.data.description || null;
  }
  if (parsed.data.status !== undefined) body.status = parsed.data.status;

  try {
    const project = await backendFetch<Project>(
      `/api/v1/projects/${parsedId.data}`,
      { method: "PATCH", token, body },
    );
    revalidateAll();
    return { ok: true, data: project };
  } catch (error) {
    return { ok: false, error: toErrorMessage(error) };
  }
}

export async function deleteProject(
  projectId: string,
): Promise<ActionResult<{ id: string }>> {
  const parsedId = idSchema.safeParse(projectId);
  if (!parsedId.success) {
    return { ok: false, error: firstIssue(parsedId.error), code: "validation_error" };
  }

  const token = await actionToken();
  if (!token) {
    return { ok: false, error: "Your session has expired. Sign in again.", code: "unauthenticated" };
  }

  try {
    await backendFetch<void>(`/api/v1/projects/${parsedId.data}`, {
      method: "DELETE",
      token,
    });
    const cookieStore = await cookies();
    if (cookieStore.get(ACTIVE_PROJECT_COOKIE)?.value === parsedId.data) {
      cookieStore.delete(ACTIVE_PROJECT_COOKIE);
    }
    revalidateAll();
    return { ok: true, data: { id: parsedId.data } };
  } catch (error) {
    return { ok: false, error: toErrorMessage(error) };
  }
}

export async function setActiveProject(
  projectId: string | null,
): Promise<ActionResult<{ projectId: string | null }>> {
  const cookieStore = await cookies();

  if (projectId === null) {
    cookieStore.delete(ACTIVE_PROJECT_COOKIE);
    revalidateAll();
    return { ok: true, data: { projectId: null } };
  }

  const parsedId = idSchema.safeParse(projectId);
  if (!parsedId.success) {
    return { ok: false, error: firstIssue(parsedId.error), code: "validation_error" };
  }

  const token = await actionToken();
  if (!token) {
    return { ok: false, error: "Your session has expired. Sign in again.", code: "unauthenticated" };
  }

  try {
    // Confirm the project exists and belongs to the current user.
    await backendFetch<Project>(`/api/v1/projects/${parsedId.data}`, { token });
    cookieStore.set(ACTIVE_PROJECT_COOKIE, parsedId.data, {
      httpOnly: true,
      sameSite: "lax",
      secure: process.env.NODE_ENV === "production",
      path: "/",
      maxAge: 60 * 60 * 24 * 30,
    });
    revalidateAll();
    return { ok: true, data: { projectId: parsedId.data } };
  } catch (error) {
    return { ok: false, error: toErrorMessage(error) };
  }
}
