import React, { useRef } from "react";

/**
 * 分段控件（tab 语义）。
 * 支持左右方向键切换 —— 键盘用户不用一个个 Tab 过去。
 */
export function Segmented<T extends string>({
  value,
  options,
  onChange,
  label,
}: {
  value: T;
  options: { v: T; label: string }[];
  onChange: (v: T) => void;
  label?: string;
}) {
  const wrap = useRef<HTMLDivElement>(null);

  const move = (dir: 1 | -1) => {
    const i = options.findIndex((o) => o.v === value);
    const next = options[(i + dir + options.length) % options.length];
    if (!next) return;
    onChange(next.v);
    const btn = wrap.current?.querySelectorAll<HTMLButtonElement>("button")[
      options.indexOf(next)
    ];
    btn?.focus();
  };

  return (
    <div className="seg" role="tablist" aria-label={label} ref={wrap}>
      {options.map((o) => (
        <button
          key={o.v}
          type="button"
          role="tab"
          aria-selected={value === o.v}
          tabIndex={value === o.v ? 0 : -1}
          className={value === o.v ? "on" : ""}
          onClick={() => onChange(o.v)}
          onKeyDown={(e) => {
            if (e.key === "ArrowRight") {
              e.preventDefault();
              move(1);
            } else if (e.key === "ArrowLeft") {
              e.preventDefault();
              move(-1);
            }
          }}
        >
          {o.label}
        </button>
      ))}
    </div>
  );
}
