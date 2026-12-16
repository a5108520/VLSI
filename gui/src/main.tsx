import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import App from "./App";
import "./styles.css";
import "./theme.css";   // VS Code Dark Modern / Light Modern look, loaded last so it wins
import { installInPageSelect } from "./selectShim";

installInPageSelect();   // Linux Qt window only: dropdown lists drawn in the page (the native popup grew as a white area)

createRoot(document.getElementById("root")!).render(
  <StrictMode>
    <App />
  </StrictMode>,
);
