import React, { useState } from "react";
import { api, type Task } from "../api";
import { Empty, ErrorState, Skeleton } from "../components/StateView";
import { PageHeader } from "../components/PageHeader";
import { TaskStatus } from "../components/StatusChip";
import { useAsync } from "../hooks/useAsync";
import { usePolling } from "../hooks/usePolling";
import { useToast } from "../components/Toast";
import { fmt } from "../lib/format";

const ACTIVE = new Set(["queued", "running", "awaiting_approval"]);

/** 步骤状态也是英文枚举，界面上要给人话 */
const STEP_TEXT: Record<string, string> = {
  pending: "等待",
  queued: "排队",
  running: "执行中",
  done: "已完成",
  failed: "失败",
  skipped: "已跳过",
  cancelled: "已取消",
};

export default function Tasks() {
  const toast = useToast().push;
  const [prompt, setPrompt] = useState("");
  const [busy, setBusy] = useState(false);
  const [open, setOpen] = useState<string | null>(null);
  const { data, loading, error, reload } = useAsync((s) => api<Task[]>("/tasks", { signal: s }), []);
  const tasks = data || [];

  // 只有存在「会变的状态」才轮询，静止的列表没必要一直打后端
  const hasActive = tasks.some((t) => ACTIVE.has(t.status));
  usePolling(() => reload({ quiet: true }), 4000, hasActive);

  async function create() {
    const p = prompt.trim();
    if (!p || busy) return;
    setBusy(true);
    try {
      await api("/tasks", { method: "POST", body: { prompt: p } });
      setPrompt("");
      toast("任务已建立");
      await reload({ quiet: true });
    } catch (e: any) {
      toast(e?.status === 503 ? "后端没有可用的 plan 模型（503）" : e?.message || "建立失败", true);
    } finally {
      setBusy(false);
    }
  }

  async function act(id: string, action: "pause" | "resume" | "cancel" | "retry") {
    const label = { pause: "暂停", resume: "恢复", cancel: "取消", retry: "重试" }[action];
    try {
      await api(`/tasks/${id}/${action}`, { method: "POST" });
      toast("已" + label);
      await reload({ quiet: true });
    } catch (e: any) {
      toast(e?.message || `${label}失败`, true);
    }
  }

  async function undo(id: string, stepId: string) {
    try {
      await api(`/tasks/${id}/steps/${stepId}/undo`, { method: "POST" });
      toast("该步已撤销");
      await reload({ quiet: true });
    } catch (e: any) {
      toast(e?.message || "撤销失败", true);
    }
  }

  return (
    <div className="page">
      <PageHeader eyebrow="任务" title="它替你做的事" sub="写一件事，它会拆成步骤执行；有风险的动作会先问你" />

      <form
        className="stack"
        style={{ marginBottom: 22, alignItems: "flex-end" }}
        onSubmit={(e) => {
          e.preventDefault();
          create();
        }}
      >
        <label className="sr-only" htmlFor="task-prompt">
          任务描述
        </label>
        <textarea
          id="task-prompt"
          className="textarea"
          placeholder="例如：把上周的会议纪要整理成待办，并给相关同事发邮件草稿"
          value={prompt}
          onChange={(e) => setPrompt(e.target.value)}
          style={{ width: "100%" }}
        />
        <button className="btn primary" type="submit" disabled={busy || !prompt.trim()}>
          {busy && <span className="spinner" aria-hidden="true" />}
          {busy ? "正在规划…" : "交给它"}
        </button>
      </form>

      {loading && !data && <Skeleton n={2} />}
      {error && !data && <ErrorState error={error} onRetry={() => reload()} />}
      {!loading && !error && !tasks.length && (
        <Empty title="还没有任务">上面写一句就能开始</Empty>
      )}

      <div className="stack">
        {tasks.map((t) => {
          const expanded = open === t.id;
          return (
            <div key={t.id} className="item tap" onClick={() => setOpen(expanded ? null : t.id)}>
              <div className="spread" style={{ alignItems: "flex-start" }}>
                <div className="grow">
                  <h3 className="truncate" style={{ fontWeight: 500 }}>
                    {t.prompt || "任务"}
                  </h3>
                  <div className="faint mono" style={{ marginTop: 4 }}>
                    {fmt(t.created_at)}
                    {!!t.steps?.length && ` · ${t.steps.length} 步`}
                  </div>
                </div>
                <TaskStatus status={t.status} />
              </div>

              {expanded && (
                <div style={{ marginTop: 14 }} onClick={(e) => e.stopPropagation()}>
                  <div className="steps">
                    {(t.steps || []).map((s, i) => (
                      <div key={s.id} className={`step ${s.status === "done" ? "done" : s.status === "failed" ? "failed" : s.status === "running" ? "running" : ""}`}>
                        <div className="rail">
                          <div className="node" />
                          <div className="line" />
                        </div>
                        <div className="body">
                          <div className="spread">
                            <span style={{ fontSize: 13.5 }}>
                              {i + 1}. {s.action || s.status}
                            </span>
                            <span className="faint mono">{STEP_TEXT[s.status] || s.status}</span>
                          </div>
                          {s.output && <div className="diff" style={{ marginTop: 8 }}>{String(s.output).slice(0, 600)}</div>}
                          {s.error && (
                            <div className="diff" style={{ marginTop: 8, color: "var(--danger)" }}>
                              {s.error}
                            </div>
                          )}
                          {s.status === "done" && (
                            <button className="btn ghost sm" style={{ marginTop: 8 }} onClick={() => undo(t.id, s.id)} type="button">
                              撤销这一步
                            </button>
                          )}
                        </div>
                      </div>
                    ))}
                    {!t.steps?.length && <div className="faint mono">还没有步骤记录</div>}
                  </div>

                  <div className="row-wrap" style={{ marginTop: 14 }}>
                    {["running", "queued", "awaiting_approval"].includes(t.status) && (
                      <button className="btn sm" type="button" onClick={() => act(t.id, "pause")}>
                        暂停
                      </button>
                    )}
                    {["suspended", "failed"].includes(t.status) && (
                      <button className="btn sm" type="button" onClick={() => act(t.id, "resume")}>
                        恢复
                      </button>
                    )}
                    {t.status === "failed" && (
                      <button className="btn sm" type="button" onClick={() => act(t.id, "retry")}>
                        重试
                      </button>
                    )}
                    {!["done", "cancelled"].includes(t.status) && (
                      <button className="btn sm danger" type="button" onClick={() => act(t.id, "cancel")}>
                        取消
                      </button>
                    )}
                  </div>
                </div>
              )}
            </div>
          );
        })}
      </div>
    </div>
  );
}
