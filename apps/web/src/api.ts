/* Lumen API 客户端：真接口，不造假数据。
   约定：
   - 所有请求都带超时，断网/后端挂掉时不会永远转圈；
   - 401 先尝试 refresh，失败则清空会话并通知上层（AuthProvider）；
   - 支持外部 AbortSignal，页面切换时取消在途请求。 */

const LS_BASE = "lumen.api";
const LS_AT = "lumen.at";
const LS_RT = "lumen.rt";

const DEFAULT_TIMEOUT = 20_000;

export function apiBase(): string {
  const stored = localStorage.getItem(LS_BASE);
  if (stored) return stored.replace(/\/$/, "");
  const env = (import.meta as any).env?.VITE_API_BASE as string | undefined;
  return (env || "").replace(/\/$/, "");
}

export function setApiBase(v: string) {
  const clean = v.trim().replace(/\/$/, "");
  if (clean) localStorage.setItem(LS_BASE, clean);
  else localStorage.removeItem(LS_BASE);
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

/** 会话失效时由 api 层回调，AuthProvider 负责把用户踢回登录页。 */
let onUnauthorized: (() => void) | null = null;
export function setUnauthorizedHandler(fn: (() => void) | null) {
  onUnauthorized = fn;
}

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

type Opts = {
  method?: string;
  body?: unknown;
  raw?: BodyInit;
  headers?: Record<string, string>;
  retry?: boolean;
  signal?: AbortSignal;
  timeout?: number;
};

export async function api<T = any>(path: string, opts: Opts = {}): Promise<T> {
  const headers: Record<string, string> = { ...(opts.headers || {}) };
  const at = tokens.at();
  if (at) headers.Authorization = `Bearer ${at}`;

  let body: BodyInit | undefined;
  if (opts.raw !== undefined) body = opts.raw;
  else if (opts.body !== undefined) {
    headers["Content-Type"] = "application/json";
    body = JSON.stringify(opts.body);
  }

  // 超时与外部取消合并成一个内部 signal
  const ctl = new AbortController();
  const timer = globalThis.setTimeout(() => ctl.abort(), opts.timeout ?? DEFAULT_TIMEOUT);
  const relay = () => ctl.abort();
  opts.signal?.addEventListener("abort", relay, { once: true });

  let res: Response;
  try {
    res = await fetch(`${apiBase()}${path}`, {
      method: opts.method || "GET",
      headers,
      body,
      signal: ctl.signal,
    });
  } catch (e) {
    if (opts.signal?.aborted) throw e; // 上层主动取消，交给调用方忽略
    throw new ApiError(0, ctl.signal.aborted ? "请求超时，后端没有响应" : "网络不可达，检查服务器地址");
  } finally {
    globalThis.clearTimeout(timer);
    opts.signal?.removeEventListener("abort", relay);
  }

  if (res.status === 401 && opts.retry !== false && tokens.rt()) {
    if (await refresh()) return api<T>(path, { ...opts, retry: false });
    tokens.clear();
    onUnauthorized?.();
    throw new ApiError(401, "登录已过期，请重新登录");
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
export type TaskStep = {
  id: string;
  seq?: number;
  kind?: string;
  status: string;
  action?: string | null;
  target?: string | null;
  summary?: string | null;
  output?: unknown;
  error?: string | null;
  undone?: boolean;
};
export type Task = {
  id: string;
  status: string;
  /** 后端 TaskResponse 用 title；prompt 是早期 mock 的字段，保留兼容 */
  title?: string;
  prompt?: string;
  conversation_id?: string | null;
  created_at?: string;
  updated_at?: string;
  steps?: TaskStep[];
};
/** 与后端 ApprovalCardResponse 一致 */
export type Approval = {
  id: string;
  task_id?: string | null;
  step_id?: string | null;
  action: string;
  target: string;
  risk_level: string; // L0–L3
  params?: Record<string, unknown>;
  diff?: { before?: unknown; after?: unknown } | null;
  revocable: boolean;
  revoke_window_hours?: number;
  rejection_effect?: string | null;
  requires_second_confirm?: boolean;
  decision: string; // pending | approved_once | approved_always | rejected
  scope?: string | null;
  expires_at?: string | null;
  created_at: string;
};

/* ---------- muse 对齐：目标 / 点子 / 动态 ---------- */
export type Goal = {
  id: string;
  title: string;
  note?: string | null;
  category: string; // health | social | finance | career | interest | custom
  status: string; // active | done
  tracked: boolean;
  created_at?: string;
  updated_at?: string;
};
export type Idea = {
  id: string;
  title: string;
  body: string;
  icon: string;
  status: string; // suggested | accepted | dismissed
  prompt?: string | null;
  created_at?: string;
};
export type FeedItem = {
  id: string;
  title: string;
  body: string;
  kind: string; // digest | task
  icon: string;
  reaction: string; // none | up | down
  published_at?: string;
};
export type ConnectorInfo = {
  type: string;
  status: string; // connected | expired | disconnected
  connected_at?: string | null;
};

/* ---------- SSE 流式聊天 ---------- */
export async function streamMessage(
  convId: string,
  content: string,
  on: {
    delta?: (t: string) => void;
    done?: (d: any) => void;
    error?: (e: string) => void;
    aborted?: () => void;
  },
  signal?: AbortSignal
): Promise<void> {
  let res: Response;
  try {
    res = await fetch(`${apiBase()}/conversations/${convId}/messages`, {
      method: "POST",
      headers: { "Content-Type": "application/json", Authorization: `Bearer ${tokens.at()}` },
      body: JSON.stringify({ content }),
      signal,
    });
  } catch {
    if (signal?.aborted) return on.aborted?.();
    return on.error?.("网络中断，消息没发出去");
  }

  if (!res.ok || !res.body) {
    const t = await res.text();
    on.error?.(t || `HTTP ${res.status}`);
    return;
  }

  const reader = res.body.getReader();
  const dec = new TextDecoder();
  let buf = "";

  try {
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
          if (!raw || raw === "[DONE]") continue;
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
  } catch {
    if (signal?.aborted) on.aborted?.();
    else on.error?.("连接中断");
  }
}

/**
 * 后端 /drive/files 接的是 JSON { path, content, source }，不是 multipart。
 * 目前只支持文本文件：二进制强行按 UTF-8 读会损坏，宁可明确报错。
 */
export async function uploadFile(file: File, signal?: AbortSignal) {
  if (file.type && !/^(text\/|application\/(json|xml|javascript)|.*\+json$)/.test(file.type)) {
    throw new ApiError(0, "当前后端只支持文本文件（.txt/.md/.json 等）");
  }
  const content = await file.text();
  return api<{ id: string; name: string; size_bytes: number }>("/drive/files", {
    method: "POST",
    body: { path: file.name, content, source: "upload" },
    signal,
    timeout: 120_000,
  });
}
