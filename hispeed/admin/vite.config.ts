import adminFixtures from "./src/mocks/admin-fixtures.json" with { type: "json" };
import { environmentPlugin } from "../packages/frontend-sdk/src/vite-environment.js";
import { scopedLocales } from "../packages/frontend-sdk/src/vite-locales.js";
import { defineConfig, loadEnv } from "vite";
import { resolveFrontendEnvironment } from "../packages/frontend-sdk/src/environment.js";
import vue from "@vitejs/plugin-vue";

export default defineConfig(({ mode }) => {
  const env = { ...loadEnv(mode, process.cwd(), ""), ...process.env };
  const environment = resolveFrontendEnvironment(env, mode);
  return {
    base: env.VITE_HISPEED_ADMIN_BASE || "/",
    plugins: [environmentPlugin(environment, adminFixtures), scopedLocales(), vue()],
    server: {
      host: "127.0.0.1",
      port: 18577,
      strictPort: true,
      proxy: {
        // Keep the development routing consistent with the production nginx
        // config: admin APIs belong to the admin hidata_backend, while session APIs
        // (login/refresh/logout) are provided by the main hidata_backend.
        "/api/admin": {
          target: env.VITE_ADMIN_API_BASE_URL || "http://127.0.0.1:18542",
          changeOrigin: true,
        },
        "/api": {
          target: env.VITE_API_BASE_URL || "http://127.0.0.1:18541",
          changeOrigin: true,
        },
      },
    },
  };
});
