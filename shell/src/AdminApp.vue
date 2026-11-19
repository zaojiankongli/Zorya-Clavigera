<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref, watch } from "vue";
import AdminSidebar from "./admin/AdminSidebar.vue";
import AdminSection from "./admin/AdminSection.vue";
import AdminMemoryPanel from "./admin/AdminMemoryPanel.vue";
import AdminOverview from "./admin/AdminOverview.vue";
import AdminReadonlySummary from "./admin/AdminReadonlySummary.vue";
import {
  ADMIN_NAV_GROUPS,
  ADMIN_DEFAULT_SECTION,
  adminSectionMeta,
  isAdminSectionId,
  type AdminSectionId,
} from "./admin/sections";
import { useAdminSession } from "./admin/useAdminSession";
import { useAdminInitiatives } from "./admin/useAdminInitiatives";
import { useAdminMemory } from "./admin/useAdminMemory";
import { useAdminProjects } from "./admin/useAdminProjects";
import { useAdminSettings } from "./admin/useAdminSettings";
import { useAdminSkills } from "./admin/useAdminSkills";
import ChannelsPanel from "./components/ChannelsPanel.vue";
import ProviderConfig from "./components/ProviderConfig.vue";
import AudioSettings from "./components/AudioSettings.vue";
import VaultPanel from "./components/VaultPanel.vue";
import AutonomyPanel from "./components/AutonomyPanel.vue";
import BroadcastStageSummary from "./admin/BroadcastStageSummary.vue";
import AppearanceSettings from "./components/AppearanceSettings.vue";
import CoPresencePanel from "./components/CoPresencePanel.vue";
import InitiativesPanel from "./components/InitiativesPanel.vue";
import ProjectPanel from "./components/ProjectPanel.vue";
import SettingsPanel from "./components/SettingsPanel.vue";
import SkillsPanel from "./components/SkillsPanel.vue";

const session = useAdminSession();
const { authed, error, coreVersion, versionError, send, request, reload } = session;

// 技能面板的数据走同一条 bridge：管理窗只开一条 WS，面板本身原样复用。
const {
  skills: skillRows,
  error: skillError,
  limits: skillLimits,
  limitError: skillLimitError,
  competences: skillCompetences,
  competenceError: skillCompetenceError,
  setEnabled: setSkillEnabled,
  remove: removeSkill,
  explain: explainSkill,
  readCompetence: readSkillCompetence,
} = useAdminSkills(request, authed);

// 主动提议面板同理：命令经同一条 bridge，窗口仍然只有一条 WS。
const {
  candidates: initiativeRows,
  decided: initiativeDecidedRows,
  steps: initiativeSteps,
  verdicts: initiativeVerdicts,
  silence: initiativeSilence,
  mode: initiativeMode,
  would: initiativeWould,
  busy: initiativeBusy,
  error: initiativeError,
  refresh: refreshInitiatives,
  decide: decideInitiative,
  setMode: setInitiativeMode,
} = useAdminInitiatives(request, authed, (handler) => session.bridge.onEvent(handler));

// 项目面板自己读取项目本身；这里补约定、对话模型状态与「证据来源会话」。
const {
  agreements: projectAgreements,
  agreementBusy: projectAgreementBusy,
  agreementError: projectAgreementError,
  conversationsError: projectConversationsError,
  chatConfigured,
  conversations: projectConversations,
  conversationId: projectConversationId,
  projectRevision,
  addAgreement: addProjectAgreement,
  supersedeAgreement: supersedeProjectAgreement,
} = useAdminProjects(request, authed, (handler) => session.bridge.onEvent(handler));

// 记忆半块：用户事实与好奇心都走请求。设置半块（工具批准、身份历史）依赖 WS
// 事件，管理端的 bridge 还没有事件通道，留到补上订阅之后。
const {
  userFacts: adminUserFacts,
  factsError: adminFactsError,
  refreshFacts: refreshAdminFacts,
  forgetFact: forgetAdminFact,
  curiosities: adminCuriosities,
  curiosityTotal: adminCuriosityTotal,
  curiositySweepAt: adminCuriositySweepAt,
  curiositySweepAdded: adminCuriositySweepAdded,
  curiosityDecided: adminCuriosityDecided,
  curiosityDecidedTotal: adminCuriosityDecidedTotal,
  curiosityError: adminCuriosityError,
  refreshCuriosities: refreshAdminCuriosities,
  decideCuriosity: decideAdminCuriosity,
  addCuriosity: addAdminCuriosity,
} = useAdminMemory(request, authed);

// 管理端没有「当前对话」：检索命中自带 conversation_id，按它取命中前后的几行。
const loadAround = async (
  seq: number,
  size = 7,
  conversationId?: string,
): Promise<{ id: string; role: string; content: string; seq?: number }[]> => {
  if (!seq || !conversationId) return [];
  const payload = await request("conversation.history", {
    conversation_id: conversationId,
    before_seq: seq + 1,
    limit: size,
  });
  return (payload.messages as { id: string; role: string; content: string; seq?: number }[]) ?? [];
};

// 工具批准：待批准清单问 Core 要（`tool.approvals`），回答后重读。管理窗看不到
// 连接内的「最近工具结果 / 最近打开的链接」，挂载时那两行不显示。
const {
  pendingApprovals: adminPendingApprovals,
  approvalsError: adminApprovalsError,
  refreshApprovals: refreshAdminApprovals,
  approve: approveTool,
  reject: rejectTool,
} = useAdminSettings(request, authed);

const active = ref<AdminSectionId>(ADMIN_DEFAULT_SECTION);

// 打开分区时重读这一页自己的数据。
//
// 记忆面板的事实清单在页面加载时读一次，而她中途学到的东西不会自己出现——
// 主窗当初为此专门加了「进入视图时重读」（P-172）。管理端是一扇常驻的窗，
// 没有这一步，人事后写进去的事实永远是旧的。待批准清单同理。
const panelEpoch = ref(0);

function refreshSection(section: AdminSectionId): void {
  // 自己读数据的面板（项目面板读项目与时间线）靠重新挂载来重读；数据层持有的
  // 几块在这里显式重读。再点一次当前分区就是「重读这一页」。
  panelEpoch.value += 1;
  if (section === "memory") {
    void refreshAdminFacts();
    void refreshAdminCuriosities();
  }
  if (section === "autonomy") void refreshInitiatives();
  if (section === "system") void refreshAdminApprovals();
}

watch(active, refreshSection);

function readHash(): AdminSectionId {
  const raw = window.location.hash.replace(/^#/, "");
  return isAdminSectionId(raw) ? raw : ADMIN_DEFAULT_SECTION;
}

function select(id: AdminSectionId): void {
  // 点当前分区也是一次「再看一眼」：这扇窗常驻，数据不会自己回来。
  if (id === active.value) refreshSection(id);
  active.value = id;
  window.location.hash = id;
}

function onHashChange(): void {
  active.value = readHash();
}

onMounted(() => {
  active.value = readHash();
  window.addEventListener("hashchange", onHashChange);
});
onBeforeUnmount(() => window.removeEventListener("hashchange", onHashChange));

const meta = computed(() => adminSectionMeta(active.value));
</script>

<template>
  <div class="admin-app" data-admin-app>
    <AdminSidebar :groups="ADMIN_NAV_GROUPS" :active="active" :authed="authed" @select="select" />

    <div class="admin-workspace" data-admin-workspace>
      <header class="admin-topbar" data-admin-topbar>
        <div class="admin-topbar-title">
          <span class="eyebrow">早空 · 管理端</span>
          <span class="admin-topbar-current" data-admin-current-section>{{ meta.label }}</span>
        </div>
        <div class="admin-topbar-status">
          <span class="admin-auth-badge" :class="{ online: authed }" :data-admin-authed="authed ? 'true' : 'false'">
            <span class="status-dot" :class="{ online: authed }"></span>
            {{ authed ? "已鉴权" : "未鉴权" }}
          </span>
          <span class="admin-topbar-version" data-admin-core-version>Core {{ coreVersion ?? "版本未读到" }}</span>
          <button type="button" class="ghost" data-admin-reload @click="reload">重新载入</button>
        </div>
      </header>

      <div class="admin-alerts" data-admin-alerts>
        <p v-if="error" class="error" role="alert" data-admin-error>连接错误：{{ error }}</p>
        <p v-if="versionError" class="error" role="alert" data-admin-version-error>{{ versionError }}</p>
      </div>

      <main class="admin-main" data-admin-main>
        <AdminSection :id="active" :label="meta.label" :hint="meta.hint">
          <AdminOverview v-if="active === 'overview'" :request="request" :authed="authed" />

          <div v-else-if="active === 'channels'" class="admin-panel-block" data-admin-panel="ChannelsPanel">
            <ChannelsPanel :send="send" :authed="authed" />
          </div>

          <template v-else-if="active === 'models'">
            <div class="admin-panel-block" data-admin-panel="ProviderConfig">
              <ProviderConfig :restart="session.restart" :visible="true" :backend="session.configBackend" />
            </div>
            <div class="admin-panel-block" data-admin-panel="AudioSettings">
              <AudioSettings />
            </div>
          </template>

          <template v-else-if="active === 'memory'">
            <div class="admin-panel-block" data-admin-panel="AdminMemoryPanel">
              <AdminMemoryPanel :key="'memory-' + panelEpoch" :request="request" :authed="authed" />
            </div>
            <div class="admin-panel-block" data-admin-panel="VaultPanel">
              <VaultPanel :send="send" :authed="authed" />
            </div>
            <div class="admin-panel-block" data-admin-panel="SettingsPanel" data-admin-mode="memory">
              <SettingsPanel
                mode="memory"
                :send="send"
                :authed="authed"
                :user-facts="adminUserFacts"
                :forget-fact="forgetAdminFact"
                :refresh-facts="refreshAdminFacts"
                :curiosities="adminCuriosities"
                :curiosity-total="adminCuriosityTotal"
                :load-around="loadAround"
                :curiosity-sweep-at="adminCuriositySweepAt"
                :curiosity-sweep-added="adminCuriositySweepAdded"
                :curiosity-decided="adminCuriosityDecided"
                :curiosity-decided-total="adminCuriosityDecidedTotal"
                :curiosity-error="adminCuriosityError"
                :refresh-curiosities="refreshAdminCuriosities"
                :decide-curiosity="decideAdminCuriosity"
                :add-curiosity="addAdminCuriosity"
                :pending-approvals="adminPendingApprovals"
                :last-tool-result="null"
                :last-open-url="null"
                :approve="approveTool"
                :reject="rejectTool"
                :show-tool-observations="false"
              />
            </div>
            <p v-if="adminFactsError" class="error" role="alert">{{ adminFactsError }}</p>
            <p v-if="adminApprovalsError" class="error" role="alert">{{ adminApprovalsError }}</p>
            <AdminReadonlySummary
              summary-id="memory-capacity"
              title="容量与备份"
              command-type="capacity.get"
              :request="request"
              :authed="authed"
            />
          </template>

          <template v-else-if="active === 'autonomy'">
            <div class="admin-panel-block" data-admin-panel="AutonomyPanel">
              <AutonomyPanel :send="send" :authed="authed" />
            </div>
            <div class="admin-panel-block" data-admin-panel="InitiativesPanel">
              <InitiativesPanel
                :authed="authed"
                :candidates="initiativeRows"
                :decided="initiativeDecidedRows"
                :steps="initiativeSteps"
                :verdicts="initiativeVerdicts"
                :silence="initiativeSilence"
                :busy="initiativeBusy"
                :panel-error="initiativeError"
                :refresh="refreshInitiatives"
                :decide="decideInitiative"
                :mode="initiativeMode"
                :would="initiativeWould"
                :set-mode="setInitiativeMode"
              />
            </div>
            <div class="admin-panel-block" data-admin-panel="ProjectPanel">
              <label class="admin-field">
                证据来源会话
                <select v-model="projectConversationId" data-admin-evidence-conversation>
                  <option value="">不选：只能管理项目，不能跑步骤</option>
                  <option v-for="thread in projectConversations" :key="thread.id" :value="thread.id">
                    {{ thread.title || thread.id }}
                  </option>
                </select>
              </label>
              <p
                v-if="projectConversationsError"
                class="error"
                role="alert"
                data-admin-conversations-error
              >{{ projectConversationsError }}</p>
              <ProjectPanel
                :key="'project-' + panelEpoch"
                :send="send"
                :authed="authed"
                :chat-configured="chatConfigured"
                :conversation-id="projectConversationId"
                :revision="projectRevision"
                :agreements="projectAgreements"
                :agreement-busy="projectAgreementBusy"
                :agreement-error="projectAgreementError"
                :add-agreement="addProjectAgreement"
                :supersede-agreement="supersedeProjectAgreement"
              />
            </div>
            <div class="admin-panel-block" data-admin-panel="SkillsPanel">
              <SkillsPanel
                :skills="skillRows"
                :error="skillError"
                :set-enabled="setSkillEnabled"
                :remove="removeSkill"
                :explain="explainSkill"
                :limits="skillLimits"
                :limit-error="skillLimitError"
                :read-competence="readSkillCompetence"
                :competences="skillCompetences"
                :competence-error="skillCompetenceError"
              />
            </div>
          </template>

          <template v-else-if="active === 'broadcast'">
            <div class="admin-panel-block" data-admin-panel="CoPresencePanel">
              <CoPresencePanel :send="send" :authed="authed" />
            </div>
            <BroadcastStageSummary :send="send" :authed="authed" />
          </template>

          <div v-else-if="active === 'appearance'" class="admin-panel-block" data-admin-panel="AppearanceSettings">
            <AppearanceSettings :send="send" :authed="authed" />
          </div>

          <div v-else class="admin-panel-block" data-admin-panel="SettingsPanel" data-admin-mode="settings">
            <button
              type="button"
              class="ghost"
              data-admin-approvals-refresh
              :disabled="!authed"
              @click="refreshAdminApprovals"
            >刷新待批准</button>
            <SettingsPanel
              mode="settings"
              :load-around="loadAround"
              :send="send"
              :authed="authed"
              :pending-approvals="adminPendingApprovals"
              :last-tool-result="null"
              :last-open-url="null"
              :approve="approveTool"
              :reject="rejectTool"
              :show-tool-observations="false"
            />
          </div>
        </AdminSection>
      </main>
    </div>
  </div>
</template>

<style scoped>
.admin-app { display: flex; min-height: 100vh; background: var(--page); color: var(--ink); }
@media (max-width: 700px) { .admin-app { flex-direction: column; } }
.admin-workspace { flex: 1; min-width: 0; display: flex; flex-direction: column; }
.admin-topbar { position: sticky; top: 0; z-index: 2; display: flex; align-items: center; justify-content: space-between; gap: 16px; flex-wrap: wrap; padding: 14px 28px; background: var(--overlay); backdrop-filter: blur(12px); border-bottom: 1px solid var(--line); }
.admin-topbar-title { display: flex; align-items: baseline; gap: 14px; }
.admin-topbar-current { font-family: var(--font-display); font-size: var(--text-lg); color: var(--ink); }
.admin-topbar-status { display: flex; align-items: center; gap: 14px; flex-wrap: wrap; }
.admin-auth-badge { display: inline-flex; align-items: center; gap: 8px; padding: 5px 11px; border: 1px solid var(--line-strong); border-radius: 999px; font-size: var(--text-sm); color: var(--muted); }
.admin-auth-badge.online { border-color: var(--accent-line); background: var(--accent-soft); color: var(--accent-strong); }
.admin-topbar-version { font-size: var(--text-sm); color: var(--muted); }
.admin-alerts { padding: 0 28px; }
.admin-alerts .error { margin: 12px 0 0; padding: 10px 14px; border: 1px solid var(--danger-line); border-radius: var(--radius-s); background: var(--danger-soft); }
.admin-main { flex: 1; min-width: 0; overflow-x: auto; }
.admin-panel-block { padding: 20px 22px; border: 1px solid var(--line); border-radius: var(--radius-l); background: var(--surface); box-shadow: var(--shadow-1); }
.admin-field { display: grid; gap: 6px; margin-bottom: 14px; font-size: var(--text-sm); color: var(--muted); }
.admin-field select { max-width: 420px; padding: 6px 10px; border: 1px solid var(--line-strong); border-radius: var(--radius-s); background: var(--surface); color: var(--ink); }
.error { color: var(--danger); font-size: var(--text-sm); }
</style>
