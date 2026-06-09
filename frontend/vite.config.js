import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

export default defineConfig({
  plugins: [react()],
  server: {
    proxy: {
      "/employees": "http://127.0.0.1:5000",
      "/branches": "http://127.0.0.1:5000",
      "/ask": "http://127.0.0.1:5000",
      "/employees/add": "http://127.0.0.1:5000",
      "/upload": "http://127.0.0.1:5000",
      "/dashboard": "http://127.0.0.1:5000",
      "/uploads": "http://127.0.0.1:5000",
    },
  },
});