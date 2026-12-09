import React from "react";
import ReactDOM from "react-dom/client";
import { App } from "./app/App";
// Порядок слоёв дизайн-системы: токены → база → каркас → компоненты → правила экранов → движение.
import "./styles/tokens.css";
import "./styles/theme-dark.css";
import "./styles/base.css";
import "./styles/shell.css";
import "./styles/components.css";
import "./styles/globals.css";
import "./styles/signalCard.css";
import "./styles/cabinet.css";
import "./styles/motion.css";
import { applyMotion, applyTheme } from "./theme/theme";

// Тема и движение до первой отрисовки: в тёмной теме (своей, устройства или Telegram) первый кадр не светлый. Встроенный
// скрипт в странице политика источников не пустит, поэтому здесь, до createRoot.
applyTheme();
applyMotion();

ReactDOM.createRoot(document.getElementById("root")!).render(
  <React.StrictMode>
    <App />
  </React.StrictMode>,
);
