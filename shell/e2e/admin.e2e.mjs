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
import { DatabaseSync } from "node:sqlite";
import { fileURLToPath } from "node:url";

const HERE = path.dirname(fileURLToPath(import.meta.url));
const REPO = path.resolve(HERE, "../..");
const RUN_ROOT = path.join(REPO, "core", "dist", "admin-browser-e2e");
mkdirSync(RUN_ROOT, { recursive: true });
// 记忆系统面板的目视证据：读数与列表由这条旅程写入的真实数据渲染。
const ARTIFACTS = path.join(REPO, "output", "playwright", "admin");
mkdirSync(ARTIFACTS, { recursive: true });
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

// 管理端记忆面板的读数要与 Core 的同一份应答对齐，所以这条旅程自己开一条管理端
// WS：先经真实 IPC 写入几条记忆，再用同一条命令读回期望值，最后与页面逐项比对。
// 页面读的是真实的独立记忆库，没有替身。
function makeAdminRequestId(counter) {
  return "00000000-0000-4000-8000-" + String(counter).padStart(12, "0");
}

async function openAdminSocket(base) {
  const session = await fetch(base + "/admin/session").then((response) => response.json());
  const socket = new WebSocket(base.replace(/^http/, "ws") + "/ws");
  const pending = new Map();
  let counter = 0;

  await new Promise((resolve, reject) => {
    const timer = setTimeout(() => reject(new Error("管理端 WS 打开超时")), 15000);
    socket.addEventListener("open", () => { clearTimeout(timer); resolve(); }, { once: true });
    socket.addEventListener("error", () => { clearTimeout(timer); reject(new Error("管理端 WS 打开失败")); }, { once: true });
  });

  socket.addEventListener("message", (event) => {
    const message = JSON.parse(String(event.data));
    const entry = message.reply_to ? pending.get(message.reply_to) : undefined;
    if (!entry) return;
    pending.delete(message.reply_to);
    clearTimeout(entry.timer);
    if (message.type === "error") {
      entry.reject(new Error("Core 拒绝 " + entry.type + "：" + (message.payload?.code ?? "") + " " + (message.payload?.message ?? "")));
      return;
    }
    entry.resolve(message.payload ?? {});
  });

  const authed = new Promise((resolve, reject) => {
    const timer = setTimeout(() => reject(new Error("管理端 WS 鉴权超时")), 15000);
    function onMessage(event) {
      const message = JSON.parse(String(event.data));
      if (message.type !== "hello.ack") return;
      clearTimeout(timer);
      socket.removeEventListener("message", onMessage);
      resolve();
    }
    socket.addEventListener("message", onMessage);
  });
  socket.send(JSON.stringify({ v: 1, revision: 0, type: "auth", payload: { token: session.token } }));
  await authed;

  function request(type, payload = {}) {
    counter += 1;
    const id = makeAdminRequestId(counter);
    return new Promise((resolve, reject) => {
      const timer = setTimeout(() => {
        pending.delete(id);
        reject(new Error("Core 应答超时：" + type));
      }, 20000);
      pending.set(id, { resolve, reject, timer, type });
      socket.send(JSON.stringify({ v: 1, revision: 0, id, type, payload }));
    });
  }

  return { request, close: () => socket.close() };
}

let adminSocket = null;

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
  // 两块读数各自异步到达：等自主状态的卡片本身出现，别把渲染时延当成缺陷。
  await page.locator("[data-admin-overview-autonomy] [data-admin-status-card]").first().waitFor({ timeout: 30000 });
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

  // 记忆系统面板：先用真实 IPC 写入几条记忆（同一句话先后两个值会留下一条冲突），
  // 再把同一条 WS 读到的 memory.provider_status / autonomy.status 作为页面数值的
  // 对照。页面读的是真实独立记忆库。
  adminSocket = await openAdminSocket(BASE);
  const memorySeed = [
    { type: "fact", scope: "private", privacy: "private", claim: { subject: "阿策", predicate: "喜欢", object: "咖啡", value: "咖啡" }, narrative: "阿策喜欢咖啡。", source: "admin-e2e", confidence: 0.8 },
    { type: "fact", scope: "private", privacy: "private", claim: { subject: "阿策", predicate: "喜欢", object: "咖啡", value: "拿铁" }, narrative: "阿策喜欢拿铁。", source: "admin-e2e", confidence: 0.9 },
    // 置信度取 1.0：检索会提升命中条目的置信度，取上限后详情里的百分比才是稳定值。
    { type: "fact", scope: "private", privacy: "private", claim: { subject: "阿策", predicate: "喜欢", object: "音乐", value: "音乐" }, narrative: "阿策喜欢音乐。", source: "admin-e2e", confidence: 1.0 },
    { type: "relationship", scope: "private", privacy: "private", claim: { subject: "阿策", predicate: "close", object: "小林", value: "小林" }, narrative: "阿策和小林关系很好。", source: "admin-e2e", confidence: 0.8 },
    { type: "episode", scope: "private", privacy: "private", claim: { subject: "private", predicate: "episode", object: "傍晚一起散步", value: "傍晚一起散步" }, narrative: "傍晚一起散步。", source: "admin-e2e", confidence: 0.8 },
    { type: "fact", scope: "group:e2e-room", privacy: "private", claim: { subject: "群友", predicate: "喜欢", object: "钓鱼", value: "钓鱼" }, narrative: "群友喜欢钓鱼。", source: "admin-e2e", confidence: 0.8 },
    // 人物档案：relationship 记下人物条目；同作用域、主语等于他名字的条目才是
    // 他名下的事实。老王只有条目没有事实，用来看空事实那一支。
    { type: "relationship", scope: "private", privacy: "private", claim: { subject: "阿策", predicate: "familiar", object: "老王", value: "老王" }, narrative: "阿策和老王刚认识。", source: "admin-e2e", confidence: 0.7 },
    { type: "fact", scope: "private", privacy: "private", claim: { subject: "小林", predicate: "喜欢", object: "钓鱼", value: "钓鱼" }, narrative: "小林喜欢钓鱼。", source: "admin-e2e", confidence: 0.7 },
  ];
  const importReceipt = await adminSocket.request("memory.import", { records: memorySeed });
  assert.equal(importReceipt.imported, memorySeed.length, "每条种子记忆都应写入独立记忆库");
  const seededStatus = await adminSocket.request("memory.provider_status");
  const seededAutonomy = await adminSocket.request("autonomy.status");
  const seededInsights = await adminSocket.request("memory.insights", { limit: 20 });
  const seededSuppressions = await adminSocket.request("memory.suppressions", { action: "list" });
  assert.ok(seededStatus.items >= 1, "独立记忆库应有活动条目");
  assert.ok(seededStatus.by_scope.private >= 1, "私聊作用域应有条目: " + JSON.stringify(seededStatus.by_scope));
  assert.ok(seededAutonomy.memory, "autonomy.status 应带 memory 读数");
  console.log("SEEDED_MEMORY " + JSON.stringify({ items: seededStatus.items, by_scope: seededStatus.by_scope, by_type: seededAutonomy.memory.by_type }));

  await page.locator('[data-admin-nav-item="memory"]').click();
  const memorySystem = page.locator("[data-memory-system]");
  await memorySystem.waitFor({ timeout: 20000 });
  const providerName = page.locator("[data-memory-provider-name]");
  await providerName.waitFor({ timeout: 20000 });
  const providerText = (await providerName.innerText()).trim();
  assert.equal(providerText, seededStatus.provider, "provider 卡片应显示 memory.provider_status 的 provider");
  assert.equal(
    await page.locator("[data-memory-provider] [data-memory-health]").getAttribute("data-memory-health"),
    seededStatus.healthy ? "healthy" : "unhealthy",
    "健康徽章应来自 memory.provider_status 的 healthy",
  );
  const itemsCard = page.locator('[data-admin-status="items"] .status-card-scalar');
  await itemsCard.waitFor({ timeout: 20000 });
  assert.equal((await itemsCard.innerText()).trim(), String(seededStatus.items), "条目卡片应等于 provider_status.items");
  assert.equal((await page.locator('[data-admin-status="events"] .status-card-scalar').innerText()).trim(), String(seededStatus.events), "事件卡片应等于 provider_status.events");
  passed("记忆 provider 卡片来自 memory.provider_status", "provider=" + providerText + " items=" + seededStatus.items + " events=" + seededStatus.events);

  const privateScopeRow = page.locator('[data-memory-scope-distribution] [data-scope="private"]');
  await privateScopeRow.waitFor({ timeout: 20000 });
  assert.equal(
    await privateScopeRow.locator("[data-count]").getAttribute("data-count"),
    String(seededStatus.by_scope.private),
    "作用域分布应等于 provider_status.by_scope",
  );
  const factTypeRow = page.locator('[data-memory-type-distribution] [data-type="fact"] [data-count]');
  await factTypeRow.waitFor({ timeout: 20000 });
  assert.equal(
    await factTypeRow.getAttribute("data-count"),
    String(seededAutonomy.memory.by_type.fact),
    "类型分布应等于 autonomy.status.memory.by_type",
  );
  assert.ok((await page.locator("[data-memory-policy]").innerText()).includes(seededStatus.policy.version), "策略快照应显示 Core 的版本号");
  assert.match(await page.locator("[data-memory-invariants]").innerText(), /没有发现不变量违反/, "不变量检查应显示 Core 的空违反清单");
  passed("作用域/类型分布、策略与不变量来自 Core 应答", "private=" + seededStatus.by_scope.private + " fact=" + seededAutonomy.memory.by_type.fact);

  // 默认作用域是私聊：列表条数与 provider_status 的 private 计数一致。
  await page.waitForFunction((expected) => {
    const line = document.querySelector("[data-memory-search-count]");
    return line !== null && line.textContent.includes("显示 " + expected + " 条");
  }, seededStatus.by_scope.private);
  assert.equal(await page.locator("[data-memory-hit]").count(), seededStatus.by_scope.private, "私聊列表应等于 private 作用域的条目数");
  passed("记忆列表按作用域读回", "private=" + seededStatus.by_scope.private);

  // 切到公开作用域：这次没有写入任何 world 记忆，必须显示空状态而不是旧行。
  await page.selectOption("[data-memory-scope]", "world");
  await page.locator("[data-memory-empty]").waitFor({ timeout: 20000 });
  assert.match(await page.locator("[data-memory-empty]").innerText(), /该作用域还没有记忆/);
  assert.equal(await page.locator("[data-memory-hit]").count(), 0, "空作用域不应留着上一作用域的行");
  await page.locator("[data-memory-system]").screenshot({ path: path.join(ARTIFACTS, "memory-world-empty.png") });
  passed("空作用域显示真实空状态", "world 没有记忆");

  // 群作用域：从 provider_status.by_scope 学到的 group:<id> 出现在选择器里。
  await page.selectOption("[data-memory-scope]", "group:e2e-room");
  await page.waitForFunction(() => document.querySelectorAll("[data-memory-hit]").length === 1);
  assert.match(await page.locator("[data-memory-hit]").innerText(), /群友喜欢钓鱼/);
  passed("群作用域可按 group:<id> 过滤", "group:e2e-room 命中 1 条");

  await page.selectOption("[data-memory-scope]", "private");
  await page.waitForFunction((expected) => document.querySelectorAll("[data-memory-hit]").length === expected, seededStatus.by_scope.private);
  await page.locator("[data-memory-query]").fill("音乐");
  await page.locator("[data-memory-search-button]").click();
  await page.waitForFunction(() => {
    const hits = [...document.querySelectorAll("[data-memory-hit]")];
    return hits.length === 1 && hits[0].textContent.includes("阿策喜欢音乐");
  });
  await page.locator("[data-memory-query]").fill("不存在的关键词");
  await page.locator("[data-memory-search-button]").click();
  await page.waitForFunction(() => {
    const empty = document.querySelector("[data-memory-empty]");
    return empty !== null && empty.textContent.includes("没有匹配的记忆");
  });
  passed("关键词过滤有命中也有真实空结果");

  await page.locator("[data-memory-query]").fill("音乐");
  await page.locator("[data-memory-search-button]").click();
  await page.waitForFunction(() => document.querySelectorAll("[data-memory-hit]").length === 1);
  await page.locator("[data-memory-hit]").click();
  const memoryDetail = page.locator("[data-memory-detail]");
  await memoryDetail.waitFor({ timeout: 15000 });
  assert.match(await memoryDetail.locator("[data-memory-detail-claim]").innerText(), /阿策 · 喜欢 · 音乐/);
  // 置信度会随每次检索被 Core 提升，所以详情的百分比与列表行里那一份比：
  // 两处都必须显示 Core 这次的同一个读数，而不是各自算一遍。
  const rowConfidence = (await page.locator("[data-memory-hit]").innerText()).match(/置信度 (\d+)%/);
  assert.ok(rowConfidence !== null, "列表行应显示 Core 的置信度百分比");
  assert.equal(
    (await memoryDetail.locator("[data-memory-detail-confidence]").innerText()).trim(),
    rowConfidence[0].replace("置信度 ", ""),
    "详情的置信度应与列表行一致",
  );
  assert.equal((await memoryDetail.locator("[data-memory-detail-strength]").innerText()).trim(), "未返回");
  assert.equal((await memoryDetail.locator("[data-memory-detail-scope-tags]").innerText()).trim(), "未返回");
  assert.equal((await memoryDetail.locator("[data-memory-detail-source]").innerText()).trim(), "admin-e2e");
  await page.locator("[data-memory-system]").screenshot({ path: path.join(ARTIFACTS, "memory-detail.png") });
  passed("条目详情显示 claim/置信度/来源，缺字段如实写未返回");

  // 遗忘走真实 memory.forget：列表与 provider_status 都要跟着变。
  await memoryDetail.locator("[data-memory-forget-arm]").click();
  await memoryDetail.locator("[data-memory-forget-confirm]").click();
  await page.waitForFunction(() => document.querySelectorAll("[data-memory-hit]").length === 0);
  const afterForget = await adminSocket.request("memory.provider_status");
  assert.equal(afterForget.items, seededStatus.items - 1, "遗忘一条后活动条目应减一");
  await page.waitForFunction(
    (expected) => document.querySelector('[data-admin-status="items"] .status-card-scalar')?.textContent.trim() === String(expected),
    afterForget.items,
  );
  await page.locator("[data-memory-query]").fill("");
  await page.locator("[data-memory-search-button]").click();
  await page.waitForFunction((expected) => document.querySelectorAll("[data-memory-hit]").length === expected, afterForget.by_scope.private);
  passed("管理端遗忘写回 Core 并重读", "items " + seededStatus.items + " -> " + afterForget.items);

  const insightCounts = seededInsights.insights;
  assert.ok(insightCounts.conflicts.length >= 1, "种子数据应留下一条冲突");
  await page.waitForFunction(
    (expected) => document.querySelectorAll('[data-memory-insight="conflicts"] .memory-insight-row').length === expected,
    insightCounts.conflicts.length,
  );
  assert.match(await page.locator('[data-memory-insight="conflicts"]').innerText(), /咖啡/);
  assert.match(await page.locator('[data-memory-insight="conflicts"]').innerText(), /拿铁/);
  assert.ok(insightCounts.people.length >= 1, "种子数据应留下一个人物");
  await page.waitForFunction(
    (expected) => document.querySelectorAll('[data-memory-insight="people"] .memory-insight-row').length === expected,
    insightCounts.people.length,
  );
  assert.match(await page.locator('[data-memory-insight="people"]').innerText(), /小林/);
  assert.ok(insightCounts.quality_metrics.length >= 1, "provider_status 的 stats 应写下质量指标");
  await page.waitForFunction(
    (expected) => document.querySelectorAll('[data-memory-insight="quality_metrics"] .memory-metric-row').length === expected,
    insightCounts.quality_metrics.length,
  );
  if (insightCounts.shared_events.length === 0) {
    assert.match(await page.locator('[data-memory-insight="shared_events"]').innerText(), /还没有共同事件/);
  } else {
    await page.waitForFunction(
      (expected) => document.querySelectorAll('[data-memory-insight="shared_events"] .memory-insight-row').length === expected,
      insightCounts.shared_events.length,
    );
  }
  if (insightCounts.narratives.length === 0) {
    assert.match(await page.locator('[data-memory-insight="narratives"]').innerText(), /还没有叙事/);
  } else {
    await page.waitForFunction(
      (expected) => document.querySelectorAll('[data-memory-insight="narratives"] .memory-insight-row').length === expected,
      insightCounts.narratives.length,
    );
  }
  passed(
    "Insights 与 memory.insights 逐块对齐",
    "冲突=" + insightCounts.conflicts.length + " 人物=" + insightCounts.people.length + " 指标=" + insightCounts.quality_metrics.length,
  );

  // ---- 人物档案 ------------------------------------------------------------
  // 人物行可以点开档案：memory.person 读这个人的条目与他在同作用域里说过的事实。
  // 旅程用同一条管理端 WS 的应答做对照，页面读的是真实 Core 与真实独立记忆库。
  assert.ok(DATA_ROOT, "ADMIN_DATA_ROOT 必须指向启动 Core 时的根目录，才能核对人物档案");
  const people = insightCounts.people;
  const personWithFacts = people.find((row) => row.name === "小林");
  const personWithoutFacts = people.find((row) => row.name === "老王");
  assert.ok(
    personWithFacts,
    "种子数据应留下人物小林: " + JSON.stringify(people.map((row) => row.name)),
  );
  assert.ok(personWithoutFacts, "种子数据应留下没有事实的人物老王");
  const personAnswer = await adminSocket.request("memory.person", { person_id: personWithFacts.id });
  assert.equal(personAnswer.person.person.name, "小林", "memory.person 应返回同一个人物条目");
  assert.equal(
    personAnswer.person.fact_count,
    personAnswer.person.facts.length,
    "fact_count 是这次读到的条数",
  );
  console.log(
    "SEEDED_PERSON " +
      JSON.stringify({
        name: personAnswer.person.person.name,
        fact_count: personAnswer.person.fact_count,
        facts: personAnswer.person.facts.map((row) => row.narrative),
      }),
  );

  await page.locator('[data-memory-person-open="' + personWithFacts.id + '"]').click();
  const personProfilePanel = page.locator("[data-memory-person-profile]");
  await personProfilePanel.waitFor({ timeout: 20000 });
  await page.waitForFunction(
    (expected) => {
      const node = document.querySelector("[data-memory-person-fact-count]");
      return node !== null && node.textContent.includes("这次读到 " + expected + " 条事实");
    },
    personAnswer.person.fact_count,
  );
  const personText = await personProfilePanel.innerText();
  for (const expectedText of [
    "小林",
    personAnswer.person.person.relation,
    "私聊",
    personAnswer.person.person.notes,
  ]) {
    assert.ok(personText.includes(expectedText), "档案缺少「" + expectedText + "」: " + personText);
  }
  assert.match(personText, /创建/, "档案应显示创建时间");
  assert.equal(
    await page.locator("[data-memory-person-fact]").count(),
    personAnswer.person.facts.length,
    "档案里的事实行数应等于 memory.person 的 facts",
  );
  // 置信度会随检索被 Core 提升，所以与点击之后同一条 memory.person 的应答比，
  // 不拿种子里的 0.7 当期望值。页面读与这次读之间没有任何检索或导入。
  const confirmAnswer = await adminSocket.request("memory.person", { person_id: personWithFacts.id });
  const expectedFact = confirmAnswer.person.facts[0];
  assert.equal(
    confirmAnswer.person.fact_count,
    personAnswer.person.fact_count,
    "档案读取不应改动人物名下的事实条数",
  );
  const expectedConfidence = Math.round(expectedFact.confidence * 100) + "%";
  const firstFact = page.locator("[data-memory-person-fact]").first();
  const firstFactText = await firstFact.innerText();
  assert.ok(firstFactText.includes("小林喜欢钓鱼"), "事实行应显示叙述: " + firstFactText);
  assert.ok(firstFactText.includes("事实"), "事实行应显示类型文案: " + firstFactText);
  assert.ok(
    firstFactText.includes(expectedConfidence),
    "事实行应显示 Core 的置信度 " + expectedConfidence + ": " + firstFactText,
  );
  assert.match(firstFactText, /记录 \d{4}/, "事实行应显示记录时间: " + firstFactText);
  await personProfilePanel.screenshot({ path: path.join(ARTIFACTS, "memory-person.png") });
  passed(
    "人物档案显示条目与他说过的事实",
    "小林 " + personAnswer.person.fact_count + " 条事实",
  );

  // 没有事实的人物是空事实，不是读取失败。
  await page.locator('[data-memory-person-open="' + personWithoutFacts.id + '"]').click();
  const emptyFacts = page.locator("[data-memory-person-facts-empty]");
  await emptyFacts.waitFor({ timeout: 20000 });
  assert.match(await emptyFacts.innerText(), /这个人物名下还没有可读的事实/);
  await personProfilePanel.screenshot({ path: path.join(ARTIFACTS, "memory-person-empty.png") });
  passed("没有事实的人物显示真实空事实", "老王 0 条事实");

  // 读取失败：另一处把这条人物删掉，再点开档案，Core 回 not_found。
  await page.locator("[data-memory-person-close]").click();
  await page.waitForFunction(() => document.querySelector("[data-memory-person-profile]") === null);
  const personDb = new DatabaseSync(path.join(DATA_ROOT, "data", "memory-independent.db"));
  try {
    personDb.exec("PRAGMA busy_timeout=5000");
    personDb.prepare("DELETE FROM memory_people WHERE id = ?").run(personWithoutFacts.id);
  } finally {
    personDb.close();
  }
  await page.locator('[data-memory-person-open="' + personWithoutFacts.id + '"]').click();
  const personError = page.locator("[data-memory-person-error]");
  await personError.waitFor({ timeout: 20000 });
  const personErrorText = await personError.innerText();
  assert.match(personErrorText, /人物档案读取失败/);
  assert.match(personErrorText, /not_found|person/, "错误行应带上 Core 的拒绝理由: " + personErrorText);
  await personProfilePanel.screenshot({ path: path.join(ARTIFACTS, "memory-person-error.png") });
  passed("人物档案读取失败显示 Core 的拒绝", personErrorText.replace(/\s+/g, " ").slice(0, 120));

  // 收起档案并重读洞见：被删掉的人物不再出现在名单里。
  await page.locator("[data-memory-person-close]").click();
  await page.locator("[data-memory-insights-refresh]").click();
  await page.waitForFunction(
    (expected) => document.querySelectorAll('[data-memory-insight="people"] .memory-insight-row').length === expected,
    insightCounts.people.length - 1,
  );
  passed(
    "洞见重读后名单不再包含被删掉的人物",
    "人物 " + insightCounts.people.length + " -> " + (insightCounts.people.length - 1),
  );

  const suppressionRows = seededSuppressions.suppressions ?? [];
  assert.equal(await page.locator("[data-memory-suppression]").count(), suppressionRows.length, "抑制列表应与 memory.suppressions 一致");
  if (suppressionRows.length === 0) {
    assert.match(await page.locator("[data-memory-suppressions-empty]").innerText(), /没有被抑制的话题/);
  }
  await page.locator("[data-memory-system]").screenshot({ path: path.join(ARTIFACTS, "memory-panel.png") });
  passed("抑制列表显示真实读数", "抑制=" + suppressionRows.length);

  // ---- 知识候选审核 --------------------------------------------------------
  // 候选由静默学习在后台写入，没有「写入候选」的 IPC 命令，所以这条旅程直接往
  // Core 的 state.db 写真实的候选行，再用同一条管理端 WS 的 memory.candidates 读回
  // 作为页面数值的对照。页面读的、点的都是真实 Core 与真实数据库，没有替身。
  const CANDIDATE_IDS = [
    "e2e-cand-approve",
    "e2e-cand-reject",
    "e2e-cand-retract",
    "e2e-cand-missing",
  ];
  const candidateSeed = [
    {
      id: CANDIDATE_IDS[0],
      claim: "曼波鱼就是翻车鱼",
      evidence: "视频里说曼波鱼也叫翻车鱼。",
      source_kind: "private_share",
      source_ref: "https://www.bilibili.com/video/BV1e2eadmin",
      conversation_id: "conv-e2e-candidate",
      speaker_id: "user",
      speaker_name: "阿策",
      visibility: "private",
      confidence: 0.62,
      reason: "shared_video",
      created_at: "2026-11-19T03:04:00+00:00",
    },
    {
      id: CANDIDATE_IDS[1],
      claim: "群友周末都去钓鱼",
      evidence: "群里连着三个人说周末去钓鱼。",
      source_kind: "group",
      source_ref: "group:e2e-room",
      conversation_id: "group:e2e-room",
      speaker_id: "",
      speaker_name: "",
      visibility: "public",
      confidence: 0.45,
      reason: "",
      created_at: "2026-11-19T03:03:00+00:00",
    },
    {
      id: CANDIDATE_IDS[2],
      claim: "翻车鱼会晒太阳",
      evidence: "字幕里提到它们浮到水面晒太阳。",
      source_kind: "private_share",
      source_ref: "https://www.bilibili.com/video/BV1e2eadmin",
      conversation_id: "conv-e2e-candidate",
      speaker_id: "user",
      speaker_name: "阿策",
      visibility: "private",
      confidence: 0.5,
      reason: "shared_video",
      created_at: "2026-11-19T03:02:00+00:00",
    },
    {
      id: CANDIDATE_IDS[3],
      claim: "这条候选会被别处删掉",
      evidence: "用来验证审核失败时的错误行。",
      source_kind: "group",
      source_ref: "",
      conversation_id: "group:e2e-room",
      speaker_id: "",
      speaker_name: "",
      visibility: "public",
      confidence: 0.4,
      reason: "",
      created_at: "2026-11-19T03:01:00+00:00",
    },
  ];

  assert.ok(DATA_ROOT, "ADMIN_DATA_ROOT 必须指向启动 Core 时的根目录，才能写入候选种子");
  function openStateDb() {
    const db = new DatabaseSync(path.join(DATA_ROOT, "data", "state.db"));
    db.exec("PRAGMA busy_timeout=5000");
    return db;
  }

  const seedDb = openStateDb();
  try {
    seedDb.prepare("DELETE FROM knowledge_candidates WHERE candidate_id LIKE 'e2e-cand-%'").run();
    const insert = seedDb.prepare(
      "INSERT INTO knowledge_candidates (candidate_id, claim, evidence, source_kind,"
        + " source_ref, conversation_id, speaker_id, speaker_name, visibility, confidence,"
        + " status, reason, created_at, reviewed_at)"
        + " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'candidate', ?, ?, NULL)",
    );
    for (const row of candidateSeed) {
      insert.run(
        row.id,
        row.claim,
        row.evidence,
        row.source_kind,
        row.source_ref,
        row.conversation_id,
        row.speaker_id,
        row.speaker_name,
        row.visibility,
        row.confidence,
        row.reason,
        row.created_at,
      );
    }
  } finally {
    seedDb.close();
  }

  const seededCandidates = await adminSocket.request("memory.candidates", { status: "candidate" });
  assert.equal(seededCandidates.shown, candidateSeed.length, "候选种子应全部写进 Core 的候选表");
  const expectedOrder = seededCandidates.candidates.map((row) => row.candidate_id);
  console.log("SEEDED_CANDIDATES " + JSON.stringify({ shown: seededCandidates.shown, order: expectedOrder }));

  await page.locator('[data-admin-nav-item="memory"]').click();
  const candidatePanel = page.locator("[data-memory-candidates]");
  await candidatePanel.waitFor({ timeout: 20000 });
  await page.locator("[data-memory-candidate]").first().waitFor({ timeout: 20000 });

  // 位置：候选区在记忆洞见之后、抑制列表之前。
  const sectionOrder = await page.evaluate(() => {
    const pick = (selector) => {
      const node = document.querySelector(selector);
      return node === null ? null : node.getBoundingClientRect().top + window.scrollY;
    };
    return {
      insights: pick("[data-memory-insights]"),
      candidates: pick("[data-memory-candidates]"),
      suppressions: pick("[data-memory-suppressions]"),
    };
  });
  assert.ok(
    sectionOrder.insights !== null && sectionOrder.candidates !== null && sectionOrder.suppressions !== null,
    "记忆洞见、知识候选与抑制列表都应挂载: " + JSON.stringify(sectionOrder),
  );
  assert.ok(sectionOrder.insights < sectionOrder.candidates, "知识候选应排在记忆洞见之后");
  assert.ok(sectionOrder.candidates < sectionOrder.suppressions, "知识候选应排在抑制列表之前");
  passed("知识候选区排在洞见之后、抑制列表之前", JSON.stringify(sectionOrder));

  // 列表逐行等于 Core 这次返回的候选，顺序也一致。
  assert.equal(
    await page.locator("[data-memory-candidate]").count(),
    seededCandidates.shown,
    "候选行数应等于 memory.candidates 的 shown",
  );
  const pageOrder = await page
    .locator("[data-memory-candidate]")
    .evaluateAll((nodes) => nodes.map((node) => node.getAttribute("data-memory-candidate")));
  assert.deepEqual(pageOrder, expectedOrder, "候选顺序应与 memory.candidates 一致");
  const firstRow = page.locator('[data-memory-candidate="' + CANDIDATE_IDS[0] + '"]');
  const firstRowText = await firstRow.innerText();
  for (const expectedText of [
    candidateSeed[0].claim,
    candidateSeed[0].evidence,
    "私聊分享",
    "只给私聊",
    "阿策",
    "62%",
    "待审核",
    "从分享的视频里学到",
  ]) {
    assert.ok(firstRowText.includes(expectedText), "候选行缺少「" + expectedText + "」: " + firstRowText);
  }
  passed("候选行显示陈述、证据、来源、说话人、可见范围、置信度与状态", firstRowText.replace(/\s+/g, " ").slice(0, 120));
  await page.locator("[data-memory-candidates]").screenshot({ path: path.join(ARTIFACTS, "memory-candidates.png") });

  // 换一档状态就是一次新的读取：approved 这一档此时没有候选，必须显示空状态。
  await page.selectOption("[data-memory-candidate-status]", "approved");
  const candidateEmpty = page.locator("[data-memory-candidates-empty]");
  await candidateEmpty.waitFor({ timeout: 20000 });
  assert.match(await candidateEmpty.innerText(), /这一档还没有知识候选/);
  assert.equal(await page.locator("[data-memory-candidate]").count(), 0, "空档不应留着上一档的行");
  await page.locator("[data-memory-candidates]").screenshot({ path: path.join(ARTIFACTS, "memory-candidates-empty.png") });
  await page.selectOption("[data-memory-candidate-status]", "candidate");
  await page.waitForFunction(
    (expected) => document.querySelectorAll("[data-memory-candidate]").length === expected,
    seededCandidates.shown,
  );
  passed("候选状态筛选与真实空状态", "approved 档为空，candidate 档 " + seededCandidates.shown + " 条");

  // 两步确认：点「通过」只进入确认态，取消之后 Core 里的候选没有变。
  const approveRow = page.locator('[data-memory-candidate="' + CANDIDATE_IDS[0] + '"]');
  await approveRow.locator('[data-memory-candidate-arm="approved"]').click();
  await approveRow.locator("[data-memory-candidate-confirm]").waitFor({ timeout: 10000 });
  assert.match(await approveRow.locator("[data-memory-candidate-confirm]").innerText(), /确认通过/);
  assert.match(await approveRow.locator("[data-memory-candidate-warning]").innerText(), /写进世界知识/);
  await page.locator("[data-memory-candidates]").screenshot({ path: path.join(ARTIFACTS, "memory-candidates-confirm.png") });
  await approveRow.locator("[data-memory-candidate-cancel]").click();
  const afterCancel = await adminSocket.request("memory.candidates", { status: "candidate" });
  assert.equal(afterCancel.shown, seededCandidates.shown, "取消确认之后候选不应被改动");
  assert.equal(await page.locator("[data-memory-candidate]").count(), seededCandidates.shown);
  passed("审核两步确认：取消不改动 Core", "candidate 仍有 " + afterCancel.shown + " 条");

  // 审核失败要显示 Core 的拒绝：另一处把这行候选删掉，页面上的审核就会 not_found。
  const deleteDb = openStateDb();
  try {
    deleteDb.prepare("DELETE FROM knowledge_candidates WHERE candidate_id = ?").run(CANDIDATE_IDS[3]);
  } finally {
    deleteDb.close();
  }
  const missingRow = page.locator('[data-memory-candidate="' + CANDIDATE_IDS[3] + '"]');
  await missingRow.locator('[data-memory-candidate-arm="approved"]').click();
  await missingRow.locator("[data-memory-candidate-confirm]").click();
  const candidateError = page.locator("[data-memory-candidate-review-error]");
  await candidateError.waitFor({ timeout: 20000 });
  const candidateErrorText = await candidateError.innerText();
  assert.match(candidateErrorText, /审核失败/);
  assert.match(candidateErrorText, /not_found|候选/, "错误行应带上 Core 的拒绝理由: " + candidateErrorText);
  // 审核失败不影响这一档的读取：其余候选的行还在。
  assert.equal(
    await page.locator("[data-memory-candidate]").count(),
    seededCandidates.shown,
    "审核失败不应把这一档的行一起清掉",
  );
  await page.locator("[data-memory-candidates]").screenshot({ path: path.join(ARTIFACTS, "memory-candidates-error.png") });
  await page.locator("[data-memory-candidates-refresh]").click();
  await page.waitForFunction(
    () => document.querySelector("[data-memory-candidate-review-error]") === null,
    undefined,
    { timeout: 20000 },
  );
  passed("审核失败显示 Core 的拒绝并可在重读后恢复", candidateErrorText.replace(/\s+/g, " ").slice(0, 120));

  // 通过：写进世界知识，候选离开待审核列表。
  await page.waitForFunction(
    (expected) => document.querySelectorAll("[data-memory-candidate]").length === expected,
    seededCandidates.shown - 1,
  );
  await page.locator('[data-memory-candidate="' + CANDIDATE_IDS[0] + '"] [data-memory-candidate-arm="approved"]').click();
  await page.locator('[data-memory-candidate="' + CANDIDATE_IDS[0] + '"] [data-memory-candidate-confirm]').click();
  await page.waitForFunction(
    (id) => document.querySelector('[data-memory-candidate="' + id + '"]') === null,
    CANDIDATE_IDS[0],
    { timeout: 20000 },
  );
  const approvedList = await adminSocket.request("memory.candidates", { status: "approved" });
  assert.ok(
    approvedList.candidates.some((row) => row.candidate_id === CANDIDATE_IDS[0]),
    "通过之后这一条应出现在 approved 档",
  );
  const worldClaims = await adminSocket.request("world.claim.list");
  assert.ok(
    worldClaims.claims.some((row) => row.claim === candidateSeed[0].claim),
    "通过之后陈述应写进世界知识: " + JSON.stringify(worldClaims.claims.map((row) => row.claim)),
  );
  passed("通过候选写进世界知识并从待审核列表消失", "approved=" + approvedList.shown);

  // 拒绝：留在库里但不再是待审核。
  await page.locator('[data-memory-candidate="' + CANDIDATE_IDS[1] + '"] [data-memory-candidate-arm="rejected"]').click();
  await page.locator('[data-memory-candidate="' + CANDIDATE_IDS[1] + '"] [data-memory-candidate-confirm]').click();
  await page.waitForFunction(
    (id) => document.querySelector('[data-memory-candidate="' + id + '"]') === null,
    CANDIDATE_IDS[1],
    { timeout: 20000 },
  );
  const rejectedList = await adminSocket.request("memory.candidates", { status: "rejected" });
  assert.ok(
    rejectedList.candidates.some((row) => row.candidate_id === CANDIDATE_IDS[1]),
    "拒绝之后这一条应出现在 rejected 档",
  );
  passed("拒绝候选离开待审核列表", "rejected=" + rejectedList.shown);

  // 撤回：同样离开待审核，并记下 reviewed_at。
  await page.locator('[data-memory-candidate="' + CANDIDATE_IDS[2] + '"] [data-memory-candidate-arm="retracted"]').click();
  await page.locator('[data-memory-candidate="' + CANDIDATE_IDS[2] + '"] [data-memory-candidate-confirm]').click();
  await page.waitForFunction(
    (id) => document.querySelector('[data-memory-candidate="' + id + '"]') === null,
    CANDIDATE_IDS[2],
    { timeout: 20000 },
  );
  const retractedList = await adminSocket.request("memory.candidates", { status: "retracted" });
  assert.ok(
    retractedList.candidates.some((row) => row.candidate_id === CANDIDATE_IDS[2]),
    "撤回之后这一条应出现在 retracted 档",
  );
  assert.equal(
    await page.locator("[data-memory-candidate]").count(),
    0,
    "三条都审核过之后待审核列表应为空",
  );
  await page.locator("[data-memory-candidate-status]").selectOption("retracted");
  await page.waitForFunction(
    (expected) => document.querySelectorAll("[data-memory-candidate]").length === expected,
    retractedList.shown,
  );
  await page.locator("[data-memory-candidates]").screenshot({ path: path.join(ARTIFACTS, "memory-candidates-reviewed.png") });
  await page.selectOption("[data-memory-candidate-status]", "candidate");
  passed("撤回候选离开待审核列表", "retracted=" + retractedList.shown);

  adminSocket.close();
  adminSocket = null;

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
  if (adminSocket) adminSocket.close();
  if (browser) await browser.close();
}
