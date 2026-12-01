import React, { useState } from "react";
import { api, type Task } from "../api";
import { Empty, Skeleton, fmt, useAsync, useToast } from "../ui";

const STATUS_LABEL: Record<string, string> = {
  queued: "排队", running: "执行中", awaiting_approval: "等审批",
  suspended: "已暂停", done: "完成", failed: "失败", cancelled: "已取消",
};
const STATUS_CLASS: Record<string, string> = {
  done: "ok", failed: "bad", awaiting_approval: "warn", running: "warn", cancelled: "mute", suspended: "mute",
};

export default function Tasks() {
  const toast = useToast().push;
  const [prompt, setPrompt] = useState("");
  const [busy, setBusy] = useState(false);
  const [open, setOpen] = useState<string | null>(null);
  const { data, loading, reload } = useAsync(() => api<Task[]>("/tasks"), []);
  const tasks = data || [];

  async function create() {
    const p = prompt.trim();
    if (!p) return;
    setBusy(true);
    try {
      await api("/tasks", { method: "POST", body: { prompt: p } });
      setPrompt("");
      toast("任务已建立");
      reload();
    } catch (e: any) {
      toast(e.status === 503 ? "后端没有可用的 plan 模型（503）" : e.message, true);
    } finally {
      setBusy(false);
    }
  }

  async function act(id: string, action: "pause" | "resume" | "cancel" | "retry") {
    try {
      await api(`/tasks/${id}/${action}`, { method: "POST" });
      toast("已" + ({ pause: "暂停", resume: "恢复", cancel: "取消", retry: "重试" }[action]));
      reload();
    } catch (e: any) {
      toast(e.message, true);
    }
  }

  async function undo(id: string, stepId: string) {
    try {
      await api(`/tasks/${id}/steps/${stepId}/undo`, { method: "POST" });
      toast("该步已撤销");
      reload();
    } catch (e: any) {
      toast(e.message, true);
    }
  }

  return (
    <div className="page">
      <div className="topbar">
        <div>
          <div className="eyebrow">任务</div>
          <h1 style={{ marginTop: 4 }}>它替你做的事</h1>
        </div>
      </div>

      <div className="stack" style={{ marginBottom: 18 }}>
        <textarea
          className="textarea"
          placeholder="描述一件事，Lumen 会拆成步骤执行，有风险的动作先问你"
          value={prompt}
          onChange={(e) => setPrompt(e.target.value)}
        />
        <button className="btn primary" onClick={create} disabled={busy || !prompt.trim()}>
          {busy ? "正在规划…" : "交给它"}
        </button>
      </div>

      {loading && <Skeleton n={2} />}
      {!loading && !tasks.length && <Empty>还没有任务<br /><span className="faint">上面写一句就能开始</span></Empty>}

      <div className="stack">
        {tasks.map((t) => {
          const expanded = open === t.id;
          return (
            <div key={t.id} className="item tap" onClick={() => setOpen(expanded ? null : t.id)}>
              <div className="spread">
                <div style={{ minWidth: 0 }}>
                  <h3 style={{ fontWeight: 500, overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }}>
                    {t.prompt || "任务"}
                  </h3>
                  <div className="faint mono" style={{ marginTop: 4 }}>{fmt(t.created_at)}</div>
                </div>
                <span className={`chip ${STATUS_CLASS[t.status] || ""}`}>
                  <span className="dot" />{STATUS_LABEL[t.status] || t.status}
                </span>
              </div>

              {expanded && (
                <div style={{ marginTop: 14 }} onClick={(e) => e.stopPropagation()}>
                  <div className="steps">
                    {(t.steps || []).map((s, i) => (
                      <div key={s.id} className={`step ${s.status === "done" ? "done" : s.status === "failed" ? "failed" : s.status === "running" ? "running" : ""}`}>
                        <div className="rail"><div className="node" /><div className="line" /></div>
                        <div className="body">
                          <div className="spread">
                            <span style={{ fontSize: 13.5 }}>{i + 1}. {s.action || s.status}</span>
                            <span className="faint mono">{s.status}</span>
                          </div>
                          {s.output && <div className="diff" style={{ marginTop: 8 }}>{String(s.output).slice(0, 600)}</div>}
                          {s.error && <div className="diff" style={{ marginTop: 8, color: "var(--danger)" }}>{s.error}</div>}
                          {s.status === "done" && (
                            <button className="btn ghost sm" style={{ marginTop: 8 }} onClick={() => undo(t.id, s.id)}>撤销这一步</button>
                          )}
                        </div>
                      </div>
                    ))}
                    {!t.steps?.length && <div className="faint mono">还没有步骤记录</div>}
                  </div>

                  <div className="row" style={{ marginTop: 14, flexWrap: "wrap" }}>
                    {["running", "queued"].includes(t.status) && <button className="btn sm" onClick={() => act(t.id, "pause")}>暂停</button>}
                    {["suspended", "failed"].includes(t.status) && <button className="btn sm" onClick={() => act(t.id, "resume")}>恢复</button>}
                    {t.status === "failed" && <button className="btn sm" onClick={() => act(t.id, "retry")}>重试</button>}
                    {!["done", "cancelled"].includes(t.status) && <button className="btn sm danger" onClick={() => act(t.id, "cancel")}>取消</button>}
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