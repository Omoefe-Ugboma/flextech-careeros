import { StrictMode } from "react";
import { createRoot } from "react-dom/client";

import App from "./App";
import ToastProvider from "./components/ui/ToastProvider";
import { AuthProvider } from "./context/AuthContext";

import "./styles/theme.css";

createRoot(document.getElementById("root")!).render(
  <StrictMode>
    <AuthProvider>
      <ToastProvider>
        <App />
      </ToastProvider>
    </AuthProvider>
  </StrictMode>,
);
