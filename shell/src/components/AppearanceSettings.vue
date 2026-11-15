<script setup lang="ts">
import { ref, useId } from "vue";
import { useAppearance } from "../composables/useAppearance";
import { LIVE2D_MODELS } from "../avatar/soullinkProfile";
import type { SendFn } from "./SettingsPanel.vue";
import { errorSentence } from "../lib/userFacingError";

// P-152: her emotion / expression / motion come from Core (ADR: the shell only
// renders the semantic Presentation). Nothing in the shell ever reset them, so an
// interrupted run or a motion that never finished could leave her stuck in a pose
// with no way back short of restarting Core. presentation.reset existed with no
// caller; this is the recovery affordance. It is deliberately separate from the
// theme/scene chooser: those are the app look, this is HER posture.
const props = defineProps<{ send: SendFn; authed: boolean }>();

const resetBusy = ref(false);
const resetNotice = ref("");
const resetError = ref("");

async function resetPresentation() {
  if (!props.authed || resetBusy.value) return;
  resetBusy.value = true;
  resetNotice.value = "";
  resetError.value = "";
  try {
    await props.send("presentation.reset", {}, ["presentation.state"]);
    resetNotice.value = "她回到默认姿态了。";
  } catch (cause) {
    // Core's refusal is the sentence the person needs; nothing is retried here.
    resetError.value = errorSentence(cause);
  } finally {
    resetBusy.value = false;
  }
}

const { theme, scene, portrait, live2dModel, setTheme, setScene, setPortrait, setLive2dModel } = useAppearance();
const id = useId();
</script>

<template>
  <section class="appearance-settings" :aria-labelledby="`${id}-title`">
    <header class="appearance-header">
      <span class="appearance-badge" aria-hidden="true"></span>
      <div>
        <p class="appearance-eyebrow">APPEARANCE · 外观</p>
        <h2 :id="`${id}-title`" class="appearance-title">给日常，添一点虹彩</h2>
        <p class="appearance-intro">选择喜欢的色彩与画面，让陪伴以你喜欢的样子出现。</p>
      </div>
    </header>

    <!-- Her posture is Core's, not a theme: reset is a recovery, not a style. -->
    <section class="appearance-posture" data-testid="presentation-reset-section">
      <h3 class="appearance-legend">她的姿态</h3>
      <p class="appearance-note">
        她的表情与动作来自本机的早空。如果她卡在某个姿态里（比如一句话说到一半），
        可以让她回到默认的样子；这不会改变她的外观、记忆或情绪记录。
      </p>
      <div class="row">
        <button
          type="button"
          data-testid="presentation-reset"
          :disabled="resetBusy || !authed"
          @click="resetPresentation()"
        >让她回到默认姿态</button>
        <span v-if="resetNotice" class="muted" data-testid="presentation-reset-notice">{{ resetNotice }}</span>
      </div>
      <p v-if="resetError" class="appearance-note" role="alert" data-testid="presentation-reset-error">{{ resetError }}</p>
    </section>

    <fieldset class="appearance-fieldset" :aria-describedby="`${id}-identity-note`">
      <legend class="appearance-legend">界面皮肤</legend>
      <div class="appearance-grid">
        <label class="appearance-card" :class="{ 'is-selected': theme === 'anna' }">
          <input
            class="appearance-radio" type="radio" :name="`${id}-theme`" value="anna"
            aria-label="八奈见皮肤" :checked="theme === 'anna'" @change="setTheme('anna')"
          />
          <span class="appearance-preview appearance-preview-anna" aria-hidden="true">
            <span class="appearance-preview-tag">虹彩蓝紫 / 薄荷点缀</span>
          </span>
          <span class="appearance-card-copy">
            <span class="appearance-card-heading">八奈见 <span class="appearance-chip">蓝紫 · 樱粉</span></span>
            <span class="appearance-description">虹彩蓝紫与樱花粉，点缀一抹清新的薄荷绿。</span>
          </span>
        </label>
        <label class="appearance-card" :class="{ 'is-selected': theme === 'sora' }">
          <input
            class="appearance-radio" type="radio" :name="`${id}-theme`" value="sora"
            aria-label="Sora 原有皮肤" :checked="theme === 'sora'" @change="setTheme('sora')"
          />
          <span class="appearance-preview appearance-preview-sora" aria-hidden="true">
            <span class="appearance-sora-mark">Sora<span>早空 · 原有外观</span></span>
          </span>
          <span class="appearance-card-copy">
            <span class="appearance-card-heading">Sora <span class="appearance-chip">经典</span></span>
            <span class="appearance-description">回到熟悉的早空界面，保留原有风格。</span>
          </span>
        </label>
      </div>
    </fieldset>

    <p class="appearance-preview-note">预览使用正式 SVG 素材，呈现主题配色与装饰。</p>

    <p :id="`${id}-identity-note`" class="appearance-note">
      皮肤仅改变界面色彩与装饰，角色的记忆、情绪与关系记录保持不变。
    </p>

    <div v-if="theme === 'anna'" class="appearance-anna-options">
      <fieldset class="appearance-fieldset">
        <legend class="appearance-legend">八奈见场景</legend>
        <div class="appearance-grid">
          <label class="appearance-card appearance-scene" :class="{ 'is-selected': scene === 'iridescent' }">
            <input
              class="appearance-radio" type="radio" :name="`${id}-scene`" value="iridescent"
              aria-label="虹彩日常场景" :checked="scene === 'iridescent'" @change="setScene('iridescent')"
            />
            <span class="appearance-preview appearance-preview-iridescent" aria-hidden="true"></span>
            <span class="appearance-card-copy">
              <span class="appearance-card-heading">虹彩日常</span>
              <span class="appearance-description">蓝紫虹彩与柔亮缎带，衬以薄荷绿点缀。</span>
            </span>
          </label>
          <label class="appearance-card appearance-scene" :class="{ 'is-selected': scene === 'sakura' }">
            <input
              class="appearance-radio" type="radio" :name="`${id}-scene`" value="sakura"
              aria-label="樱花小憩场景" :checked="scene === 'sakura'" @change="setScene('sakura')"
            />
            <span class="appearance-preview appearance-preview-sakura" aria-hidden="true"></span>
            <span class="appearance-card-copy">
              <span class="appearance-card-heading">樱花小憩</span>
              <span class="appearance-description">樱花粉与轻盈花伞，映着清新的薄荷绿。</span>
            </span>
          </label>
        </div>
      </fieldset>

      <fieldset class="appearance-fieldset" :aria-describedby="`${id}-portrait-note`">
        <legend class="appearance-legend">主窗口角色画面</legend>
        <div class="appearance-grid">
          <label class="appearance-card appearance-portrait" :class="{ 'is-selected': portrait === 'illustration' }">
            <input
              class="appearance-radio" type="radio" :name="`${id}-portrait`" value="illustration"
              aria-label="主题插画" :checked="portrait === 'illustration'" @change="setPortrait('illustration')"
            />
            <span class="appearance-card-copy">
              <span class="appearance-card-heading">主题插画</span>
              <span class="appearance-description">八奈见静态画面 · 随场景切换</span>
            </span>
          </label>
          <label class="appearance-card appearance-portrait" :class="{ 'is-selected': portrait === 'live2d' }">
            <input
              class="appearance-radio" type="radio" :name="`${id}-portrait`" value="live2d"
              aria-label="原有 Live2D" :checked="portrait === 'live2d'" @change="setPortrait('live2d')"
            />
            <span class="appearance-card-copy">
              <span class="appearance-card-heading">原有 Live2D</span>
              <span class="appearance-description">沿用已有模型</span>
            </span>
          </label>
        </div>
      </fieldset>
      <p :id="`${id}-portrait-note`" class="appearance-note appearance-model-note">
        <strong>关于角色画面</strong>
        八奈见插画为静态主题插画。此选项控制主窗口画面，浮窗使用 Live2D 模型。
      </p>

      <fieldset v-if="portrait === 'live2d'" class="appearance-fieldset" :aria-describedby="`${id}-model-note`">
        <legend class="appearance-legend">Live2D 模型</legend>
        <div class="appearance-grid">
          <label
            v-for="model in LIVE2D_MODELS" :key="model.id"
            class="appearance-card appearance-portrait" :class="{ 'is-selected': live2dModel === model.id }"
          >
            <input
              class="appearance-radio" type="radio" :name="`${id}-model`" :value="model.id"
              :aria-label="model.displayName" :checked="live2dModel === model.id" @change="setLive2dModel(model.id)"
            />
            <span class="appearance-card-copy">
              <span class="appearance-card-heading">{{ model.displayName }}</span>
              <span class="appearance-description">仓库自带测试模型 · {{ model.id }}</span>
            </span>
          </label>
        </div>
      </fieldset>
      <p v-if="portrait === 'live2d'" :id="`${id}-model-note`" class="appearance-note appearance-model-note">
        <strong>关于 Live2D 模型</strong>
        模型文件、动作清单与参数映射都在模型目录的 profile.json 里声明；切换模型会重新加载形象。
      </p>
    </div>

    <p class="appearance-footer">外观偏好保存在此设备；存储可用时，主窗口与浮窗同步皮肤设置。</p>
  </section>
</template>

<style scoped>
.appearance-settings {
  color: var(--ink, #233d62);
  background: var(--surface, #fff);
  border: 1px solid var(--line, #dce4f0);
  border-radius: 22px;
  padding: clamp(18px, 3vw, 30px);
  min-width: 0;
}
.appearance-header { display: flex; align-items: center; gap: 16px; margin-bottom: 26px; }
.appearance-badge {
  flex: 0 0 58px;
  width: 58px;
  height: 58px;
  border: 1px solid var(--line, #dce4f0);
  border-radius: 18px;
  background: url('/themes/anna/iridescent-bow.svg') center / 80% no-repeat, var(--accent-soft, #eaf0fa);
  box-shadow: 4px 4px 0 var(--secondary, #c9a4bd);
}
.appearance-eyebrow {
  margin: 0 0 7px;
  font-size: 10px;
  font-weight: 800;
  letter-spacing: .15em;
  color: var(--accent-strong, #355786);
}
.appearance-title { margin: 0; font-size: 21px; font-weight: 750; line-height: 1.4; }
.appearance-intro, .appearance-footer { color: var(--muted, #64758c); font-size: 12px; line-height: 1.8; }
.appearance-intro { margin: 7px 0 0; }
.appearance-fieldset { border: 0; padding: 0; margin: 0; min-width: 0; }
.appearance-legend { padding: 0; margin-bottom: 12px; font-size: 14px; font-weight: 750; }
.appearance-grid { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 12px; }
.appearance-card {
  position: relative;
  display: flex;
  flex-direction: column;
  min-width: 0;
  overflow: hidden;
  cursor: pointer;
  border: 2px solid var(--line, #dce4f0);
  border-radius: 15px;
  background: var(--surface, #fff);
  transition: border-color .16s ease, box-shadow .16s ease;
}
.appearance-card:hover { border-color: var(--accent, #476faa); }
.appearance-card.is-selected {
  border-color: var(--accent-strong, #355786);
  background: var(--accent-soft, #eaf0fa);
  box-shadow: 0 3px 12px #233d620c;
}
.appearance-card:focus-within { outline: 3px solid var(--accent-strong, #355786); outline-offset: 3px; }
.appearance-radio {
  position: absolute;
  top: 12px;
  right: 12px;
  z-index: 1;
  width: 19px;
  height: 19px;
  margin: 0;
  cursor: pointer;
  accent-color: var(--accent-strong, #355786);
}
.appearance-preview { display: flex; align-items: flex-end; height: 138px; background-color: #eaf0fa; }
/* Preview palettes stay fixed so both themes remain identifiable under either skin. */
.appearance-preview-anna, .appearance-preview-iridescent {
  background:
    url('/themes/anna/clover-sprig.svg') 12% 20% / auto 34% no-repeat,
    url('/themes/anna/iridescent-bow.svg') 72% 35% / auto 70% no-repeat,
    url('/themes/anna/iridescent-ribbon.svg') left bottom / 75% auto no-repeat,
    linear-gradient(125deg, #eaf0ff, #e2dcf5 62%, #e0f1ec);
}
.appearance-preview-tag {
  margin: 12px;
  padding: 5px 9px;
  color: var(--ink, #233d62);
  background: var(--accent-soft, #eaf0fa);
  border-radius: 6px;
  font-size: 10px;
  font-weight: 700;
  letter-spacing: .06em;
}
.appearance-preview-sora {
  align-items: center;
  justify-content: center;
  background: radial-gradient(ellipse at 75% 20%, #e2f3f8 0, transparent 60%), #f0efeb;
}
.appearance-sora-mark { color: #395b6a; font-size: 35px; font-weight: 300; letter-spacing: .08em; }
.appearance-sora-mark > span { display: block; margin-top: 5px; font-size: 10px; letter-spacing: .18em; }
.appearance-card-copy { display: flex; flex-direction: column; gap: 7px; padding: 15px; }
.appearance-card-heading { display: flex; align-items: center; flex-wrap: wrap; gap: 8px; font-size: 14px; font-weight: 750; }
.appearance-chip {
  color: var(--accent-strong, #355786);
  background: var(--surface-soft, #f2f5fc);
  border-radius: 5px;
  padding: 2px 6px;
  font-size: 10px;
  font-weight: 500;
}
.appearance-description { color: var(--muted, #64758c); font-size: 12px; line-height: 1.7; overflow-wrap: anywhere; }
.appearance-preview-note { margin: 10px 0 0; color: var(--muted, #64758c); font-size: 11px; line-height: 1.7; }
.appearance-note {
  margin: 15px 0 23px;
  padding: 12px 14px;
  background: var(--surface-soft, #f2f5fc);
  border-left: 3px solid var(--secondary, #c9a4bd);
  border-radius: 0 9px 9px 0;
  color: var(--muted, #64758c);
  font-size: 12px;
  line-height: 1.85;
}
.appearance-note strong { color: var(--ink, #233d62); font-weight: 650; }
.appearance-anna-options { display: grid; gap: 22px; }
.appearance-scene .appearance-preview { height: 98px; }
.appearance-preview-sakura {
  background:
    url('/themes/anna/clover-sprig.svg') 20% bottom / auto 30% no-repeat,
    url('/themes/anna/sakura-branch.svg') left top / auto 88% no-repeat,
    url('/themes/anna/sakura-parasol.svg') 78% center / auto 85% no-repeat,
    linear-gradient(120deg, #fff3f7, #f3ddea 65%, #e2f2ec);
}
.appearance-portrait .appearance-card-copy { padding-right: 40px; }
.appearance-model-note { margin: -7px 0 0; }
.appearance-model-note strong { display: block; margin-bottom: 3px; }
.appearance-footer { margin: 20px 0 0; padding-top: 14px; border-top: 1px solid var(--line, #dce4f0); }
@media (max-width: 460px) {
  .appearance-grid { grid-template-columns: 1fr; }
  .appearance-header { align-items: flex-start; gap: 12px; }
  .appearance-badge { flex-basis: 42px; width: 42px; height: 42px; border-radius: 12px; }
  .appearance-title { font-size: 18px; }
}
@media (prefers-reduced-motion: reduce) {
  .appearance-card { transition: none; }
}
@media (forced-colors: active) {
  .appearance-card.is-selected { border-color: Highlight; }
  .appearance-card:focus-within { outline-color: Highlight; }
}
</style>



