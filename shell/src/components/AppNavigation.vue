<script setup lang="ts">
import { MessageCircle, Settings2 } from "@lucide/vue";
import { useAppearance } from "../composables/useAppearance";
defineProps<{ view: string; connected: boolean }>();
const emit = defineEmits<{ navigate: [view: string]; openAdmin: [] }>();
const { theme } = useAppearance();
</script>

<template>
  <aside class="nav-rail">
    <a class="brand-mark" href="#" aria-label="早空首页" @click.prevent="emit('navigate', 'chat')"><span class="brand-symbol">早</span><span>早空<small>SORA COMPANION</small></span></a>
    <nav aria-label="主要导航">
      <div class="nav-group">
        <button class="nav-item" :class="{ selected: view === 'chat' }" :aria-current="view === 'chat' ? 'page' : undefined" @click="emit('navigate', 'chat')"><MessageCircle :size="19" :stroke-width="1.7" /><span>相伴</span></button>
        <button class="nav-item" data-admin-nav="open-admin" @click="emit('openAdmin')"><Settings2 :size="19" :stroke-width="1.7" /><span>管理</span></button>
      </div>
    </nav>
    <div class="rail-bottom"><img v-if="theme === 'anna'" src="/themes/anna/iridescent-bow.svg" alt="" width="36" height="30" /><span>{{ theme === 'anna' ? '虹彩日常 · 八奈见' : '留一点时间，相伴' }}</span><small><i class="status-dot" :class="{ online: connected }" />{{ connected ? '本机已连接' : '等待本机连接' }}</small></div>
  </aside>
</template>

<style scoped>
.nav-rail { position: relative; z-index: 1; display: flex; flex-direction: column; padding: 28px 16px 20px; border-right: 1px solid var(--line-soft); background: linear-gradient(180deg, var(--surface-raised), var(--surface)); min-height: 0; }
.brand-mark { display: flex; align-items: center; gap: 10px; text-decoration: none; font-family: var(--font-display); font-size: 19px; font-weight: 650; letter-spacing: 1px; padding: 0 6px; color: var(--ink); }
.brand-symbol { display: grid; place-items: center; width: 38px; height: 40px; border-radius: 13px 13px 13px 3px; background: linear-gradient(150deg, var(--accent), var(--accent-strong)); color: #fff; font-family: var(--font-display); box-shadow: 0 4px 12px var(--accent-glow); }
.brand-mark small { display: block; margin-top: 4px; font-size: 8px; letter-spacing: 1.5px; color: var(--muted); font-weight: 500; }
nav { flex: 1; overflow-y: auto; margin-top: 30px; }
.nav-group { display: grid; gap: 3px; }
.nav-item { position: relative; width: 100%; justify-content: flex-start; gap: 12px; margin: 3px 0; min-height: 44px; padding: 0 12px; border: 0; background: transparent; color: var(--muted); border-radius: 10px; }
.nav-item:hover { color: var(--ink); background: var(--surface-soft); }
.nav-item.selected { color: var(--accent-strong); background: var(--accent-soft); font-weight: 600; box-shadow: inset 0 0 0 1px var(--accent-line); }
.nav-item.selected::before { content: ''; position: absolute; left: 0; width: 3px; height: 17px; background: linear-gradient(180deg, var(--secondary), var(--accent)); border-radius: 2px; }
.rail-bottom { display: flex; flex-direction: column; gap: 10px; align-items: center; padding: 18px 0 0; font-size: 11px; color: var(--muted); border-top: 1px solid var(--line-soft); }
.rail-bottom img { object-fit: contain; }
.rail-bottom small { display: flex; align-items: center; gap: 7px; font-size: 10px; }
@media (max-width: 1080px) and (min-width: 701px) {
  .nav-rail { padding: 24px 10px 16px; }
  .brand-mark { justify-content: center; padding: 0; }
  .brand-mark > span:last-child, .rail-bottom > span, .rail-bottom small { display: none; }
  .nav-item { flex-direction: column; gap: 5px; padding: 9px 0; font-size: 10px; }
  nav { margin-top: 22px; }
}
@media (max-width: 700px) {
  .nav-rail { position: fixed; z-index: 12; bottom: 0; left: 0; right: 0; padding: 6px 12px max(6px, env(safe-area-inset-bottom)); border: 0; border-top: 1px solid var(--line-soft); background: var(--overlay); backdrop-filter: blur(14px); box-shadow: 0 -6px 24px var(--accent-glow); }
  .brand-mark, .rail-bottom { display: none; }
  nav { display: flex; overflow: visible; margin: 0; }
  .nav-group { display: flex; gap: 4px; width: 100%; }
  .nav-item { flex: 1; flex-direction: column; justify-content: center; gap: 4px; min-height: 48px; padding: 5px; margin: 0; font-size: 10px; color: var(--muted); }
}
</style>
