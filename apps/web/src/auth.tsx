import React, { createContext, useCallback, useContext, useEffect, useMemo, useState } from "react";
import { api, tokens, type User } from "./api";

type Ctx = {
  user: User | null;
  ready: boolean;
  login: (email: string, password: string) => Promise<void>;
  register: (email: string, password: string, nickname?: string) => Promise<void>;
  logout: () => void;
  refreshMe: () => Promise<void>;
};

const AuthCtx = createContext<Ctx>(null as any);

export function AuthProvider({ children }: { children: React.ReactNode }) {
  const [user, setUser] = useState<User | null>(null);
  const [ready, setReady] = useState(false);

  const refreshMe = useCallback(async () => {
    if (!tokens.at() && !tokens.rt()) return;
    try {
      setUser(await api<User>("/auth/me"));
    } catch {
      setUser(null);
    }
  }, []);

  useEffect(() => {
    (async () => {
      await refreshMe();
      setReady(true);
    })();
  }, [refreshMe]);

  const login = useCallback(async (email: string, password: string) => {
    const d = await api<{ access_token: string; refresh_token: string }>("/auth/login", {
      method: "POST",
      body: { email, password },
    });
    tokens.set(d.access_token, d.refresh_token);
    setUser(await api<User>("/auth/me"));
  }, []);

  const register = useCallback(async (email: string, password: string, nickname?: string) => {
    const d = await api<{ access_token: string; refresh_token: string }>("/auth/register", {
      method: "POST",
      body: { email, password, nickname: nickname || null },
    });
    tokens.set(d.access_token, d.refresh_token);
    setUser(await api<User>("/auth/me"));
  }, []);

  const logout = useCallback(() => {
    tokens.clear();
    setUser(null);
  }, []);

  const value = useMemo(() => ({ user, ready, login, register, logout, refreshMe }), [user, ready, login, register, logout, refreshMe]);
  return <AuthCtx.Provider value={value}>{children}</AuthCtx.Provider>;
}

export const useAuth = () => useContext(AuthCtx);