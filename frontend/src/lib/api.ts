// Typed API client. Paths, params and bodies come from the generated OpenAPI
// types (src/lib/api-schema.d.ts), so a backend change that breaks the frontend
// fails `pnpm typecheck` instead of failing at runtime.
import createClient from "openapi-fetch";

import type { paths } from "./api-schema";

// Server components run inside the compose network and reach the API by service
// name; the browser uses the host-mapped port.
export const BASE_URL =
  typeof window === "undefined"
    ? (process.env.API_INTERNAL_URL ?? process.env.NEXT_PUBLIC_API_URL ?? "http://localhost:8000")
    : (process.env.NEXT_PUBLIC_API_URL ?? "http://localhost:8000");

export const client = createClient<paths>({
  baseUrl: BASE_URL,
  cache: "no-store",
  // The session cookie (httpOnly, set by /auth/google/callback) rides on every call.
  credentials: "include",
  // GET /jobs?status=a&status=b, as FastAPI expects for list params.
  querySerializer: { array: { style: "form", explode: true } },
});

/** A non-2xx response, with FastAPI's `detail` turned into a readable message. */
export class ApiError extends Error {
  constructor(
    readonly status: number,
    message: string,
    readonly detail?: unknown,
  ) {
    super(message);
    this.name = "ApiError";
  }
}

type ValidationItem = { loc?: (string | number)[]; msg?: string };

export function errorMessage(detail: unknown, fallback: string): string {
  if (typeof detail === "string") return detail;
  if (Array.isArray(detail)) {
    return (detail as ValidationItem[])
      .map((d) => {
        const where = (d.loc ?? []).filter((p) => p !== "body").join(".");
        return where ? `${where}: ${d.msg}` : (d.msg ?? "invalid");
      })
      .join("; ");
  }
  return fallback;
}

/** Return `data`, or throw an ApiError for an error response. */
export async function unwrap<T>(call: Promise<{ data?: T; error?: unknown; response: Response }>): Promise<T> {
  let result: Awaited<typeof call>;
  try {
    result = await call;
  } catch (e) {
    throw toApiError(e);
  }
  const { data, error, response } = result;
  if (!response.ok) {
    const detail = (error as { detail?: unknown } | undefined)?.detail ?? error;
    throw new ApiError(response.status, errorMessage(detail, `${response.status} ${response.statusText}`), detail);
  }
  return data as T;
}

/** Status of an ApiError for a request that never got a response (API down, CORS, offline). */
export const UNREACHABLE = 0;

export const isUnreachable = (e: unknown) => e instanceof ApiError && e.status === UNREACHABLE;
export const isNotFound = (e: unknown) => e instanceof ApiError && e.status === 404;
export const isSignedOut = (e: unknown) => e instanceof ApiError && e.status === 401;

/** A failed fetch becomes an ApiError that says what to check; aborts pass through. */
export function toApiError(e: unknown): unknown {
  if (e instanceof ApiError || (e instanceof DOMException && e.name === "AbortError")) return e;
  return new ApiError(UNREACHABLE, `Can't reach the API at ${BASE_URL}. Is it running? (docker compose up)`);
}

/** URLs the browser opens directly (sign-in, downloads, the PDF preview iframe). */
export const urls = {
  signIn: `${BASE_URL}/auth/google/login`,
  draftPdf: (id: string, inline = false) => `${BASE_URL}/drafts/${id}/pdf${inline ? "?inline=true" : ""}`,
  coverLetter: (id: string, download = false) =>
    `${BASE_URL}/drafts/${id}/cover-letter${download ? "?download=true" : ""}`,
  draftPreview: (id: string) => `${BASE_URL}/drafts/${id}/preview`,
  applicationPdf: (id: string, inline = false) => `${BASE_URL}/applications/${id}/pdf${inline ? "?inline=true" : ""}`,
  cvPreview: (id: string) => `${BASE_URL}/cv/${id}/preview`,
  cvUnsavedPreview: `${BASE_URL}/cv/preview`,
  cvPdf: (id: string, download = false) => `${BASE_URL}/cv/${id}/pdf${download ? "?download=true" : ""}`,
};
