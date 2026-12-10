import { defineConfig } from "vitest/config";
import react from "@vitejs/plugin-react";

const apiProxy = {
  target: "http://127.0.0.1:8000",
  changeOrigin: true,
};

export default defineConfig({
  plugins: [react()],
  server: {
    proxy: {
      "/health": apiProxy,
      "/identity": apiProxy,
      "/planning": apiProxy,
      "/plans": apiProxy,
      "/copilot": apiProxy,
      "/regulations": apiProxy,
      "/interventions": apiProxy,
      "/imports": apiProxy,
    },
  },
  test: {
    environment: "jsdom",
  },
});
