import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

export default defineConfig({
  plugins: [react()],
  test: {
    environment: "jsdom",
    setupFiles: "./src/setupTests.js",
    globals: true,
  },
  server: {
    proxy: {
      "/employees": "http://127.0.0.1:5000",
      "/branches": "http://127.0.0.1:5000",
      "/upload": "http://127.0.0.1:5000",
      "/dashboard": "http://127.0.0.1:5000",
      "/onboarding": "http://127.0.0.1:5000",
      "/weekly-performance": "http://127.0.0.1:5000",
      "/shift-submissions": "http://127.0.0.1:5000",
      "/weekly-schedules": "http://127.0.0.1:5000",
      "/virtual-shift-simulation": "http://127.0.0.1:5000",
      "/platform": "http://127.0.0.1:5000",
      "/cloud-sync": "http://127.0.0.1:5000",
      "/automation": "http://127.0.0.1:5000",
      "/ai-assistant": "http://127.0.0.1:5000",
      "/ai-agent": "http://127.0.0.1:5000",
      "/employee-chemistry": "http://127.0.0.1:5000",
    },
  },
});