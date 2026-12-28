import { defineConfig, loadEnv } from "vite";
import vue from "@vitejs/plugin-vue";
import { customerMessages, customerPrivacyLocales } from "./tooling/customerPrivacyLocales.ts";
import { scopedLocales } from "../packages/frontend-sdk/src/vite-locales.js";
import { fileURLToPath, URL } from "node:url";
export default defineConfig(({ mode }) => {
  const env = { ...loadEnv(mode, process.cwd(), ""), ...process.env };
  return {
    plugins: [scopedLocales(customerMessages), customerPrivacyLocales(), vue()],
    resolve: { dedupe: ["vue"], alias: { "@": fileURLToPath(new URL("./src", import.meta.url)) } },
    server: { host: "127.0.0.1", port: 18573, strictPort: true, proxy: {
      "/api": { target: env.VITE_API_BASE_URL || "http://127.0.0.1:18541", changeOrigin: true },
    } },
  };
});
