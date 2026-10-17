<script setup lang="ts">
import { ref } from "vue";
import { MessageCircle, BookHeart, Cable, Settings2, FolderKanban, BellRing, Coffee, Ellipsis, X, Sparkles } from "@lucide/vue";
import { useAppearance } from "../composables/useAppearance";
defineProps<{ view: string; pendingCount: number; connected: boolean }>();
const emit = defineEmits<{ navigate: [view: string] }>();
const { theme } = useAppearance();
const expanded = ref(false);
const groups = [
  { label: "日常相伴", items: [{ id: "chat", label: "相伴", icon: MessageCircle }, { id: "copresence", label: "共处", icon: Coffee }, { id: "memory", label: "记忆", icon: BookHeart }] },
  { label: "一起做点事", items: [{ id: "projects", label: "项目", icon: FolderKanban }, { id: "initiatives", label: "提议", icon: BellRing }, { id: "skills", label: "她会的", icon: Sparkles }] },
  { label: "连接与管理", items: [{ id: "channels", label: "渠道", icon: Cable }, { id: "settings", label: "设置", icon: Settings2 }] },
];
function navigate(id: string) { expanded.value = false; emit("navigate", id); }
</script>

<template>
  <aside class="nav-rail" :class="{ expanded }" @keydown.esc="expanded = false">
    <a class="brand-mark" href="#" aria-label="早空首页" @click.prevent="navigate('chat')"><span class="brand-symbol">早</span><span>早空<small>SORA COMPANION</small></span></a>
    <nav aria-label="主要导航">
      <div v-for="(group, index) in groups" :key="group.label" class="nav-group" :class="{ secondary: index > 0 }">
        <p class="group-label">{{ group.label }}</p>
        <button v-for="item in group.items" :key="item.id" :class="{ selected: view === item.id }" :aria-current="view === item.id ? 'page' : undefined" @click="navigate(item.id)">
          <component :is="item.icon" :size="19" :stroke-width="1.7" /><span>{{ item.label }}</span>
          <span v-if="item.id === 'settings' && pendingCount" class="approval-count" :aria-label="`${pendingCount} 项待批准`">{{ pendingCount }}</span>
        </button>
      </div>
      <button class="more-button" :class="{ selected: !['chat', 'copresence', 'memory'].includes(view) }" :aria-expanded="expanded" aria-controls="mobile-more" @click="expanded = !expanded"><component :is="expanded ? X : Ellipsis" :size="20" /><span>{{ expanded ? '收起' : '更多' }}</span></button>
      <div id="mobile-more" class="mobile-more" v-if="expanded"><span class="group-label">一起做点事 · 连接与管理</span><div class="more-grid"><template v-for="group in groups.slice(1)" :key="group.label"><button v-for="item in group.items" :key="item.id" :aria-current="view === item.id ? 'page' : undefined" @click="navigate(item.id)"><component :is="item.icon" :size="18" />{{ item.label }}<span v-if="item.id === 'settings' && pendingCount" class="approval-count">{{ pendingCount }}</span></button></template></div></div>
    </nav>
    <div class="rail-bottom"><img v-if="theme === 'anna'" src="/themes/anna/iridescent-bow.svg" alt="" width="36" height="30" /><span>{{ theme === 'anna' ? '虹彩日常 · 八奈见' : '留一点时间，相伴' }}</span><small><i class="status-dot" :class="{ online: connected }" />{{ connected ? '本机已连接' : '等待本机连接' }}</small></div>
  </aside>
</template>

<style scoped>
.nav-rail { display: flex; flex-direction: column; padding: 28px 16px 20px; border-right: 1px solid var(--line); background: var(--surface); min-height: 0; }
.brand-mark { display: flex; align-items: center; gap: 10px; text-decoration: none; font-size: 19px; font-weight: 650; padding: 0 6px; color: var(--ink); }
.brand-symbol { display: grid; place-items: center; width: 38px; height: 40px; border-radius: 13px 13px 13px 3px; background: var(--accent); color: white; font-family: var(--font-display); }
.brand-mark small { display: block; margin-top: 4px; font-size: 8px; letter-spacing: 1.5px; color: var(--muted); font-weight: 500; }
nav { flex: 1; overflow-y: auto; margin-top: 30px; }
.nav-group { margin-bottom: 22px; }
.group-label { margin: 0 12px 10px; color: var(--muted); font-size: 10px; letter-spacing: 1px; }
.nav-group button { position: relative; width: 100%; justify-content: flex-start; gap: 12px; margin: 3px 0; min-height: 44px; border: 0; background: transparent; color: var(--muted); border-radius: 10px; }
.nav-group button:hover { color: var(--ink); background: var(--surface-soft); }
.nav-group button.selected { color: var(--accent-strong); background: var(--accent-soft); font-weight: 600; }
.nav-group button.selected::before { content: ''; position: absolute; left: 0; width: 3px; height: 17px; background: var(--secondary); border-radius: 2px; }
.approval-count { display: inline-grid; place-items: center; min-width: 18px; height: 18px; font-size: 10px; background: var(--accent); color: white; border-radius: 20px; margin-left: auto; }
.rail-bottom { display: flex; flex-direction: column; gap: 10px; align-items: center; padding: 18px 0 0; font-size: 11px; color: var(--muted); border-top: 1px solid var(--line); }
.rail-bottom img { object-fit: contain; }
.rail-bottom small { display: flex; align-items: center; gap: 7px; font-size: 10px; }
.more-button, .mobile-more { display: none; }
@media (max-width: 1080px) and (min-width: 701px) {
  .nav-rail { padding: 24px 10px 16px; }
  .brand-mark { justify-content: center; padding: 0; }
  .brand-mark > span:last-child, .group-label, .rail-bottom > span, .rail-bottom small { display: none; }
  .nav-group button { flex-direction: column; gap: 5px; padding: 9px 0; font-size: 10px; }
  .nav-group { margin-bottom: 16px; }
  nav { margin-top: 22px; }
  .approval-count { position: absolute; top: 3px; right: 0; }
}
@media (max-width: 700px) {
  .nav-rail { position: fixed; z-index: 12; bottom: 0; left: 0; right: 0; padding: 6px 12px max(6px, env(safe-area-inset-bottom)); border: 0; border-top: 1px solid var(--line); }
  .brand-mark, .rail-bottom, .group-label, .nav-group.secondary { display: none; }
  nav { display: flex; overflow: visible; margin: 0; gap: 4px; }
  .nav-group:first-child { display: contents; }
  .nav-group button, .more-button { display: flex; flex-direction: column; flex: 1; justify-content: center; gap: 4px; min-height: 48px; padding: 5px; margin: 0; background: transparent; border: 0; font-size: 10px; color: var(--muted); }
  .more-button.selected { color: var(--accent-strong); background: var(--accent-soft); }
  .mobile-more { display: block; position: absolute; bottom: calc(100% + 8px); left: 12px; right: 12px; background: var(--surface); border: 1px solid var(--line); box-shadow: 0 8px 35px #203b5520; border-radius: 16px; padding: 18px; }
  .mobile-more .group-label { display: block; margin: 0 0 14px; }
  .more-grid { display: grid; grid-template-columns: 1fr 1fr; gap: 10px; }
}
</style>
