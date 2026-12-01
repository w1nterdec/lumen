import React, { createContext, useCallback, useContext, useEffect, useRef, useState } from "react";

type ToastItem = { id: number; text: string; err?: boolean };
type Ctx = { push: (text: string, err?: boolean) => void };

const ToastCtx = createContext<Ctx>({ push: () => {} });

/**
 * 轻提示。最多同时显示 3 条（再多就刷屏了），
 * 用 role="status" + aria-live 让读屏用户也能听到失败原因。
 */
export function ToastProvider({ children }: { children: React.ReactNode }) {
  const [list, setList] = useState<ToastItem[]>([]);
  const timers = useRef<number[]>([]);

  const push = useCallback((text: string, err = false) => {
    const id = Date.now() + Math.random();
    setList((l) => [...l.slice(-2), { id, text, err }]);
    const t = window.setTimeout(() => setList((l) => l.filter((x) => x.id !== id)), err ? 5200 : 3200);
    timers.current.push(t);
  }, []);

  useEffect(() => () => timers.current.forEach(clearTimeout), []);

  return (
    <ToastCtx.Provider value={{ push }}>
      {children}
      <div className="toasts" role="status" aria-live="polite" aria-atomic="false">
        {list.map((t) => (
          <div key={t.id} className={`toast ${t.err ? "err" : ""}`}>
            {t.err ? "· " : ""}
            {t.text}
          </div>
        ))}
      </div>
    </ToastCtx.Provider>
  );
}

export const useToast = () => useContext(ToastCtx);
