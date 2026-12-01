import React, { useEffect, useRef, useState } from "react";
import { api, streamMessage, type Conversation, type Msg } from "../api";
import { Empty, Glass, Skeleton, fmt, useToast } from "../ui";

const LS_CONV = "lumen.conv";

export default function Chat() {
  const toast = useToast().push;
  const [convs, setConvs] = useState<Conversation[] | null>(null);
  const [convId, setConvId] = useState<string>(localStorage.getItem(LS_CONV) || "");
  const [msgs, setMsgs] = useState<Msg[]>([]);
  const [draft, setDraft] = useState("");
  const [streaming, setStreaming] = useState(false);
  const [live, setLive] = useState("");
  const [loadingMsgs, setLoadingMsgs] = useState(true);
  const [pickerOpen, setPickerOpen] = useState(false);
  const endRef = useRef<HTMLDivElement>(null);
  const taRef = useRef<HTMLTextAreaElement>(null);

  async function loadConvs() {
    try {
      const list = await api<Conversation[]>("/conversations");
      setConvs(list);
      if (!convId && list.length) pick(list[0].id);
      return list;
    } catch (e: any) {
      toast(e.message || "会话列表加载失败", true);
      setConvs([]);
      return [] as Conversation[];
    }
  }

  async function pick(id: string) {
    setConvId(id);
    localStorage.setItem(LS_CONV, id);
    setPickerOpen(false);
    setLoadingMsgs(true);
    setLive("");
    try {
      const d = await api<{ messages?: Msg[] }>(`/conversations/${id}`);
      setMsgs(d.messages || []);
    } catch (e: any) {
      toast(e.message || "读取历史失败", true);
      setMsgs([]);
    } finally {
      setLoadingMsgs(false);
    }
  }

  useEffect(() => { loadConvs().then(() => { if (!convId) setLoadingMsgs(false); }); }, []);
  useEffect(() => { if (convId) pick(convId); }, []);
  useEffect(() => { endRef.current?.scrollIntoView({ behavior: "smooth" }); }, [msgs, live]);

  async function newConv() {
    try {
      const c = await api<Conversation>("/conversations", { method: "POST", body: {} });
      setConvs((l) => [c, ...(l || [])]);
      setMsgs([]);
      setConvId(c.id);
      localStorage.setItem(LS_CONV, c.id);
      setPickerOpen(false);
      return c.id;
    } catch (e: any) {
      toast(e.message || "新建会话失败", true);
      return "";
    }
  }

  async function send() {
    const text = draft.trim();
    if (!text || streaming) return;
    let id = convId;
    if (!id) {
      id = await newConv();
      if (!id) return;
    }
    setDraft("");
    setStreaming(true);
    setLive("");
    setMsgs((m) => [...m, { id: `local-${Date.now()}`, role: "user", content: text }]);

    let acc = "";
    await streamMessage(id, text, {
      delta: (t) => { acc += t; setLive(acc); },
      done: (d) => {
        setMsgs((m) => [...m, { id: d.message_id || `a-${Date.now()}`, role: "assistant", content: acc }]);
        setLive("");
      },
      error: (e) => {
        toast(e.includes("503") ? "后端没配模型密钥（503）" : e, true);
        setLive("");
      },
    });
    setStreaming(false);
    loadConvs();
  }

  const title = convs?.find((c) => c.id === convId)?.title || "新对话";

  return (
    <>
      <div className="page" style={{ display: "flex", flexDirection: "column" }}>
        <div className="topbar">
          <div>
            <div className="eyebrow">对话</div>
            <h1 style={{ marginTop: 4 }}>Lumen</h1>
            <div className="faint mono" style={{ marginTop: 3, maxWidth: "58vw", overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }}>
              {title}
            </div>
          </div>
          <div className="row" style={{ gap: 8 }}>
            <button className="btn ghost sm" onClick={() => { setPickerOpen(true); loadConvs(); }}>历史</button>
            <button className="btn primary sm" onClick={newConv}>新对话</button>
          </div>
        </div>

        <div className="thread" style={{ flex: 1 }}>
          {loadingMsgs && <Skeleton n={3} />}
          {!loadingMsgs && !msgs.length && !live && (
            <Empty>
              说点什么，Lumen 会接着你的上下文<br />
              <span className="faint">它记得你上次聊到哪</span>
            </Empty>
          )}
          {msgs.map((m) => (
            <div key={m.id} className={`bubble ${m.role === "user" ? "me" : "zx"}`}>{m.content}</div>
          ))}
          {live && <div className="bubble zx caret">{live}</div>}
          <div ref={endRef} style={{ height: 1 }} />
        </div>
      </div>

      <div className="composer">
        <textarea
          ref={taRef}
          rows={1}
          value={draft}
          placeholder="发消息…"
          onChange={(e) => {
            setDraft(e.target.value);
            const el = e.target;
            el.style.height = "auto";
            el.style.height = Math.min(el.scrollHeight, 120) + "px";
          }}
          onKeyDown={(e) => {
            if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); send(); }
          }}
        />
        <button className="send" onClick={send} disabled={streaming || !draft.trim()} aria-label="发送">
          <svg width="17" height="17" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.2" strokeLinecap="round" strokeLinejoin="round">
            <path d="M12 19V5M5 12l7-7 7 7" />
          </svg>
        </button>
      </div>

      {pickerOpen && (
        <div onClick={() => setPickerOpen(false)} style={{ position: "fixed", inset: 0, zIndex: 30, background: "rgba(0,0,0,.5)", backdropFilter: "blur(5px)" }}>
          <Glass onClick={(e: any) => e.stopPropagation()} style={{ position: "absolute", left: 12, right: 12, top: 76, maxHeight: "68%", overflowY: "auto", padding: 12 }}>
            <div className="spread" style={{ padding: "4px 4px 10px" }}>
              <h2>最近会话</h2>
              <button className="btn ghost sm" onClick={() => { setPickerOpen(false); newConv(); }}>新建</button>
            </div>
            <div className="stack">
              {(convs || []).map((c) => (
                <div key={c.id} className="item tap" onClick={() => pick(c.id)}
                     style={{ borderColor: c.id === convId ? "rgba(216,166,87,.45)" : undefined }}>
                  <div className="spread">
                    <h3 style={{ fontWeight: 500 }}>{c.title || "未命名对话"}</h3>
                    <span className="faint mono">{fmt(c.updated_at)}</span>
                  </div>
                </div>
              ))}
              {convs && !convs.length && <Empty>还没有对话</Empty>}
            </div>
          </Glass>
        </div>
      )}
    </>
  );
}