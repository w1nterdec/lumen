import React, { useState } from "react";
import { api, type Approval } from "../api";
import { Empty, Skeleton, fmt, useAsync, useToast } from "../ui";

export default function Approvals() {
  const toast = useToast().push;
  const pending = useAsync(() => api<Approval[]>("/approvals"), []);
  const history = useAsync(() => api<Approval[]>("/approvals/history"), []);
  const [tab, setTab] = useState<"pending" | "history">("pending");
  const [confirmId, setConfirmId] = useState<string | null>(null);

  const rows = (tab === "pending" ? pending.data : history.data) || [];
  const loading = tab === "pending" ? pending.loading : history.loading;

  async function decide(a: Approval, approve: boolean, scope: "once" | "always" = "once", remember = false) {
    try {
      if (approve) {
        if (String(a.level) === "L3" && confirmId !== a.id) {
          setConfirmId(a.id);
          toast("L3 动作需要再点一次确认");
          return;
        }
        await api(`/approvals/${a.id}/approve`, { method: "POST", body: { scope, second_confirm: String(a.level) === "L3" } });
        toast("已批准");
      } else {
        await api(`/approvals/${a.id}/reject`, { method: "POST", body: { remember_reject: remember } });
        toast(remember ? "已拒绝，下次同类自动拦下" : "已拒绝");
      }
      setConfirmId(null);
      pending.reload();
      history.reload();
    } catch (e: any) {
      toast(e.message, true);
    }
  }

  async function revoke(a: Approval) {
    try {
      await api(`/approvals/${a.id}/revoke-grant`, { method: "POST" });
      toast("授权已撤销");
      history.reload();
    } catch (e: any) {
      toast(e.message, true);
    }
  }

  return (
    <div className="page">
      <div className="topbar">
        <div>
          <div className="eyebrow">审批</div>
          <h1 style={{ marginTop: 4 }}>等你点头</h1>
        </div>
        <div className="row" style={{ gap: 6 }}>
          <button className={`btn sm ${tab === "pending" ? "primary" : "ghost"}`} onClick={() => setTab("pending")}>待处理</button>
          <button className={`btn sm ${tab === "history" ? "primary" : "ghost"}`} onClick={() => setTab("history")}>历史</button>
        </div>
      </div>

      {loading && <Skeleton n={2} />}
      {!loading && !rows.length && (
        <Empty>{tab === "pending" ? "没有待批的动作\n它要么在只读，要么在等你" : "还没有审批记录"}</Empty>
      )}

      <div className="stack">
        {rows.map((a) => (
          <div key={a.id} className="item approval">
            <div className="spread" style={{ alignItems: "flex-start" }}>
              <div>
                <h3 style={{ fontWeight: 600 }}>{a.action}</h3>
                {a.target && <div className="dim mono" style={{ marginTop: 3 }}>{a.target}</div>}
              </div>
              <div className="row" style={{ gap: 6 }}>
                {a.level && <span className="chip mute">{String(a.level)}</span>}
                {a.revocable && <span className="chip warn">可撤销</span>}
                <span className="faint mono">{fmt(a.created_at)}</span>
              </div>
            </div>

            {a.diff && (
              <div className="diff" style={{ marginTop: 12 }}>
                {String(a.diff).split("\n").map((line, i) => (
                  <div key={i} className={line.startsWith("+") ? "add" : line.startsWith("-") ? "del" : ""}>{line}</div>
                ))}
              </div>
            )}

            {tab === "pending" && a.status === "pending" && (
              <div className="row" style={{ marginTop: 14, flexWrap: "wrap" }}>
                <button className="btn sm primary" onClick={() => decide(a, true, "once")}>
                  {confirmId === a.id ? "再点一次确认" : "允许"}
                </button>
                <button className="btn sm ghost" onClick={() => decide(a, true, "always")}>总是允许</button>
                <button className="btn sm" onClick={() => decide(a, false, "once", false)}>拒绝</button>
                <button className="btn sm ghost" onClick={() => decide(a, false, "once", true)}>拒绝且别再问</button>
              </div>
            )}

            {tab === "history" && a.status !== "pending" && (
              <div className="row" style={{ marginTop: 12 }}>
                <span className={`chip ${a.status === "approved" ? "ok" : "bad"}`}>{a.status}</span>
                <button className="btn ghost sm" onClick={() => revoke(a)}>撤销授权</button>
              </div>
            )}
          </div>
        ))}
      </div>
    </div>
  );
}