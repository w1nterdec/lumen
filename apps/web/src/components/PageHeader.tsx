import React from "react";

/** 页面头部：统一 eyebrow / 标题 / 说明 / 右侧动作的间距与基线。 */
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
      <div className="titles grow">
        {eyebrow && <div className="eyebrow">{eyebrow}</div>}
        <h1 title={typeof title === "string" ? title : undefined}>{title}</h1>
        {sub && <div className="sub truncate">{sub}</div>}
      </div>
      {actions && <div className="actions">{actions}</div>}
    </header>
  );
}
