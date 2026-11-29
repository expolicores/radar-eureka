import react from "@vitejs/plugin-react";
import { defineConfig } from "vitest/config";

export default defineConfig({
  plugins: [react()],
  server: {
    // En desarrollo la SPA llama a la API local sin CORS.
    // La API nacional (solo lectura local) va antes que la API de Regional.
    proxy: { "/api/nacional": "http://127.0.0.1:8010", "/api": "http://localhost:8000" },
  },
  test: {
    environment: "jsdom",
    setupFiles: ["./src/test/setup.ts"],
  },
});
