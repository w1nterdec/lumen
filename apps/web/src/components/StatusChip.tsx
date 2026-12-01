import React from "react";

const TASK_LABEL: Record<string, string> = {
  queued: "排队",
  running: "执行中",
  awaiting_approval: "等审批",
  suspended: "已暂停",
  done: "完成",
  failed: "失败",
  cancelled: "已取消",
};

const TASK_TONE: Record<string, string> = {
  done: "ok",
  failed: "bad",
  awaiting_approval: "warn",
  running: "warn",
  cancelled: "mute",
  suspended: "mute",
};

/** 任务状态徽章。颜色 + 点的形状双重编码，不只靠颜色区分。 */
export function TaskStatus({ status }: { status: string }) {
  return (
    <span className={`chip ${TASK_TONE[status] || ""}`}>
      <span className="dot" />
      {TASK_LABEL[status] || status}
    </span>
  );
}

export function taskLabel(status: string): string {
  return TASK_LABEL[status] || status;
}

/** 审批状态徽章。 */
export function ApprovalStatus({ status }: { status: string }) {
  const tone = status === "approved" ? "ok" : status === "pending" ? "warn" : "bad";
  const label = status === "approved" ? "已批准" : status === "pending" ? "待处理" : "已拒绝";
  return (
    <span className={`chip ${tone}`}>
      <span className="dot" />
      {label}
    </span>
  );
}
