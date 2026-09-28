import { createApp } from "vue";
import FloatApp from "./FloatApp.vue";
import "./theme.css";
import { useAppearance } from "./composables/useAppearance";

useAppearance();
createApp(FloatApp).mount("#app");
