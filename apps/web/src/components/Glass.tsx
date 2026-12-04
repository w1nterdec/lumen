import React from "react";

/**
 * 玻璃容器：指针移动时更新 CSS 变量 --mx/--my，
 * 由 .glass::before 画出一团跟着手指走的径向高光。
 */
export function Glass({
  children,
  className = "",
  as: Tag = "div",
  ...rest
}: {
  children?: React.ReactNode;
  className?: string;
  as?: React.ElementType;
} & React.HTMLAttributes<HTMLElement>) {
  const ref = React.useRef<HTMLElement>(null);

  const onMove = (e: React.PointerEvent<HTMLElement>) => {
    const el = ref.current;
    if (!el) return;
    const r = el.getBoundingClientRect();
    el.style.setProperty("--mx", `${((e.clientX - r.left) / r.width) * 100}%`);
    el.style.setProperty("--my", `${((e.clientY - r.top) / r.height) * 100}%`);
  };

  const onDown = () => {
    const el = ref.current;
    if (!el) return;
    el.classList.add("touch");
    window.setTimeout(() => el.classList.remove("touch"), 420);
  };

  return (
    <Tag ref={ref} className={`glass ${className}`} onPointerMove={onMove} onPointerDown={onDown} {...rest}>
      {children}
    </Tag>
  );
}
