# Cubism SDK for Web 5-r.5

Unmodified upstream Framework sources, Core declarations and licenses are vendored here.
The redistributable minified Core and matching WebGL shaders are in
`shell/public/vendor/cubism`. Framework JavaScript/declarations are generated locally
by `pnpm cubism:build`; generated `dist` is not committed.

Source: https://cubism.live2d.com/sdk-web/bin/CubismSdkForWeb-5-r.5.zip

Archive SHA-256: `67064a7fb1812cf502f5c4a03bfe12cc638c75a621bb4acf06bb28763df06ba0`

Core, Framework and shaders must be upgraded together. No runtime CDN is used.
Framework uses the Live2D Open Software License. Core uses Live2D's proprietary
redistribution terms. See the preserved LICENSE, NOTICE and Core license files;
check the applicable Live2D publication/business terms before distribution.

The models under `shell/public/live2d` (lafei, xuefeng; declared in
`shell/src/avatar/live2d-models.json`) were selected by the workspace owner from
game-extracted collections and are copied unchanged. No model ownership or
redistribution license is asserted by this integration; they are development-time
test assets and must not ship until the licensing question is settled.
