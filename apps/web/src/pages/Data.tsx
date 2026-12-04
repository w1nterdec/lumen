import React, { useRef, useState } from "react";
import { api, uploadFile } from "../api";
import { Empty, ErrorState, Skeleton } from "../components/StateView";
import { PageHeader } from "../components/PageHeader";
import { Segmented } from "../components/Segmented";
import { Sheet } from "../components/Sheet";
import { useAsync } from "../hooks/useAsync";
import { useToast } from "../components/Toast";
import { bytes, fmt } from "../lib/format";

type Tab = "todos" | "calendar" | "notes" | "mail" | "drive" | "memories";

const TAB_LABEL: Record<Tab, string> = {
  todos: "待办",
  calendar: "日历",
  notes: "笔记",
  mail: "邮件",
  drive: "云盘",
  memories: "记忆",
};

const TAB_TITLE: Record<Tab, string> = {
  todos: "待办",
  calendar: "日程",
  notes: "笔记",
  mail: "邮件草稿",
  drive: "云盘",
  memories: "它记住的事",
};

const ENDPOINT: Record<Tab, string> = {
  todos: "/todos",
  calendar: "/calendar/events",
  notes: "/notes",
  mail: "/mail/drafts",
  drive: "/drive/files",
  memories: "/memories",
};

const EMPTY_HINT: Record<Tab, string> = {
  todos: "加一条，它会替你盯着",
  calendar: "还没有日程",
  notes: "随手记点什么",
  mail: "邮件是草稿模式——它不会替你发出去",
  drive: "让它在对话里帮你存文件，或从右上角上传",
  memories: "聊着聊着它就会记住一些事",
};

const CREATABLE: Tab[] = ["todos", "calendar", "notes", "mail", "memories"];

/* 后端返回的状态是英文枚举，直接摊给用户看不懂，这里翻成人话 */
const STATUS_TEXT: Record<string, string> = {
  open: "未完成",
  done: "已完成",
  active: "进行中",
  closed: "已关闭",
  sent: "已发送",
  draft: "草稿",
};

const KIND_TEXT: Record<string, string> = {
  fact: "事实",
  preference: "偏好",
  event: "事件",
  person: "人物",
};

function rowTitle(r: Record<string, any>): string {
  return r.title || r.subject || r.name || (r.content ? String(r.content).slice(0, 40) : "") || r.action || "记录";
}

export default function Data() {
  const toast = useToast().push;
  const [tab, setTab] = useState<Tab>("todos");
  const [open, setOpen] = useState(false);
  const [draft, setDraft] = useState("");
  const [when, setWhen] = useState("");
  const [to, setTo] = useState("");
  const [busy, setBusy] = useState(false);
  const [uploading, setUploading] = useState(false);
  const fileRef = useRef<HTMLInputElement>(null);

  const list = useAsync((s) => api<Record<string, any>[]>(ENDPOINT[tab], { signal: s }), [tab]);
  const rows = list.data || [];

  function closeSheet() {
    setOpen(false);
    setDraft("");
    setWhen("");
    setTo("");
  }

  async function create() {
    const t = draft.trim();
    if (!t || busy) return;
    setBusy(true);
    try {
      if (tab === "todos") {
        await api("/todos", { method: "POST", body: { title: t } });
      } else if (tab === "calendar") {
        const start = when ? new Date(when) : new Date(Date.now() + 3_600_000);
        // 后端字段是 start_at / end_at，不是 start / end
        await api("/calendar/events", {
          method: "POST",
          body: { title: t, start_at: start.toISOString(), end_at: new Date(start.getTime() + 3_600_000).toISOString() },
        });
      } else if (tab === "notes") {
        await api("/notes", { method: "POST", body: { title: t, content: "" } });
      } else if (tab === "memories") {
        await api("/memories", { method: "POST", body: { kind: "fact", content: t } });
      } else if (tab === "mail") {
        // 后端要求 to 是邮箱数组，且至少一位收件人
        const recipients = to.split(/[,，\s]+/).map((s) => s.trim()).filter(Boolean);
        if (!recipients.length) throw new Error("请填写收件人邮箱");
        await api("/mail/drafts", { method: "POST", body: { to: recipients, subject: t, body: "" } });
      }
      toast("已创建");
      closeSheet();
      list.reload({ quiet: true });
    } catch (e: any) {
      toast(e?.status === 503 ? "该连接器未连接（503）" : e?.message || "创建失败", true);
    } finally {
      setBusy(false);
    }
  }

  async function upload(file: File) {
    setUploading(true);
    try {
      await uploadFile(file);
      toast("已上传 " + file.name);
      list.reload({ quiet: true });
    } catch (e: any) {
      toast(e?.status === 503 ? "云盘未连接（503）" : e?.message || "上传失败", true);
    } finally {
      setUploading(false);
      if (fileRef.current) fileRef.current.value = "";
    }
  }

  return (
    <div className="page">
      <PageHeader
        eyebrow="资源库"
        title={TAB_TITLE[tab]}
        sub={tab === "mail" ? "它只会写草稿，发送永远要你确认" : undefined}
        actions={
          <>
            {tab === "drive" && (
              <>
                <input
                  ref={fileRef}
                  type="file"
                  id="drive-upload"
                  className="sr-only"
                  onChange={(e) => e.target.files?.[0] && upload(e.target.files[0])}
                />
                <button
                  className="btn sm ghost"
                  type="button"
                  disabled={uploading}
                  onClick={() => fileRef.current?.click()}
                >
                  {uploading && <span className="spinner" aria-hidden="true" />}
                  {uploading ? "上传中…" : "上传"}
                </button>
              </>
            )}
            {CREATABLE.includes(tab) && (
              <button className="btn sm" type="button" onClick={() => setOpen(true)}>
                新建
              </button>
            )}
          </>
        }
      />

      <Segmented
        value={tab}
        label="数据类型"
        onChange={(v) => {
          setTab(v);
          closeSheet();
        }}
        options={(Object.keys(TAB_LABEL) as Tab[]).map((k) => ({ v: k, label: TAB_LABEL[k] }))}
      />

      {list.loading && !list.data && <Skeleton n={3} />}
      {list.error && !list.data && <ErrorState error={list.error} onRetry={() => list.reload()} />}
      {!list.loading && !list.error && !rows.length && <Empty title="这里是空的">{EMPTY_HINT[tab]}</Empty>}

      <div className="stack">
        {rows.map((r, i) => {
          const sub = r.content || r.snippet || r.body;
          return (
            <div key={r.id || i} className="item">
              <div className="spread" style={{ alignItems: "flex-start" }}>
                <h3 className="grow" style={{ fontWeight: 500 }}>
                  {rowTitle(r)}
                </h3>
                <span className="faint mono" style={{ flex: "none" }}>
                  {fmt(r.created_at || r.updated_at || r.start)}
                </span>
              </div>
              {sub && (
                <div className="dim truncate" style={{ marginTop: 6, fontSize: 13 }}>
                  {String(sub).slice(0, 120)}
                </div>
              )}
              <div className="row-wrap" style={{ marginTop: 6, gap: 8 }}>
                {r.kind && <span className="chip mute">{KIND_TEXT[r.kind] || String(r.kind)}</span>}
                {r.size_bytes != null && <span className="faint mono">{bytes(r.size_bytes)}</span>}
                {/* 待办后端给的是 done 布尔，没有 status 字段 */}
                {tab === "todos" && <span className={`chip ${r.done ? "ok" : "mute"}`}>{r.done ? "已完成" : "未完成"}</span>}
                {/* 已知状态翻译成中文；未知枚举原样兜底，不至于信息丢失 */}
                {tab !== "todos" && r.status && <span className="chip mute">{STATUS_TEXT[r.status] || String(r.status)}</span>}
              </div>
            </div>
          );
        })}
      </div>

      <Sheet open={open} onClose={closeSheet} title={`新建${TAB_LABEL[tab]}`}>
        <form
          className="stack"
          onSubmit={(e) => {
            e.preventDefault();
            create();
          }}
        >
          <label className="sr-only" htmlFor="new-title">
            {tab === "memories" ? "要记住的内容" : "标题"}
          </label>
          <input
            id="new-title"
            className="input"
            placeholder={tab === "memories" ? "要它记住什么，例如：我不喝美式" : "标题"}
            value={draft}
            onChange={(e) => setDraft(e.target.value)}
            autoFocus
          />
          {tab === "calendar" && (
            <>
              <label className="label" htmlFor="new-when">
                开始时间（留空则一小时后）
              </label>
              <input
                id="new-when"
                className="input"
                type="datetime-local"
                value={when}
                onChange={(e) => setWhen(e.target.value)}
              />
            </>
          )}
          {tab === "mail" && (
            <>
              <label className="label" htmlFor="new-to">
                收件人（多个用逗号分隔）
              </label>
              <input
                id="new-to"
                className="input"
                type="email"
                placeholder="someone@example.com"
                value={to}
                onChange={(e) => setTo(e.target.value)}
                required
              />
            </>
          )}
          <button className="btn primary block" type="submit" disabled={!draft.trim() || busy}>
            {busy && <span className="spinner" aria-hidden="true" />}
            {busy ? "创建中…" : "创建"}
          </button>
        </form>
      </Sheet>
    </div>
  );
}
