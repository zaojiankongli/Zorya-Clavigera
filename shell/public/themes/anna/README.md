# 八奈见：正式生产素材复用

本目录复用 `WeKnora-0.8.0/frontend/src/assets/theme/anna/materials/` 中的正式生产素材，按用户指定从本机同级项目复制；不依赖原项目运行，也不在运行时请求外部素材。

来源通过实际引用确认：

- `frontend/src/main.ts` 加载 `anna-materials.css`。
- `AnnaWelcome.vue` 使用虹彩人物、蝴蝶结、飘带、花枝与四叶草。
- `AnnaComposerAccent.vue` 使用虹彩蝴蝶结。
- `views/auth/Login.vue` 使用樱花人物、花枝与纸伞。
- `materials/README.md` 将此目录标为当前生产素材，明确旧校服汽水系列已停用。

六款装饰直接使用 SVG：`iridescent-bow`、`iridescent-ribbon`、`sakura-branch`、`sakura-parasol`、`clover-corner`、`clover-sprig`。
复杂人物沿用同一正式 SVG 素材集的生产 PNG 精细渲染预览：`iridescent-character.png`、`sakura-character.png`。这与来源项目的加载策略一致，并非旧校服系列，不简化人物矢量细节。完整矢量母版仍位于来源项目的 `docs/dev/assets/anna-reference-pack/`，不装入本项目首屏。

`manifest.json` 记录来源路径、字节数与 SHA-256，所有图片字节保持原样。本记录只证明本地来源与内容一致性，不新赋予素材版权或修改上游授权。

用途：主窗主题场景、聊天空态、输入区署名、侧栏点缀、外观设置预览。装饰位不承载角色状态；静态主题画面不冒充 Live2D，也不修改早空的人格、记忆或身份。
