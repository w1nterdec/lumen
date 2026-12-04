import React, { useState } from "react";
import { api, apiBase, setApiBase, type ConnectorInfo } from "../api";
import { useAuth } from "../auth";
import { Empty, ErrorState, Skeleton } from "../components/StateView";
import { PageHeader } from "../components/PageHeader";
import { Sheet } from "../components/Sheet";
import { useAsync } from "../hooks/useAsync";
import { useToast } from "../components/Toast";
import { fmt } from "../lib/format";

type View = "home" | "conn" | "usage";

/** 连接器类型是后端的英文标识，界面上给人看的中文名在这里映射 */
const CONNECTOR_NAME: Record<string, string> = {
  gmail: "邮箱",
  mail: "邮箱",
  notion: "Notion",
  drive: "云盘",
  calendar: "日历",
  browser: "浏览器",
  notes: "笔记",
  todo: "待办",
  wechat: "微信",
  github: "GitHub",
};

/** 宽松但够用的地址校验：接受 http(s)://host，也接受留空（同源）。 */
function validBase(v: string): boolean {
  const s = v.trim();
  if (!s) return true;
  return /^https?:\/\/[^\s/]+/i.test(s);
}

function Chevron() {
  return (
    <svg className="chev" width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor"
         strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
      <path d="M9 6l6 6-6 6" />
    </svg>
  );
}

/** 设置（muse 对齐）：分组列表主页 + 连接器 / 用量两个子视图。 */
export default function Me() {
  const { user, logout, refreshMe } = useAuth();
  const toast = useToast().push;

  const [view, setView] = useState<View>("home");
  const [sheet, setSheet] = useState(false);
  const [base, setBase] = useState(apiBase());
  const [confirmDel, setConfirmDel] = useState("");
  const [busyId, setBusyId] = useState<string | null>(null);

  const conns = useAsync(
    (s) => (view === "conn" ? api<ConnectorInfo[]>("/connectors", { signal: s }) : Promise.resolve(null)),
    [view]
  );
  const usage = useAsync(
    (s) => (view === "usage" ? api<any>("/me/usage", { signal: s }) : Promise.resolve(null)),
    [view]
  );

  async function connect(type: string) {
    setBusyId(type);
    try {
      await api(`/connectors/${type}/connect`, { method: "POST", body: {} });
      toast("已发起连接");
      conns.reload({ quiet: true });
    } catch (e: any) {
      toast(e?.status === 503 ? "这一类还不支持网页连接（503）" : e?.message || "操作失败", true);
    } finally {
      setBusyId(null);
    }
  }

  async function revoke(type: string) {
    setBusyId(type);
    try {
      await api(`/connectors/${type}/revoke`, { method: "POST" });
      toast("已断开");
      conns.reload({ quiet: true });
    } catch (e: any) {
      toast(e?.message || "断开失败", true);
    } finally {
      setBusyId(null);
    }
  }

  async function exportData() {
    try {
      const d = await api<any>("/me/export");
      const blob = new Blob([JSON.stringify(d, null, 2)], { type: "application/json" });
      const url = URL.createObjectURL(blob);
      const a = document.createElement("a");
      a.href = url;
      a.download = `lumen-export-${new Date().toISOString().slice(0, 10)}.json`;
      a.click();
      // 不释放会一直占着内存
      setTimeout(() => URL.revokeObjectURL(url), 1000);
      toast("已导出");
    } catch (e: any) {
      toast(e?.message || "导出失败", true);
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
      toast(e?.message || "删除失败", true);
    }
  }

  function saveBase() {
    if (!validBase(base)) {
      toast("地址要形如 https://lumen.example.com", true);
      return;
    }
    setApiBase(base);
    setSheet(false);
    toast("已保存，正在重新连接");
    setTimeout(() => location.reload(), 400);
  }

  const used = Number(usage.data?.used ?? usage.data?.calls ?? 0);
  const limit = Number(usage.data?.limit ?? usage.data?.daily_cap ?? 0);
  const pct = limit > 0 ? Math.min(100, Math.round((used / limit) * 100)) : 0;

  /* ---------- 子视图：连接器 ---------- */
  if (view === "conn") {
    return (
      <div className="page">
        <PageHeader
          eyebrow="设置"
          title="连接器"
          sub="它读写外部世界都要经过这里"
          actions={
            <button className="btn ghost sm" type="button" onClick={() => setView("home")}>
              返回
            </button>
          }
        />
        {conns.loading && !conns.data && <Skeleton n={3} />}
        {conns.error && !conns.data && <ErrorState error={conns.error} onRetry={() => conns.reload()} />}
        <div className="stack">
          {(conns.data || []).map((c) => {
            // 三态：已连接 / 凭证过期 / 未连接
            const state: "on" | "expired" | "off" =
              c.status === "connected" ? "on" : c.status === "expired" ? "expired" : "off";
            const chip =
              state === "on"
                ? { tone: "ok", text: "已连接" }
                : state === "expired"
                  ? { tone: "warn", text: "凭证过期" }
                  : { tone: "mute", text: "未连接" };
            return (
              <div key={c.type} className="item">
                <div className="spread">
                  <div className="grow">
                    <h3 style={{ fontWeight: 500 }}>{CONNECTOR_NAME[c.type] || c.type}</h3>
                    <div className="faint mono" style={{ marginTop: 3 }}>
                      {state === "on" && c.connected_at
                        ? `连接于 ${fmt(c.connected_at)}`
                        : state === "expired"
                          ? "需要重新授权"
                          : "未连接"}
                    </div>
                  </div>
                  <div className="row" style={{ gap: 8, flex: "none" }}>
                    <span className={`chip ${chip.tone}`}>
                      <span className="dot" />
                      {chip.text}
                    </span>
                    {state === "on" ? (
                      <button className="btn ghost sm" type="button" disabled={busyId === c.type} onClick={() => revoke(c.type)}>
                        断开
                      </button>
                    ) : (
                      <button className="btn sm" type="button" disabled={busyId === c.type} onClick={() => connect(c.type)}>
                        {state === "expired" ? "重新连接" : "连接"}
                      </button>
                    )}
                  </div>
                </div>
              </div>
            );
          })}
          {conns.data && !conns.data.length && <Empty title="没有可用的连接器" />}
        </div>
      </div>
    );
  }

  /* ---------- 子视图：用量 ---------- */
  if (view === "usage") {
    return (
      <div className="page">
        <PageHeader
          eyebrow="设置"
          title="用量"
          actions={
            <button className="btn ghost sm" type="button" onClick={() => setView("home")}>
              返回
            </button>
          }
        />
        {usage.loading && !usage.data && <Skeleton n={2} />}
        {usage.error && !usage.data && <ErrorState error={usage.error} onRetry={() => usage.reload()} />}
        {usage.data && (
          <div className="stack">
            <div className="item">
              <div className="spread">
                <span className="dim">今日调用</span>
                <span className="num" style={{ fontSize: 22, fontWeight: 600 }}>
                  {used}
                </span>
              </div>
              {limit > 0 && (
                <>
                  <div
                    className="meter"
                    data-high={pct >= 90}
                    role="progressbar"
                    aria-valuenow={pct}
                    aria-valuemin={0}
                    aria-valuemax={100}
                    aria-label="今日额度使用率"
                  >
                    <i style={{ width: `${pct}%` }} />
                  </div>
                  <div className="faint mono" style={{ marginTop: 8 }}>
                    免费额度 {limit} · 已用 {pct}%
                  </div>
                </>
              )}
            </div>

            {usage.data.by_model && (
              <div className="item">
                <div className="label">按模型</div>
                {Object.entries(usage.data.by_model).map(([k, v]) => (
                  <div key={k} className="spread" style={{ padding: "5px 0" }}>
                    <span className="mono dim">{k}</span>
                    <span className="mono num">{typeof v === "object" ? JSON.stringify(v) : String(v)}</span>
                  </div>
                ))}
              </div>
            )}
          </div>
        )}
      </div>
    );
  }

  /* ---------- 主页：分组列表 ---------- */
  return (
    <div className="page">
      <PageHeader
        eyebrow="设置"
        title={user?.nickname || user?.email?.split("@")[0] || "未登录"}
        sub={user?.email}
        actions={
          <button className="btn ghost sm" type="button" onClick={refreshMe} title="重新拉取账户信息">
            刷新
          </button>
        }
      />

      <div className="stack">
        <div className="item settings-group">
          <button className="settings-row" type="button" onClick={() => setView("conn")}>
            <span>连接器</span>
            <Chevron />
          </button>
          <button className="settings-row" type="button" onClick={() => setView("usage")}>
            <span>用量</span>
            <Chevron />
          </button>
        </div>

        <div className="item settings-group">
          <button className="settings-row" type="button" onClick={() => setSheet(true)}>
            <span>服务器地址</span>
            <span className="faint mono truncate" style={{ maxWidth: "45%", marginLeft: "auto" }}>
              {apiBase() || "同源"}
            </span>
            <Chevron />
          </button>
          <button className="settings-row" type="button" onClick={exportData}>
            <span>导出我的数据</span>
            <span className="faint" style={{ marginLeft: "auto" }}>
              JSON
            </span>
            <Chevron />
          </button>
          <button className="settings-row" type="button" onClick={logout}>
            <span>退出登录</span>
            <Chevron />
          </button>
        </div>

        <div className="item" style={{ borderColor: "rgba(217,117,107,.3)" }}>
          <div className="label" style={{ color: "var(--danger)" }}>
            危险区
          </div>
          <p className="dim" style={{ fontSize: 13, marginBottom: 10, lineHeight: 1.7 }}>
            删除账户会连同所有数据一起清除，不可恢复。输入邮箱确认。
          </p>
          <label className="sr-only" htmlFor="del-confirm">
            输入邮箱确认删除
          </label>
          <input
            id="del-confirm"
            className="input"
            placeholder={user?.email}
            value={confirmDel}
            onChange={(e) => setConfirmDel(e.target.value)}
            aria-invalid={!!confirmDel && confirmDel !== user?.email}
          />
          <button
            className="btn danger block"
            style={{ marginTop: 10 }}
            type="button"
            disabled={!confirmDel || confirmDel !== user?.email}
            onClick={deleteAccount}
          >
            删除账户
          </button>
        </div>
      </div>

      <Sheet open={sheet} onClose={() => setSheet(false)} title="服务器地址">
        <p className="dim" style={{ fontSize: 13, marginBottom: 10, lineHeight: 1.7 }}>
          打包成 App 后需要填后端地址，例如 <span className="mono">https://lumen.example.com</span>。留空表示同源。
        </p>
        <label className="sr-only" htmlFor="api-base">
          服务器地址
        </label>
        <input
          id="api-base"
          className="input"
          value={base}
          onChange={(e) => setBase(e.target.value)}
          placeholder="https://…"
          aria-invalid={!validBase(base)}
          inputMode="url"
          autoCapitalize="none"
          autoCorrect="off"
        />
        {!validBase(base) && <div className="field-error">地址要以 http:// 或 https:// 开头</div>}
        <button className="btn primary block" style={{ marginTop: 12 }} type="button" onClick={saveBase}>
          保存并重载
        </button>
      </Sheet>
    </div>
  );
}
