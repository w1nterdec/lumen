import React, { useState } from "react";
import { api, apiBase, setApiBase } from "../api";
import { useAuth } from "../auth";
import { Empty, Skeleton, Segmented, Sheet, useAsync, useToast } from "../ui";

export default function Me() {
  const { user, logout } = useAuth();
  const toast = useToast().push;
  const [tab, setTab] = useState<"conn" | "usage" | "account">("conn");
  const [sheet, setSheet] = useState(false);
  const [base, setBase] = useState(apiBase());
  const [confirmDel, setConfirmDel] = useState("");

  const conns = useAsync(() => (tab === "conn" ? api<any[]>("/connectors") : Promise.resolve([])), [tab]);
  const usage = useAsync(() => (tab === "usage" ? api<any>("/me/usage") : Promise.resolve(null)), [tab]);

  async function connect(type: string) {
    try {
      await api(`/connectors/${type}/connect`, { method: "POST", body: {} });
      toast("已发起连接");
      conns.reload();
    } catch (e: any) {
      toast(e.status === 503 ? "这一类还不支持网页连接（503）" : e.message, true);
    }
  }

  async function revoke(type: string) {
    try {
      await api(`/connectors/${type}/revoke`, { method: "POST" });
      toast("已断开");
      conns.reload();
    } catch (e: any) {
      toast(e.message, true);
    }
  }

  async function exportData() {
    try {
      const d = await api<any>("/me/export");
      const blob = new Blob([JSON.stringify(d, null, 2)], { type: "application/json" });
      const a = document.createElement("a");
      a.href = URL.createObjectURL(blob);
      a.download = "lumen-export.json";
      a.click();
      toast("已导出");
    } catch (e: any) {
      toast(e.message, true);
    }
  }

  async function deleteAccount() {
    if (confirmDel !== user?.email) {
      toast("请把邮箱完整输入一遍", true);
      return;
    }
    try {
      await api("/me", { method: "DELETE", body: { confirm: confirmDel } });
      toast("账户已删除");
      logout();
    } catch (e: any) {
      toast(e.message, true);
    }
  }

  return (
    <div className="page">
      <div className="topbar">
        <div>
          <div className="eyebrow">我的</div>
          <h1 style={{ marginTop: 4 }}>{user?.nickname || user?.email?.split("@")[0] || "未登录"}</h1>
          <div className="faint mono" style={{ marginTop: 4 }}>{user?.email}</div>
        </div>
      </div>

      <div style={{ marginBottom: 14 }}>
        <Segmented
          value={tab}
          onChange={setTab}
          options={[{ v: "conn", label: "连接器" }, { v: "usage", label: "用量" }, { v: "account", label: "账户" }]}
        />
      </div>

      {tab === "conn" && (
        <>
          {conns.loading && <Skeleton n={3} />}
          <div className="stack">
            {(conns.data || []).map((c: any) => {
              const on = c.status === "connected";
              return (
                <div key={c.type} className="item">
                  <div className="spread">
                    <div>
                      <h3 style={{ fontWeight: 500 }}>{c.type}</h3>
                      <div className="faint mono" style={{ marginTop: 3 }}>{c.connected_at ? "已连接" : "未连接"}</div>
                    </div>
                    <div className="row" style={{ gap: 8 }}>
                      <span className={`chip ${on ? "ok" : "mute"}`}><span className="dot" />{on ? "已连接" : "未连接"}</span>
                      {on ? (
                        <button className="btn ghost sm" onClick={() => revoke(c.type)}>断开</button>
                      ) : (
                        <button className="btn sm" onClick={() => connect(c.type)}>连接</button>
                      )}
                    </div>
                  </div>
                </div>
              );
            })}
            {conns.data && !conns.data.length && <Empty>没有可用的连接器</Empty>}
          </div>
        </>
      )}

      {tab === "usage" && (
        <>
          {usage.loading && <Skeleton n={2} />}
          {usage.data && (
            <div className="stack">
              <div className="item">
                <div className="spread">
                  <span className="dim">今日调用</span>
                  <span className="num" style={{ fontSize: 20 }}>{usage.data.used ?? usage.data.calls ?? 0}</span>
                </div>
              </div>
              <div className="item">
                <div className="spread">
                  <span className="dim">免费额度</span>
                  <span className="num" style={{ fontSize: 20 }}>{usage.data.limit ?? usage.data.daily_cap ?? "—"}</span>
                </div>
              </div>
              {usage.data.by_model && (
                <div className="item">
                  <div className="label">按模型</div>
                  {Object.entries(usage.data.by_model).map(([k, v]: any) => (
                    <div key={k} className="spread" style={{ padding: "4px 0" }}>
                      <span className="mono dim">{k}</span>
                      <span className="mono num">{typeof v === "object" ? JSON.stringify(v) : String(v)}</span>
                    </div>
                  ))}
                </div>
              )}
            </div>
          )}
        </>
      )}

      {tab === "account" && (
        <div className="stack">
          <div className="item tap" onClick={() => setSheet(true)}>
            <div className="spread">
              <span>服务器地址</span>
              <span className="faint mono">{apiBase() || "同域"}</span>
            </div>
          </div>
          <div className="item tap" onClick={exportData}>
            <div className="spread"><span>导出我的数据</span><span className="faint">JSON</span></div>
          </div>
          <div className="item tap" onClick={logout}>
            <div className="spread"><span>退出登录</span><span className="faint">→</span></div>
          </div>
          <div className="item" style={{ borderColor: "rgba(217,117,107,.3)" }}>
            <div className="label" style={{ color: "var(--danger)" }}>危险区</div>
            <p className="dim" style={{ fontSize: 13, marginBottom: 10 }}>
              删除账户会连同所有数据一起清除，不可恢复。输入邮箱确认。
            </p>
            <input className="input" placeholder={user?.email} value={confirmDel} onChange={(e) => setConfirmDel(e.target.value)} />
            <button className="btn danger" style={{ marginTop: 10, width: "100%" }} onClick={deleteAccount}>删除账户</button>
          </div>
        </div>
      )}

      <Sheet open={sheet} onClose={() => setSheet(false)}>
        <h2 style={{ marginBottom: 12 }}>服务器地址</h2>
        <p className="dim" style={{ fontSize: 13, marginBottom: 10 }}>
          打包成 App 后需要填后端地址，例如 <span className="mono">https://lumen.example.com</span>。留空表示同域。
        </p>
        <input className="input" value={base} onChange={(e) => setBase(e.target.value)} placeholder="https://..." />
        <button
          className="btn primary"
          style={{ marginTop: 12, width: "100%" }}
          onClick={() => { setApiBase(base.trim()); setSheet(false); toast("已保存，正在重新连接"); setTimeout(() => location.reload(), 400); }}
        >
          保存
        </button>
      </Sheet>
    </div>
  );
}