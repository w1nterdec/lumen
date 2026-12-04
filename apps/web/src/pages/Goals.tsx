import React, { useState } from "react";
import { api, type Goal } from "../api";
import { Empty, ErrorState, Skeleton } from "../components/StateView";
import { PageHeader } from "../components/PageHeader";
import { Sheet } from "../components/Sheet";
import { useAsync } from "../hooks/useAsync";
import { useToast } from "../components/Toast";

/** muse 目标页的五个分类入口 */
const CATEGORIES = [
  { v: "health", label: "健康", icon: "♡" },
  { v: "social", label: "人际关系", icon: "👥" },
  { v: "finance", label: "金融", icon: "¥" },
  { v: "career", label: "事业", icon: "🏢" },
  { v: "interest", label: "兴趣", icon: "🎨" },
] as const;

type Category = (typeof CATEGORIES)[number]["v"];

/** 目标：用户自己追踪的长期事项。写操作全是直接用户动作（plan p10）。 */
export default function Goals() {
  const toast = useToast().push;
  const list = useAsync((s) => api<Goal[]>("/goals", { signal: s }), []);
  const [sheetCat, setSheetCat] = useState<Category | null>(null);
  const [title, setTitle] = useState("");
  const [busy, setBusy] = useState(false);

  async function toggle(goal: Goal) {
    try {
      await api(`/goals/${goal.id}/toggle`, { method: "POST" });
      list.reload({ quiet: true });
    } catch (e: any) {
      toast(e?.message || "操作失败", true);
    }
  }

  async function remove(goal: Goal) {
    try {
      await api(`/goals/${goal.id}`, { method: "DELETE" });
      toast("已删除");
      list.reload({ quiet: true });
    } catch (e: any) {
      toast(e?.message || "删除失败", true);
    }
  }

  async function create() {
    const t = title.trim();
    if (!t || !sheetCat || busy) return;
    setBusy(true);
    try {
      await api("/goals", { method: "POST", body: { title: t, category: sheetCat } });
      toast("已创建");
      setTitle("");
      setSheetCat(null);
      list.reload({ quiet: true });
    } catch (e: any) {
      toast(e?.message || "创建失败", true);
    } finally {
      setBusy(false);
    }
  }

  const rows = list.data || [];
  const catLabel = (v: string) => CATEGORIES.find((c) => c.v === v)?.label || "自定义";

  return (
    <div className="page">
      <PageHeader eyebrow="目标" title="目标" sub="长期追踪的事，它会记在心里" />

      {list.loading && !list.data && <Skeleton n={3} />}
      {list.error && !list.data && <ErrorState error={list.error} onRetry={() => list.reload()} />}

      {!list.error && (
        <>
          <div className="goal-section-head">
            <span className="goal-track-dot" aria-hidden="true" />
            <span>追踪</span>
          </div>
          {!list.loading && !rows.length && <Empty title="还没有追踪中的目标">从下面选一个分类开始</Empty>}
          <div className="stack" style={{ marginBottom: 28 }}>
            {rows.map((g) => (
              <div key={g.id} className="item goal-row">
                <button
                  className={`goal-check ${g.status === "done" ? "done" : ""}`}
                  type="button"
                  onClick={() => toggle(g)}
                  aria-label={g.status === "done" ? `把「${g.title}」标回进行中` : `把「${g.title}」标为完成`}
                  aria-pressed={g.status === "done"}
                >
                  {g.status === "done" && (
                    <svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.6"
                         strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
                      <path d="M20 6L9 17l-5-5" />
                    </svg>
                  )}
                </button>
                <div className="grow">
                  <h3 className={g.status === "done" ? "goal-done" : ""}>{g.title}</h3>
                  <div className="faint" style={{ marginTop: 3, fontSize: 12 }}>
                    {catLabel(g.category)}
                    {g.note ? ` · ${g.note}` : ""}
                  </div>
                </div>
                <button className="btn ghost sm" type="button" onClick={() => remove(g)} aria-label={`删除「${g.title}」`}>
                  删除
                </button>
              </div>
            ))}
          </div>

          <div className="goal-section-head dim">创建目标</div>
          <div className="stack">
            {CATEGORIES.map((c) => (
              <button key={c.v} className="item tap goal-cat" type="button" onClick={() => setSheetCat(c.v)}>
                <span className="goal-cat-icon" aria-hidden="true">
                  {c.icon}
                </span>
                <span className="grow">{c.label}</span>
                <span className="goal-plus" aria-hidden="true">
                  +
                </span>
              </button>
            ))}
          </div>
        </>
      )}

      <Sheet open={sheetCat !== null} onClose={() => setSheetCat(null)} title={`新建${sheetCat ? catLabel(sheetCat) : ""}目标`}>
        <form
          className="stack"
          onSubmit={(e) => {
            e.preventDefault();
            create();
          }}
        >
          <label className="sr-only" htmlFor="goal-title">
            目标名称
          </label>
          <input
            id="goal-title"
            className="input"
            placeholder="想达成什么，例如：每周运动三次"
            value={title}
            onChange={(e) => setTitle(e.target.value)}
            autoFocus
          />
          <button className="btn primary block" type="submit" disabled={!title.trim() || busy}>
            {busy && <span className="spinner" aria-hidden="true" />}
            {busy ? "创建中…" : "创建"}
          </button>
        </form>
      </Sheet>
    </div>
  );
}