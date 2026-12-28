import { createApp } from "vue";
import { installFrontendLocalization } from "@hidata/frontend-sdk/localization";
import App from "./App.vue";
import router from "./router";
import "element-plus/theme-chalk/base.css";
installFrontendLocalization();
createApp(App).use(router).mount("#app");
