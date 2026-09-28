<script setup lang="ts">
import { onMounted, ref } from "vue";
import { invoke, isTauri } from "@tauri-apps/api/core";
import { Save } from "@lucide/vue";

// Provider settings the user fills in the app. They are persisted to a local
// JSON file under the data root and injected as env vars into Core at spawn —
// the same trust level as the user exporting the variables themselves. Keys
// never enter SQLite or IPC payloads.
const props = defineProps<{ restart: () => Promise<void> | void }>();

const loading = ref(true);
const unavailable = ref(false);
const saving = ref(false);
const notice = ref("");
const error = ref("");
const showKeys = ref(false);

const modelProfile = ref("offline-v1");
const openaiBaseUrl = ref("");
const openaiModel = ref("");
const openaiKey = ref("");
const voiceProfile = ref("disabled");
const mimoKey = ref("");
const mimoVoice = ref("");
const embeddingBaseUrl = ref("");
const embeddingModel = ref("");
const embeddingApiKey = ref("");

function fill(config: Record<string, string>) {
  modelProfile.value = config.SORA_MODEL_PROFILE || "offline-v1";
  openaiBaseUrl.value = config.SORA_OPENAI_BASE_URL || "";
  openaiModel.value = config.SORA_OPENAI_MODEL || "";
  openaiKey.value = config.SORA_OPENAI_API_KEY || "";
  voiceProfile.value = config.SORA_VOICE_PROFILE || "disabled";
  mimoKey.value = config.SORA_MIMO_API_KEY || "";
  mimoVoice.value = config.SORA_MIMO_TTS_VOICE || "";
  embeddingBaseUrl.value = config.SORA_EMBEDDING_BASE_URL || "";
  embeddingModel.value = config.SORA_EMBEDDING_MODEL || "";
  embeddingApiKey.value = config.SORA_EMBEDDING_API_KEY || "";
}

async function load() {
  if (!isTauri()) { unavailable.value = true; loading.value = false; return; }
  try {
    fill(await invoke<Record<string, string>>("provider_config_get"));
  } catch (e) {
    error.value = String(e);
  } finally {
    loading.value = false;
  }
}

async function save() {
  if (saving.value) return;
  saving.value = true; error.value = ""; notice.value = "";
  try {
    const payload: Record<string, string> = {};
    const set = (key: string, value: string) => {
      const trimmed = value.trim();
      if (trimmed) payload[key] = trimmed;
    };
    set("SORA_MODEL_PROFILE", modelProfile.value);
    set("SORA_OPENAI_BASE_URL", openaiBaseUrl.value);
    set("SORA_OPENAI_MODEL", openaiModel.value);
    set("SORA_OPENAI_API_KEY", openaiKey.value);
    set("SORA_VOICE_PROFILE", voiceProfile.value);
    set("SORA_MIMO_API_KEY", mimoKey.value);
    set("SORA_MIMO_TTS_VOICE", mimoVoice.value);
    set("SORA_EMBEDDING_BASE_URL", embeddingBaseUrl.value);
    set("SORA_EMBEDDING_MODEL", embeddingModel.value);
    set("SORA_EMBEDDING_API_KEY", embeddingApiKey.value);
    await invoke("provider_config_set", { config: payload });
    await props.restart();
    await load();
    notice.value = "已保存并重启 Core，新配置已生效。";
  } catch (e) {
    error.value = String(e);
  } finally {
    saving.value = false;
  }
}

onMounted(load);
</script>
<template>
  <section class="settings-section">
    <div class="section-heading">
      <h3>自定义 Provider 配置</h3>
      <label class="muted show-keys"><input v-model="showKeys" type="checkbox" /> 显示密钥明文</label>
    </div>
    <p class="muted">
      配置只保存在本机（数据目录下 <code>config/provider-env.json</code>），保存后重启 Core
      时作为环境变量注入。密钥以 Windows DPAPI（当前用户）加密存储，不进数据库、不进日志、
      不再放注册表。网关和语音配好即用，无需手动设系统环境变量。
    </p>
    <template v-if="unavailable">
      <p class="muted">请在桌面应用内配置（浏览器预览不加载本机配置）。</p>
    </template>
    <template v-else-if="!loading">
      <div class="provider-block">
        <h4>对话模型</h4>
        <label class="field"><span>档位</span>
          <select v-model="modelProfile" aria-label="对话模型档位">
            <option value="offline-v1">离线（不联网，零 Provider）</option>
            <option value="openai-compatible-default">OpenAI 兼容网关</option>
          </select>
        </label>
        <template v-if="modelProfile === 'openai-compatible-default'">
          <label class="field"><span>网关地址</span><input v-model="openaiBaseUrl" type="text" placeholder="https://api.openai.com/v1（或任意兼容网关）" autocomplete="off" /></label>
          <label class="field"><span>模型名</span><input v-model="openaiModel" type="text" placeholder="gpt-4o-mini / 网关上的模型名" autocomplete="off" /></label>
          <label class="field"><span>API Key</span><input v-model="openaiKey" :type="showKeys ? 'text' : 'password'" placeholder="网关密钥" autocomplete="off" /></label>
        </template>
      </div>
      <div class="provider-block">
        <h4>语音 / TTS</h4>
        <label class="field"><span>档位</span>
          <select v-model="voiceProfile" aria-label="语音档位">
            <option value="disabled">关闭语音</option>
            <option value="mimo-tts-template">MiMo TTS（回复后自动朗读）</option>
          </select>
        </label>
        <template v-if="voiceProfile === 'mimo-tts-template'">
          <label class="field"><span>MiMo API Key</span><input v-model="mimoKey" :type="showKeys ? 'text' : 'password'" placeholder="MiMo 平台密钥" autocomplete="off" /></label>
          <label class="field"><span>音色（可选）</span><input v-model="mimoVoice" type="text" placeholder="默认：冰糖" autocomplete="off" /></label>
        </template>
      </div>
      <div class="provider-block">
        <h4>记忆向量检索（可选）</h4>
        <p class="muted">三项都填写才启用；留空即保持关闭。</p>
        <label class="field"><span>Embedding 地址</span><input v-model="embeddingBaseUrl" type="text" placeholder="https://api.example.com/v1" autocomplete="off" /></label>
        <label class="field"><span>Embedding 模型</span><input v-model="embeddingModel" type="text" placeholder="embedding 模型名" autocomplete="off" /></label>
        <label class="field"><span>API Key</span><input v-model="embeddingApiKey" :type="showKeys ? 'text' : 'password'" placeholder="embedding 密钥" autocomplete="off" /></label>
      </div>
      <div class="row save-row">
        <button type="button" class="save-button" :disabled="saving" @click="save"><Save :size="15" /> {{ saving ? "保存并重启中…" : "保存并重启 Core" }}</button>
        <span v-if="notice" class="muted">{{ notice }}</span>
      </div>
      <p v-if="error" class="error">{{ error }}</p>
    </template>
    <p v-else class="muted">读取本机配置中…</p>
  </section>
</template>
<style scoped>
.provider-block { margin: 14px 0 4px; }
.provider-block h4 { font-size: 13px; margin: 0 0 8px; color: #406e59; }
.field { display: grid; grid-template-columns: 110px minmax(0, 1fr); gap: 10px; align-items: center; margin: 8px 0; font-size: 13px; }
.field span { color: var(--muted); }
.show-keys { display: inline-flex; align-items: center; gap: 6px; font-size: 12px; }
.show-keys input { width: auto; }
.save-button { display: inline-flex; align-items: center; gap: 6px; }
.error { color: #9b515e; font-size: 12px; }
</style>
