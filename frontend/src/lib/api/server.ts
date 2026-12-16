import "server-only";
import type { ApiErrorBody, HealthResponse } from "./types";

const DEFAULT_BACKEND_URL = "http://localhost:8000";

export function getBackendUrl(): string {
  const configured =
    process.env.BACKEND_URL ?? process.env.NEXT_PUBLIC_API_URL ?? DEFAULT_BACKEND_URL;
  return configured.replace(/\/+$/, "");
}

export class BackendError extends Error {
  readonly status: number;
  readonly code: string;
  readonly details?: unknown;

  constructor(
    message: string,
    status: number,
    code: string,
    details?: unknown,
  ) {
    super(message);
    this.name = "BackendError";
    this.status = status;
    this.code = code;
    this.details = details;
  }
}

interface BackendFetchOptions {
  method?: "GET" | "POST" | "PATCH" | "PUT" | "DELETE";
  token?: string | null;
  body?: unknown;
}

export async function backendFetch<T>(
  path: string,
  options: BackendFetchOptions = {},
): Promise<T> {
  const { method = "GET", token, body } = options;
  const headers: Record<string, string> = { Accept: "application/json" };
  if (token) {
    headers.Authorization = `Bearer ${token}`;
  }
  if (body !== undefined) {
    headers["Content-Type"] = "application/json";
  }

  let response: Response;
  try {
    response = await fetch(`${getBackendUrl()}${path}`, {
      method,
      headers,
      body: body === undefined ? undefined : JSON.stringify(body),
      cache: "no-store",
    });
  } catch {
    throw new BackendError(
      "Could not reach the backend API.",
      0,
      "backend_unreachable",
    );
  }

  if (response.status === 204) {
    return undefined as T;
  }

  const text = await response.text();
  let payload: unknown = null;
  if (text) {
    try {
      payload = JSON.parse(text);
    } catch {
      payload = null;
    }
  }

  if (!response.ok) {
    const errorBody = payload as ApiErrorBody | null;
    throw new BackendError(
      errorBody?.error?.message ??
        `Backend request failed with status ${response.status}.`,
      response.status,
      errorBody?.error?.code ?? "backend_error",
      errorBody?.error?.details,
    );
  }

  return payload as T;
}

export async function getBackendHealth(): Promise<HealthResponse | null> {
  try {
    return await backendFetch<HealthResponse>("/api/v1/health");
  } catch {
    return null;
  }
}
