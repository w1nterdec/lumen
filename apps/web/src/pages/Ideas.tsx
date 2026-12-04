import React from "react";
import { useNavigate } from "react-router-dom";
import { api, type Idea } from "../api";
import { Empty, ErrorState, Skeleton } from "../components/StateView";
import { PageHeader } from "../components/PageHeader";
import { useAsync } from "../hooks/useAsync";
import { useToast } from "../components/Toast";

const LS_DRAFT = "lumen.draft";

/** 点子：agent 从你的真实数据（过期待办、临近日程、过期连接）派生的建议。 */
export default function Ideas() {
  const toast = useToast().push;
  const navigate = useNavigate();
  const list = useAsync((s) => api<Idea[]>("/ideas", { signal: s }), []);

  async function accept(idea: Idea) {
    try {
      await api(`/ideas/${idea.id}/accept`, { method: "POST" });
      if (idea.prompt) {
        // 把建议落成一句可直接发送的草稿，带回对话页
        localStorage.setItem(LS_DRAFT, idea.prompt);
        navigate("/");
      } else {
        list.reload({ quiet: true });
      }
    } catch (e: any) {
      toast(e?.message || "操作失败", true);
    }
  }

  async function dismiss(idea: Idea) {
    try {
      await api(`/ideas/${idea.id}/dismiss`, { method: "POST" });
      list.reload({ quiet: true });
    } catch (e: any) {
      toast(e?.message || "操作失败", true);
    }
  }

  const rows = list.data || [];

  return (
    <div className="page">
      <PageHeader eyebrow="点子" title="点子" sub="它从待办、日程和连接状态里发现的、可以替你做的事" />

      {list.loading && !list.data && <Skeleton n={3} />}
      {list.error && !list.data && <ErrorState error={list.error} onRetry={() => list.reload()} />}
      {!list.loading && !list.error && !rows.length && (
        <Empty title="眼下没有新点子">它盯着你的待办和日程，发现能搭把手的会列在这里</Empty>
      )}

      <div className="stack">
        {rows.map((idea) => (
          <div key={idea.id} className="item idea-card">
            <div className="feed-head">
              <span className="feed-icon" aria-hidden="true">
                {idea.icon}
              </span>
              <h3 className="grow">{idea.title}</h3>
            </div>
            <p className="dim feed-body">{idea.body}</p>
            <div className="feed-foot">
              {idea.prompt && (
                <button className="btn primary sm" type="button" onClick={() => accept(idea)}>
                  让它去做
                </button>
              )}
              <button className="btn ghost sm" type="button" onClick={() => dismiss(idea)}>
                不用了
              </button>
            </div>
          </div>
        ))}
      </div>
    </div>
  );
}