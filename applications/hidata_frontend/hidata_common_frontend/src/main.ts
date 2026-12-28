import { installEnvironmentNotice } from "@hidata/frontend-sdk/environment";
import { frontendEnvironment } from "@/shared/config/runtime";
import { createApp } from "vue";
import {
  createFrontendLogger,
  installBrowserLogging,
  setActiveLogger,
} from "@hidata/frontend-sdk/logger";
import App from "@/app/App.vue";
import router from "@/app/router";
import "element-plus/dist/index.css";
import { installFrontendLocalization } from "@hidata/frontend-sdk/localization";

installEnvironmentNotice(frontendEnvironment);
installFrontendLocalization();

const clientLogEndpoint =
  (import.meta.env.VITE_CLIENT_LOG_ENDPOINT as string | undefined) ||
  (import.meta.env.DEV ? "http://127.0.0.1:8005/api/admin/logs/client" : "");
const logger = setActiveLogger(
  createFrontendLogger({
    serviceName: "hidata_common_frontend",
    environment: frontendEnvironment.environment,
    minLevel: import.meta.env.DEV ? "debug" : "info",
    uploadUrl: clientLogEndpoint,
    uploadEnabled:
      !frontendEnvironment.mockEnabled && Boolean(clientLogEndpoint),
  }),
);
installBrowserLogging(logger);

createApp(App).use(router).mount("#app");
