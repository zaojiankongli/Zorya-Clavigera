// 管理端浏览器 e2e：真实 Core、真实 Chromium、真实点击。
//
// 与 settings-form.e2e.mjs 的区别：这里不替换任何桥接，也不启动自己的 Core。
// 页面由 Core 在 loopback 托管，取令牌、连 WS、读写配置都走生产路径。
//
// 用法：ADMIN_URL=http://127.0.0.1:<port> ADMIN_DATA_ROOT=<根目录> node e2e/admin.e2e.mjs
//
// ADMIN_DATA_ROOT 是「根目录」，里面同时有 `config/` 与数据目录；它对应 Core 的
// SORA_DATA_ROOT。把 Core 的数据目录指到 `<根>/data` 启动时，配置写到
// `<根>/config/`，与数据目录同级——把这里指向 `<根>/data` 会读不到刚保存的文件。
// 想一次跑完整趟（含「重启后自行重连」）用 `core/scripts/e2e_admin.py`：它负责
// 起 Core 并在重启后拉起来。

import assert from "node:assert/strict";
import { chromium } from "playwright";
import { mkdirSync, readFileSync } from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

const HERE = path.dirname(fileURLToPath(import.meta.url));
const REPO = path.resolve(HERE, "../..");
const RUN_ROOT = path.join(REPO, "core", "dist", "admin-browser-e2e");
mkdirSync(RUN_ROOT, { recursive: true });
// Playwright 在 OS 临时根建目录，这台机器对子进程不可写，先重定向。
process.env.TEMP = RUN_ROOT;
process.env.TMP = RUN_ROOT;
process.env.TMPDIR = RUN_ROOT;

const BASE = process.env.ADMIN_URL || "http://127.0.0.1:57702";
const DATA_ROOT = process.env.ADMIN_DATA_ROOT;
const CFG = DATA_ROOT ? path.join(DATA_ROOT, "config", "provider-env.json") : null;

const results = [];
const pageErrors = [];
const failedResponses = [];
function passed(name, detail) {
  results.push({ step: name, ok: true, detail });
  console.log("PASS " + name + (detail ? " | " + detail : ""));
}

const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

let browser;
try {
  browser = await chromium.launch({ headless: true });
  const context = await browser.newContext();
  const page = await context.newPage();
  page.on("pageerror", (err) => pageErrors.push(String(err)));
  page.on("console", (msg) => { if (msg.type() === "error") pageErrors.push(msg.text()); });
  page.on("response", (resp) => {
    if (resp.status() >= 400) failedResponses.push(resp.status() + " " + resp.url());
  });

  await page.goto(BASE + "/admin", { waitUntil: "domcontentloaded" });
  await page.locator("[data-admin-app]").waitFor({ timeout: 15000 });
  passed("页面挂载", "data-admin-app 存在");

  // WS 鉴权成功后顶部徽章与侧栏页脚都会变。
  await page.locator('[data-admin-authed="true"]').waitFor({ timeout: 20000 });
  passed("取得令牌并连上 WS", "data-admin-authed=true");

  const navIds = await page.locator("[data-admin-nav-item]").evaluateAll(
    (nodes) => nodes.map((n) => n.getAttribute("data-admin-nav-item")),
  );
  const expected = ["overview", "channels", "models", "memory", "autonomy", "broadcast", "appearance", "system"];
  assert.deepEqual(navIds, expected);
  passed("八个分区", navIds.join(", "));

  // 概览页用 health.get 与 autonomy.status 的真实应答渲染。读数是异步到的，
  // 先等它画出来再断言：直接读会读到「尚未读到服务健康数据」，把渲染时延当成失败。
  const healthBlock = page.locator("[data-admin-overview-health]");
  await healthBlock.filter({ hasText: "版本" }).waitFor({ timeout: 20000 });
  const overviewText = await healthBlock.innerText();
  assert.match(overviewText, /0\.1\.1|版本/);
  const statusCards = await page.locator("[data-admin-status-card]").count();
  assert.ok(statusCards >= 6, "六张自主状态卡片应渲染");
  passed("概览页真实数据", "版本=" + overviewText.replace(/\s+/g, " ").slice(0, 60) + " 状态卡片=" + statusCards);

  // hash 定位：交互端的外观按钮会打开 /admin#appearance。
  await page.goto(BASE + "/admin#appearance", { waitUntil: "domcontentloaded" });
  await page.locator('[data-admin-nav-item="appearance"].active').waitFor({ timeout: 15000 });
  passed("hash 定位", "#appearance 选中外观分区");

  // 外观设置搬到管理端后，主题与场景切换、姿态重置都在这里真实点击一次。
  // 场景选项只在 anna 皮肤下显示，先切场景再切皮肤，顺序反了控件会被 v-if 移走。
  const sakuraRadio = page.locator("[data-admin-panel='AppearanceSettings'] input[aria-label='樱花小憩场景']");
  await sakuraRadio.check();
  assert.equal(await sakuraRadio.isChecked(), true);
  const soraRadio = page.locator("[data-admin-panel='AppearanceSettings'] input[aria-label='Sora 原有皮肤']");
  await soraRadio.check();
  assert.equal(await page.locator("html").getAttribute("data-theme"), "sora");
  passed("管理端外观分区切换主题与场景", "scene=sakura, data-theme=sora");

  await page.locator('[data-testid="presentation-reset"]').click();
  const resetNotice = page.locator('[data-testid="presentation-reset-notice"]');
  await resetNotice.waitFor({ timeout: 20000 });
  assert.match(await resetNotice.innerText(), /默认姿态/);
  passed("管理端可重置她的姿态");

  // models 分区：表单必须读到本机配置，不能显示 Tauri 专属的停用提示。
  await page.locator('[data-admin-nav-item="models"]').click();
  await page.locator("[data-admin-panel='ProviderConfig'] input").first().waitFor({ timeout: 15000 });
  const bodyText = await page.locator("[data-admin-panel='ProviderConfig']").innerText();
  assert.ok(!bodyText.includes("请在桌面应用内配置"), "浏览器管理端不应出现 Tauri 停用提示");
  const modelProfile = await page.locator("[data-admin-panel='ProviderConfig'] select").first().inputValue();
  const inputs = await page.locator("[data-admin-panel='ProviderConfig'] input[aria-label]").evaluateAll(
    (nodes) => nodes.map((n) => ({ label: n.getAttribute("aria-label"), value: n.value })),
  );
  const baseUrl = inputs.find((i) => i.label && i.label.includes("网关地址"));
  passed("Provider 表单读到本机配置", "档位=" + modelProfile + " 网关地址=" + (baseUrl ? baseUrl.value : "未找到"));

  // channels 分区：QQ 身份采纳按钮不再被 isTauri() 挡住。
  await page.locator('[data-admin-nav-item="channels"]').click();
  await page.locator("[data-admin-panel='ChannelsPanel']").waitFor({ timeout: 15000 });
  const channelsText = await page.locator("[data-admin-panel='ChannelsPanel']").innerText();
  assert.ok(!channelsText.includes("请在桌面应用内采纳"), "浏览器里不该出现采纳停用提示");
  passed("渠道面板可用", channelsText.replace(/\s+/g, " ").slice(0, 80));

  // 技能面板接进管理端：真实渲染列表或空态，只读摘要与待接占位都不该再出现。
  await page.locator('[data-admin-nav-item="autonomy"]').click();
  const skillsPanel = page.locator("[data-admin-panel='SkillsPanel']");
  await skillsPanel.waitFor({ timeout: 15000 });
  await skillsPanel.locator(".skills-empty, .skills-row").first().waitFor({ timeout: 15000 });
  const skillsText = await skillsPanel.innerText();
  assert.ok(!skillsText.includes("待接入"), "技能面板仍有待接占位");
  passed("管理端技能面板可交互", "列表或空态已渲染");

  // 主动提议面板也接进来了：开口模式从 Core 读回，不是本地默认值。
  const initiativesPanel = page.locator("[data-admin-panel='InitiativesPanel']");
  await initiativesPanel.waitFor({ timeout: 15000 });
  await initiativesPanel.locator("[data-testid='initiative-mode']").waitFor({ timeout: 15000 });
  const pressedModes = await initiativesPanel
    .locator(".mode-chip[aria-pressed='true']")
    .count();
  assert.equal(pressedModes, 1, "开口模式没有唯一选中项");
  passed("管理端主动提议面板可交互", "开口模式已从 Core 读回");

  // 项目面板接进来：内容块渲染，且有一只「证据来源会话」选择器（管理端没有
  // 聊天上下文，跑步骤要显式挑一段会话）。
  const projectPanel = page.locator("[data-admin-panel='ProjectPanel']");
  await projectPanel.waitFor({ timeout: 15000 });
  const evidenceSelect = page.locator("[data-admin-evidence-conversation]");
  await evidenceSelect.waitFor({ timeout: 15000 });
  passed(
    "管理端项目面板可交互",
    "会话选择器 " + (await evidenceSelect.locator("option").count()) + " 项",
  );

  // 记忆半块：用户事实与好奇心按记忆模式渲染，数据经请求读取。
  // P-184 账本：推流与播出、自主页上的只读读数要真的渲染出来，钩子也要被旅程
  // 引用——没人看的表面与没人验证的表面是同一种问题。
  await page.locator('[data-admin-nav-item="broadcast"]').click();
  await page.locator('[data-admin-panel="BroadcastStageSummary"]').waitFor({ timeout: 15000 });
  for (const hook of [
    "broadcast-stage",
    "stage-programme",
    "stage-topic",
    "stage-scene-switch",
    "stage-alerts",
    "stage-obs",
  ]) {
    await page.locator(`[data-testid="${hook}"]`).waitFor({ timeout: 15000 });
  }
  passed("推流与播出分区渲染播出摘要", "六个钩子都在");
  await page.locator('[data-admin-nav-item="autonomy"]').click();
  for (const hook of ["autonomy-desktop", "autonomy-audience-pool"]) {
    await page.locator(`[data-testid="${hook}"]`).waitFor({ timeout: 15000 });
  }
  passed("自主页渲染桌面动作与观众池读数", "两个钩子都在");

  await page.locator('[data-admin-nav-item="memory"]').click();
  const memoryPanel = page.locator("[data-admin-panel='SettingsPanel']");
  await memoryPanel.waitFor({ timeout: 15000 });
  await memoryPanel.locator("[data-testid='user-facts']").waitFor({ timeout: 15000 });
  passed("管理端记忆面板可交互", "用户事实区块已渲染");
  // 只读摘要曾宣称「完整操作面板…尚未接入」，而那个面板就在同一个分区里。
  const summaryText = await page
    .locator("[data-admin-summary-id='memory-capacity']")
    .innerText();
  assert.ok(
    !summaryText.includes("待接入") && !summaryText.includes("尚未接入"),
    "容量摘要仍宣称完整面板待接入: " + summaryText,
  );
  passed("管理端容量摘要不再宣称面板待接入", summaryText.replace(/s+/g, " ").slice(0, 60));

  // 设置半块：待批准清单问 Core 要（tool.approvals），连接内的观察不显示。
  await page.locator('[data-admin-nav-item="system"]').click();
  const settingsPanel = page.locator("[data-admin-mode='settings']");
  await settingsPanel.waitFor({ timeout: 15000 });
  await settingsPanel.locator("[data-admin-approvals-refresh]").waitFor({ timeout: 15000 });
  passed("管理端设置面板可交互", "待批准入口已渲染");

  // 设置面板搬到管理端后，窄屏分区溢出审计也跟着搬过来。含一个注入 600px
  // 的负对照，证明这个审计本身能看见溢出，而不是永远报绿。
  await page.setViewportSize({ width: 390, height: 844 });
  const adminMain = page.locator("[data-admin-main]");
  const overflowBySection = {};
  for (const id of ["overview", "channels", "models", "memory", "autonomy", "broadcast", "appearance", "system"]) {
    await page.locator('[data-admin-nav-item="' + id + '"]').click();
    await sleep(150);
    overflowBySection[id] = await adminMain.evaluate(
      (el) => el.scrollWidth - Math.ceil(el.getBoundingClientRect().width));
  }
  console.log("ADMIN_390_OVERFLOW " + JSON.stringify(overflowBySection));
  // 内容宽的分区允许在主内容区里横向滚动；页面本身不能被撑破。
  const pageOverflow = await page.evaluate(
    () => document.documentElement.scrollWidth - window.innerWidth);
  assert.ok(pageOverflow <= 1, "管理端在 390px 下页面不应横向破版: " + pageOverflow);
  const controlCaught = await adminMain.evaluate((el) => {
    const probe = document.createElement("div");
    probe.style.width = "600px";
    el.appendChild(probe);
    const caught = el.scrollWidth > Math.ceil(el.getBoundingClientRect().width) + 1;
    probe.remove();
    return caught;
  });
  assert.ok(controlCaught, "注入的 600px 探针必须被溢出审计发现");
  passed("管理端 390px 不破版（含负对照）", "页面溢出=" + pageOverflow + ", 分区内容溢出=" + JSON.stringify(overflowBySection));
  await page.setViewportSize({ width: 1280, height: 900 });

  // 真实保存：改一个明文键，点按钮，验证磁盘与 Core 重启后的页面状态。
  await page.locator('[data-admin-nav-item="models"]').click();
  await page.locator("[data-admin-panel='ProviderConfig'] input").first().waitFor({ timeout: 15000 });
  // SORA_MODEL_PROFILE=offline-v1 时网关地址被 VisibleWhen 隐藏，改用始终可见的
  // OBS WebSocket 地址（无 visible_when）。找不到就让断言失败，不退回随便一个 input。
  const marker = "ws://127.0.0.1:59999";
  const target = page.locator("[data-admin-panel='ProviderConfig'] input[aria-label='OBS WebSocket 地址']");
  // 等这一只元素本身出现，不先数一次输入框：面板重挂时字段是异步渲染的，
  // 瞬时的 count 会把「还没画出来」当成「没有这一行」（实测在这台机器上会闪）。
  await target.waitFor({ timeout: 15000 });
  await target.fill(marker);
  // 新数据根里第一次保存前文件不存在，读不到按空配置处理，不让脚本提前退出。
  function readCfg() {
    if (!CFG) return null;
    try { return JSON.parse(readFileSync(CFG, "utf-8")); } catch { return {}; }
  }
  const before = readCfg();
  // 保存前的控制台必须干净；重启期间资源请求失败属于预期，单独记录。
  console.log("FAILED_RESPONSES " + JSON.stringify(failedResponses));
  assert.equal(pageErrors.length, 0, "保存前浏览器控制台不应有错误: " + pageErrors.join(" | "));
  passed("浏览器控制台无错误（保存前）", pageErrors.length + " 条");
  const errorsBeforeSave = pageErrors.length;
  await page.locator("[data-admin-panel='ProviderConfig'] .save-button").click();
  await sleep(2500);
  const after = readCfg();
  const saved = after && Object.values(after).includes(marker);
  const formText = await page.locator("[data-admin-panel='ProviderConfig']").innerText();
  console.log("SAVE_FORM " + formText.replace(/\s+/g, " ").slice(0, 260));
  assert.ok(saved, "浏览器点保存后磁盘应出现 " + marker);
  passed("浏览器点击保存写入磁盘", "命中=" + !!saved + " 写入前键数=" + Object.keys(before || {}).length);

  // 重启后页面能否自行恢复：这一步如实记录，不断言通过。
  let recovered = false;
  try {
    await page.locator('[data-admin-authed="true"]').waitFor({ timeout: 12000 });
    recovered = true;
  } catch {
    recovered = false;
  }
  const banner = await page.locator("[data-admin-error]").allInnerTexts();
  console.log("OBSERVATION 重启后页面 authed=" + recovered + " errors=" + JSON.stringify(banner));
  console.log("OBSERVATION 重启期间新增控制台错误=" + (pageErrors.length - errorsBeforeSave));
  assert.ok(recovered, "保存触发 Core 重启后，管理端应自行重新连上");
  passed("重启后页面自动恢复", banner.join(" | ") || "无连接错误");
  console.log("RESTART_NOISE " + JSON.stringify(pageErrors.slice(errorsBeforeSave)));
  results.push({ step: "重启后页面恢复", ok: recovered, detail: banner.join(" | ") });

  // 重启后的 Core 是另一个进程；它读同一份文件才说明配置真的到了桌面端。
  const freshSession = await fetch(BASE + "/admin/session").then((r) => r.json());
  const freshCfg = await fetch(BASE + "/admin/provider-config", {
    headers: { "X-Sora-Admin-Token": freshSession.token },
  }).then((r) => r.json());
  assert.equal(freshCfg.values.SORA_OBS_URL, marker, "重启后的 Core 应读到浏览器保存的值");
  passed("重启后新 Core 读到保存的配置", "SORA_OBS_URL=" + freshCfg.values.SORA_OBS_URL);

  // 生产形状的英文拒绝要在表单里读成中文句子，原始原因作为「技术原因」保留。
  // 用真实浏览器拦截 /admin/provider-config 的 GET，重新加载页面触发一次读取。
  let intercepted = 0;
  await page.route((url) => url.pathname === "/admin/provider-config", async (route) => {
    if (route.request().method() !== "GET") return route.continue();
    intercepted += 1;
    return route.fulfill({
      status: 500,
      contentType: "application/json",
      body: JSON.stringify({ status: "rejected", error: { code: "read provider env failed" } }),
    });
  });
  // 只改 hash 不会重新加载文档，组件不会重新调用 load()；必须真的 reload。
  await page.reload({ waitUntil: "domcontentloaded" });
  await page.locator("[data-admin-app]").waitFor({ timeout: 15000 });
  const formError = page.locator("[data-admin-panel='ProviderConfig'] .error");
  try {
    await formError.waitFor({ timeout: 12000 });
  } catch {
    const panel = await page.locator("[data-admin-panel='ProviderConfig']").innerText();
    console.log("DIAG intercepted=" + intercepted + " panel=" + JSON.stringify(panel.slice(0, 400)));
    throw new Error("注入的读取失败没有渲染成错误行");
  }
  console.log("DIAG intercepted=" + intercepted);
  const mapped = (await formError.innerText()).replace(/\s+/g, " ");
  assert.ok(mapped.includes("Provider 配置读取失败"), mapped);
  assert.ok(mapped.includes("技术原因"), mapped);
  assert.ok(mapped.includes("read provider env failed"), mapped);
  passed("英文拒绝渲染成中文句子并保留原始原因", mapped.slice(0, 120));
  await page.unroute((url) => url.pathname === "/admin/provider-config");

  console.log("ADMIN_E2E_RESULT " + JSON.stringify(results));
} finally {
  if (browser) await browser.close();
}
