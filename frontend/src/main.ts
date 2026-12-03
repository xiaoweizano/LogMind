import { createPinia } from "pinia";
import { createApp } from "vue";
import App from "./App.vue";
import router from "./router";
import "./styles/main.css";

// Element Plus 组件经 unplugin-vue-components 按需引入（含样式）；
// ElMessage/ElMessageBox 等函数式组件仍需手动引入样式。
import "element-plus/es/components/message/style/css";
import "element-plus/es/components/message-box/style/css";

createApp(App).use(createPinia()).use(router).mount("#app");
