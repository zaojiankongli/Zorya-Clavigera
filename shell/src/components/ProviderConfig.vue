<script setup lang="ts">
import { computed, ref, watch } from "vue";
import { invoke, isTauri } from "@tauri-apps/api/core";
import { Save } from "@lucide/vue";
import { describeTechnicalFailure } from "../lib/userFacingError";

// Provider settings the user fills in the app. They are persisted to a local
// JSON file under the data root and injected as env vars into Core at spawn —
// the same trust level as the user exporting the variables themselves. Keys
// never enter SQLite or IPC payloads.
//
// Save is MERGE semantics (model-face-routing D2): the payload below
// overwrites same-name keys and never deletes anything, so hand-edited keys
// (realtime/ASR/budget) survive a settings-page save untouched.
const props = defineProps<{
  restart: () => Promise<void> | void;
  visible: boolean;
}>();

const loading = ref(true);
const unavailable = ref(false);
const saving = ref(false);
const notice = ref("");
const error = ref("");
const showKeys = ref(false);

// --- 发言权槽（speaker）：profile 一挑一，互斥替换 ---
const modelProfile = ref("offline-v1");
const openaiBaseUrl = ref("");
const openaiModel = ref("");
const openaiKey = ref("");
const omniBaseUrl = ref("");
const omniModel = ref("");
const omniKey = ref("");
const omniVoice = ref("");

// --- 语音出口槽（voice_out）：链式 TTS ---
const voiceProfile = ref("disabled");
const mimoKey = ref("");
const mimoVoice = ref("");

// --- 通话槽（call）：Omni Realtime（本页只展示状态，键由文件/env 管理） ---

// --- 感知槽（perceive）：ASR（同上） ---

// --- 外部渠道（qq-official-adapter）：QQ 官方机器人凭据 ---
const qqAppId = ref("");
const qqAppSecret = ref("");
const qqAllowedSenders = ref("");
// One-time openid discovery window. Off by default; only ever meaningful with an
// EMPTY allowed-senders list, and the Core ignores it if that list is filled in.
const qqPairing = ref(false);

// --- 记忆向量（embedding，独立） ---
const embeddingBaseUrl = ref("");
const embeddingModel = ref("");
const embeddingApiKey = ref("");

function fill(config: Record<string, string>) {
  modelProfile.value = config.SORA_MODEL_PROFILE || "offline-v1";
  openaiBaseUrl.value = config.SORA_OPENAI_BASE_URL || "";
  openaiModel.value = config.SORA_OPENAI_MODEL || "";
  openaiKey.value = config.SORA_OPENAI_API_KEY || "";
  omniBaseUrl.value = config.SORA_OMNI_BASE_URL || "";
  omniModel.value = config.SORA_OMNI_MODEL || "";
  omniKey.value = config.SORA_OMNI_API_KEY || "";
  omniVoice.value = config.SORA_OMNI_VOICE || "";
  voiceProfile.value = config.SORA_VOICE_PROFILE || "disabled";
  mimoKey.value = config.SORA_MIMO_API_KEY || "";
  mimoVoice.value = config.SORA_MIMO_TTS_VOICE || "";
  embeddingBaseUrl.value = config.SORA_EMBEDDING_BASE_URL || "";
  embeddingModel.value = config.SORA_EMBEDDING_MODEL || "";
  embeddingApiKey.value = config.SORA_EMBEDDING_API_KEY || "";
  qqAppId.value = config.SORA_QQ_APP_ID || "";
  qqAppSecret.value = config.SORA_QQ_APP_SECRET || "";
  qqAllowedSenders.value = config.SORA_QQ_ALLOWED_SENDERS || "";
  qqPairing.value = ["1", "true", "yes", "on"].includes((config.SORA_QQ_PAIRING || "").trim().toLowerCase());
}

async function load() {
  if (!isTauri()) { unavailable.value = true; loading.value = false; return; }
  try {
    fill(await invoke<Record<string, string>>("provider_config_get"));
  } catch (e) {
    error.value = describeTechnicalFailure("Provider 配置读取失败", e);
  } finally {
    loading.value = false;
  }
}

// Speaker-slot hint: the switch decides which keyed face actually routes;
// the other side's keys sit idle this boot — say so instead of leaving the
// user to discover it from silence (model-face-routing §2.5).
const speakerHint = computed(() => {
  if (modelProfile.value === "openai-compatible-default") {
    return omniKey.value ? "Omni 语音对话已配置但当前档位不使用（发言权属于文本网关）。" : "";
  }
  if (modelProfile.value === "omni-compatible") {
    return "本档位由 Omni 语音模型接管回复：回复自带语音；文本网关配置闲置，链式朗读不会触发。";
  }
  return "";
});

const ttsHint = computed(() => {
  if (voiceProfile.value !== "mimo-tts-template") return "";
  return modelProfile.value === "omni-compatible"
    ? "当前对话档位回复自带语音，链式朗读只在手动播放时用到。"
    : "";
});

async function save() {
  if (saving.value) return;
  saving.value = true; error.value = ""; notice.value = "";
  try {
    // Owned fields send an EXPLICIT empty string to delete (the merge layer
    // treats "" as remove): without this, clearing a field and saving would
    // silently resurrect the old value on the next load -- merge semantics
    // must not turn "visible field, empty input" into "keep forever".
    // Switches (profiles) always send their real value; empty never applies.
    const payload: Record<string, string> = {};
    const set = (key: string, value: string) => {
      const trimmed = value.trim();
      if (trimmed) payload[key] = trimmed;
      else payload[key] = "";
    };
    set("SORA_MODEL_PROFILE", modelProfile.value);
    set("SORA_OPENAI_BASE_URL", openaiBaseUrl.value);
    set("SORA_OPENAI_MODEL", openaiModel.value);
    set("SORA_OPENAI_API_KEY", openaiKey.value);
    set("SORA_OMNI_BASE_URL", omniBaseUrl.value);
    set("SORA_OMNI_MODEL", omniModel.value);
    set("SORA_OMNI_API_KEY", omniKey.value);
    set("SORA_OMNI_VOICE", omniVoice.value);
    set("SORA_VOICE_PROFILE", voiceProfile.value);
    set("SORA_MIMO_API_KEY", mimoKey.value);
    set("SORA_MIMO_TTS_VOICE", mimoVoice.value);
    set("SORA_EMBEDDING_BASE_URL", embeddingBaseUrl.value);
    set("SORA_EMBEDDING_MODEL", embeddingModel.value);
    set("SORA_EMBEDDING_API_KEY", embeddingApiKey.value);
    // QQ official-bot adapter. Empty app id/secret means "not configured": the
    // adapter opens no outbound connection at all, so clearing these is a
    // supported way to turn the channel off, not a broken half-config.
    set("SORA_QQ_APP_ID", qqAppId.value);
    set("SORA_QQ_APP_SECRET", qqAppSecret.value);
    set("SORA_QQ_ALLOWED_SENDERS", qqAllowedSenders.value);
    // The pairing switch always sends its real value: "" is the explicit
    // "delete this key" that the merge layer treats as remove, which is exactly
    // what "window closed" means on disk.
    set("SORA_QQ_PAIRING", qqPairing.value ? "1" : "");
    await invoke("provider_config_set", { config: payload });
    await props.restart();
    await load();
    notice.value = "已保存并重启 Core，新配置已生效。";
  } catch (e) {
    error.value = describeTechnicalFailure("Provider 配置没能保存", e);
  } finally {
    saving.value = false;
  }
}

// This component mounts with the settings view, but the "模型与声音" block sits
// behind v-show — so loading on mount would invoke provider_config_get (and
// DPAPI-decrypt every key) as soon as Settings was opened, even while the user
// stayed on the appearance tab. Load on the first reveal instead, and exactly
// once: re-loading on a later tab switch would discard unsaved drafts.
let loaded = false;
watch(
  () => props.visible,
  (visible) => {
    if (!visible || loaded) return;
    loaded = true;
    void load();
  },
  { immediate: true },
);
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
      不再放注册表。本页字段清空后保存即删除该键；不在本页编辑的键（如通话/转写/预算）
      不会被改动。
    </p>
    <template v-if="unavailable">
      <p class="muted">请在桌面应用内配置（浏览器预览不加载本机配置）。</p>
    </template>
    <template v-else-if="!loading">
      <div class="provider-block">
        <h4>对话模型（发言权 · 三选一）</h4>
        <p class="muted slot-note">同一时间只有一个模型回复；换档位即换模型，其他两个自动闲置。</p>
        <label class="field"><span>档位</span>
          <select v-model="modelProfile" aria-label="对话模型档位">
            <option value="offline-v1">离线（不联网，零 Provider）</option>
            <option value="openai-compatible-default">文本 · OpenAI 兼容网关</option>
            <option value="omni-compatible">语音 · Omni 语音对话（回复自带语音）</option>
          </select>
        </label>
        <template v-if="modelProfile === 'openai-compatible-default'">
          <label class="field"><span>网关地址</span><input v-model="openaiBaseUrl" type="text" placeholder="https://api.openai.com/v1（或任意兼容网关）" autocomplete="off" /></label>
          <label class="field"><span>模型名</span><input v-model="openaiModel" type="text" placeholder="gpt-4o-mini / 网关上的模型名" autocomplete="off" /></label>
          <label class="field"><span>API Key</span><input v-model="openaiKey" :type="showKeys ? 'text' : 'password'" placeholder="网关密钥" autocomplete="off" /></label>
        </template>
        <template v-else-if="modelProfile === 'omni-compatible'">
          <label class="field"><span>网关地址</span><input v-model="omniBaseUrl" type="text" placeholder="https://dashscope.aliyuncs.com/compatible-mode/v1" autocomplete="off" /></label>
          <label class="field"><span>模型名</span><input v-model="omniModel" type="text" placeholder="qwen-omni-turbo / 网关上的模型名" autocomplete="off" /></label>
          <label class="field"><span>API Key</span><input v-model="omniKey" :type="showKeys ? 'text' : 'password'" placeholder="网关密钥" autocomplete="off" /></label>
          <label class="field"><span>音色（可选）</span><input v-model="omniVoice" type="text" placeholder="默认：alloy" autocomplete="off" /></label>
        </template>
        <p v-if="speakerHint" class="muted hint">{{ speakerHint }}</p>
      </div>
      <div class="provider-block">
        <h4>链式朗读（TTS · 可与文本档位叠加）</h4>
        <label class="field"><span>档位</span>
          <select v-model="voiceProfile" aria-label="语音档位">
            <option value="disabled">关闭朗读</option>
            <option value="mimo-tts-template">MiMo TTS（回复后自动朗读）</option>
          </select>
        </label>
        <template v-if="voiceProfile === 'mimo-tts-template'">
          <label class="field"><span>MiMo API Key</span><input v-model="mimoKey" :type="showKeys ? 'text' : 'password'" placeholder="MiMo 平台密钥" autocomplete="off" /></label>
          <label class="field"><span>音色（可选）</span><input v-model="mimoVoice" type="text" placeholder="默认：冰糖" autocomplete="off" /></label>
        </template>
        <p v-if="ttsHint" class="muted hint">{{ ttsHint }}</p>
      </div>
      <div class="provider-block">
        <h4>实时通话 / 语音转写（进阶）</h4>
        <p class="muted">
          Omni Realtime 通话（WS 全双工）与按键说话转写（ASR）不在本页编辑：
          在 <code>config/provider-env.json</code> 配 <code>SORA_OMNI_REALTIME_*</code> /
          <code>SORA_ASR_*</code>（密钥建议经 DPAPI 加密），保存本页设置不会动它们。
        </p>
      </div>
      <div class="provider-block">
        <h4>外部渠道：QQ 官方机器人（可选）</h4>
        <p class="muted">
          留空即关闭：不建立任何出站连接，<code>native_adapters</code> 也不会列出
          <code>qq</code>。凭据按 DPAPI 加密落盘，不进日志与状态载荷。
          保存后重启 Core 生效。<strong>真实 QQ 收发尚未验收</strong>，需用你自己的机器人凭据联调。
        </p>
        <label class="field"><span>机器人 AppID</span><input v-model="qqAppId" type="text" placeholder="QQ 开放平台机器人 AppID" autocomplete="off" /></label>
        <label class="field"><span>AppSecret</span><input v-model="qqAppSecret" :type="showKeys ? 'text' : 'password'" placeholder="机器人 AppSecret" autocomplete="off" /></label>
        <label class="field"><span>允许的发送者</span><input v-model="qqAllowedSenders" type="text" placeholder='JSON 数组，如 ["openid"]；留空则用本地网关的 qq 绑定' autocomplete="off" /></label>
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
.slot-note { margin: 0 0 6px; font-size: 12px; }
.hint { margin: 6px 0 0; font-size: 12px; }
</style>
