# @soullink-emotion/engine 0.2.0-beta.1

Upstream dist artifacts are vendored here unmodified, following the same pattern as
`shell/vendor/cubism`: sources live under `shell/vendor/`, application code imports
them by relative path (`../../vendor/soullink-engine/dist/index`), and no npm
registry or runtime CDN is involved. `dist/` is pure ESM with zero runtime
dependencies (`sideEffects: false`); it is committed as-is because upstream is a
private npm workspace that never published this beta to a registry.

Source repository: https://github.com/nanlingyin/soullink-emotion-sdk
Local checkout used: `C:\Users\饶策\Desktop\me\soullink-emotion-sdk`
Commit: `02cd75ac0a085a87d84d1a885f1b33eca8742d53` (matches the research lock in
`docs/compose/spec/soullink-emotion-engine-research-20260926.md`)

Taken from upstream: `packages/engine/dist/` (all 9 files) and the root `LICENSE`
(Apache-2.0). `manifest.json` records the SHA-256 of every vendored file;
`tests/test_soullink_engine_contract.py` verifies the directory against it.
`dist/index.js.map` and `dist/internal.js.map` are byte-identical upstream: both
are empty source maps for pure re-export entry modules.

Upgrades replace the whole `dist/` directory, update `manifest.json` and the
commit above, and must pass the contract test before landing. The engine is a
beta; its public API and the speech-performance ownership boundary are pinned by
`shell/e2e/soullink-engine.test.mjs` rather than trusted as a compatibility
promise.