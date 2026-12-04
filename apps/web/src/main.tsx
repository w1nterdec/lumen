import React from "react";
import ReactDOM from "react-dom/client";
import App from "./App";
import "./styles/index.css";

ReactDOM.createRoot(document.getElementById("root")!).render(
  <React.StrictMode>
    <>
      {/* 氛围层：慢速漂移的柔光 + 颗粒，z-index 在内容之下 */}
      <div className="mesh" aria-hidden="true" />
      <div className="grain" aria-hidden="true" />
      <App />
    </>
  </React.StrictMode>
);
