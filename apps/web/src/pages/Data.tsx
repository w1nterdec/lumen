import React, { useState } from "react";
import { api, uploadFile } from "../api";
import { Empty, Segmented, Sheet, Skeleton, fmt, useAsync, useToast } from "../ui";

type Tab = "todos" | "calendar" | "notes" | "mail" | "drive" | "memories";

const LABEL: Record<Tab, string> = {
  todos: "待办", calendar: "日历", notes: "笔记", mail: "邮件", drive: "云盘", memories: "记忆",
};

export default function Data() {
  const toast = useToast().push;
  const [tab, setTab] = useState<Tab>("todos");
  const [open, setOpen] = useState(false);
  const [draft, setDraft] = useState("");
  const [extra, setExtra] = useState("");

  const todos = useAsync(() => (tab === "todos" ? api<any[]>("/todos") : Promise.resolve([])), [tab]);
  const events = useAsync(() => (tab === "calendar" ? api<any[]>("/calendar/events") : Promise.resolve([])), [tab]);
  const notes = useAsync(() => (tab === "notes" ? api<any[]>("/notes") : Promise.resolve([])), [tab]);
  const drafts = useAsync(() => (tab === "mail" ? api<any[]>("/mail/drafts") : Promise.resolve([])), [tab]);
  const files = useAsync(() => (tab === "drive" ? api<any[]>("/drive/files") : Promise.resolve([])), [tab]);
  const memories = useAsync(() => (tab === "memories" ? api<any[]>("/memories") : Promise.resolve([])), [tab]);

  const current = { todos, calendar: events, notes, mail: drafts, drive: files, memories }[tab];

  async function create() {
    const t = draft.trim();
    if (!t) return;
    try {
      if (tab === "todos") await api("/todos", { method: "POST", body: { title: t } });
      else if (tab === "calendar") {
        const start = extra.trim() || new Date(Date.now() + 3600_000).toISOString();
        await api("/calendar/events", { method: "POST", body: { title: t, start, end: new Date(new Date(start).getTime() + 3600_000).toISOString() } });
      } else if (tab === "notes") await api("/notes", { method: "POST", body: { title: t, content: "" } });
      else if (tab === "memories") await api("/memories", { method: "POST", body: { kind: "fact", content: t } });
      else if (tab === "mail") await api("/mail/drafts", { method: "POST", body: { subject: t, body: "" } });
      else return;
      toast("已创建");
      setOpen(false);
      setDraft("");
      setExtra("");
      current.reload();
    } catch (e: any) {
      toast(e.status === 503 ? "该连接器未连接（503）" : e.message, true);
    }
  }

  async function upload(file: File) {
    try {
      await uploadFile(file);
      toast("已上传 " + file.name);
      files.reload();
    } catch (e: any) {
      toast(e.status === 503 ? "云盘未连接（503）" : e.message, true);
    }
  }

  return (
    <div className="page">
      <div className="topbar">
        <div>
          <div className="eyebrow">数据</div>
          <h1 style={{ marginTop: 4 }}>{LABEL[tab]}</h1>
        </div>
        <div className="row" style={{ gap: 6 }}>
          {tab === "drive" && (
            <label className="btn sm ghost" style={{ cursor: "pointer" }}>
              上传
              <input type="file" hidden onChange={(e) => e.target.files?.[0] && upload(e.target.files[0])} />
            </label>
          )}
          {["todos", "calendar", "notes", "memories"].includes(tab) && (
            <button className="btn sm" onClick={() => setOpen(true)}>新建</button>
          )}
        </div>
      </div>

      <div style={{ marginBottom: 14 }}>
        <Segmented
          value={tab}
          onChange={setTab}
          options={(Object.keys(LABEL) as Tab[]).map((k) => ({ v: k, label: LABEL[k] }))}
        />
      </div>

      {current.loading && <Skeleton n={3} />}
      {!current.loading && !(current.data || []).length && (
        <Empty>{tab === "mail" ? "邮件是草稿模式——它不会替你发出去" : "这里还是空的"}</Empty>
      )}

      <div className="stack">
        {(current.data || []).map((r: any, i: number) => (
          <div key={r.id || i} className="item">
            <div className="spread">
              <h3 style={{ fontWeight: 500 }}>
                {r.title || r.subject || r.name || r.content?.slice(0, 40) || r.action || "记录"}
              </h3>
              <span className="faint mono">{fmt(r.created_at || r.updated_at || r.start)}</span>
            </div>
            {(r.content || r.snippet || r.body) && (
              <div className="dim" style={{ marginTop: 6, fontSize: 13, overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }}>
                {String(r.content || r.snippet || r.body).slice(0, 120)}
              </div>
            )}
            {r.size != null && <div className="faint mono" style={{ marginTop: 6 }}>{Math.round(Number(r.size) / 1024)} KB</div>}
          </div>
        ))}
      </div>

      <Sheet open={open} onClose={() => setOpen(false)}>
        <h2 style={{ marginBottom: 12 }}>新建{LABEL[tab]}</h2>
        <div className="stack">
          <input className="input" placeholder="标题 / 内容" value={draft} onChange={(e) => setDraft(e.target.value)} autoFocus />
          {tab === "calendar" && (
            <input className="input" placeholder="开始时间，如 2026-12-03T14:00:00" value={extra} onChange={(e) => setExtra(e.target.value)} />
          )}
          <button className="btn primary" onClick={create} disabled={!draft.trim()}>创建</button>
        </div>
      </Sheet>
    </div>
  );
}