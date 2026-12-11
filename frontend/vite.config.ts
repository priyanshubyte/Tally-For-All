import react from "@vitejs/plugin-react";
import { defineConfig } from "vite";

export default defineConfig({
  plugins: [react()],
  // Two separate bundles: the customer site and the UniMisk admin portal.
  build: { rollupOptions: { input: { main: "index.html", admin: "admin/index.html" } } },
  server: { proxy: { "/api": "http://localhost:8720", "/auth": "http://localhost:8720" } },
});
