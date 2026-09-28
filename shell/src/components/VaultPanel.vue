<script setup lang="ts">
import { onMounted, ref, watch } from "vue";
import { Lock, LockOpen, ShieldCheck } from "@lucide/vue";
import type { SendFn } from "./SettingsPanel.vue";

// 11.6: the shell's manual lock entry. Lock/unlock are Core decisions
// (`vault.lock` / `vault.unlock`); the page only shows the returned status.
const props = defineProps<{ send: SendFn; authed: boolean }>();

type VaultStatus = {
  exists: boolean;
  state: string;
  mode: string | null;
  locked: boolean;
  last_error: string | null;
};

const status = ref<VaultStatus | null>(null);
const password = ref("");
const busy = ref(false);
const error = ref("");

const stateLabel = (row: VaultStatus) => {
  if (!row.exists) return "未创建（首次启动向导中创建）";
  if (row.state === "unlocked") return "已解锁";
  if (row.state === "sealed") return "已锁定";
  return row.state;
};

async function refresh() {
  if (!props.authed || busy.value) return;
  try {
    const reply = await props.send("vault.status", {}, ["vault.state"]);
    status.value = reply.payload as unknown as VaultStatus;
  } catch (cause) {
    error.value = String(cause);
  }
}

async function lock() {
  busy.value = true;
  error.value = "";
  try {
    const reply = await props.send("vault.lock", { reason: "manual" }, ["vault.state"]);
    status.value = reply.payload as unknown as VaultStatus;
  } catch (cause) {
    error.value = String(cause);
  } finally {
    busy.value = false;
  }
}

async function unlock() {
  if (!password.value) return;
  busy.value = true;
  error.value = "";
  try {
    const reply = await props.send(
      "vault.unlock",
      { password: password.value },
      ["vault.state"],
    );
    status.value = reply.payload as unknown as VaultStatus;
    password.value = "";
  } catch (cause) {
    // Wrong credentials fail closed in Core; the vault file is untouched.
    error.value = String(cause);
  } finally {
    busy.value = false;
  }
}

watch(() => props.authed, (authed) => { if (authed) void refresh(); });
onMounted(() => void refresh());
</script>

<template>
  <section class="vault-panel" data-testid="vault-panel">
    <div class="section-heading"><h2><ShieldCheck :size="16" />保险库</h2></div>
    <p v-if="error" class="vault-error" role="alert">{{ error }}</p>
    <template v-if="status">
      <div class="vault-row">
        <span>状态</span>
        <span class="vault-state" :data-state="status.state">{{ stateLabel(status) }}</span>
      </div>
      <div class="vault-row"><span>模式</span><span class="muted">{{ status.mode === "privacy" ? "隐私锁定" : status.mode === "convenience" ? "便捷（本机账户）" : "—" }}</span></div>
      <div class="vault-actions">
        <button
          v-if="status.exists && !status.locked"
          class="vault-lock-button"
          data-testid="vault-lock"
          title="锁定保险库"
          :disabled="busy"
          @click="lock"
        ><Lock :size="14" />锁定</button>
        <template v-else-if="status.exists && status.mode === 'privacy'">
          <input
            v-model="password"
            type="password"
            aria-label="保险库密码"
            placeholder="输入密码解锁"
            @keyup.enter="unlock"
          />
          <button data-testid="vault-unlock" :disabled="busy || !password" @click="unlock"><LockOpen :size="14" />解锁</button>
        </template>
      </div>
    </template>
    <p v-else class="muted">正在读取保险库状态…</p>
  </section>
</template>

<style scoped>
.vault-panel { border: 1px solid var(--line); border-radius: 10px; padding: 15px 18px; background: #fff; display: grid; gap: 4px; margin-top: 18px; }
.section-heading { display: flex; justify-content: space-between; align-items: center; }
.section-heading h2 { display: inline-flex; align-items: center; gap: 6px; margin: 0; font-size: 13px; font-weight: 550; }
.vault-row { display: flex; justify-content: space-between; gap: 15px; padding: 9px 0; font-size: 13px; border-top: 1px solid #edf1ee; }
.vault-row:first-of-type { border-top: 0; }
.vault-state[data-state="unlocked"] { color: #4c8063; }
.vault-state[data-state="sealed"] { color: #a2535f; }
.vault-actions { display: flex; gap: 7px; align-items: center; margin-top: 8px; }
.vault-actions input { min-width: 0; flex: 1; border: 1px solid var(--line); border-radius: 7px; padding: 8px 10px; background: white; color: inherit; font: inherit; font-size: 12px; }
.vault-actions button { display: inline-flex; align-items: center; gap: 5px; border: 1px solid #a6c3b2; border-radius: 7px; padding: 8px 12px; background: #eaf3ed; color: #38634e; font-size: 12px; }
.vault-lock-button { border-color: #d8b0b6; background: #f7eced; color: #7d4550; }
.vault-error { color: #a2535f; font-size: 12px; margin: 0; }
.muted { color: var(--muted); font-size: 12px; }
</style>
