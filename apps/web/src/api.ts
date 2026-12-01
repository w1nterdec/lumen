/* Lumen API 客户端：真接口，不造假数据。 */

const LS_BASE = "lumen.api";
const LS_AT = "lumen.at";
const LS_RT = "lumen.rt";

export function apiBase(): string {
  const stored = localStorage.getItem(LS_BASE);
  if (stored) return stored.replace(/\/$/, "");
  const env = (import.meta as any).env?.VITE_API_BASE as string | undefined;
  return (env || "").replace(/\/$/, "");
}

export function setApiBase(v: string) {
  localStorage.setItem(LS_BASE, v.replace(/\/$/, ""));
}

export const tokens = {
  at: () => localStorage.getItem(LS_AT) || "",
  rt: () => localStorage.getItem(LS_RT) || "",
  set(at: string, rt: string) {
    localStorage.setItem(LS_AT, at);
    localStorage.setItem(LS_RT, rt);
  },
  clear() {
    localStorage.removeItem(LS_AT);
    localStorage.removeItem(LS_RT);
  },
};

export class ApiError extends Error {
  status: number;
  detail: unknown;
  constructor(status: number, detail: unknown) {
    super(typeof detail === "string" ? detail : `HTTP ${status}`);
    this.status = status;
    this.detail = detail;
  }
}

let refreshing: Promise<boolean> | null = null;

async function refresh(): Promise<boolean> {
  if (refreshing) return refreshing;
  const rt = tokens.rt();
  if (!rt) return false;
  refreshing = (async () => {
    try {
      const r = await fetch(`${apiBase()}/auth/refresh`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ refresh_token: rt }),
      });
      if (!r.ok) return false;
      const d = await r.json();
      tokens.set(d.access_token, d.refresh_token);
      return true;
    } catch {
      return false;
    } finally {
      refreshing = null;
    }
  })();
  return refreshing;
}

type Opts = { method?: string; body?: unknown; raw?: BodyInit; headers?: Record<string, string>; retry?: boolean };

export async function api<T = any>(path: string, opts: Opts = {}): Promise<T> {
  const headers: Record<string, string> = { ...(opts.headers || {}) };
  if (tokens.at()) headers.Authorization = `Bearer ${tokens.at()}`;
  let body: BodyInit | undefined;
  if (opts.raw !== undefined) body = opts.raw;
  else if (opts.body !== undefined) {
    headers["Content-Type"] = "application/json";
    body = JSON.stringify(opts.body);
  }

  const res = await fetch(`${apiBase()}${path}`, { method: opts.method || "GET", headers, body });

  if (res.status === 401 && opts.retry !== false && tokens.rt()) {
    if (await refresh()) return api<T>(path, { ...opts, retry: false });
  }

  const text = await res.text();
  const data = text ? safeJson(text) : null;
  if (!res.ok) {
    const detail = (data as any)?.detail ?? data ?? res.statusText;
    throw new ApiError(res.status, detail);
  }
  return data as T;
}

function safeJson(t: string): unknown {
  try {
    return JSON.parse(t);
  } catch {
    return t;
  }
}

/* ---------- 类型 ---------- */
export type User = { id: string; email: string; nickname?: string | null; created_at?: string };
export type Conversation = { id: string; title?: string | null; summary?: string | null; updated_at?: string };
export type Msg = { id: string; role: string; content: string; created_at?: string };
export type Task = {
  id: string; status: string; prompt?: string; created_at?: string;
  steps?: { id: string; status: string; action?: string; output?: string | null; error?: string | null }[];
};
export type Approval = {
  id: string; action: string; target?: string; status: string;
  level?: string | number; params?: unknown; diff?: string | null;
  revocable?: boolean; created_at?: string;
};
export type Connector = { type: string; status: string; connected_at?: string | null };

/* ---------- SSE 流式聊天 ---------- */
export async function streamMessage(
  convId: string,
  content: string,
  on: { delta?: (t: string) => void; done?: (d: any) => void; error?: (e: string) => void }
): Promise<void> {
  const res = await fetch(`${apiBase()}/conversations/${convId}/messages`, {
    method: "POST",
    headers: { "Content-Type": "application/json", Authorization: `Bearer ${tokens.at()}` },
    body: JSON.stringify({ content }),
  });
  if (!res.ok || !res.body) {
    const t = await res.text();
    on.error?.(t || `HTTP ${res.status}`);
    return;
  }
  const reader = res.body.getReader();
  const dec = new TextDecoder();
  let buf = "";
  while (true) {
    const { done, value } = await reader.read();
    if (done) break;
    buf += dec.decode(value, { stream: true });
    const parts = buf.split("\n\n");
    buf = parts.pop() || "";
    for (const part of parts) {
      for (const line of part.split("\n")) {
        if (!line.startsWith("data:")) continue;
        const raw = line.slice(5).trim();
        if (!raw) continue;
        try {
          const ev = JSON.parse(raw);
          if (ev.type === "delta") on.delta?.(ev.content || "");
          else if (ev.type === "done") on.done?.(ev);
          else if (ev.type === "error") on.error?.(ev.message || "模型错误");
        } catch {
          /* 忽略非 JSON 心跳 */
        }
      }
    }
  }
}

export async function uploadFile(file: File) {
  const fd = new FormData();
  fd.append("file", file);
  return api<{ id: string; name?: string; size?: number }>("/drive/files", { method: "POST", raw: fd });
}