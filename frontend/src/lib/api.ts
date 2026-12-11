// Supabase Auth (GoTrue) sign-in plus calls to our API. Tokens live in localStorage.
export interface Session { access_token: string; refresh_token: string; expires_at: number; user: { email: string } }

const KEY = "utx.session";
const ORG = "utx.org";

export const session = {
  get(): Session | null { return JSON.parse(localStorage.getItem(KEY) ?? "null"); },
  set(s: Session | null) { s ? localStorage.setItem(KEY, JSON.stringify(s)) : localStorage.removeItem(KEY); },
};
export const orgId = {
  get: () => localStorage.getItem(ORG),
  set: (id: string) => localStorage.setItem(ORG, id),
};

export class ApiError extends Error {
  constructor(message: string, public status: number) { super(message); }
}

async function read(response: Response) {
  const body = await response.json().catch(() => ({}));
  if (response.ok) return body;
  const detail = body.detail ?? body.error_description ?? body.msg ?? body.message;
  const text = Array.isArray(detail) ? detail.map((d: any) => `${d.loc?.slice(1).join(".")}: ${d.msg}`).join("; ") : detail;
  throw new ApiError(text || `Something went wrong (${response.status})`, response.status);
}

async function authCall(path: string, payload: object) {
  const body = await read(await fetch(`/auth/v1/${path}`, {
    method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(payload),
  }));
  if (body.access_token) {
    session.set({ ...body, expires_at: body.expires_at ?? Date.now() / 1000 + body.expires_in });
  }
  return body;
}

export const signIn = (email: string, password: string) => authCall("token?grant_type=password", { email, password });
export const signUp = (email: string, password: string) => authCall("signup", { email, password });
export function signOut() { session.set(null); location.hash = "#/"; location.reload(); }

let refreshing: Promise<unknown> | null = null;

async function token(): Promise<string> {
  let s = session.get();
  if (!s) throw new ApiError("Please sign in", 401);
  if (s.expires_at - Date.now() / 1000 < 60) {
    refreshing ??= authCall("token?grant_type=refresh_token", { refresh_token: s.refresh_token })
      .catch(() => signOut()).finally(() => { refreshing = null; });
    await refreshing;
    s = session.get();
  }
  return s!.access_token;
}

export async function api<T = any>(path: string, method = "GET", body?: unknown): Promise<T> {
  const headers: Record<string, string> = { Authorization: `Bearer ${await token()}` };
  const org = orgId.get();
  if (org) headers["X-Org-Id"] = org;
  const form = body instanceof FormData;
  if (body !== undefined && !form) headers["Content-Type"] = "application/json";
  const response = await fetch(`/api/${path}`, {
    method, headers, body: body === undefined ? undefined : form ? body : JSON.stringify(body),
  });
  return read(response);
}
