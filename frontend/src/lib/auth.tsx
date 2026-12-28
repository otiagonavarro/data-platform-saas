import { useQueryClient } from "@tanstack/react-query";
import { createContext, useCallback, useContext, useEffect, useState, type ReactNode } from "react";
import { api, getToken, setToken } from "./api";
import type { User } from "./types";

interface AuthState {
  user: User | null;
  ready: boolean;
  login: (email: string, password: string) => Promise<void>;
  logout: () => void;
  refresh: () => void;
}

const Ctx = createContext<AuthState>({ user: null, ready: false, login: async () => {}, logout: () => {}, refresh: () => {} });

export function AuthProvider({ children }: { children: ReactNode }) {
  const [user, setUser] = useState<User | null>(null);
  const [ready, setReady] = useState(false);
  const qc = useQueryClient();

  useEffect(() => {
    if (!getToken()) {
      setReady(true);
      return;
    }
    api<User>("/api/auth/me").then(setUser).catch(() => setToken(null)).finally(() => setReady(true));
  }, []);

  const logout = useCallback(() => {
    setToken(null);
    setUser(null);
    qc.clear();
  }, [qc]);

  useEffect(() => {
    window.addEventListener("lakeforge:logout", logout);
    return () => window.removeEventListener("lakeforge:logout", logout);
  }, [logout]);

  const refresh = useCallback(() => {
    api<User>("/api/auth/me").then(setUser).catch(() => setToken(null));
  }, []);

  const login = async (email: string, password: string) => {
    const res = await api<{ token: string; user: User }>("/api/auth/login", { method: "POST", body: { email, password } });
    setToken(res.token);
    setUser(res.user);
  };

  return <Ctx.Provider value={{ user, ready, login, logout, refresh }}>{children}</Ctx.Provider>;
}

export const useAuth = () => useContext(Ctx);
