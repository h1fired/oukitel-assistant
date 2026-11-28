import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

// In production the backend serves dist/ itself. In development (`npm run dev`) Vite serves the
// UI and forwards the API and the live WebSocket to a backend running on :8000.
const backend = "http://localhost:8000";

export default defineConfig({
  plugins: [react()],
  server: {
    host: true,
    port: 5173,
    proxy: {
      "/api": backend,
      "/ws": { target: backend, ws: true },
    },
  },
});
