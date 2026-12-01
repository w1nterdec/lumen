import React, { useState } from "react";
import { api, apiBase, setApiBase } from "../api";
import { useAuth } from "../auth";
import { Glass, Segmented, Sheet, useToast } from "../ui";

type Mode = "login" | "register" | "code";

export default function Login() {
  const { login, register } = useAuth();
  const toast = useToast().push;
  const [mode, setMode] = useState<Mode>("login");
  const [email, setEmail] = useState("");
  const [pw, setPw] = useState("");
  const [nick, setNick] = useState("");
  const [code, setCode] = useState("");
  const [sent, setSent] = useState(false);
  const [busy, setBusy] = useState(false);
  const [sheet, setSheet] = useState(false);
  const [base, setBase] = useState(apiBase());

  async function submit() {
    if (busy) return;
    setBusy(true);
    try {
      if (mode === "login") await login(email.trim(), pw);
      else if (mode === "register") await register(email.trim(), pw, nick.trim() || undefined);
      else {
        if (!sent) {
          await api("/auth/email-code/request", { method: "POST", body: { email: email.trim() } });
          setSent(true);
          toast("验证码已发送（若后端没配 SMTP 会返回 503）");
        } else {
          const d = await api<{ access_token: string; refresh_token: string }>("/auth/email-code/verify", {
            method: "POST",
            body: { email: email.trim(), code: code.trim() },
          });
          localStorage.setItem("lumen.at", d.access_token);
          localStorage.setItem("lumen.rt", d.refresh_token);
          location.reload();
        }
      }
    } catch (e: any) {
      const msg = e?.status === 503 ? "这个后端没配邮件服务（503），用密码登录" : e?.message || "失败了";
      toast(msg, true);
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="login-wrap">
      <Glass className="login-card fade-in">
        <div className="brand">
          <div className="mark" />
          <div>
            <div style={{ fontSize: 18, fontWeight: 600, letterSpacing: "-0.02em" }}>Lumen</div>
            <div className="faint" style={{ fontSize: 12 }}>个人智能体</div>
          </div>
        </div>

        <Segmented
          value={mode}
          onChange={(v) => { setMode(v); setSent(false); }}
          options={[{ v: "login", label: "登录" }, { v: "register", label: "注册" }, { v: "code", label: "邮箱码" }]}
        />

        <div className="stack">
          <input className="input" type="email" placeholder="邮箱" value={email} onChange={(e) => setEmail(e.target.value)} autoComplete="email" />
          {mode !== "code" && (
            <input className="input" type="password" placeholder="密码（至少 8 位）" value={pw} onChange={(e) => setPw(e.target.value)}
                   autoComplete={mode === "login" ? "current-password" : "new-password"} />
          )}
          {mode === "register" && (
            <input className="input" placeholder="昵称（可选）" value={nick} onChange={(e) => setNick(e.target.value)} />
          )}
          {mode === "code" && sent && (
            <input className="input" placeholder="6 位验证码" value={code} onChange={(e) => setCode(e.target.value)} inputMode="numeric" />
          )}

          <button
            className="btn primary"
            onClick={submit}
            disabled={busy || !email.trim() || (mode !== "code" ? pw.length < 8 : sent ? code.length < 6 : false)}
            style={{ marginTop: 4 }}
          >
            {busy ? "处理中…" : mode === "login" ? "进入" : mode === "register" ? "创建账户" : sent ? "验证并进入" : "发送验证码"}
          </button>
        </div>

        <div className="spread" style={{ marginTop: 16 }}>
          <button className="btn ghost sm" onClick={() => setSheet(true)}>服务器地址</button>
          <span className="faint mono" style={{ fontSize: 11 }}>{apiBase() || "同域"}</span>
        </div>
      </Glass>

      <Sheet open={sheet} onClose={() => setSheet(false)}>
        <h2 style={{ marginBottom: 12 }}>服务器地址</h2>
        <p className="dim" style={{ fontSize: 13, marginBottom: 10 }}>
          浏览器里同域部署就留空；APK 里必须填完整地址（如 <span className="mono">https://lumen.example.com</span>）。
        </p>
        <input className="input" value={base} onChange={(e) => setBase(e.target.value)} placeholder="https://..." />
        <button className="btn primary" style={{ marginTop: 12, width: "100%" }}
                onClick={() => { setApiBase(base.trim()); setSheet(false); location.reload(); }}>
          保存并重载
        </button>
      </Sheet>
    </div>
  );
}