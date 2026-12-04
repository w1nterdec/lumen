import React from "react";
import { api, type FeedItem } from "../api";
import { Empty, ErrorState, Skeleton } from "../components/StateView";
import { PageHeader } from "../components/PageHeader";
import { useAsync } from "../hooks/useAsync";
import { usePolling } from "../hooks/usePolling";
import { useToast } from "../components/Toast";
import { relTime } from "../lib/format";

/** 动态：agent 主动产出的卡片流（每日摘要、定时任务触发），全部来自后端真实记录。 */
export default function Feed() {
  const toast = useToast().push;
  const list = useAsync((s) => api<FeedItem[]>("/feed", { signal: s }), []);
  usePolling(() => list.reload({ quiet: true }), 30_000, true);

  async function react(item: FeedItem, reaction: "up" | "down") {
    // 再点一次同一个表情 = 取消
    const next = item.reaction === reaction ? "none" : reaction;
    try {
      await api(`/feed/${item.id}/react`, { method: "POST", body: { reaction: next } });
      list.reload({ quiet: true });
    } catch (e: any) {
      toast(e?.message || "操作失败", true);
    }
  }

  const rows = list.data || [];

  return (
    <div className="page">
      <PageHeader eyebrow="动态" title="动态" sub="它主动记下的、值得你知道的事" />

      {list.loading && !list.data && <Skeleton n={3} />}
      {list.error && !list.data && <ErrorState error={list.error} onRetry={() => list.reload()} />}
      {!list.loading && !list.error && !rows.length && (
        <Empty title="还没有动态">每日摘要和定时任务的进展会出现在这里</Empty>
      )}

      <div className="stack">
        {rows.map((f) => (
          <article key={f.id} className="item feed-card">
            <div className="feed-head">
              <span className="feed-icon" aria-hidden="true">
                {f.icon}
              </span>
              <h3 className="grow">{f.title}</h3>
            </div>
            <p className="dim feed-body">{f.body}</p>
            <div className="feed-foot">
              <button
                className={`feed-react ${f.reaction === "up" ? "on" : ""}`}
                type="button"
                onClick={() => react(f, "up")}
                aria-label="有用"
                aria-pressed={f.reaction === "up"}
              >
                👍
              </button>
              <button
                className={`feed-react ${f.reaction === "down" ? "on" : ""}`}
                type="button"
                onClick={() => react(f, "down")}
                aria-label="没用"
                aria-pressed={f.reaction === "down"}
              >
                👎
              </button>
              <span className="faint mono feed-time">{relTime(f.published_at)}</span>
            </div>
          </article>
        ))}
      </div>
    </div>
  );
}