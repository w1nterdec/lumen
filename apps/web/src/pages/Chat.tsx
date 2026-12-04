import React, { useCallback, useEffect, useRef, useState } from "react";
import { useNavigate } from "react-router-dom";
import { api, streamMessage, type Approval, type Conversation, type Msg, type Task } from "../api";
import { Empty, Skeleton } from "../components/StateView";
import { Sheet } from "../components/Sheet";
import { useToast } from "../components/Toast";
import { PageHeader } from "../components/PageHeader";
import { useAsync } from "../hooks/useAsync";
import { relTime } from "../lib/format";

const LS_CONV = "lumen.conv";
const LS_DRAFT = "lumen.draft";

/** 进行中（还活着）的任务状态 */
const LIVE_TASK_STATUS = new Set(["queued", "running", "awaiting_approval", "suspended"]);

/* muse 对齐：任务与审批融进聊天流顶部，卡片点击进详情页 */
function ChatCards() {
  const navigate = useNavigate();
  const tasks = useAsync((s) => api<Task[]>("/tasks", { signal: s }).catch(() => [] as Task[]), []);
  const approvals = useAsync((s) => api<Approval[]>("/approvals", { signal: s }).catch(() => [] as Approval[]), []);

  const liveTasks = (tasks.data || []).filter((t) => LIVE_TASK_STATUS.has(t.status)).slice(0, 3);
  const pending = (approvals.data || []).slice(0, 3);
  if (!liveTasks.length && !pending.length) return null;

  return (
    <div className="chat-cards" aria-label="进行中的任务与待审批">
      {pending.map((a) => (
        <button key={a.id} className="chat-card" type="button" onClick={() => navigate("/approvals")}>
          <span className="chat-card-kind">
            <span className="dot" style={{ background: "var(--brass)" }} />
            待审批 · {a.risk_level}
          </span>
          <span className="chat-card-title">{a.target || a.action}</span>
          <span className="chat-card-sub">需要你确认后才能继续 ›</span>
        </button>
      ))}
      {liveTasks.map((t) => (
        <button key={t.id} className="chat-card" type="button" onClick={() => navigate("/tasks")}>
          <span className="chat-card-kind">
            <span className="dot" style={{ background: "var(--ok)" }} />
            {t.status === "awaiting_approval" ? "任务 · 等待审批" : "任务 · 执行中"}
          </span>
          <span className="chat-card-title">{t.title || t.prompt || "未命名任务"}</span>
          <span className="chat-card-sub">{relTime(t.updated_at || t.created_at)} ›</span>
        </button>
      ))}
    </div>
  );
}

/** 带本地状态的消息：失败态用于「这条没发出去，点一下重发」。 */
type Item = Msg & { failed?: boolean };

export default function Chat() {
  const toast = useToast().push;

  const [convs, setConvs] = useState<Conversation[] | null>(null);
  const [listError, setListError] = useState<string | null>(null);
  const [convId, setConvId] = useState("");
  const [items, setItems] = useState<Item[]>([]);
  const [draft, setDraft] = useState("");
  const [streaming, setStreaming] = useState(false);
  const [live, setLive] = useState("");
  const [loadingMsgs, setLoadingMsgs] = useState(true);
  const [pickerOpen, setPickerOpen] = useState(false);

  const threadRef = useRef<HTMLDivElement>(null);
  const taRef = useRef<HTMLTextAreaElement>(null);
  const stickToBottom = useRef(true);
  const abortRef = useRef<AbortController | null>(null);
  const busyRef = useRef(false);
  // 会话切换的请求序号：慢的旧响应不许覆盖新会话
  const reqSeq = useRef(0);

  const loadConvs = useCallback(
    async (quiet = false) => {
      try {
        const list = await api<Conversation[]>("/conversations");
        setConvs(list);
        setListError(null);
        return list;
      } catch (e: any) {
        if (!quiet) {
          setListError(e?.message || "会话列表加载失败");
          setConvs([]);
        }
        return [] as Conversation[];
      }
    },
    []
  );

  const pick = useCallback(
    async (id: string) => {
      abortRef.current?.abort();
      const mine = ++reqSeq.current;
      setConvId(id);
      localStorage.setItem(LS_CONV, id);
      setPickerOpen(false);
      setLoadingMsgs(true);
      setLive("");
      try {
        const d = await api<{ messages?: Msg[] }>(`/conversations/${id}`);
        if (mine !== reqSeq.current) return;
        setItems(d.messages || []);
        stickToBottom.current = true;
      } catch (e: any) {
        if (mine !== reqSeq.current) return;
        toast(e?.message || "读取历史失败", true);
        setItems([]);
      } finally {
        if (mine === reqSeq.current) setLoadingMsgs(false);
      }
    },
    [toast]
  );

  // 首屏：一次请求拿到列表，再决定进哪个会话（原来两个 effect 会重复打两次）
  useEffect(() => {
    let alive = true;
    // 点子页「让它去做」带过来的草稿：填进输入框，只消费一次
    const preset = localStorage.getItem(LS_DRAFT);
    if (preset) {
      localStorage.removeItem(LS_DRAFT);
      setDraft(preset);
    }
    (async () => {
      const list = await loadConvs();
      if (!alive) return;
      const stored = localStorage.getItem(LS_CONV) || "";
      const target = list.find((c) => c.id === stored)?.id || list[0]?.id || "";
      if (target) await pick(target);
      else setLoadingMsgs(false);
    })();
    return () => {
      alive = false;
      abortRef.current?.abort();
    };
  }, [loadConvs, pick]);

  // 抽屉里的旁聊 / 新对话入口：事件穿过外壳直达这里
  useEffect(() => {
    const onOpen = (e: Event) => {
      const id = (e as CustomEvent<string>).detail;
      if (id) pick(id);
    };
    const onNew = () => {
      newConv();
    };
    window.addEventListener("lumen:open-conv", onOpen);
    window.addEventListener("lumen:new-conv", onNew);
    return () => {
      window.removeEventListener("lumen:open-conv", onOpen);
      window.removeEventListener("lumen:new-conv", onNew);
    };
    // newConv 只依赖 setter 与 toast（皆稳定），旧闭包安全
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [pick]);

  // 新消息 / 流式增量时贴底；用户手动上滑后就不再抢滚动
  useEffect(() => {
    const el = threadRef.current;
    if (!el || !stickToBottom.current) return;
    el.scrollTop = el.scrollHeight;
  }, [items, live]);

  const resetComposer = () => {
    setDraft("");
    const el = taRef.current;
    if (el) el.style.height = "auto";
  };

  async function newConv() {
    try {
      const c = await api<Conversation>("/conversations", { method: "POST", body: {} });
      setConvs((l) => [c, ...(l || [])]);
      setItems([]);
      setConvId(c.id);
      localStorage.setItem(LS_CONV, c.id);
      setPickerOpen(false);
      resetComposer();
      requestAnimationFrame(() => taRef.current?.focus());
      return c.id;
    } catch (e: any) {
      toast(e?.message || "新建会话失败", true);
      return "";
    }
  }

  async function send(text?: string) {
    const content = (text ?? draft).trim();
    if (!content || busyRef.current) return;

    const id = convId || (await newConv());
    if (!id) return;

    if (text === undefined) resetComposer();

    const localId = `local-${Date.now()}`;
    setItems((m) => [...m, { id: localId, role: "user", content }]);
    setLive("");
    setStreaming(true);
    busyRef.current = true;
    stickToBottom.current = true;

    const ctrl = new AbortController();
    abortRef.current = ctrl;
    let acc = "";

    const commit = (content: string) =>
      setItems((m) => [...m, { id: `a-${Date.now()}`, role: "assistant", content }]);

    const markFailed = () =>
      setItems((m) => m.map((x) => (x.id === localId ? { ...x, failed: true } : x)));

    await streamMessage(
      id,
      content,
      {
        delta: (t) => {
          acc += t;
          setLive(acc);
        },
        done: (d) => {
          if (acc.trim()) setItems((m) => [...m, { id: d?.message_id || `a-${Date.now()}`, role: "assistant", content: acc }]);
          setLive("");
        },
        error: (e) => {
          setLive("");
          markFailed();
          toast(e.includes("503") ? "后端没配模型密钥（503）" : e, true);
        },
        aborted: () => {
          // 用户主动停止：已经吐出来的内容留着，不要白等
          if (acc.trim()) commit(acc);
          setLive("");
        },
      },
      ctrl.signal
    );

    abortRef.current = null;
    busyRef.current = false;
    setStreaming(false);
    loadConvs(true);
  }

  function stop() {
    abortRef.current?.abort();
  }

  function retry(item: Item) {
    setItems((m) => m.filter((x) => x.id !== item.id));
    send(item.content);
  }

  const title = convs?.find((c) => c.id === convId)?.title || "新对话";

  const convList = (
    <>
      {listError && (
        <div className="dim" style={{ fontSize: 12, padding: "6px 8px", lineHeight: 1.6 }}>
          {listError}
          <button className="btn ghost sm" style={{ marginTop: 8 }} onClick={() => loadConvs()}>
            重试
          </button>
        </div>
      )}
      {convs?.map((c) => (
        <button
          key={c.id}
          type="button"
          className={`conv-item ${c.id === convId ? "on" : ""}`}
          onClick={() => pick(c.id)}
          aria-current={c.id === convId ? "true" : undefined}
        >
          <div className="t">{c.title || "未命名对话"}</div>
          <div className="d mono">{relTime(c.updated_at)}</div>
        </button>
      ))}
      {convs && !convs.length && !listError && <div className="faint" style={{ padding: 12, fontSize: 13 }}>还没有对话</div>}
    </>
  );

  return (
    <div className="page page--chat">
      <div className="chat-grid">
        <aside className="conv-aside" aria-label="会话列表">
          <div className="aside-head">
            <span className="aside-title">对话</span>
            <button className="btn ghost sm" onClick={newConv} type="button">
              新对话
            </button>
          </div>
          <div className="conv-list">{convList}</div>
        </aside>

        <div className="chat-main">
          <PageHeader
            eyebrow="对话"
            title={title}
            actions={
              <>
                <button
                  className="btn ghost sm only-narrow"
                  type="button"
                  onClick={() => {
                    setPickerOpen(true);
                    loadConvs(true);
                  }}
                >
                  历史
                </button>
                <button className="btn primary sm only-narrow" type="button" onClick={newConv}>
                  新对话
                </button>
              </>
            }
          />

          <ChatCards />

          <div
            className={`thread ${!loadingMsgs && !items.length && !live ? "thread--empty" : ""}`}
            ref={threadRef}
            role="log"
            aria-live="polite"
            aria-relevant="additions text"
            onScroll={(e) => {
              const el = e.currentTarget;
              stickToBottom.current = el.scrollHeight - el.scrollTop - el.clientHeight < 80;
            }}
          >
            {loadingMsgs ? (
              <Skeleton n={3} />
            ) : !items.length && !live ? (
              <Empty title="说点什么，Lumen 会接着你的上下文">它记得你上次聊到哪一步</Empty>
            ) : (
              items.map((m, i) => {
                const mine = m.role === "user";
                // 连续的 AI 消息不再重复头像和署名，长对话才安静得下来
                const prev = items[i - 1];
                const grouped = !mine && !!prev && prev.role !== "user" && !prev.failed;
                return (
                  <div key={m.id} className={`msg ${mine ? "me" : "ai"} ${grouped ? "grouped" : ""}`}>
                    {!mine && !grouped && (
                      <span className="avatar" aria-hidden="true">
                        L
                      </span>
                    )}
                    <div className="msg-body">
                      {!mine && !grouped && <span className="msg-name">Lumen</span>}
                      {m.failed ? (
                        <div className="bubble failed">
                          {m.content}
                          <button className="retry" onClick={() => retry(m)} type="button">
                            没发出去，点一下重发
                          </button>
                        </div>
                      ) : (
                        <div className={`bubble ${mine ? "me" : "ai"}`}>{m.content}</div>
                      )}
                    </div>
                  </div>
                );
              })
            )}
            {live && (
              <div className="msg ai">
                <span className="avatar" aria-hidden="true">
                  L
                </span>
                <div className="msg-body">
                  <span className="msg-name">Lumen</span>
                  <div className="bubble ai caret">{live}</div>
                </div>
              </div>
            )}
          </div>

          <form
            className="composer"
            onSubmit={(e) => {
              e.preventDefault();
              send();
            }}
          >
            <textarea
              ref={taRef}
              rows={1}
              value={draft}
              placeholder="发消息…"
              aria-label="消息内容"
              aria-keyshortcuts="Enter"
              title="Enter 发送，Shift+Enter 换行"
              onChange={(e) => {
                setDraft(e.target.value);
                const el = e.target;
                el.style.height = "auto";
                el.style.height = Math.min(el.scrollHeight, 120) + "px";
              }}
              onKeyDown={(e) => {
                // 中文输入法选词时的 Enter 不能当发送
                if (e.key === "Enter" && !e.shiftKey && !e.nativeEvent.isComposing) {
                  e.preventDefault();
                  send();
                }
              }}
            />
            {streaming ? (
              <button className="send stop" type="button" onClick={stop} aria-label="停止生成">
                <svg width="14" height="14" viewBox="0 0 24 24" fill="currentColor" aria-hidden="true">
                  <rect x="6" y="6" width="12" height="12" rx="2" />
                </svg>
              </button>
            ) : (
              <button className="send" type="submit" disabled={!draft.trim()} aria-label="发送">
                <svg width="17" height="17" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.2"
                     strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
                  <path d="M12 19V5M5 12l7-7 7 7" />
                </svg>
              </button>
            )}
          </form>
        </div>
      </div>

      <Sheet open={pickerOpen} onClose={() => setPickerOpen(false)} title="最近会话">
        <div className="stack" style={{ gap: 4 }}>
          {convList}
        </div>
      </Sheet>
    </div>
  );
}
