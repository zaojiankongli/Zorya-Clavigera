<script setup lang="ts">
import type { AdminNavGroup, AdminSectionId } from "./sections";

defineProps<{ groups: AdminNavGroup[]; active: AdminSectionId; authed: boolean }>();
const emit = defineEmits<{ select: [id: AdminSectionId] }>();
</script>

<template>
  <aside class="admin-sidebar" data-admin-sidebar>
    <div class="admin-brand">
      <span class="admin-brand-name">早空</span>
      <span class="admin-brand-tag">管理</span>
    </div>
    <nav class="admin-nav" aria-label="管理分区">
      <section
        v-for="group in groups"
        :key="group.id"
        class="admin-nav-group"
        :data-admin-nav-group="group.id"
      >
        <p class="admin-nav-group-label">{{ group.label }}</p>
        <button
          v-for="section in group.sections"
          :key="section.id"
          type="button"
          class="admin-nav-item"
          :class="{ active: section.id === active }"
          :data-admin-nav-item="section.id"
          :aria-current="section.id === active ? 'page' : undefined"
          @click="emit('select', section.id)"
        >
          <span class="admin-nav-item-label">{{ section.label }}</span>
          <span class="admin-nav-item-hint">{{ section.hint }}</span>
        </button>
      </section>
    </nav>
    <footer class="admin-sidebar-foot" data-admin-sidebar-foot>
      <span class="status-dot" :class="{ online: authed }"></span>
      <span>{{ authed ? "Core 已连接" : "等待 Core 连接" }}</span>
    </footer>
  </aside>
</template>

<style scoped>
.admin-sidebar { width: 248px; flex: none; display: flex; flex-direction: column; height: 100vh; position: sticky; top: 0; background: var(--surface-soft); border-right: 1px solid var(--line); overflow-y: auto; }
/* 管理端是桌面工具，窄屏时侧栏改成顶部横条，把整行宽度让给内容。 */
@media (max-width: 700px) {
  .admin-sidebar { width: 100%; height: auto; max-height: 42vh; position: static; border-right: 0; border-bottom: 1px solid var(--line); }
  .admin-nav { display: flex; flex-wrap: wrap; gap: 4px; }
  .admin-nav-group { display: contents; }
  .admin-nav-group-label { width: 100%; margin: 4px 0 0; }
  .admin-nav-item { width: auto; flex: 1 1 44%; }
  .admin-sidebar-foot { display: none; }
}
.admin-brand { display: flex; align-items: baseline; gap: 10px; padding: 24px 20px 18px; }
.admin-brand-name { font-family: var(--font-display); font-size: var(--text-2xl); color: var(--accent-strong); }
.admin-brand-tag { font-size: var(--text-xs); letter-spacing: .2em; color: var(--muted); }
.admin-nav { flex: 1; padding: 0 12px 20px; }
.admin-nav-group { margin-bottom: 18px; }
.admin-nav-group-label { margin: 0 0 8px; padding: 0 8px; font-size: var(--text-2xs); font-weight: 600; letter-spacing: .16em; color: var(--faint); }
.admin-nav-item { display: flex; flex-direction: column; align-items: flex-start; gap: 3px; width: 100%; min-height: 0; padding: 9px 12px; margin-bottom: 3px; border: 1px solid transparent; border-radius: var(--radius-s); background: transparent; text-align: left; }
.admin-nav-item.active { background: var(--accent-soft); border-color: var(--accent-line); }
.admin-nav-item-label { font-size: var(--text-md); font-weight: 600; color: var(--ink); }
.admin-nav-item-hint { font-size: var(--text-xs); line-height: 1.5; color: var(--muted); white-space: normal; }
.admin-sidebar-foot { display: flex; align-items: center; gap: 8px; padding: 16px 20px; border-top: 1px solid var(--line); font-size: var(--text-sm); color: var(--muted); }
</style>
