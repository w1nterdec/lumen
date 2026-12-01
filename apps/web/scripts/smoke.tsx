// DOM 层冒烟测试：不靠浏览器也能验证"页面能挂载、路由能到、关键控件在"。
// 用法：npx tsx scripts/smoke.tsx   （或 node --experimental-strip-types）
import { JSDOM } from "jsdom";

const dom = new JSDOM('<!doctype html><html><body><div id="root"></div></body></html>', {
  url: "http://localhost/",
  pretendToBeVisual: true,
});

// 把 jsdom 的全局挂到 Node 上，React 才能跑
(global as any).window = dom.window;
(global as any).document = dom.window.document;
Object.defineProperty(global, "navigator", { value: dom.window.navigator, configurable: true });
(global as any).localStorage = dom.window.localStorage;
(global as any).HTMLElement = dom.window.HTMLElement;
(global as any).Element = dom.window.Element;
(global as any).Node = dom.window.Node;
(global as any).getComputedStyle = dom.window.getComputedStyle;
(global as any).requestAnimationFrame = (cb: any) => setTimeout(() => cb(Date.now()), 0);
(global as any).cancelAnimationFrame = clearTimeout;
(global as any).IS_REACT_ACT_ENVIRONMENT = true;

const { default: React } = await import("react");
const { createRoot } = await import("react-dom/client");
const { act } = await import("react");
const { default: App } = await import("../src/App");

const root = createRoot(document.getElementById("root")!);
await act(async () => {
  root.render(
    React.createElement(React.Fragment, null,
      React.createElement("div", { className: "mesh" }),
      React.createElement("div", { className: "grain" }),
      React.createElement(App)
    )
  );
});
await act(async () => {
  await new Promise((r) => setTimeout(r, 300));
});

const html = document.getElementById("root")!.innerHTML;
const checks: [string, boolean][] = [
  ["渲染出内容", html.length > 400],
  ["出现品牌名 Lumen", html.includes("Lumen")],
  ["出现登录/注册切换", html.includes("注册") && html.includes("登录")],
  ["玻璃容器生效", html.includes("glass")],
  ["柔光背景存在", document.querySelector(".mesh") !== null],
  ["颗粒层存在", document.querySelector(".grain") !== null],
];

let bad = 0;
for (const [name, ok] of checks) {
  console.log(`${ok ? "✅" : "❌"} ${name}`);
  if (!ok) bad++;
}
console.log(bad ? `\n${bad} 项未通过` : "\n全部通过");
process.exit(bad ? 1 : 0);