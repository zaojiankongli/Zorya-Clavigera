<script setup lang="ts">
import { computed, reactive, ref, watch } from "vue";
import { invoke, isTauri } from "@tauri-apps/api/core";
import { Save } from "@lucide/vue";
import { describeTechnicalFailure } from "../lib/userFacingError";
import {
  PROVIDER_ENV_GROUPS,
  PROVIDER_ENV_KEYS,
  PROVIDER_ENV_SWITCH_FALSE,
  PROVIDER_ENV_SWITCH_TRUTHY,
  type ProviderEnvField,
} from "../composables/providerEnvSchema.generated";

// Provider settings the user fills in the app. They are persisted to a local
// JSON file under the data root and injected as env vars into Core at spawn —
// the same trust level as the user exporting the variables themselves. Keys
// never enter SQLite or IPC payloads.
//
// THE FORM IS GENERATED (B1). It used to be hand-written: every visible field
// needed a ``ref``, a line in ``fill()`` and a line in ``save()``, so a field
// added to one and not the others was not an error — the field simply was not
// there, or did not persist. The shape (which fields exist, their labels,
// hints, options and page groups) now comes from
// ``providerEnvSchema.generated.ts``, whose single source is
// ``core/src/sora/provider_env.py``. What stays hand-written is only what a
// declaration cannot know: the slot-dependent hints and the prose.
const props = defineProps<{
  restart: () => Promise<void> | void;
  visible: boolean;
  // 管理端从 bridge 派生读写通道；桌面端不传 backend，仍走 Tauri invoke 路径。
  backend?: { get(): Promise<Record<string, string>>; set(v: Record<string, string>): Promise<unknown> };
}>();

const loading = ref(true);
const unavailable = ref(false);
const saving = ref(false);
const notice = ref("");
const error = ref("");
const showKeys = ref(false);
// 读取成功之前禁止保存：values 只在 load() 成功时被填充。读取失败时表单
// 是全空的，一次保存会把全部声明键写成 ""（合并层读作删除），抹掉手工
// 编辑的配置与密钥。
const loadedOk = ref(false);

/**
 * Every value, keyed by env name. One flat record instead of one ``ref`` per
 * field: a generated form cannot declare named refs at compile time, and a
 * single record also makes the save payload trivially provable as "exactly the
 * keys the declaration lists".
 */
const values = reactive<Record<string, string>>({});

for (const key of PROVIDER_ENV_KEYS) values[key] = "";

const groups = PROVIDER_ENV_GROUPS;

// 槽提示挂在「某个键所在分组」上：分组名由声明单一拥有，这里按字段归属
// 派生，不写字面量——声明里改组名/拆组时提示跟着走，而不是静默消失。
const groupOf = (key: string): string | undefined =>
  groups.find((group) => group.fields.some((field) => field.key === key))?.name;

/**
 * Whether a field's row should be shown, given the values currently on screen.
 *
 * Two properties matter here and both are easy to get wrong:
 *
 *  1. Hiding is PRESENTATION ONLY. ``save()`` iterates every declared field, so
 *     a hidden row still sends its value; switching from the OpenAI profile to
 *     the Omni one and back must not have emptied the gateway keys. The
 *     hand-written form behaved the same way (v-if hid the row, the ref kept
 *     the value, set() still sent it).
 *  2. An unknown/empty value for the controlling field hides the row. That is
 *     the safe direction: a field whose condition names a value the select can
 *     never produce would otherwise be shown forever, or never, with no way to
 *     tell which.
 */
function isVisible(field: ProviderEnvField): boolean {
  const condition = field.visibleWhen;
  if (!condition) return true;
  return condition.values.includes(values[condition.key] ?? "");
}

function visibleFields(group: { fields: ProviderEnvField[] }): ProviderEnvField[] {
  return group.fields.filter(isVisible);
}

function inputType(field: ProviderEnvField): string {
  // The mask is a UI convenience ONLY; the value is DPAPI-encrypted at rest by
  // the Rust side regardless of what this returns.
  if (field.widget === "number") return "number";
  return field.secret && !showKeys.value ? "password" : "text";
}

const SWITCH_TRUTHY = new Set<string>(PROVIDER_ENV_SWITCH_TRUTHY);
// 开关的「关」是写进配置文件的一个值，不是空串：合并层把空串读作删除该键，而缺键时
// Core 回落到字段自己的默认值——默认开的开关关掉再保存，重启后自己又亮着。
const SWITCH_FALSE = PROVIDER_ENV_SWITCH_FALSE;

function fill(config: Record<string, string>) {
  for (const field of allFields()) {
    const raw = config[field.key] || field.defaultValue || "";
    // Core 的开关解析器接受 1/true/yes/on，checkbox 的 true-value 是 "1"：
    // 手工编辑的存量拼写不归一，页面会显示「关」而 Core 读作「开」。
    values[field.key] = field.widget === "switch"
      ? (SWITCH_TRUTHY.has(raw.trim().toLowerCase()) ? "1" : SWITCH_FALSE)
      : raw;
  }
}

function allFields(): ProviderEnvField[] {
  return groups.flatMap((group) => group.fields);
}

let loadInFlight = false;

async function load() {
  if (!isTauri() && !props.backend) { unavailable.value = true; loading.value = false; return; }
  // 在途门：首次读取没回来时切走再切回会并发第二次 get（重复解密全部
  // 密钥），而且较晚返回的那份会把用户刚输入的草稿 fill 掉。
  if (loadInFlight) return;
  loadInFlight = true;
  loadedOk.value = false;
  error.value = "";
  try {
    if (props.backend) {
      fill(await props.backend.get());
    } else {
      fill(await invoke<Record<string, string>>("provider_config_get"));
    }
    loadedOk.value = true;
  } catch (e) {
    error.value = describeTechnicalFailure("Provider 配置读取失败", e);
  } finally {
    loadInFlight = false;
    loading.value = false;
  }
}

// Slot hints: which keyed face actually routes is a property of the profile
// choice, and the idle side should say so instead of leaving the user to
// discover it from silence (model-face-routing §2.5).
const speakerHint = computed(() => {
  if (values.SORA_MODEL_PROFILE === "openai-compatible-default") {
    return values.SORA_OMNI_API_KEY
      ? "Omni 语音对话已配置但当前档位不使用（发言权属于文本网关）。"
      : "";
  }
  if (values.SORA_MODEL_PROFILE === "omni-compatible") {
    return "本档位由 Omni 语音模型接管回复：回复自带语音；文本网关配置闲置，链式朗读不会触发。";
  }
  return "";
});

const ttsHint = computed(() => {
  if (values.SORA_VOICE_PROFILE !== "mimo-tts-template") return "";
  return values.SORA_MODEL_PROFILE === "omni-compatible"
    ? "当前对话档位回复自带语音，链式朗读只在手动播放时用到。"
    : "";
});

async function save() {
  if (saving.value || !loadedOk.value) return;
  saving.value = true; error.value = ""; notice.value = "";
  try {
    // Owned fields send an EXPLICIT empty string to delete (the merge layer
    // treats "" as remove): without this, clearing a field and saving would
    // silently resurrect the old value on the next load -- merge semantics
    // must not turn "visible field, empty input" into "keep forever".
    //
    // The payload covers EXACTLY the declared keys. A key that is not declared
    // has no form row, so writing it from here would be the code inventing a
    // field the declaration does not have.
    const payload: Record<string, string> = {};
    for (const field of allFields()) {
      // String() 先归一：type="number" 的输入经 v-model 已是 number，
      // 直接 .trim 会在用户填了数值的那一刻抛 TypeError，整个表单存不了。
      const raw = String(values[field.key] ?? "").trim();
      payload[field.key] = raw;
    }
    // Switches always send their real value: "" is the explicit "delete this
    // key" that the merge layer treats as remove, which is exactly what "this
    // switch is off" means on disk. A switch's ``defaultValue`` is what was
    // shipped; ``fill()`` shows it, so an untouched switch round-trips as the
    // user's actual choice rather than as a missing key.
    if (props.backend) {
      await props.backend.set(payload);
    } else {
      await invoke("provider_config_set", { config: payload });
    }
    try {
      await props.restart();
    } catch (cause) {
      // 配置已经写进去了：重启失败要单独说。把它说成「保存失败」会让用户
      // 把同一份配置再存一遍，而他真正要处理的是 Core 没起来。
      error.value = describeTechnicalFailure("新配置已保存，但重启 Core 失败", cause);
      return;
    }
    await load();
    // 保存成功但随后的重读失败（重启刚起来、IPC 未就绪）时，不能同时
    // 挂绿色成功提示与红色读取错误——成功与否由重读结果说话。
    if (loadedOk.value) notice.value = "已保存并重启 Core，新配置已生效。";
  } catch (e) {
    error.value = describeTechnicalFailure("Provider 配置没能保存", e);
  } finally {
    saving.value = false;
  }
}

// This component mounts with the settings view, but the block sits behind
// v-show -- so loading on mount would invoke provider_config_get (and
// DPAPI-decrypt every key) as soon as Settings was opened, even while the user
// stayed on the appearance tab. Load on the first reveal instead; a reveal
// after a FAILED load retries (the form is empty and save is disabled until a
// read succeeds), while a successful load is never repeated on a tab switch,
// so unsaved drafts survive.
watch(
  () => props.visible,
  (visible) => {
    if (!visible || loadedOk.value) return;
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
      不再放注册表。本页字段清空后保存即删除该键。
    </p>
    <template v-if="unavailable">
      <p class="muted">请在桌面应用内配置（浏览器预览不加载本机配置）。</p>
    </template>
    <template v-else-if="!loading">
      <!-- Generated from core/src/sora/provider_env.py. The declaration owns the
           page order, the labels, the widget and the options; this template owns
           only how a widget looks. A field added to the declaration appears here
           with no edit to this file. -->
      <div v-for="group in groups" :key="group.name" class="provider-block">
        <h4>{{ group.name }}</h4>
        <label v-for="field in visibleFields(group)" :key="field.key" class="field">
          <span>{{ field.label }}</span>
          <select
            v-if="field.widget === 'select'"
            v-model="values[field.key]"
            :aria-label="field.label"
          >
            <option
              v-if="!field.options.some((o) => o.value === (values[field.key] ?? ''))"
              value=""
            >未设置（当前值不在可选列表内）</option>
            <option v-for="option in field.options" :key="option.value" :value="option.value">
              {{ option.label }}
            </option>
          </select>
          <input
            v-else-if="field.widget === 'switch'"
            v-model="values[field.key]"
            type="checkbox"
            :true-value="'1'"
            :false-value="SWITCH_FALSE"
            :aria-label="field.label"
          />
          <input
            v-else
            v-model="values[field.key]"
            :type="inputType(field)"
            :placeholder="field.placeholder"
            :aria-label="field.label"
            autocomplete="off"
          />
        </label>
        <p v-if="group.name === groupOf('SORA_MODEL_PROFILE') && speakerHint" class="muted hint">{{ speakerHint }}</p>
        <p v-if="group.name === groupOf('SORA_VOICE_PROFILE') && ttsHint" class="muted hint">{{ ttsHint }}</p>
        <p v-for="field in visibleFields(group).filter((f) => f.hint)" :key="`${field.key}-hint`" class="muted hint">
          <strong>{{ field.label }}：</strong>{{ field.hint }}
        </p>
      </div>
      <div class="row save-row">
        <button type="button" class="save-button" :disabled="saving || !loadedOk" @click="save"><Save :size="15" /> {{ saving ? "保存并重启中…" : "保存并重启 Core" }}</button>
        <span v-if="notice" class="muted">{{ notice }}</span>
      </div>
      <p v-if="error" class="error" role="alert">{{ error }}</p>
    </template>
    <p v-else class="muted">读取本机配置中…</p>
  </section>
</template>
<style scoped>
.provider-block { margin: 14px 0 4px; }
.provider-block h4 { font-size: 13px; margin: 0 0 8px; color: var(--accent-strong); }
.field { display: grid; grid-template-columns: 110px minmax(0, 1fr); gap: 10px; align-items: center; margin: 8px 0; font-size: 13px; }
.field span { color: var(--muted); }
.field input[type="text"], .field input[type="password"], .field input[type="number"], .field select { width: 100%; box-sizing: border-box; }
.field input[type="checkbox"] { justify-self: start; }
.hint { font-size: 11px; line-height: 1.6; margin: 6px 0 0; }
.show-keys { display: inline-flex; gap: 6px; align-items: center; font-size: 12px; }
.save-row { margin-top: 18px; display: flex; gap: 12px; align-items: center; }
.save-button { display: inline-flex; align-items: center; gap: 6px; }
.error { color: var(--danger); font-size: 12px; }
</style>