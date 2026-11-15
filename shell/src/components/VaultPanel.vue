<script setup lang="ts">
import { computed, onMounted, ref, watch } from "vue";
import { Lock, LockOpen, ShieldCheck } from "@lucide/vue";
import type { SendFn } from "./SettingsPanel.vue";
import { errorSentence } from "../lib/userFacingError";

// 11.6: the shell's manual lock entry. Lock/unlock are Core decisions
// (`vault.lock` / `vault.unlock`); the page only shows the returned status.
const props = defineProps<{ send: SendFn; authed: boolean }>();

type VaultStatus = {
  exists: boolean;
  state: string;
  mode: string | null;
  locked: boolean;
  last_error: string | null;
  // Whether the DATABASE FILE is encrypted, or null when Core could not tell.
  // The vault can be unlocked over a plaintext database, so the vault state
  // alone would read as "protected" when the data on disk is not.
  db_encrypted: boolean | null;
  // Which key opened the live database (P-16): "vault" | "env" | null. A database
  // opened with the environment key is NOT held by the vault, and saying
  // "保险库握着它" when it does not would be a claim the file does not support.
  db_key_source?: string | null;
  // Whether a plaintext->encrypted conversion is staged for the next start.
  // Reported by Core from the marker file the boot path consumes, so the panel
  // survives refresh: a component-local "I clicked it" flag would forget.
  conversion_pending: boolean;
  // The last conversion attempt's outcome, recorded by Core at boot (null when
  // there has never been one). Shown so a failed attempt is visible before the
  // button is offered again.
  last_conversion: {
    at: string;
    converted: boolean;
    error: string | null;
    deferred?: boolean;
  } | null;
  // P-02 (measured 2026-10-19): a successful conversion leaves a PLAINTEXT whole
  // database copy at backups/conversion-rollback/<db name> -- readable without the
  // key, overwritten on every attempt. Whether to keep/delete/encrypt it is still an
  // open product decision, so Core only REPORTS it here; the defect being closed is
  // that the panel said nothing at all about a plaintext copy of the user's data.
  conversion_rollback: {
    exists: boolean;
    bytes: number | null;
    relative_path: string | null;
  } | null;
  // Whether staging a conversion now could actually run at the next start.
  // UPDATED 2026-10-19 (S3): the old answer ("it cannot in either vault mode") was
  // measured before the sealed window existed. S2b now keeps the boot WAITING for
  // the unlock, so a privacy vault can land its conversion in the same start, and
  // Core reports that as supported. What the panel must still not do is promise the
  // plain "next start" for a vault that will stop at a password prompt first --
  // that is `conversion_needs_unlock` below (W4).
  conversion_supported?: boolean;
  // W4 (measured 2026-10-19, U1): true when the next start asks for the vault
  // password BEFORE it converts. A privacy vault without SORA_DB_KEY: the key only
  // exists after the user types it, so "将在下次启动时转换" is half of the story.
  conversion_needs_unlock?: boolean;
};

const status = ref<VaultStatus | null>(null);
const password = ref("");
const busy = ref(false);
const error = ref("");

// Whether the last recorded conversion attempt failed. Computed (not a method):
// a method reference in the template is always truthy, which the type checker
// catches — and a computed re-evaluates when status updates.
//
// A DEFERRAL is not a failure, and excluding it here is not cosmetic. Measured
// 2026-10-18 on a real render (shell/e2e/vault-privacy.e2e.mjs, screenshot in
// dist/vault-privacy-e2e/): `converted === false` is equally true for "we tried and it
// broke" and "we never tried because there was no key", so the panel showed BOTH the
// failure notice ("上次转换未能完成… 重试将再次安排在下次启动时进行") AND the deferred
// notice for the same single event -- two contradictory accounts of one thing.
const lastConversionFailed = computed(() => {
  const last = status.value?.last_conversion;
  return last != null && last.converted === false && last.deferred !== true;
});
const lastConversionError = computed(() => {
  const message = status.value?.last_conversion?.error;
  return typeof message === "string" && message.trim() ? message.trim() : null;
});
// Deferred is NOT failed: the request is still queued, but the boot could not get
// a key. Shown separately so the page tells the truth instead of promising the
// same "next start" indefinitely.
const lastConversionDeferred = computed(
  () => status.value?.last_conversion?.deferred === true,
);
const rollbackArchive = computed(() => status.value?.conversion_rollback ?? null);
// Human-readable size; no number formatting libraries, one helper is enough.
const rollbackArchiveSize = computed(() => {
  const bytes = rollbackArchive.value?.bytes;
  if (typeof bytes !== "number") return "";
  if (bytes >= 1024 * 1024) return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
  if (bytes >= 1024) return `${Math.round(bytes / 1024)} KB`;
  return `${bytes} B`;
});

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
    error.value = errorSentence(cause);
  }
}

async function lock() {
  busy.value = true;
  error.value = "";
  try {
    const reply = await props.send("vault.lock", { reason: "manual" }, ["vault.state"]);
    status.value = reply.payload as unknown as VaultStatus;
  } catch (cause) {
    error.value = errorSentence(cause);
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
    error.value = errorSentence(cause);
  } finally {
    busy.value = false;
  }
}

// 11.6: the entrance for the plaintext -> encrypted conversion. There is no
// "convert now" — an engine that merely exists makes the swap succeed and then
// that engine can never open the file again (create_engine decides
// plaintext-vs-encrypted when it is built), so Core stages a marker and the
// conversion lands on the next start, before the engine opens.
//
// Whether something is staged is read from Core (conversion_pending on the
// status), NOT from a local flag: a component ref forgets on refresh, and then
// the panel would re-offer a conversion that is already queued. After staging,
// a refresh also picks up the marker, so the state line persists without the
// panel having to remember anything.
function stageConversion() {
  // The user must see what this does and does not do BEFORE opting in. A
  // convenience-mode vault derives its key from the OS account, so the converted
  // file can still be opened without a password they know: this stops casual file
  // copying, not a determined local attacker. Saying "encrypted" without that
  // caveat would be the reassuring half-truth this panel exists to avoid.
  const message =
    "将在下次启动时把数据库转为加密文件。\n\n" +
    "请注意：便捷模式（本机账户）的加密可以阻止直接拷走文件后被读取，" +
    "但无法阻止本机上的其他程序或使用者——它不等同于密码保护。\n\n" +
    "确认继续吗？";
  if (!window.confirm(message) || busy.value) return;
  void (async () => {
    busy.value = true;
    error.value = "";
    try {
      await props.send(
        "vault.stage_conversion",
        { confirm_plaintext_expiry: true },
        ["vault.conversion"],
      );
      // Re-read the status so the staged line comes from the marker on disk
      // rather than from assuming the send worked. Clear busy FIRST:
      // refresh() returns early while busy is set (it guards against overlapping
      // status reads), so refreshing before this made the panel keep showing the
      // button even though the marker existed -- the e2e caught the staged line
      // never appearing.
      busy.value = false;
      await refresh();
    } catch (cause) {
      error.value = errorSentence(cause);
    } finally {
      busy.value = false;
    }
  })();
}

// 11.6 key lifecycle (P-148): `vault.rekey` existed over IPC with tests that prove
// the OLD password stops working and the wrap version moves forward -- but no
// surface called it, so a person could not change the password of their own
// vault. Offered for a PRIVACY vault only: for a convenience vault the same call
// re-wraps the VMK under a password and switches the mode, and the honest copy for
// that is a mode switch with different consequences -- a separate decision, not
// this entrance.
//
// The section is gated on `mode === "privacy"` (not on state): when the vault is
// sealed the current password is required and Core unlocks with it first; when it
// is already unlocked there is nothing to prove, and asking for a password the
// panel cannot check would be theatre (Core only unlocks when sealed).
const canRekey = computed(
  () => status.value?.exists === true && status.value?.mode === "privacy",
);
const needsCurrent = computed(() => status.value?.state !== "unlocked");
const rekeyOpen = ref(false);
const rekeyCurrent = ref("");
const rekeyNew = ref("");
const rekeyNewAgain = ref("");
const rekeyError = ref("");
const rekeyNotice = ref("");

function openRekey() {
  rekeyCurrent.value = "";
  rekeyNew.value = "";
  rekeyNewAgain.value = "";
  rekeyError.value = "";
  rekeyNotice.value = "";
  rekeyOpen.value = true;
}

async function rekeyVault() {
  if (!props.authed || busy.value) return;
  rekeyError.value = "";
  rekeyNotice.value = "";
  if (!rekeyNew.value) {
    rekeyError.value = "新密码不能是空的。";
    return;
  }
  if (rekeyNew.value !== rekeyNewAgain.value) {
    rekeyError.value = "两次输入的新密码不一样。";
    return;
  }
  if (needsCurrent.value && !rekeyCurrent.value) {
    rekeyError.value = "保险库现在是锁着的，要先输入现在的密码。";
    return;
  }
  busy.value = true;
  try {
    const payload: Record<string, unknown> = { new_password: rekeyNew.value };
    if (needsCurrent.value) payload.current_password = rekeyCurrent.value;
    const reply = await props.send("vault.rekey", payload, ["vault.state"]);
    const version = (reply.payload as { key_version?: number }).key_version;
    status.value = reply.payload as unknown as VaultStatus;
    rekeyOpen.value = false;
    rekeyCurrent.value = "";
    rekeyNew.value = "";
    rekeyNewAgain.value = "";
    rekeyNotice.value =
      "密码已换。下次启动要用新密码——忘了就打不开，没有找回。" +
      (typeof version === "number" ? `（密钥版本 v${version}）` : "");
  } catch (cause) {
    // A wrong current password, or a rotation Core refused: its sentence is the
    // one the person needs, and the vault file is untouched.
    rekeyError.value = errorSentence(cause);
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

    <!-- 11.6 key lifecycle: rotate the password of a privacy vault. Two steps,
         because there is no recovery: the copy says so before the click, not
         after. -->
    <section v-if="canRekey" class="vault-rekey" data-testid="vault-rekey">
      <h3>换密码</h3>
      <p class="vault-db-detail">
        换的是打开保险库的那一把钥匙：数据不会重新加密，也不会复制一份。
        <strong>忘了新密码就打不开</strong>——没有找回，也没有后门。
      </p>
      <button
        v-if="!rekeyOpen"
        type="button"
        class="vault-action"
        data-testid="vault-rekey-open"
        :disabled="busy"
        @click="openRekey()"
      >换密码</button>
      <template v-else>
        <input
          v-if="needsCurrent"
          v-model="rekeyCurrent"
          type="password"
          class="vault-input"
          aria-label="现在的密码"
          placeholder="现在的密码"
          data-testid="vault-rekey-current"
        />
        <input
          v-model="rekeyNew"
          type="password"
          class="vault-input"
          aria-label="新密码"
          placeholder="新密码"
          data-testid="vault-rekey-new"
        />
        <input
          v-model="rekeyNewAgain"
          type="password"
          class="vault-input"
          aria-label="再输一次新密码"
          placeholder="再输一次新密码"
          data-testid="vault-rekey-confirm"
        />
        <button
          type="button"
          class="vault-action"
          data-testid="vault-rekey-submit"
          :disabled="busy"
          @click="rekeyVault()"
        >确认换密码</button>
        <button type="button" class="vault-action" :disabled="busy" @click="rekeyOpen = false">先不</button>
      </template>
      <p v-if="rekeyError" class="vault-error" role="alert" data-testid="vault-rekey-error">{{ rekeyError }}</p>
      <p v-if="rekeyNotice" class="vault-db-detail" role="status" data-testid="vault-rekey-notice">{{ rekeyNotice }}</p>
    </section>
    <template v-if="status">
      <div class="vault-row">
        <span>状态</span>
        <span class="vault-state" :data-state="status.state">{{ stateLabel(status) }}</span>
      </div>
      <div class="vault-row"><span>模式</span><span class="muted">{{ status.mode === "privacy" ? "隐私锁定" : status.mode === "convenience" ? "便捷（本机账户）" : "—" }}</span></div>
      <!-- The vault state alone is a reassuring half-truth: a privacy vault can
           read "已解锁" while the database holding the data is still plaintext
           (measured: the engine opens before the vault exists, and nothing
           converts an existing database afterwards). Report the FILE's real
           state instead of letting "unlocked" imply "encrypted". Rendered only
           when Core could actually determine it, so an unknown never claims
           either answer. -->
      <div v-if="status.db_encrypted === false" class="vault-row" data-testid="vault-db-plaintext">
        <span>数据库</span>
        <span class="vault-db-warning">未加密（明文文件）</span>
      </div>
      <div v-else-if="status.db_encrypted === true" class="vault-row" data-testid="vault-db-encrypted">
        <span>数据库</span>
        <span class="muted">已加密</span>
      </div>
      <p v-if="status.db_encrypted === false" class="vault-db-note" role="note">
        保险库已解锁，但数据本身仍以明文存放在磁盘上，因此锁定保险库不会使这段数据不可读。
      </p>
      <!-- P-16 (2026-07-20): the database is encrypted, but with the ENVIRONMENT
           key -- so this vault does not hold it. Core reports which key opened the
           file (db_key_source) precisely so this sentence can be said: "已加密" is
           true, "保险库握着它" is not. -->
      <p
        v-if="status.exists && status.db_encrypted === true && status.db_key_source === 'env'"
        class="vault-db-note"
        data-testid="vault-db-key-source-note"
        role="note"
      >
        这个库是用 SORA_DB_KEY 那把钥匙加密的，<strong>保险库并没有握着它</strong>——换句话说，锁定或删除保险库都不会影响它的可读性。想要保险库接管，在下面再转换一次即可。
      </p>
      <!-- P-02 decision (2026-10-19): the plaintext rollback copy is deleted right
           after the swap, so this notice should normally never render. It still does
           for the two states that outlive that rule -- a process killed between the
           swap and the delete, before the next start sweeps it, or a delete that
           failed (reported by Core). Silence about a plaintext copy of the user's
           data was the original defect; the promise is now "it goes away", not
           "it stays forever". -->
      <p
        v-if="rollbackArchive?.exists"
        class="vault-db-note"
        data-testid="vault-conversion-rollback-notice"
        role="note"
      >
        磁盘上还留着一份转换前的未加密回滚副本（{{ rollbackArchiveSize }}，位于
        {{ rollbackArchive.relative_path }}）。转换成功后会立即删除它；这个提示出现，说明删除尚未完成或旧版本留下的副本还在。可在文件管理器中手动删除，或下次启动时由 Core 清理。
      </p>
      <!-- 11.6: the conversion entrance, offered only while the database is
           actually plaintext and only when Core could determine that (an unknown
           never claims either answer). The button stages; the conversion happens
           on the next start, so the confirmation must say so. Whether something
           is staged comes from Core (the marker file), so the state line
           survives a panel refresh instead of forgetting the user's click. -->
      <div v-if="status.db_encrypted === false" class="vault-convert">
        <!-- The last attempt's outcome comes from Core (recorded at boot, where
             the log scrolls away). A failed attempt must be visible BEFORE the
             button is offered again, or "I clicked, restarted, nothing happened"
             is all the user ever learns.

             The Chinese sentence and the technical reason are SEPARATE elements.
             Measured 2026-10-18 by rendering a real failure (shell/e2e/vault-privacy
             .e2e.mjs): Core's `error` is raw English -- "conversion failed: [Errno 21]
             Is a directory: ..." -- and interpolating it into the middle of a Chinese
             sentence produced "上次转换未能完成: conversion failed: ...。重试将再次安排…",
             which a Chinese reader cannot parse. The raw text is still needed to
             diagnose, so it is kept on its own labelled line rather than dropped.
             Deliberately NO claim that the data was untouched: a failure inside
             adoption is a documented untested case, so asserting it would be a guess. -->
        <p
          v-if="lastConversionFailed"
          class="vault-db-note"
          data-testid="vault-convert-failed"
          role="alert"
        >
          上次转换未能完成。重试会再次安排在下次启动时进行。
        </p>
        <p
          v-if="lastConversionFailed && lastConversionError"
          class="vault-db-detail"
          data-testid="vault-convert-failed-reason"
        >
          技术原因（供排查）：{{ lastConversionError }}
        </p>
        <button
          v-if="!status.conversion_pending && status.conversion_supported"
          data-testid="vault-convert"
          :disabled="busy"
          title="下次启动时加密数据库"
          @click="stageConversion"
        ><ShieldCheck :size="14" />下次启动时加密数据库</button>
        <!-- Not supported in this configuration: say so instead of offering a
             button whose request would defer forever. Updated 2026-10-18 after the
             ordering fix: a CONVENIENCE vault now supplies the key at startup (boot
             matrix case "convenience / conversion staged" lands), so the entrance is
             offered for it. Two configurations remain unsupported and they have
             DIFFERENT reasons, so the note must not blame one for the other:
               * no vault and no SORA_DB_KEY -> there is no key source at all;
               * a privacy vault -> sealed at startup, no key without the password. -->
        <p
          v-else-if="!status.conversion_pending && !status.conversion_supported"
          class="vault-db-note"
          data-testid="vault-convert-unsupported"
          role="note"
        >
          <template v-if="status.exists && status.mode === 'privacy'">
            当前配置下无法在启动时转换：隐私保险库在启动阶段是锁定的，拿不到数据库密钥，所以请求会一直延后。解锁保险库本身不会改变这一点——启动阶段永远没有密码。要加密数据，请在设置 SORA_DB_KEY 的安装上使用转换，或改用免密（便利）保险库。
          </template>
          <template v-else>
            当前配置下无法在启动时转换：启动阶段没有任何可用的数据库密钥来源（既没有免密保险库，也没有 SORA_DB_KEY），所以请求会一直延后。设置 SORA_DB_KEY，或改用免密（便利）保险库，即可完成转换。
          </template>
        </p>
        <!-- A staged request that keeps deferring must not repeat "next start"
             forever. Updated 2026-10-18 after the ordering fix: a deferred result is
             now expected only for a PRIVACY vault, which is sealed at startup so no
             key exists then. The advice must not be "unlock the vault" -- unlocking
             happens later in the SAME session, and the next startup is sealed again,
             so that action changes nothing. The text names the real reason instead. -->
        <p
          v-else-if="lastConversionDeferred"
          class="vault-db-note"
          data-testid="vault-convert-deferred"
          role="alert"
        >
          已记录，但上次启动时无法完成：启动阶段拿不到数据库密钥。隐私保险库在启动时是锁定的，而解锁只对当前这次会话有效——下次启动仍然拿不到钥匙。免密（便利）保险库没有这个问题。
        </p>
        <!-- W4 (measured 2026-10-19, U1, screenshot 02-settings-vault.png): this line
             used to say "将在下次启动时把数据库转为加密文件" unconditionally. Once S2b
             makes a privacy vault's staged conversion land in the start AFTER the next
             one, that sentence is true but incomplete in the way that matters: the next
             start does not convert first, it STOPS and asks for the password. Core
             reports which of the two it will be (`conversion_needs_unlock`, true for a
             privacy vault with no SORA_DB_KEY), so the panel forks on Core's answer
             instead of guessing from the mode name. One testid on both branches: the
             difference is the sentence, and the journeys already anchor on it. -->
        <p
          v-if="status.conversion_needs_unlock"
          class="vault-db-note"
          data-testid="vault-convert-staged"
          data-needs-unlock="true"
          role="status"
        >
          已记录：下次启动会先请你解锁保险库，然后在启动时完成转换。
        </p>
        <p v-else class="vault-db-note" data-testid="vault-convert-staged" data-needs-unlock="false" role="status">
          已记录：将在下次启动时把数据库转为加密文件。
        </p>
      </div>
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
.vault-panel { border: 1px solid var(--line-soft); border-radius: 12px; padding: 15px 18px; background: var(--surface-raised); display: grid; gap: 4px; margin-top: 18px; box-shadow: var(--shadow-0); }
.section-heading { display: flex; justify-content: space-between; align-items: center; }
.section-heading h2 { display: inline-flex; align-items: center; gap: 6px; margin: 0; font-size: 13px; font-weight: 550; }
.vault-row { display: flex; justify-content: space-between; gap: 15px; padding: 9px 0; font-size: 13px; border-top: 1px solid var(--line-soft); }
.vault-row:first-of-type { border-top: 0; }
.vault-state[data-state="unlocked"] { color: var(--success); }
.vault-state[data-state="sealed"] { color: var(--danger); }
.vault-actions { display: flex; gap: 7px; align-items: center; margin-top: 8px; }
.vault-actions input { min-width: 0; flex: 1; border: 1px solid var(--line); border-radius: 8px; padding: 8px 10px; background: var(--surface-raised); color: inherit; font: inherit; font-size: 12px; }
.vault-actions button { display: inline-flex; align-items: center; gap: 5px; border: 1px solid var(--accent-line); border-radius: 8px; padding: 8px 12px; background: var(--accent-soft); color: var(--accent-strong); font-size: 12px; }
.vault-lock-button { border-color: var(--rose-line); background: var(--rose-soft); color: var(--rose-strong); }
.vault-error { color: var(--danger); font-size: 12px; margin: 0; }
.vault-db-warning { color: var(--danger); font-size: 13px; }
.vault-db-note { margin: 6px 0 0; font-size: 12px; line-height: 1.6; color: var(--danger); white-space: pre-wrap; overflow-wrap: anywhere; }
/* The technical reason sits below its Chinese sentence, muted rather than alarming:
   it is diagnostic material, not the message. `overflow-wrap: anywhere` matters here
   because the value is an exception string that can contain a long path. */
.vault-db-detail { margin: 2px 0 0; font-size: 11px; line-height: 1.5; color: var(--muted); white-space: pre-wrap; overflow-wrap: anywhere; }
.vault-convert { margin-top: 8px; display: flex; flex-direction: column; gap: 6px; }
.vault-convert button {
  display: inline-flex; align-items: center; gap: 6px; justify-content: center;
  border: 1px solid var(--accent-line); border-radius: 8px; padding: 8px 12px;
  background: var(--accent-soft); color: var(--accent-strong); font-size: 12px;
}
.muted { color: var(--muted); font-size: 12px; }
</style>
