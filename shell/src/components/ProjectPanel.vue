<script setup lang="ts">
import { computed, onMounted, ref, watch } from "vue";
import {
  CheckCircle2,
  CircleDot,
  FolderKanban,
  HelpCircle,
  Pause,
  Play,
  Plus,
  RefreshCw,
} from "@lucide/vue";
import type { SendFn } from "./SettingsPanel.vue";

const props = defineProps<{ send: SendFn; authed: boolean }>();

type ProjectSummary = {
  project_id: string;
  title: string;
  kind: string;
  status: string;
  current_version: number;
  shared_goal: string;
  waiting_on: string | null;
  next_step: string | null;
  revision: number;
  updated_at: string;
};

type Artifact = {
  artifact_id: string;
  version: number;
  content: string;
  actor: string;
  status: string;
  source_evidence_id: string | null;
};

type Question = { id: string; question: string; status: string };
type Decision = { decision_id: string; question: string; selected_option: string; actor: string };
type NextStep = { text: string; status: string; waiting_on: string | null; actor: string };
type ProjectDetail = ProjectSummary & {
  artifacts: Artifact[];
  open_questions: Question[];
  decisions: Decision[];
  next_step: NextStep | null;
  artifact_count: number;
  has_more_artifacts: boolean;
};

const projects = ref<ProjectSummary[]>([]);
const selected = ref<ProjectDetail | null>(null);
const title = ref("");
const goal = ref("");
const nextStepText = ref("");
const waitingOn = ref("");
const busy = ref(false);
const error = ref("");

const selectedId = computed(() => selected.value?.project_id ?? "");
const statusLabel = (status: string) =>
  status === "paused" ? "已暂停" : status === "done" ? "已完成" : "进行中";

async function refresh() {
  if (!props.authed || busy.value) return;
  busy.value = true;
  error.value = "";
  try {
    const reply = await props.send("project.list", {}, ["project.state"]);
    projects.value = (reply.payload.projects as ProjectSummary[] | undefined) ?? [];
    const keep = projects.value.find((item) => item.project_id === selectedId.value);
    const first = keep ?? projects.value[0];
    if (first) await loadProject(first.project_id);
    else selected.value = null;
  } catch (cause) {
    error.value = String(cause);
  } finally {
    busy.value = false;
  }
}

async function loadProject(projectId: string) {
  const reply = await props.send(
    "project.get",
    { project_id: projectId },
    ["project.state"],
  );
  selected.value = reply.payload.project as ProjectDetail;
  nextStepText.value = selected.value.next_step?.text ?? "";
  waitingOn.value = selected.value.next_step?.waiting_on ?? "";
}

async function createProject() {
  const projectTitle = title.value.trim();
  if (!projectTitle || !props.authed) return;
  busy.value = true;
  error.value = "";
  try {
    const reply = await props.send(
      "project.create",
      { title: projectTitle, shared_goal: goal.value.trim() },
      ["project.state"],
    );
    const project = reply.payload.project as ProjectDetail;
    title.value = "";
    goal.value = "";
    selected.value = project;
    await refreshListOnly();
  } catch (cause) {
    error.value = String(cause);
  } finally {
    busy.value = false;
  }
}

async function refreshListOnly() {
  const reply = await props.send("project.list", {}, ["project.state"]);
  projects.value = (reply.payload.projects as ProjectSummary[] | undefined) ?? [];
}

async function setStatus(status: "active" | "paused") {
  if (!selected.value) return;
  busy.value = true;
  try {
    const reply = await props.send(
      "project.status",
      { project_id: selected.value.project_id, status },
      ["project.state"],
    );
    selected.value = reply.payload.project as ProjectDetail;
    await refreshListOnly();
  } catch (cause) {
    error.value = String(cause);
  } finally {
    busy.value = false;
  }
}

async function saveNextStep() {
  if (!selected.value || !nextStepText.value.trim()) return;
  busy.value = true;
  try {
    const reply = await props.send(
      "project.next_step.set",
      {
        project_id: selected.value.project_id,
        text: nextStepText.value.trim(),
        status: waitingOn.value.trim() ? "waiting" : "ready",
        waiting_on: waitingOn.value.trim() || undefined,
      },
      ["project.state"],
    );
    selected.value = reply.payload.project as ProjectDetail;
    await refreshListOnly();
  } catch (cause) {
    error.value = String(cause);
  } finally {
    busy.value = false;
  }
}

watch(() => props.authed, (authed) => {
  if (authed) void refresh();
});
onMounted(() => void refresh());
</script>

<template>
  <section class="project-panel" data-testid="project-panel">
    <header class="project-header">
      <div>
        <span class="eyebrow">SHARED PROJECTS</span>
        <h1>一起做完的事</h1>
        <p>项目、版本、取舍和下一步都从 Core 恢复，不由页面单独保存。</p>
      </div>
      <button class="icon-button ghost" title="刷新项目" aria-label="刷新项目" :disabled="!authed || busy" @click="refresh">
        <RefreshCw :size="17" />
      </button>
    </header>

    <form class="project-create" @submit.prevent="createProject">
      <div class="create-title"><FolderKanban :size="17" /><strong>新建共同项目</strong></div>
      <input v-model="title" aria-label="项目名称" placeholder="例如：共同写完第一章" />
      <input v-model="goal" aria-label="共同目标" placeholder="共同目标（可选）" />
      <button type="submit" :disabled="!authed || busy || !title.trim()"><Plus :size="15" />创建</button>
    </form>

    <p v-if="error" class="error" role="alert">{{ error }}</p>
    <div v-if="!projects.length" class="project-empty">
      <FolderKanban :size="28" />
      <p>还没有共同项目。先创建一个，下一次回来会从这里继续。</p>
    </div>

    <div v-else class="project-layout">
      <aside class="project-list" aria-label="共同项目列表">
        <button
          v-for="project in projects"
          :key="project.project_id"
          class="project-list-item"
          :class="{ selected: project.project_id === selectedId }"
          @click="loadProject(project.project_id)"
        >
          <span class="project-list-title">{{ project.title }}</span>
          <span class="project-list-meta">
            <span>{{ statusLabel(project.status) }}</span>
            <span>v{{ project.current_version }}</span>
          </span>
          <span v-if="project.next_step" class="project-list-next">{{ project.next_step }}</span>
        </button>
      </aside>

      <article v-if="selected" class="project-detail">
        <header class="detail-heading">
          <div>
            <span class="project-kind">{{ selected.kind }}</span>
            <h2>{{ selected.title }}</h2>
            <p v-if="selected.shared_goal">{{ selected.shared_goal }}</p>
          </div>
          <div class="detail-actions">
            <span class="status-label" :class="{ online: selected.status === 'active' }">{{ statusLabel(selected.status) }}</span>
            <button v-if="selected.status === 'active'" class="icon-button ghost" title="暂停项目" aria-label="暂停项目" :disabled="busy" @click="setStatus('paused')"><Pause :size="15" /></button>
            <button v-else-if="selected.status === 'paused'" class="icon-button ghost" title="恢复项目" aria-label="恢复项目" :disabled="busy" @click="setStatus('active')"><Play :size="15" /></button>
          </div>
        </header>

        <section class="next-step-card">
          <div class="section-heading"><h3>下一步</h3><span v-if="selected.waiting_on">等待：{{ selected.waiting_on }}</span></div>
          <div class="next-step-form">
            <input v-model="nextStepText" aria-label="下一步内容" placeholder="写下可执行的下一步" />
            <input v-model="waitingOn" aria-label="等待谁" placeholder="等待谁（可选）" />
            <button type="button" :disabled="busy || !nextStepText.trim()" @click="saveNextStep">保存</button>
          </div>
        </section>

        <section class="project-section">
          <div class="section-heading"><h3>最近版本</h3><span>{{ selected.artifact_count }} 个版本<span v-if="selected.has_more_artifacts"> · 仅显示最近窗口</span></span></div>
          <div v-if="selected.artifacts.length" class="artifact-list">
            <div v-for="artifact in selected.artifacts.slice().reverse()" :key="artifact.artifact_id" class="artifact-row">
              <div class="artifact-meta"><span>v{{ artifact.version }}</span><span>{{ artifact.actor }}</span><span v-if="artifact.status === 'completed'"><CheckCircle2 :size="13" /></span></div>
              <p>{{ artifact.content }}</p>
            </div>
          </div>
          <p v-else class="muted">还没有产物。</p>
        </section>

        <section class="project-grid">
          <div class="project-section">
            <div class="section-heading"><h3><HelpCircle :size="15" />未决问题</h3><span>{{ selected.open_questions.length }}</span></div>
            <ul v-if="selected.open_questions.length"><li v-for="question in selected.open_questions" :key="question.id">{{ question.question }}</li></ul>
            <p v-else class="muted">当前没有未决问题。</p>
          </div>
          <div class="project-section">
            <div class="section-heading"><h3><CircleDot :size="15" />最近取舍</h3><span>{{ selected.decisions.length }}</span></div>
            <ul v-if="selected.decisions.length"><li v-for="decision in selected.decisions" :key="decision.decision_id">{{ decision.question }}：{{ decision.selected_option }}</li></ul>
            <p v-else class="muted">还没有取舍记录。</p>
          </div>
        </section>
      </article>
    </div>
  </section>
</template>

<style scoped>
.project-panel { display: grid; gap: 20px; }
.project-header { display: flex; justify-content: space-between; gap: 20px; align-items: flex-start; }
.project-header h1 { font-size: 25px; font-weight: 500; margin: 9px 0 7px; }
.project-header p { color: var(--muted); font-size: 12px; margin: 0; line-height: 1.7; }
.project-create { display: grid; grid-template-columns: auto minmax(150px, 1fr) minmax(150px, 1fr) auto; align-items: center; gap: 9px; padding: 14px; border: 1px solid var(--line); border-radius: 10px; background: #fbfdfb; }
.create-title { display: inline-flex; align-items: center; gap: 7px; color: var(--accent); font-size: 12px; white-space: nowrap; }
.project-create input, .next-step-form input { min-width: 0; border: 1px solid var(--line); border-radius: 7px; padding: 8px 10px; background: white; color: inherit; font: inherit; font-size: 12px; }
.project-create button, .next-step-form button { display: inline-flex; align-items: center; justify-content: center; gap: 5px; border: 1px solid #a6c3b2; border-radius: 7px; padding: 8px 12px; background: #eaf3ed; color: #38634e; font-size: 12px; }
.project-layout { display: grid; grid-template-columns: 220px minmax(0, 1fr); gap: 18px; min-height: 380px; }
.project-list { display: grid; align-content: start; gap: 7px; }
.project-list-item { display: grid; gap: 5px; text-align: left; border: 1px solid transparent; border-radius: 9px; padding: 11px; background: transparent; color: inherit; }
.project-list-item:hover, .project-list-item.selected { border-color: #bdd0c2; background: #f1f7f2; }
.project-list-title { font-size: 13px; font-weight: 550; }
.project-list-meta, .project-list-next { color: var(--muted); font-size: 10px; }
.project-list-meta { display: flex; justify-content: space-between; }
.project-list-next { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.project-detail { min-width: 0; border: 1px solid var(--line); border-radius: 10px; padding: 20px; background: #fff; }
.detail-heading { display: flex; justify-content: space-between; gap: 12px; padding-bottom: 14px; border-bottom: 1px solid var(--line); }
.detail-heading h2 { margin: 6px 0 5px; font-size: 20px; font-weight: 550; }
.detail-heading p { margin: 0; color: var(--muted); font-size: 12px; }
.project-kind { color: var(--accent); font-size: 10px; text-transform: uppercase; letter-spacing: .08em; }
.detail-actions { display: flex; gap: 8px; align-items: center; }
.status-label { color: var(--muted); font-size: 11px; white-space: nowrap; }
.status-label.online { color: #4c8063; }
.next-step-card { margin: 16px 0; padding: 13px; border-radius: 8px; background: #f4f8f4; }
.section-heading { display: flex; justify-content: space-between; align-items: center; gap: 8px; }
.section-heading h3 { display: inline-flex; align-items: center; gap: 6px; margin: 0; font-size: 13px; font-weight: 550; }
.section-heading > span { color: var(--muted); font-size: 10px; }
.next-step-form { display: grid; grid-template-columns: minmax(0, 1fr) 120px auto; gap: 7px; margin-top: 10px; }
.project-section { margin-top: 18px; }
.artifact-list { margin-top: 8px; }
.artifact-row { padding: 10px 0; border-top: 1px solid #edf1ee; }
.artifact-meta { display: flex; align-items: center; gap: 9px; color: var(--muted); font-size: 10px; }
.artifact-row p { white-space: pre-wrap; margin: 6px 0 0; font-size: 12px; line-height: 1.7; }
.project-grid { display: grid; grid-template-columns: 1fr 1fr; gap: 18px; }
.project-section ul { margin: 9px 0 0; padding-left: 18px; color: var(--muted); font-size: 12px; line-height: 1.8; }
.project-empty { display: grid; justify-items: center; gap: 8px; padding: 70px 20px; color: var(--muted); text-align: center; border: 1px dashed #cbd8ce; border-radius: 10px; }
.project-empty p { margin: 0; font-size: 12px; }
.error { color: #a2535f; font-size: 12px; }
.muted { color: var(--muted); font-size: 12px; }
@media (max-width: 720px) {
  .project-create, .project-layout, .project-grid { grid-template-columns: 1fr; }
  .project-layout { gap: 12px; }
  .project-list { display: flex; overflow-x: auto; }
  .project-list-item { min-width: 185px; }
  .next-step-form { grid-template-columns: 1fr; }
}
</style>
