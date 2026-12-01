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

/** 审批状态徽章。后端 decision 是 approved_once / approved_always / rejected / pending。 */
const APPROVAL_LABEL: Record<string, string> = {
  pending: "待处理",
  approved_once: "已批准一次",
  approved_always: "已永久授权",
  rejected: "已拒绝",
};
const APPROVAL_TONE: Record<string, string> = {
  pending: "warn",
  approved_once: "ok",
  approved_always: "ok",
  rejected: "bad",
};

export function ApprovalStatus({ status }: { status: string }) {
  return (
    <span className={`chip ${APPROVAL_TONE[status] || "mute"}`}>
      <span className="dot" />
      {APPROVAL_LABEL[status] || status}
    </span>
  );
}
