import React from "react";

/**
 * 页面头部。
 * 小标题和动作放在同一行，标题独占整行 —— 原来标题和按钮挤一行，
 * 窄屏上要么标题被截断，要么按钮悬在半空。
 */
export function PageHeader({
  eyebrow,
  title,
  sub,
  actions,
}: {
  eyebrow?: React.ReactNode;
  title: React.ReactNode;
  sub?: React.ReactNode;
  actions?: React.ReactNode;
}) {
  return (
    <header className="topbar">
      <div className="topbar-head">
        {eyebrow ? <span className="eyebrow">{eyebrow}</span> : <span />}
        {actions && <div className="actions">{actions}</div>}
      </div>
      <h1 title={typeof title === "string" ? title : undefined}>{title}</h1>
      {sub && <div className="sub">{sub}</div>}
    </header>
  );
}
