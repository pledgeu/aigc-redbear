import { installEnvironmentNotice } from "@hidata/frontend-sdk/environment";
import { resolveFrontendEnvironment } from "@hidata/frontend-sdk/environment";
import { createApp } from "vue";
import {
  createFrontendLogger,
  installBrowserLogging,
  setActiveLogger,
} from "@hidata/frontend-sdk/logger";
import "./styles/admin.css";
import App from "./App.vue";
import router from "./router";
import { installFrontendLocalization } from "@hidata/frontend-sdk/localization";

const frontendEnvironment = resolveFrontendEnvironment(
  import.meta.env,
  import.meta.env.MODE,
);

installEnvironmentNotice(frontendEnvironment);
installFrontendLocalization();

const clientLogEndpoint =
  (import.meta.env.VITE_CLIENT_LOG_ENDPOINT as string | undefined) ||
  (import.meta.env.DEV ? "http://127.0.0.1:8005/api/admin/logs/client" : "");
const logger = setActiveLogger(
  createFrontendLogger({
    serviceName: "hidata_manage_frontend",
    environment: frontendEnvironment.environment,
    minLevel: import.meta.env.DEV ? "debug" : "info",
    uploadUrl: clientLogEndpoint,
    uploadEnabled:
      !frontendEnvironment.mockEnabled && Boolean(clientLogEndpoint),
  }),
);
installBrowserLogging(logger);

// AdminLogs uses native controls and standalone icon components only. Loading
// the complete Element Plus plugin added nearly 1 MB of JavaScript and 350 KB
// of CSS to every Admin visit without rendering a single Element Plus widget.
createApp(App).use(router).mount("#app");
