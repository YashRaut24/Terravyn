import { StrictMode } from "react";
import { createRoot } from "react-dom/client";

import App from "./App";
import { initClientSentry } from "./observability";
import "./index.css";

void initClientSentry();

createRoot(document.getElementById("root")).render(
  <StrictMode>
    <App />
  </StrictMode>
);
