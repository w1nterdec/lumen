import React, { createContext, useCallback, useContext, useEffect, useMemo, useState } from "react";
import { api, setUnauthorizedHandler, tokens, type User } from "./api";

const LS_USER = "lumen.user";

type Ctx = {
  user: User | null;
  ready: boolean;
  /** 登录/注册成功后写入会话（Login 页不再自己动 localStorage）。 */
  setSession: (at: string, rt: string, user?: User) => Promise<void>;
  login: (email: string, password: string) => Promise<void>;
  register: (email: string, password: string, nickname?: string) => Promise<void>;
  logout: () => void;
  refreshMe: () => Promise<void>;
};

const AuthCtx = createContext<Ctx>(null as any);

function readCachedUser(): User | null {
  try {
    const raw = localStorage.getItem(LS_USER);
    return raw ? (JSON.parse(raw) as User) : null;
  } catch {
    return null;
  }
}

function cacheUser(u: User | null) {
  if (u) localStorage.setItem(LS_USER, JSON.stringify(u));
  else localStorage.removeItem(LS_USER);
}

export function AuthProvider({ children }: { children: React.ReactNode }) {
  const [user, setUser] = useState<User | null>(null);
  const [ready, setReady] = useState(false);

  const apply = useCallback((u: User | null) => {
    setUser(u);
    cacheUser(u);
  }, []);

  /**
   * 用本地 token 换用户信息。
   * 关键区分：401 才是「没登录」；网络不通 / 后端挂了不该把用户踢出去，
   * 这时保留本地缓存的用户信息，让页面自己显示错误态。
   */
  const refreshMe = useCallback(async () => {
    if (!tokens.at() && !tokens.rt()) {
      apply(null);
      return;
    }
    try {
      apply(await api<User>("/auth/me", { timeout: 8000 }));
    } catch (e: any) {
      if (e?.status === 401) {
        tokens.clear();
        apply(null);
      }
      // 其它错误：保持现状（有缓存就用手上的缓存）
    }
  }, [apply]);

  useEffect(() => {
    // 先用手上的缓存把界面点亮，再静默校验
    const cached = readCachedUser();
    if (cached && (tokens.at() || tokens.rt())) setUser(cached);

    (async () => {
      await refreshMe();
      setReady(true);
    })();
  }, [refreshMe]);

  // token 彻底失效时，api 层会回调这里
  useEffect(() => {
    setUnauthorizedHandler(() => apply(null));
    return () => setUnauthorizedHandler(null);
  }, [apply]);

  const setSession = useCallback(
    async (at: string, rt: string, u?: User) => {
      tokens.set(at, rt);
      if (u) apply(u);
      else await refreshMe();
    },
    [apply, refreshMe]
  );

  const login = useCallback(
    async (email: string, password: string) => {
      const d = await api<{ access_token: string; refresh_token: string }>("/auth/login", {
        method: "POST",
        body: { email, password },
      });
      tokens.set(d.access_token, d.refresh_token);
      apply(await api<User>("/auth/me"));
    },
    [apply]
  );

  const register = useCallback(
    async (email: string, password: string, nickname?: string) => {
      const d = await api<{ access_token: string; refresh_token: string }>("/auth/register", {
        method: "POST",
        body: { email, password, nickname: nickname || null },
      });
      tokens.set(d.access_token, d.refresh_token);
      apply(await api<User>("/auth/me"));
    },
    [apply]
  );

  const logout = useCallback(() => {
    tokens.clear();
    apply(null);
  }, [apply]);

  const value = useMemo(
    () => ({ user, ready, setSession, login, register, logout, refreshMe }),
    [user, ready, setSession, login, register, logout, refreshMe]
  );

  return <AuthCtx.Provider value={value}>{children}</AuthCtx.Provider>;
}

export const useAuth = () => useContext(AuthCtx);
