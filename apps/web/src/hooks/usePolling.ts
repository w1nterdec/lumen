import { useEffect, useRef } from "react";

/**
 * 定时轮询：active 为 false 时不建立计时器；页面隐藏时跳过，回到前台立刻补一次。
 * 用于「任务执行中」这类需要跟后端状态对齐的列表。
 */
export function usePolling(tick: () => void, intervalMs: number, active: boolean) {
  const ref = useRef(tick);
  ref.current = tick;

  useEffect(() => {
    if (!active) return;
    let timer = 0;

    const schedule = () => {
      timer = window.setTimeout(() => {
        if (!document.hidden) ref.current();
        schedule();
      }, intervalMs);
    };
    schedule();

    const onVisible = () => {
      if (!document.hidden) ref.current();
    };
    document.addEventListener("visibilitychange", onVisible);

    return () => {
      window.clearTimeout(timer);
      document.removeEventListener("visibilitychange", onVisible);
    };
  }, [intervalMs, active]);
}
