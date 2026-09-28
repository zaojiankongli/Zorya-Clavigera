import { readonly, shallowRef } from "vue";

export type AppearanceTheme = "anna" | "sora";
export type AppearanceScene = "iridescent" | "sakura";
export type AppearancePortrait = "illustration" | "live2d";

type Appearance = {
  theme: AppearanceTheme;
  scene: AppearanceScene;
  portrait: AppearancePortrait;
};

const STORAGE_KEY = "sora.appearance.v1";
const theme = shallowRef<AppearanceTheme>("anna");
const scene = shallowRef<AppearanceScene>("iridescent");
const portrait = shallowRef<AppearancePortrait>("illustration");
let listeningWindow: Window | undefined;

function normalize(value: unknown): Appearance {
  const data = value !== null && typeof value === "object" && !Array.isArray(value)
    ? value as Record<string, unknown>
    : {};
  return {
    theme: data.theme === "sora" ? "sora" : "anna",
    scene: data.scene === "sakura" ? "sakura" : "iridescent",
    portrait: data.portrait === "live2d" ? "live2d" : "illustration",
  };
}

function decode(raw: string | null): Appearance {
  try {
    return normalize(raw === null ? null : JSON.parse(raw));
  } catch {
    return normalize(null);
  }
}

function apply(next: Appearance) {
  theme.value = next.theme;
  scene.value = next.scene;
  portrait.value = next.portrait;
  if (typeof document !== "undefined") {
    document.documentElement.dataset.theme = next.theme;
  }
}

function onStorage(event: StorageEvent) {
  if (event.key !== STORAGE_KEY && event.key !== null) return;
  try {
    // Ignore sessionStorage events; null also permits synthetic storage events.
    if (event.storageArea !== null && event.storageArea !== listeningWindow?.localStorage) return;
  } catch {
    return;
  }
  // Removal/clear resets defaults. Never echo remote changes back into storage.
  apply(decode(event.key === null ? null : event.newValue));
}

function initialize() {
  if (typeof window === "undefined" || listeningWindow) return;
  listeningWindow = window;
  window.addEventListener("storage", onStorage);
  try {
    apply(decode(window.localStorage.getItem(STORAGE_KEY)));
  } catch {
    apply(normalize(null));
  }
}

function update(patch: Partial<Appearance>) {
  initialize();
  const next = normalize({ theme: theme.value, scene: scene.value, portrait: portrait.value, ...patch });
  apply(next);
  try {
    listeningWindow?.localStorage.setItem(STORAGE_KEY, JSON.stringify(next));
  } catch {
    // Restricted storage/quota must not prevent in-memory appearance changes.
  }
}

const appearance = {
  theme: readonly(theme),
  scene: readonly(scene),
  portrait: readonly(portrait),
  setTheme: (value: AppearanceTheme) => update({ theme: value }),
  setScene: (value: AppearanceScene) => update({ scene: value }),
  setPortrait: (value: AppearancePortrait) => update({ portrait: value }),
};

/** Window-local singleton containing visual preferences only, never character state. */
export function useAppearance() {
  initialize();
  return appearance;
}

// Component unmounts must not remove a listener still used elsewhere in this window.
if (import.meta.hot) {
  import.meta.hot.dispose(() => {
    listeningWindow?.removeEventListener("storage", onStorage);
    listeningWindow = undefined;
  });
}

