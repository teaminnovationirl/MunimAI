import createClient from "openapi-fetch";
import type { paths } from "./schema";

export function readCookie(name: string): string | null {
  if (typeof document === "undefined") return null;
  const prefix = `${name}=`;
  const parts = document.cookie.split(";");
  for (const part of parts) {
    const trimmed = part.trim();
    if (trimmed.startsWith(prefix)) {
      return decodeURIComponent(trimmed.slice(prefix.length));
    }
  }
  return null;
}

export class ApiProblemError extends Error {
  status: number;
  code: string;
  title: string;

  constructor(status: number, code: string, title: string, detail: string) {
    super(detail);
    this.status = status;
    this.code = code;
    this.title = title;
  }
}

export async function apiFetch<T>(
  url: string,
  options: RequestInit & { isMutation?: boolean } = {},
): Promise<T> {
  const { isMutation = false, headers: initHeaders, ...rest } = options;
  const headers = new Headers(initHeaders);
  const method = (rest.method ?? "GET").toUpperCase();
  const needsCsrf = isMutation || ["POST", "PATCH", "PUT", "DELETE"].includes(method);

  if (needsCsrf) {
    let csrf = readCookie("munim_csrf");
    if (!csrf) {
      await fetch("/api/v1/auth/csrf", { credentials: "include" });
      csrf = readCookie("munim_csrf");
    }
    if (csrf) {
      headers.set("X-CSRF-Token", csrf);
    }
  }

  if (rest.body && !(rest.body instanceof FormData) && !headers.has("Content-Type")) {
    headers.set("Content-Type", "application/json");
  }

  const resp = await fetch(url, {
    ...rest,
    headers,
    credentials: "include",
  });

  if (!resp.ok) {
    let payload: { code?: string; title?: string; detail?: string } = {};
    try {
      payload = (await resp.json()) as { code?: string; title?: string; detail?: string };
    } catch {
      payload = {};
    }
    throw new ApiProblemError(
      resp.status,
      payload.code ?? `HTTP_${resp.status}`,
      payload.title ?? "Request failed",
      payload.detail ?? resp.statusText,
    );
  }

  if (resp.status === 204) {
    return undefined as T;
  }
  return (await resp.json()) as T;
}

export const typedApi = createClient<paths>({
  baseUrl: "",
  credentials: "include",
});
