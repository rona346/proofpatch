const apiBaseUrl = import.meta.env.PROD
  ? ""
  : (import.meta.env.VITE_API_BASE_URL ?? "http://127.0.0.1:8000");

let csrfToken: string | null = null;
export const unauthorizedEvent = "proofpatch:unauthorized";

type ErrorResponse = { detail?: string; message?: string };

async function parseError(response: Response, fallback: string): Promise<Error> {
  const body = (await response.json().catch(() => ({}))) as ErrorResponse;
  return new Error(body.detail ?? body.message ?? fallback);
}

export async function apiRequest<T>(path: string, init: RequestInit = {}): Promise<T> {
  const headers = new Headers(init.headers);
  if (csrfToken && init.method && init.method !== "GET") headers.set("X-CSRF-Token", csrfToken);
  const response = await fetch(`${apiBaseUrl}${path}`, { ...init, headers, credentials: "include" });
  if (response.status === 401) window.dispatchEvent(new Event(unauthorizedEvent));
  if (!response.ok) throw await parseError(response, "The request could not be completed.");
  if (response.status === 204) return undefined as T;
  return (await response.json()) as T;
}

export async function apiPost<T>(path: string, body?: object): Promise<T> {
  return apiRequest<T>(path, {
    method: "POST",
    headers: body ? { "Content-Type": "application/json" } : undefined,
    body: body ? JSON.stringify(body) : undefined,
  });
}

export async function apiUpload<T>(path: string, body: FormData): Promise<T> {
  return apiRequest<T>(path, { method: "POST", body });
}

export type Session = { authenticated: boolean; owner_id: string; csrf_token: string; expires_at: string };

export function setCsrfToken(token: string | null): void { csrfToken = token; }

export async function getSession(): Promise<Session> {
  const session = await apiRequest<Session>("/api/auth/session");
  csrfToken = session.csrf_token;
  return session;
}

export async function login(email: string, password: string): Promise<Session> {
  const session = await apiPost<Session>("/api/auth/login", { email, password });
  csrfToken = session.csrf_token;
  return session;
}

export async function logout(): Promise<void> {
  await apiPost<void>("/api/auth/logout");
  csrfToken = null;
}
