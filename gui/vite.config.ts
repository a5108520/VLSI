import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

// Production build goes to the Python package so `socbuilder serve` needs no Node at runtime.
export default defineConfig({
  plugins: [react()],
  base: "./",
  build: {
    outDir: process.env.GUI_OUT_DIR ?? "../socrtl/apps/api/static",
    emptyOutDir: true,
    chunkSizeWarningLimit: 6000,
  },
  server: { proxy: { "/api": "http://127.0.0.1:8765" } },
  test: { environment: "node", include: ["src/**/*.test.ts"] },
});
