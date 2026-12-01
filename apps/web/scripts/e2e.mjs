// Lumen 端到端验收：真注册 → 真对话（SSE）→ 五个页面截图
// 用法：node scripts/e2e.mjs [baseURL] [apiBase]
import { chromium } from "playwright";
import { mkdirSync } from "node:fs";

const WEB = process.argv[2] || "http://127.0.0.1:5173";
const API = process.argv[3] || "";
const OUT = "/tmp/lumen-shots";
mkdirSync(OUT, { recursive: true });

const email = process.env.E2E_EMAIL || `e2e-${Date.now()}@example.com`;
const pw = process.env.E2E_PW || "lumen-e2e-2026";
const existing = !!process.env.E2E_EMAIL;
const log = (...a) => console.log("•", ...a);

const browser = await chromium.launch({ args: ["--no-sandbox"] });
const ctx = await browser.newContext({
  viewport: { width: 390, height: 844 },
  deviceScaleFactor: 1,
  locale: "zh-CN",
});
const page = await ctx.newPage();
const errors = [];
page.on("console", (m) => m.type() === "error" && errors.push(m.text()));
page.on("pageerror", (e) => errors.push(String(e)));
page.on("crash", () => errors.push("PAGE CRASHED"));

await page.goto(WEB, { waitUntil: "domcontentloaded" });
await page.waitForFunction(() => (document.getElementById("root")?.childElementCount || 0) > 0, { timeout: 30000 }).catch(async () => {
  console.log("⚠️ 页面没渲染，控制台错误：", errors.slice(0, 6));
  console.log("HTML:", (await page.content()).slice(0, 400));
  throw new Error("render failed");
});
if (API) {
  await page.evaluate((api) => localStorage.setItem("lumen.api", api), API);
  await page.reload({ waitUntil: "domcontentloaded", timeout: 20000 }).catch((e) => log("reload 失败:", e.message));
  await page.waitForTimeout(1800);
  const count = await page.evaluate(() => document.getElementById("root")?.childElementCount || 0);
  log("reload 后 root 子节点:", count, "| url:", page.url());
  if (!count) {
    log("控制台错误:", errors.slice(0, 5));
    log("HTML 片段:", (await page.content()).slice(0, 300).replace(/\n/g, " "));
  }
}
await page.screenshot({ path: `${OUT}/01-login.png` });
log("登录页已截图");

if (existing) {
  await page.getByPlaceholder("邮箱").fill(email);
  await page.getByPlaceholder("密码（至少 8 位）").fill(pw);
  await page.getByRole("button", { name: "进入" }).click();
} else {
  await page.getByRole("button", { name: "注册" }).click();
  await page.getByPlaceholder("邮箱").fill(email);
  await page.getByPlaceholder("密码（至少 8 位）").fill(pw);
  await page.getByRole("button", { name: "创建账户" }).click();
}

await page.waitForTimeout(1200);
const tabs = await page.getByRole("link").count();
log("注册后导航链接数:", tabs);
await page.screenshot({ path: `${OUT}/02-chat-empty.png` });

// 发一条真消息，验证 SSE
const box = page.locator(".composer textarea");
await box.fill("用一句话说明你是谁，不要超过 20 字。");
await page.locator(".composer .send").click();
log("已发送，等待流式返回…");
await page.waitForFunction(
  () => document.querySelectorAll(".bubble.zx").length >= 1 && !document.querySelector(".bubble.caret"),
  { timeout: 90000 }
);
const reply = await page.locator(".bubble.zx").last().innerText();
log("回复:", reply.slice(0, 60));
await page.screenshot({ path: `${OUT}/03-chat-reply.png` });

// 逐页截图
for (const [name, path] of [["04-tasks.png", "/tasks"], ["05-approvals.png", "/approvals"], ["06-data.png", "/data"], ["07-me.png", "/me"]]) {
  await page.goto(WEB + path, { waitUntil: "domcontentloaded" });
  await page.waitForTimeout(900);
  await page.screenshot({ path: `${OUT}/${name}` });
  log("已截图", name);
}

// 任务页真建一个
await page.goto(WEB + "/tasks", { waitUntil: "domcontentloaded" });
await page.waitForSelector(".textarea", { timeout: 15000 });
await page.locator(".textarea").fill("把这周的待办整理成一份周报草稿");
await page.getByRole("button", { name: "交给它" }).click();
await page.waitForTimeout(3000);
await page.screenshot({ path: `${OUT}/08-task-created.png` });
log("任务页已截图");

if (errors.length) {
  console.log("⚠️ 控制台错误:", errors.slice(0, 5));
} else {
  console.log("✅ 无控制台错误");
}
await browser.close();
console.log("截图目录:", OUT);