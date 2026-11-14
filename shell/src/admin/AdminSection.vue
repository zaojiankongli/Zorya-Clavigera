<script setup lang="ts">
import type { AdminSectionId } from "./sections";

defineProps<{ id: AdminSectionId; label: string; hint: string }>();
defineSlots<{ default?: () => unknown }>();
</script>

<template>
  <section class="admin-section" data-admin-section :data-admin-section-id="id">
    <header class="admin-section-head">
      <p class="eyebrow">早空 · 管理</p>
      <h1 class="admin-section-title">{{ label }}</h1>
      <p class="admin-section-hint">{{ hint }}</p>
    </header>
    <div class="admin-section-body" data-admin-section-body>
      <slot />
    </div>
  </section>
</template>

<style scoped>
.admin-section { max-width: 1080px; margin: 0 auto; padding: 28px 32px 64px; }
.admin-section-head { padding-bottom: 20px; border-bottom: 1px solid var(--line); margin-bottom: 24px; }
.admin-section-title { margin: 8px 0 6px; font-family: var(--font-display); font-size: var(--text-3xl); font-weight: 500; color: var(--ink); }
.admin-section-hint { margin: 0; font-size: var(--text-md); color: var(--muted); line-height: 1.8; }
.admin-section-body { display: grid; gap: 22px; }
</style>
