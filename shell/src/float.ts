import { createApp } from "vue";
import FloatApp from "./FloatApp.vue";
import "./theme.css";
// The float window paints on a transparent surface; the document reset for that
// lives in its own global stylesheet now that FloatApp.vue is scoped.
import "./float.css";
import { useAppearance } from "./composables/useAppearance";

useAppearance();
createApp(FloatApp).mount("#app");
