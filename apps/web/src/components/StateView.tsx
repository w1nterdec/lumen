import React from "react";

/** 骨架屏：n 个占位块。 */
export function Skeleton({ n = 3, height }: { n?: number; height?: number }) {
  return (
    <div className="stack" aria-hidden="true">
      {Array.from({ length: n }).map((_, i) => (
        <div key={i} className="skel" style={height ? { height } : undefined} />
      ))}
    </div>
  );
}

/**
 * 空态。
 * 和「加载失败」必须长得不一样 —— 原来接口挂了也显示「这里还是空的」，
 * 用户会以为是自己没数据，而不是服务出了问题。
 */
export function Empty({ title, children }: { title?: React.ReactNode; children?: React.ReactNode }) {
  return (
    <div className="empty">
      {title && <strong>{title}</strong>}
      {children}
    </div>
  );
}

/** 错误态：给出原因 + 重试，而不是静默失败。 */
export function ErrorState({ error, onRetry }: { error: string; onRetry?: () => void }) {
  return (
    <div className="state-error" role="alert">
      <div className="dim" style={{ fontSize: 13 }}>
        没能取到数据
      </div>
      <div className="msg">{error}</div>
      {onRetry && (
        <button className="btn sm" onClick={onRetry} type="button">
          重试
        </button>
      )}
    </div>
  );
}
