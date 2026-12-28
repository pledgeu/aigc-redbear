import { environmentPlugin } from "../packages/frontend-sdk/src/vite-environment.js";
import { defineConfig, loadEnv } from "vite";
import { resolveFrontendEnvironment } from "../packages/frontend-sdk/src/environment.js";
import vue from "@vitejs/plugin-vue";
import { fileURLToPath, URL } from "node:url";

// https://vite.dev/config/
export default defineConfig(({ mode }) => {
  const env = { ...loadEnv(mode, process.cwd(), ""), ...process.env };
  const environment = resolveFrontendEnvironment(env, mode);
  return {
    plugins: [environmentPlugin(environment), vue()],
    resolve: {
      dedupe: ["vue", "@element-plus/icons-vue"],
      alias: {
        "@": fileURLToPath(new URL("./src", import.meta.url)),
      },
    },
    server: {
      host: "127.0.0.1",
      port: 5173,
      strictPort: true,
      proxy: {
        "/api/admin/logs/client": {
          target: env.VITE_ADMIN_API_BASE_URL || "http://127.0.0.1:8005",
          changeOrigin: env.VITE_PRESERVE_API_HOST !== "true",
        },
        "/api/canvas": {
          target: env.VITE_CANVAS_API_BASE_URL || "http://127.0.0.1:8002",
          changeOrigin: env.VITE_PRESERVE_API_HOST !== "true",
        },
        "/api": {
          target: env.VITE_API_BASE_URL || "http://127.0.0.1:8001",
          changeOrigin: env.VITE_PRESERVE_API_HOST !== "true",
        },
      },
    },
  };
});
