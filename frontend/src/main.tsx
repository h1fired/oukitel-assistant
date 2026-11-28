import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
// PROTOTYPE: the whole app is currently the throwaway main-screen prototype.
import { PrototypeApp } from "./prototype/PrototypeApp";

createRoot(document.getElementById("root")!).render(
  <StrictMode>
    <PrototypeApp />
  </StrictMode>,
);
