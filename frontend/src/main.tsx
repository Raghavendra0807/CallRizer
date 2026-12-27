import React from "react";
import ReactDOM from "react-dom/client";
import "./index.css";
import App from "./App";
import { DesktopHUD } from "./components/DesktopHUD";
import { AttentionPopup } from "./components/AttentionPopup";

const windowKind = new URLSearchParams(window.location.search).get("window");
document.documentElement.classList.toggle("mini-window", windowKind === "hud");

ReactDOM.createRoot(document.getElementById("root") as HTMLElement).render(
  <React.StrictMode>
    {windowKind === "attention-popup" ? <AttentionPopup /> : windowKind === "hud" ? <DesktopHUD /> : <App />}
  </React.StrictMode>,
);
