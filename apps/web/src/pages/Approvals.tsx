import React, { useEffect, useState } from "react";
import { api, type Approval } from "../api";
import { Empty, ErrorState, Skeleton } from "../components/StateView";
import { PageHeader } from "../components/PageHeader";
import { ApprovalStatus } from "../components/StatusChip";
import { Segmented } from "../components/Segmented";
import { useAsync } from "../hooks/useAsync";
import { useToast } from "../components/Toast";
import { fmt } from "../lib/format";

type Tab = "pending" | "history";

const isL3 = (a: Approval) => String(a.risk_level).toUpperCase() === "L3";
const pendingCard = (a: Approval) => a.decision === "pending";

/** diff 是 { before, after }，值可能是字符串或对象，别再 String() 出 [object Object]。 */
function pretty(v: unknown): string {
  if (v === null || v === undefined) return "（无）";
  if (typeof v === "string") return v;
  return JSON.stringify(v, null, 2);
}

export default function Approvals() {
  const toast = useToast().push;
  const [tab, setTab] = useState<Tab>("pending");
  const [confirmId, setConfirmId] = useState<string | null>(null);
  const [busyId, setBusyId] = useState<string | null>(null);

  const pending = useAsync((s) => api<Approval[]>("/approvals", { signal: s }), []);
  const history = useAsync((s) => api<Approval[]>("/approvals/history", { signal: s }), []);

  const rows = (tab === "pending" ? pending.data : history.data) || [];
  const loading = tab === "pending" ? pending.loading : history.loading;
  const error = tab === "pending" ? pending.error : history.error;

  // 二次确认 6 秒后自动作废，避免「以为点过一次就一直处于危险状态」
  useEffect(() => {
    if (!confirmId) return;
    const t = window.setTimeout(() => setConfirmId(null), 6000);
    return () => window.clearTimeout(t);
  }, [confirmId]);

  async function decide(
    a: Approval,
    approve: boolean,
    scope: "once" | "always" = "once",
    remember = false
  ) {
    if (busyId) return;

    // L3 第一次点击只是「举起来」，第二次才落刀。后端同样校验 second_confirm，
    // 不能靠隐藏按钮绕过。
    if (approve && isL3(a) && confirmId !== a.id) {
      setConfirmId(a.id);
      toast("L3 高危动作：再点一次确认执行");
      return;
    }
    // 后端明确拒绝 L3 的「总是允许」，前端也不该给这个按钮。
    if (approve && scope === "always" && isL3(a)) {
      toast("L3 动作不允许永久授权", true);
      return;
    }

    setBusyId(a.id);
    try {
      if (approve) {
        await api(`/approvals/${a.id}/approve`, {
          method: "POST",
          body: { scope, second_confirm: isL3(a) },
        });
        toast(isL3(a) ? "已确认并批准" : "已批准");
      } else {
        await api(`/approvals/${a.id}/reject`, {
          method: "POST",
          body: { remember_reject: remember },
        });
        toast(remember ? "已拒绝，下次同类自动拦下" : "已拒绝");
      }
      setConfirmId(null);
      pending.reload({ quiet: true });
      history.reload({ quiet: true });
    } catch (e: any) {
      toast(e?.message || "操作失败", true);
    } finally {
      setBusyId(null);
    }
  }

  async function revoke(a: Approval) {
    if (busyId) return;
    setBusyId(a.id);
    try {
      await api(`/approvals/${a.id}/revoke-grant`, { method: "POST" });
      toast("授权已撤销");
      history.reload({ quiet: true });
    } catch (e: any) {
      toast(e?.message || "撤销失败", true);
    } finally {
      setBusyId(null);
    }
  }

  return (
    <div className="page">
      <PageHeader eyebrow="审批" title="等你点头" sub="风险动作不会自己执行，级别由后端判定" />

      <Segmented
        value={tab}
        onChange={(v) => {
          setTab(v);
          setConfirmId(null);
        }}
        label="审批视图"
        options={[
          { v: "pending", label: `待处理${pending.data?.length ? ` ${pending.data.length}` : ""}` },
          { v: "history", label: "历史" },
        ]}
      />

      {loading && !rows.length && <Skeleton n={2} />}
      {error && !rows.length && (
        <ErrorState error={error} onRetry={() => (tab === "pending" ? pending.reload() : history.reload())} />
      )}
      {!loading && !error && !rows.length && (
        <Empty title={tab === "pending" ? "没有待批的动作" : "还没有审批记录"}>
          {tab === "pending" ? "它要么在只读，要么在等你" : ""}
        </Empty>
      )}

      <div className="stack">
        {rows.map((a) => (
          <article key={a.id} className={`item approval ${isL3(a) ? "risk" : ""}`}>
            <div className="spread" style={{ alignItems: "flex-start" }}>
              <div className="grow">
                <h3 style={{ fontWeight: 600 }}>{a.action}</h3>
                {a.target && <div className="dim mono" style={{ marginTop: 3 }}>{a.target}</div>}
              </div>
              <div className="row" style={{ gap: 6, flexWrap: "wrap", justifyContent: "flex-end" }}>
                <span className={`chip ${isL3(a) ? "bad" : "mute"}`}>{a.risk_level || "—"}</span>
                {a.revocable && pendingCard(a) && <span className="chip warn">可撤销</span>}
                <span className="faint mono">{fmt(a.created_at)}</span>
              </div>
            </div>

            {a.diff && (
              <div className="diff-pair" style={{ marginTop: 12 }}>
                <div className="diff-head">之前</div>
                <pre className="diff">{pretty((a.diff as any).before)}</pre>
                <div className="diff-head">之后</div>
                <pre className="diff add">{pretty((a.diff as any).after)}</pre>
              </div>
            )}
            {!a.diff && !!a.params && Object.keys(a.params).length > 0 && (
              <pre className="diff" style={{ marginTop: 12 }}>{pretty(a.params)}</pre>
            )}
            {a.rejection_effect && <div className="faint" style={{ marginTop: 10 }}>{a.rejection_effect}</div>}

            {tab === "pending" && pendingCard(a) && (
              <div className="actions">
                <button
                  className={`btn sm ${confirmId === a.id ? "danger" : "primary"}`}
                  type="button"
                  disabled={busyId === a.id}
                  onClick={() => decide(a, true, "once")}
                >
                  {busyId === a.id && <span className="spinner" aria-hidden="true" />}
                  {confirmId === a.id ? "再点一次确认" : "允许"}
                </button>
                {!isL3(a) && (
                  <button
                    className="btn sm ghost"
                    type="button"
                    disabled={busyId === a.id}
                    onClick={() => decide(a, true, "always")}
                    title="L3 动作不允许永久授权"
                  >
                    总是允许
                  </button>
                )}
                <button className="btn sm" type="button" disabled={busyId === a.id} onClick={() => decide(a, false, "once", false)}>
                  拒绝
                </button>
                <button className="btn sm ghost" type="button" disabled={busyId === a.id} onClick={() => decide(a, false, "once", true)}>
                  拒绝且别再问
                </button>
                {confirmId === a.id && (
                  <button className="btn sm ghost" type="button" onClick={() => setConfirmId(null)}>
                    取消
                  </button>
                )}
              </div>
            )}

            {tab === "history" && !pendingCard(a) && (
              <div className="row-wrap" style={{ marginTop: 12 }}>
                <ApprovalStatus status={a.decision} />
                {/* 后端只有「总是允许」的授权能被撤销；历史里的一次性批准不该有这个按钮 */}
                {a.revocable && a.decision === "approved_always" && (
                  <button className="btn ghost sm" type="button" disabled={busyId === a.id} onClick={() => revoke(a)}>
                    撤销授权
                  </button>
                )}
              </div>
            )}
          </article>
        ))}
      </div>
    </div>
  );
}
