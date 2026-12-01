import { useCallback, useEffect, useRef, useState } from "react";

type State<T> = { data: T | null; loading: boolean; error: string | null };

/**
 * 带竞态保护与取消能力的取数 hook。
 *
 * 与原来的实现相比补了三件事：
 * 1. 每次请求带 AbortSignal —— 切页/换 tab 时取消在途请求，不再出现旧数据覆盖新数据；
 * 2. 用自增序号丢弃过期响应（abort 不保证一定生效，序号是兜底）；
 * 3. 重新加载时保留旧数据（loading 为 true 但 data 不清空），避免列表闪烁。
 *
 * @param fn 取数函数，接收 signal 并透传给 api()
 * @param deps 依赖变化时自动重取
 */
export function useAsync<T>(fn: (signal: AbortSignal) => Promise<T>, deps: unknown[] = []) {
  const [state, setState] = useState<State<T>>({ data: null, loading: true, error: null });

  const fnRef = useRef(fn);
  fnRef.current = fn;

  const seq = useRef(0);
  const ctrl = useRef<AbortController | null>(null);
  const alive = useRef(true);

  useEffect(() => {
    alive.current = true;
    return () => {
      alive.current = false;
      ctrl.current?.abort();
    };
  }, []);

  const run = useCallback(
    async (opts: { quiet?: boolean } = {}) => {
      ctrl.current?.abort();
      const c = new AbortController();
      ctrl.current = c;
      const id = ++seq.current;

      // quiet 用于轮询/操作后刷新：保留旧数据，避免列表闪烁；
      // 普通重取（换 tab、换页）清空数据，防止旧 tab 的内容串到新 tab 上
      setState((s) =>
        opts.quiet && s.data !== null
          ? { ...s, error: null }
          : { data: null, loading: true, error: null }
      );

      try {
        const data = await fnRef.current(c.signal);
        if (!alive.current || id !== seq.current) return;
        setState({ data, loading: false, error: null });
      } catch (e) {
        if (c.signal.aborted || !alive.current || id !== seq.current) return;
        setState((s) => ({ ...s, loading: false, error: errText(e) }));
      }
    },
    // eslint-disable-next-line react-hooks/exhaustive-deps
    deps
  );

  useEffect(() => {
    run();
  }, [run]);

  return { ...state, reload: run, setData: (d: T) => setState((s) => ({ ...s, data: d })) };
}

export function errText(e: unknown): string {
  if (!e) return "未知错误";
  if (typeof e === "string") return e;
  const any = e as { message?: string; status?: number };
  if (any.status === 503) return "后端对应的连接器未就绪（503）";
  if (any.status === 401) return "登录已过期，请重新登录";
  return any.message || "请求失败";
}
