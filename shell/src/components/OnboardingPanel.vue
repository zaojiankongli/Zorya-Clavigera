<script setup lang="ts">
import { computed, ref } from "vue";
import { ArrowRight, LockKeyhole } from "@lucide/vue";
import type { Onboarding } from "../composables/useCompanion";
import type { SendFn } from "./SettingsPanel.vue";
import { errorSentence } from "../lib/userFacingError";
const props = defineProps<{ onboarding: Onboarding; send: SendFn }>();
const mode = ref("convenience"), password = ref(""), nickname = ref(""), error = ref("");
const busy = ref(false);
const step = computed(() => props.onboarding.state === "install_ready" ? 1 : props.onboarding.state === "vault_ready" ? 2 : 3);
async function next(skip = false) {
  busy.value = true; error.value = "";
  try {
    if (step.value === 1) await props.send("onboarding.set_vault", { mode: mode.value, ...(mode.value === "privacy" ? { password: password.value } : {}) });
    else if (step.value === 2) {
      await props.send(skip ? "onboarding.skip_nickname" : "onboarding.set_nickname", skip ? {} : { nickname: nickname.value });
      // 跳过昵称也要确认能力：少了这一步状态停在 vault_ready，面板会一直停在第 2 步，
      // 「跳过」看起来什么都没发生。
      await props.send("onboarding.ack_capabilities");
    } else await props.send("onboarding.complete");
  } catch (e) { error.value = errorSentence(e); } finally { busy.value = false; }
}
</script>
<template>
  <div class="onboarding-backdrop">
    <section class="onboarding-dialog" role="dialog" aria-modal="true" aria-label="初次见面">
      <span class="eyebrow">初次见面 · {{ step }} / 3</span>
      <template v-if="step === 1">
        <LockKeyhole :size="28" class="onboarding-symbol" />
        <h2>把我们的故事留在这里</h2>
        <label class="choice"><input v-model="mode" type="radio" value="convenience" /><span><strong>便捷模式</strong><small>跟随当前 Windows 账户解锁</small></span></label>
        <label class="choice"><input v-model="mode" type="radio" value="privacy" /><span><strong>隐私锁定</strong><small>使用独立密码，遗失后无法恢复</small></span></label>
        <input v-if="mode === 'privacy'" v-model="password" type="password" autocomplete="new-password" placeholder="设置隐私密码" />
        <button class="primary" :disabled="busy || (mode === 'privacy' && !password)" @click="next()">创建保险库 <ArrowRight :size="16" /></button>
      </template>
      <template v-else-if="step === 2">
        <h2>希望我怎么称呼你？</h2>
        <input v-model="nickname" maxlength="64" placeholder="例如：阿策" @keydown.enter="nickname.trim() && next()" />
        <div class="row"><button class="primary" :disabled="busy || !nickname.trim()" @click="next()">保存 <ArrowRight :size="16" /></button><button class="ghost" :disabled="busy" @click="next(true)">跳过</button></div>
      </template>
      <template v-else>
        <h2>你好，我是早空</h2>
        <dl class="setup-facts"><div><dt>对话服务</dt><dd>{{ onboarding.providers.chat === 'unconfigured' ? '未配置' : onboarding.providers.chat || '未配置' }}</dd></div><div><dt>数据位置</dt><dd>本机</dd></div><div><dt>渠道</dt><dd>未连接</dd></div></dl>
        <button class="primary" :disabled="busy" @click="next()">完成引导 <ArrowRight :size="16" /></button>
      </template>
      <p v-if="error" class="error" role="alert">{{ error }}</p>
    </section>
  </div>
</template>
<style scoped>
.onboarding-backdrop { position: fixed; inset: 0; z-index: 20; display: grid; place-items: center; padding: 20px; background: var(--scrim); backdrop-filter: blur(6px); }
.onboarding-dialog { width: min(390px, 100%); box-sizing: border-box; background: var(--surface-raised); border: 1px solid var(--line-soft); border-radius: 18px; padding: 30px; box-shadow: var(--shadow-3); animation: rise-in var(--dur-slow) var(--ease-out) both; }
h2 { font-family: var(--font-display); font-size: 22px; font-weight: 500; letter-spacing: 1px; margin: 22px 0; line-height: 1.5; }
.onboarding-symbol { display: block; color: var(--accent); margin-top: 22px; }
.primary { margin-top: 20px; }
.setup-facts div { display: flex; justify-content: space-between; font-size: 13px; padding: 12px 0; border-bottom: 1px solid var(--line-soft); }
dd { margin: 0; }
</style>
