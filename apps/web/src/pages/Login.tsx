import React, { useEffect, useState } from "react";
import { api, apiBase, setApiBase } from "../api";
import { useAuth } from "../auth";
import { Glass } from "../components/Glass";
import { Segmented } from "../components/Segmented";
import { Sheet } from "../components/Sheet";
import { useToast } from "../components/Toast";

type Mode = "login" | "register" | "code";

const EMAIL_RE = /^[^\s@]+@[^\s@]+\.[^\s@]{2,}$/;

export default function Login() {
  const { login, register, setSession } = useAuth();
  const toast = useToast().push;

  const [mode, setMode] = useState<Mode>("login");
  const [email, setEmail] = useState("");
  const [pw, setPw] = useState("");
  const [nick, setNick] = useState("");
  const [code, setCode] = useState("");
  const [sent, setSent] = useState(false);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const [sheet, setSheet] = useState(false);
  const [base, setBase] = useState(apiBase());
  const [cooldown, setCooldown] = useState(0);

  useEffect(() => {
    if (cooldown <= 0) return;
    const t = window.setTimeout(() => setCooldown((c) => c - 1), 1000);
    return () => window.clearTimeout(t);
  }, [cooldown]);

  const emailOk = EMAIL_RE.test(email.trim());
  const pwOk = mode === "register" ? pw.length >= 8 : pw.length > 0;
  const canSubmit =
    mode === "code" ? (sent ? code.trim().length === 6 : emailOk) : emailOk && pwOk;

  async function submit(e: React.FormEvent) {
    e.preventDefault();
    if (busy || !canSubmit) return;
    setErr(null);
    setBusy(true);
    try {
      if (mode === "login") {
        await login(email.trim(), pw);
      } else if (mode === "register") {
        await register(email.trim(), pw, nick.trim() || undefined);
      } else if (!sent) {
        await api("/auth/email-code/request", { method: "POST", body: { email: email.trim() } });
        setSent(true);
        setCooldown(60);
        toast("验证码已发送；后端没配 SMTP 会返回 503");
      } else {
        const d = await api<{ access_token: string; refresh_token: string }>("/auth/email-code/verify", {
          method: "POST",
          body: { email: email.trim(), code: code.trim() },
        });
        // 走统一的会话入口，不再自己写 localStorage + 整页 reload
        await setSession(d.access_token, d.refresh_token);
      }
    } catch (e: any) {
      const msg =
        e?.status === 503
          ? "这个后端没配邮件服务（503），用密码登录"
          : e?.status === 401
            ? "邮箱或密码不对"
            : e?.message || "失败了，稍后再试";
      setErr(msg);
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="login-wrap">
      <Glass className="login-card fade-in">
        <div className="login-brand">
          <div className="mark" aria-hidden="true" />
          <div>
            <div className="name">Lumen</div>
            <div className="tag">个人智能体</div>
          </div>
        </div>

        <Segmented
          value={mode}
          label="登录方式"
          onChange={(v) => {
            setMode(v);
            setSent(false);
            setErr(null);
          }}
          options={[
            { v: "login", label: "登录" },
            { v: "register", label: "注册" },
            { v: "code", label: "邮箱码" },
          ]}
        />

        <form className="stack" onSubmit={submit} noValidate>
          <label className="sr-only" htmlFor="email">
            邮箱
          </label>
          <input
            id="email"
            className="input"
            type="email"
            placeholder="邮箱"
            value={email}
            onChange={(e) => setEmail(e.target.value)}
            autoComplete="email"
            inputMode="email"
            autoCapitalize="none"
            autoCorrect="off"
            autoFocus
            aria-invalid={!!email && !emailOk}
          />

          {mode !== "code" && (
            <>
              <label className="sr-only" htmlFor="pw">
                密码
              </label>
              <input
                id="pw"
                className="input"
                type="password"
                placeholder={mode === "register" ? "密码（至少 8 位）" : "密码"}
                value={pw}
                onChange={(e) => setPw(e.target.value)}
                autoComplete={mode === "login" ? "current-password" : "new-password"}
              />
            </>
          )}

          {mode === "register" && (
            <>
              <label className="sr-only" htmlFor="nick">
                昵称
              </label>
              <input
                id="nick"
                className="input"
                placeholder="昵称（可选）"
                value={nick}
                onChange={(e) => setNick(e.target.value)}
                autoComplete="nickname"
              />
            </>
          )}

          {mode === "code" && sent && (
            <>
              <label className="sr-only" htmlFor="code">
                验证码
              </label>
              <input
                id="code"
                className="input"
                placeholder="6 位验证码"
                value={code}
                onChange={(e) => setCode(e.target.value.replace(/\D/g, "").slice(0, 6))}
                inputMode="numeric"
                autoComplete="one-time-code"
                autoFocus
              />
            </>
          )}

          {err && (
            <div className="field-error" role="alert">
              {err}
            </div>
          )}

          <button className="btn primary block" type="submit" disabled={busy || !canSubmit}>
            {busy && <span className="spinner" aria-hidden="true" />}
            {busy
              ? "处理中…"
              : mode === "login"
                ? "进入"
                : mode === "register"
                  ? "创建账户"
                  : sent
                    ? "验证并进入"
                    : "发送验证码"}
          </button>

          {mode === "code" && sent && (
            <button
              className="btn ghost sm block"
              type="button"
              disabled={cooldown > 0}
              onClick={async () => {
                try {
                  await api("/auth/email-code/request", { method: "POST", body: { email: email.trim() } });
                  setCooldown(60);
                  toast("已重新发送");
                } catch (e: any) {
                  toast(e?.message || "发送失败", true);
                }
              }}
            >
              {cooldown > 0 ? `${cooldown}s 后可重发` : "重新发送验证码"}
            </button>
          )}
        </form>

        <div className="login-foot">
          <button className="btn ghost sm" type="button" onClick={() => setSheet(true)}>
            服务器地址
          </button>
          <span className="faint mono truncate" style={{ fontSize: 11, maxWidth: "60%" }}>
            {apiBase() || "同源"}
          </span>
        </div>
      </Glass>

      <Sheet open={sheet} onClose={() => setSheet(false)} title="服务器地址">
        <p className="dim" style={{ fontSize: 13, marginBottom: 10, lineHeight: 1.7 }}>
          浏览器里同域部署就留空；APK 里必须填完整地址（如 <span className="mono">https://lumen.example.com</span>）。
        </p>
        <label className="sr-only" htmlFor="login-base">
          服务器地址
        </label>
        <input
          id="login-base"
          className="input"
          value={base}
          onChange={(e) => setBase(e.target.value)}
          placeholder="https://…"
          inputMode="url"
          autoCapitalize="none"
          autoCorrect="off"
        />
        <button
          className="btn primary block"
          style={{ marginTop: 12 }}
          type="button"
          onClick={() => {
            setApiBase(base);
            setSheet(false);
            location.reload();
          }}
        >
          保存并重载
        </button>
      </Sheet>
    </div>
  );
}
