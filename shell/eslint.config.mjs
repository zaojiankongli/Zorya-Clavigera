import js from "@eslint/js";
import pluginVue from "eslint-plugin-vue";
import { withVueTs, vueTsConfigs } from "@vue/eslint-config-typescript";
import globals from "globals";

// The lint contract for the shell (Vue 3 + TypeScript).
//
// It encodes the documented Vue best practices (the vue-best-practices skill:
// reactivity / sfc / component-data-flow / composables) plus the project rules,
// and it deliberately does NOT encode formatting. The shell keeps dense one-line
// templates on purpose (App.vue, ChatPane.vue and the cards are written that way
// so a template reads as one screen of markup), so `flat/recommended` is not
// extended -- its layout rules alone produced 1600+ warnings about line breaks
// and indentation, none of them a defect. The substantive rules from
// `flat/recommended` / `flat/strongly-recommended` that this project wants are
// listed explicitly below, so the list is a decision and not an inheritance.
//
// Scope: hand-written shell sources only. `vendor/` is vendored Cubism, `dist/`
// is build output, `src-tauri/` is Rust and `e2e/` is Playwright Node scripts.

export default withVueTs(
  {
    ignores: [
      "dist/**",
      "node_modules/**",
      "src-tauri/**",
      "vendor/**",
      "e2e/**",
      "public/**",
      "output/**",
    ],
  },
  js.configs.recommended,
  pluginVue.configs["flat/essential"],
  vueTsConfigs.recommendedTypeChecked,
  {
    files: ["src/**/*.{ts,vue}"],
    languageOptions: {
      ecmaVersion: 2022,
      sourceType: "module",
      globals: { ...globals.browser },
    },
    rules: {
      // --- Vue: template safety and naming (no layout opinions) -------------
      "vue/no-v-html": "error",
      "vue/require-v-for-key": "error",
      "vue/no-use-v-if-with-v-for": "error",
      "vue/no-template-shadow": "error",
      "vue/component-definition-name-casing": ["error", "PascalCase"],
      "vue/prop-name-casing": ["error", "camelCase"],
      "vue/attribute-hyphenation": ["error", "always"],
      "vue/v-on-event-hyphenation": ["error", "always"],
      "vue/require-prop-types": "error",
      "vue/require-explicit-emits": "error",
      "vue/no-mutating-props": "error",
      "vue/no-side-effects-in-computed-properties": "error",
      "vue/one-component-per-file": "error",
      "vue/no-template-target-blank": "error",
      // The shell has one global stylesheet (theme.css); every SFC style block
      // must stay scoped so a component cannot leak selectors into the others.
      "vue/enforce-style-attribute": ["error", { allow: ["scoped"] }],

      // --- Vue: Composition API + typed contracts (skill: composables /
      //     component-data-flow). These are the rules that keep a new component
      //     from drifting back to Options API or untyped props/emits.
      "vue/component-api-style": ["error", ["script-setup"]],
      "vue/define-props-declaration": ["error", "type-based"],
      "vue/define-emits-declaration": ["error", "type-based"],
      "vue/define-macros-order": ["error", { order: ["defineProps", "defineEmits"] }],
      "vue/prefer-use-template-ref": "error",
      "vue/require-typed-ref": "error",
      "vue/no-ref-object-reactivity-loss": "error",
      "vue/prefer-separate-static-class": "error",
      "vue/no-empty-component-block": "error",
      // A slot used by a caller but never declared is a contract nobody can read
      // from the component itself (ChatPane's `top` was exactly that).
      "vue/require-explicit-slots": "error",

      // --- TypeScript --------------------------------------------------------
      "@typescript-eslint/no-unused-vars": [
        "error",
        { argsIgnorePattern: "^_", varsIgnorePattern: "^_", caughtErrorsIgnorePattern: "^_" },
      ],
      "@typescript-eslint/no-explicit-any": "error",
      "@typescript-eslint/consistent-type-imports": [
        "error",
        { prefer: "type-imports", fixStyle: "inline-type-imports" },
      ],
      "@typescript-eslint/no-non-null-assertion": "error",

      // `no-unnecessary-type-assertion` is OFF, with evidence rather than taste.
      // ESLint's TypeScript service resolves a `.vue` import through the shim in
      // `src/vite-env.d.ts` (`DefineComponent<{}, {}, any>`), so a prop like
      // `send: SendFn` arrives as `any` and `reply.payload as unknown as VaultStatus`
      // LOOKS redundant. vue-tsc resolves the real SFC types and rejects the
      // "fixed" version: running `--fix` on this rule produced 13 type errors in
      // `vue-tsc --noEmit` across six components. Two checkers disagree, and the one
      // that gates the build wins.
      "@typescript-eslint/no-unnecessary-type-assertion": "off",

      // --- General -----------------------------------------------------------
      "no-console": ["warn", { allow: ["warn", "error"] }],
      "no-debugger": "error",
      eqeqeq: ["error", "smart"],
      "prefer-const": "error",
      "no-var": "error",
      "object-shorthand": "warn",
    },
  },
  {
    // The Vue type shim is generated boilerplate: `{}`/`any` are the shape of
    // the module declaration itself, not a choice we can type more narrowly.
    files: ["src/vite-env.d.ts"],
    rules: {
      "@typescript-eslint/no-empty-object-type": "off",
      "@typescript-eslint/no-explicit-any": "off",
    },
  },
);