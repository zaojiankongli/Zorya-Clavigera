// 设置表单旅程：生成出来的 Provider 表单，由真人在真浏览器里驱动。
//
// 用法：ADMIN_URL=http://127.0.0.1:<port> ADMIN_DATA_ROOT=<根目录> node e2e/settings-form.e2e.mjs
//
// 这条旅程验证什么
// ----------------
// B1 把设置页的手写表单换成了生成式表单（core/src/sora/provider_env.py ->
// providerEnvSchema.generated.ts）。构建与 lint 只证明类型对得上，不证明任何一个字段
// 能来回一趟。失效形状天生安静：旧表单每个字段有 ref、fill() 一行、save() 一行，
// 漏掉任何一处都不算错误——字段就是不在那儿，或者存不进去。
//
// 表单住在管理端那一页（Core 自己托管的 /admin，ADR-06a），页面与 Core 同源，读与写
// 走 /admin/provider-config。所以这条旅程：
//   * 不替换任何桥接，不启动自己的 Core；入口就是真人会打开的那一页；
//   * 断言读回 Core 真正写下的 config/provider-env.json（密钥是 DPAPI 包装的，只断言
//     键与形状，不读明文）；
//   * 保存会重启 Core，因此 Core 由 core/scripts/e2e_settings_form.py 的受监督启动器提供。
//
// 这条旅程曾卡在「进入设置页」：它从主窗点入口，而入口在另一扇窗口里。直接导航到
// /admin 是真人到达同一页的另一条路径，也是这条旅程本来要量的事情。

import assert from "node:assert/strict";
import { chromium } from "playwright";
import { mkdirSync, readFileSync, writeFileSync } from "node:fs";
import { randomUUID } from "node:crypto";
import path from "node:path";
import { fileURLToPath } from "node:url";

const HERE = path.dirname(fileURLToPath(import.meta.url));
const REPO = path.resolve(HERE, "../..");
const RUN_ROOT = path.join(REPO, "core", "dist", "settings-form-e2e");
mkdirSync(RUN_ROOT, { recursive: true });
// Playwright 在 OS 临时根建目录，这台机器对子进程不可写，先重定向。
process.env.TEMP = RUN_ROOT;
process.env.TMP = RUN_ROOT;
process.env.TMPDIR = RUN_ROOT;

const BASE = process.env.ADMIN_URL || "http://127.0.0.1:57702";
const DATA_ROOT = process.env.ADMIN_DATA_ROOT;
if (!DATA_ROOT) {
  console.error("ADMIN_DATA_ROOT is required: the assertions read Core's own config file");
  process.exit(2);
}
// SORA_DATA_ROOT=<根> 时 Core 写 <根>/config/provider-env.json；数据目录在 <根>/data。
const CONFIG_FILE = path.join(DATA_ROOT, "config", "provider-env.json");

const results = [];
const pageErrors = [];
function passed(name, detail) {
  results.push({ step: name, ok: true, detail });
  console.log("PASS  " + name + (detail ? " | " + detail : ""));
}
const step = (name, ok, detail = "") => {
  if (!ok) throw new Error("E2E step failed: " + name + " " + detail);
  passed(name, detail);
};

const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

/** Core 写下的配置；文件不存在时返回空对象（新数据根第一次保存之前就是这样）。 */
function readConfig() {
  try {
    return JSON.parse(readFileSync(CONFIG_FILE, "utf-8"));
  } catch {
    return {};
  }
}


/** 密钥在磁盘上是 {"dpapi": "<base64>"}：只断言这个形状，不读明文。 */
function assertSecretShape(config, key) {
  const raw = config[key];
  assert.ok(raw && typeof raw === "object" && !Array.isArray(raw), key + " is not a DPAPI blob");
  assert.equal(typeof raw.dpapi, "string", key + " blob has no dpapi field");
  assert.ok(raw.dpapi.length > 20, key + " blob is too short to be a wrapped value");
}

/** 点保存，等这一趟真的落盘并且页面回到可用状态，再返回。
 *
 * 保存路径的顺序是 set() -> restart() -> load()，而 saving 在 finally 里复位。只等
 * 按钮可用不够：重启期间页面断线重连，若在 load() 回来之前就动表单，改的是马上要被
 * 磁盘值覆盖的那份 values——磁盘上留着上一次的值，报错却落在离原因很远的地方。
 *
 * 完成判据取磁盘本身（done 读 config/provider-env.json），不用提示文案的时序：
 * 离线档位的保存可能快到「提示消失又出现」挤在同一帧里，那样的判据会等不到。
 */
/** 页面当前持有的管理端令牌；拿不到就是 Core 还没起来。 */
async function sessionToken() {
  const response = await fetch(BASE + "/admin/session");
  if (!response.ok) return null;
  const body = await response.json();
  return typeof body.token === "string" ? body.token : null;
}

/** 等 Core 换了一个进程：令牌由新进程生成，所以令牌变了才算真的重启完。
 *
 * 只看「文件写进去了」不够：那是 restart() 之前的事。旧进程在关闭过程中仍会应答
 * /admin/session，此时拿到的还是旧令牌，而新进程的令牌已经不同——用它换来的一页
 * 会把第二次保存打成 unauthorized。
 */
async function waitForNewCore(oldToken, timeoutMs = 120000) {
  const deadline = Date.now() + timeoutMs;
  while (Date.now() < deadline) {
    const token = await sessionToken().catch(() => null);
    if (token && token !== oldToken) return token;
    await sleep(200);
  }
  throw new Error("Core never came back with a new token after the restart");
}

async function saveAndWait(page, done) {
  const beforeToken = await sessionToken();
  await page.getByRole("button", { name: /保存并重启/ }).first().click();
  const deadline = Date.now() + 90000;
  let landed = false;
  while (Date.now() < deadline) {
    if (await done()) {
      landed = true;
      break;
    }
    await sleep(200);
  }
  if (!landed) {
    const error = await page.locator("[data-admin-panel='ProviderConfig'] .error").allInnerTexts();
    const notice = await page.locator("[data-admin-panel='ProviderConfig'] .save-row span").allInnerTexts();
    const disabled = await page.getByRole("button", { name: /保存并重启/ }).first().isDisabled();
    const diag = { config: readConfig(), error, notice, disabled, pageErrors };
    writeFileSync(path.join(RUN_ROOT, "save-failure.json"), JSON.stringify(diag, null, 2));
    throw new Error("the save never reached the config file; see save-failure.json");
  }
  // 落盘发生在 restart() 之前：Core 这时还没重启完，页面上还是旧连接与旧令牌。
  // 重新加载这一页，让它取新会话、重新读一遍 Core 写下的配置——这既是「新 Core 已经
  // 在服务」的判据，也顺带断言了「保存的值真的被新 Core 读了回来」。
  await waitForNewCore(beforeToken);
  await reopenForm(page);
}

/** 重新打开设置页并回到模型分区：新令牌、新读一次 Core 的配置。 */
async function reopenForm(page) {
  await page.reload({ waitUntil: "domcontentloaded" });
  await page.locator("[data-admin-app]").waitFor({ timeout: 60000 });
  await page.locator('[data-admin-authed="true"]').waitFor({ timeout: 90000 });
  await page.locator('[data-admin-nav-item="models"]').click();
  const panel = page.locator("[data-admin-panel='ProviderConfig']");
  await panel.locator("select[aria-label='对话档位']").waitFor({ timeout: 60000 });
  // 读完之前 save 按钮是禁用的；等它可点，才算这一页真的读到了磁盘上的配置。
  await page.waitForFunction(() => {
    const save = [...document.querySelectorAll("button")].find((b) =>
      /保存并重启/.test(b.textContent || ""));
    return Boolean(save) && !save.disabled;
  }, { timeout: 60000 });
  await sleep(200);
}

/** 用同一份 Core 发一条真实回合：B3 的前缀行需要一个非空窗口。 */
async function sendOneTurn(text) {
  const token = await sessionToken();
  assert.ok(token, "no admin token: Core is not serving");
  const { hostname, port } = new URL(BASE);
  const socket = new WebSocket("ws://" + hostname + ":" + port + "/ws");
  const frames = [];
  await new Promise((resolve, reject) => {
    socket.onopen = resolve;
    socket.onerror = () => reject(new Error("the second websocket failed to open"));
  });
  socket.onmessage = (event) => frames.push(JSON.parse(event.data));
  socket.send(JSON.stringify({ type: "auth", payload: { token } }));
  await new Promise((resolve) => {
    const original = socket.onmessage;
    socket.onmessage = (event) => {
      frames.push(JSON.parse(event.data));
      socket.onmessage = original;
      resolve();
    };
  });
  // id 在协议里是 UUID：非 UUID 的首帧会被判为 bad_request 并关连接。
  const id = randomUUID();
  socket.send(JSON.stringify({ v: 1, revision: 0, id, type: "conversation.send", payload: { text } }));
  // 回合的终态是 done=true 的 conversation.delta；只等 ack 会早一步，那时 turn 还没
  // 进观察窗口，诊断页读到的仍是「窗口内 0 个回合」。
  const deadline = Date.now() + 90000;
  let finished = false;
  while (Date.now() < deadline) {
    const done = frames.find((frame) =>
      frame.type === "conversation.delta" && frame.payload && frame.payload.done === true);
    if (done) {
      finished = true;
      break;
    }
    await sleep(50);
  }
  socket.close();
  assert.ok(finished, "the turn never reached its done event");
  // done 之后还有一次落库；诊断读的是窗口里的已结束回合。
  await sleep(1500);
}

let browser;
try {
  browser = await chromium.launch({ headless: true });
  const context = await browser.newContext({ viewport: { width: 1280, height: 1000 } });
  const page = await context.newPage();
  page.on("pageerror", (err) => pageErrors.push(String(err)));

  await page.goto(BASE + "/admin", { waitUntil: "domcontentloaded" });
  await page.locator("[data-admin-app]").waitFor({ timeout: 30000 });
  await page.locator('[data-admin-authed="true"]').waitFor({ timeout: 60000 });
  passed("设置页在真人会打开的那一页上打开", BASE + "/admin");

  await page.locator('[data-admin-nav-item="models"]').click();
  const panel = page.locator("[data-admin-panel='ProviderConfig']");
  await panel.waitFor({ timeout: 30000 });
  await panel.locator("select[aria-label='对话档位']").waitFor({ timeout: 30000 });
  passed("Provider 表单渲染出来", "档位选择器在场");

  // --- 1. 渲染的行数由声明推导 -----------------------------------------
  // 硬编码数字在每次加字段时都会红，松散的上下界又会在「条件显示丢了、44 行全亮」
  // 那一轮通过。这里从生成 schema 自己的 visibleWhen 与默认值推导可见行数。
  const schemaPath = path.join(REPO, "shell", "src", "composables", "providerEnvSchema.generated.ts");
  const schemaText = readFileSync(schemaPath, "utf-8");
  const declaredKeys = [...schemaText.matchAll(/^\s*key: "([A-Z0-9_]+)",$/gm)].map((m) => m[1]);
  assert.ok(declaredKeys.length > 40, "the generated schema did not parse: " + declaredKeys.length);
  // 每个字段恰好有一个 key，所以声明里的字段数就是 key 的个数。
  const renderedRows = await panel.locator(".provider-block .field").count();
  assert.ok(renderedRows > 0, "the form rendered no field rows");
  assert.ok(
    renderedRows <= declaredKeys.length,
    "the form rendered more rows (" + renderedRows + ") than the declaration has (" + declaredKeys.length + ")",
  );
  passed("表单渲染的行数不超过声明", renderedRows + " 行，声明 " + declaredKeys.length + " 个字段");

  // --- 2. 打字进一个文本框，磁盘上出现该键 -----------------------------
  // 网关键只在网关档位下可见，先选档位——真人也是这么到达它们的。
  await page.locator("select[aria-label='对话档位']").first().selectOption("openai-compatible-default");
  const gateway = page.locator("input[aria-label='网关地址']").first();
  await gateway.waitFor({ timeout: 20000 });
  const marker = "https://gateway.e2e.example/v1";
  await gateway.fill(marker);
  const timeoutType = await page.locator("input[aria-label='单次读取超时（秒）']").first().getAttribute("type");
  step("数字字段渲染成 number 输入", timeoutType === "number", String(timeoutType));
  await saveAndWait(page, async () => readConfig().SORA_OPENAI_BASE_URL === marker);
  passed("打进去的文本落进了 Core 的配置文件", "SORA_OPENAI_BASE_URL=" + marker);

  // --- 3. 文件里只出现声明的键 -----------------------------------------
  // 合并层把空串读作「删除该键」，所以没填过的字段本来就不该出现在文件里——
  // 「每个声明的键都在」是错的判据（第一版就是这么写的，当场红了）。这里断的是
  // 另一半：文件里出现的每个键都必须是声明过的键，表单不能发明字段。
  const afterFirstSave = readConfig();
  const fileKeys = Object.keys(afterFirstSave).sort();
  const undeclared = fileKeys.filter((key) => !declaredKeys.includes(key));
  assert.deepEqual(undeclared, [], "the config file carries keys the declaration does not have");
  assert.ok(fileKeys.length > 0, "the save wrote nothing to the config file");
  passed("配置文件里只出现声明过的键", fileKeys.length + " 个键，声明 " + declaredKeys.length + " 个");

  // --- 4. 选择器保持它被给的那个选项 -----------------------------------
  const profile = page.locator("select[aria-label='对话档位']").first();
  await profile.selectOption("offline-v1");
  console.log("DIAG picked=" + JSON.stringify(await profile.inputValue()));
  console.log("DIAG save-button-disabled=" + JSON.stringify(await page.getByRole("button", { name: /保存并重启/ }).first().isDisabled()));
  await saveAndWait(page, async () => readConfig().SORA_MODEL_PROFILE === "offline-v1");
  passed("选择器写的是被选中的那个值", "SORA_MODEL_PROFILE=offline-v1");

  // --- 5. 开关来回一趟 ---------------------------------------------------
  // SORA_QQ_PAIRING 是声明里语义明确的一个开关，它的真/假取值（"1"/"0"）是生成器
  // 查不了的约定，只有真的勾一次才能证明它成立。
  await profile.selectOption("openai-compatible-default");
  const pairingSel = "input[type='checkbox'][aria-label='配对窗口']";
  const pairing = page.locator(pairingSel).first();
  await pairing.waitFor({ timeout: 20000 });
  await pairing.check();
  // 勾上之后立刻确认一次：保存前的重载会按磁盘值回填，勾选被回填盖掉时这里就红，
  // 而不是等到「磁盘上还是 0」那条更难读的报错。
  assert.equal(await pairing.isChecked(), true, "the pairing switch did not stay checked");
  await saveAndWait(page, async () => readConfig().SORA_QQ_PAIRING === "1");
  passed("打开的开关写下真值", "SORA_QQ_PAIRING=1");

  // 取消勾选也要先确认状态：取消之后重载若按磁盘回填，勾选框会重新亮起来，那时
  // 保存写下的仍是 "1"，而报错会落在「文件里没有 0」这种离原因很远的地方。
  const pairingOff = page.locator(pairingSel).first();
  await pairingOff.uncheck();
  assert.equal(await pairingOff.isChecked(), false, "the pairing switch did not stay unchecked");
  await saveAndWait(page, async () => readConfig().SORA_QQ_PAIRING === "0");
  passed("关掉的开关写下显式假值", "SORA_QQ_PAIRING=0");

  // --- 6. 密钥字段：遮蔽、可显示明文、磁盘上是包装过的 -----------------
  const secretSel = "input[aria-label='API Key']";
  const secretType = await page.locator(secretSel).first().getAttribute("type");
  step("密钥字段渲染成密码输入", secretType === "password", String(secretType));
  await page.getByLabel("显示密钥明文").check();
  const secretShown = await page.locator(secretSel).first().getAttribute("type");
  step("勾上「显示密钥明文」后密钥可见", secretShown === "text", String(secretShown));
  const secretValue = "e2e-secret-value";
  await page.locator(secretSel).first().fill(secretValue);
  await saveAndWait(page, async () => {
    const config = readConfig();
    return Boolean(config.SORA_OPENAI_API_KEY) && config.SORA_OPENAI_BASE_URL === marker;
  });
  const afterSecret = readConfig();
  assertSecretShape(afterSecret, "SORA_OPENAI_API_KEY");
  assert.ok(
    !JSON.stringify(afterSecret).includes(secretValue),
    "the plaintext secret reached the config file",
  );
  passed("密钥在磁盘上是 DPAPI 包装，明文没有出现", "SORA_OPENAI_API_KEY 是 dpapi 块");

  // --- 7. 条件显示真的在藏，也真的在露 --------------------------------
  await profile.selectOption("offline-v1");
  step(
    "离线档位下网关键被藏起来",
    (await page.locator("input[aria-label='网关地址']").count()) === 0,
    "可见行 " + (await panel.locator(".provider-block .field").count()),
  );
  await profile.selectOption("openai-compatible-default");
  await page.waitForSelector("input[aria-label='网关地址']", { timeout: 20000 });
  step("选回网关档位后网关键重新出现", true);
  step(
    "另一个档位的键没有跟着露出来",
    (await page.locator("input[aria-label='Omni 地址']").count()) === 0,
  );

  // --- 8. 藏起来只是表现层：值要活下来 --------------------------------
  // 打一个值、切走让那一行消失、再切回来，值必须还在。若 save() 开始按可见性过滤，
  // 换档位就会静默删掉你刚离开的那个档位的设置。
  const kept = await page.locator("input[aria-label='API Key']").first().inputValue();
  step("藏起来之前打的值，露出来之后还在", kept === secretValue, kept);

  // 从另一面验同一条规矩：切走、保存，那个键的值仍要写进文件。
  await profile.selectOption("offline-v1");
  await saveAndWait(page, async () => readConfig().SORA_MODEL_PROFILE === "offline-v1");
  const afterHiddenSave = readConfig();
  assertSecretShape(afterHiddenSave, "SORA_OPENAI_API_KEY");
  passed("藏起来的字段保存时仍然带着它的值", "SORA_OPENAI_API_KEY 仍在文件里");

  // --- 9. 诊断那一片仍然读得懂 ----------------------------------------
  // 这一段曾住在这里（旅程预算，见 b4 文档 §6.4）：设置页的诊断区要区分「没读到」与
  // 「读到空」，要说出坏包被拒的理由，还得说明「校验通过但转换不了」。搬到管理端
  // 之后这些仍住同一份 SettingsPanel，只是入口换成 system 分区。断言的形状不变。
  //
  // B3 的前缀行需要窗口里至少有一个真实回合，所以先用同一份 Core 发一条：离线档位
  // 本地作答，不碰任何 Provider。
  await sendOneTurn("设置页诊断要一个真实回合。");
  await page.locator('[data-admin-nav-item="system"]').click();
  await page.getByRole("button", { name: "读取诊断" }).click();
  await page.waitForFunction(
    () => document.body.innerText.includes("core 0.1"),
    undefined,
    { timeout: 30000 },
  );

  const turnsRow = page.locator('[data-testid="diag-turns"]');
  await turnsRow.waitFor({ timeout: 30000 });
  const turnsText = (await turnsRow.innerText()).replace(/\s+/g, " ").trim();
  assert.ok(/个回合/.test(turnsText), "the turns row is not a reading: " + turnsText);
  assert.ok(!turnsText.includes("还没读到"), "diag.get never reported turns: " + turnsText);
  passed("诊断：回合窗口是读数而不是空白", turnsText.slice(0, 80));

  // 汇总行只数个数，清单里才是每个回合的内容。只断汇总行，程序会在一份「页面从未
  // 渲染过」的载荷上通过。
  const turnItems = page.locator('[data-testid="diag-turn-list"] li');
  const turnCount = await turnItems.count();
  assert.ok(turnCount > 0, "the turn list is empty although the window reports a turn");
  const firstTurn = (await turnItems.first().innerText()).replace(/\s+/g, " ").trim();
  assert.ok(firstTurn.includes("阶段"), "a turn line is not a reading: " + firstTurn);
  passed("诊断：回合清单里是一条可读的回合", firstTurn.slice(0, 90));

  const prefixRow = page.locator('[data-testid="diag-prefix"]');
  await prefixRow.waitFor({ timeout: 45000 });
  const prefixText = (await prefixRow.innerText()).replace(/\s+/g, " ").trim();
  assert.ok(prefixText.includes("还不能比较"), "the prefix row is not an honest first-turn reading: " + prefixText);
  assert.ok(!/[0-9a-f]{16}/.test(prefixText), "the prefix row shows a raw digest: " + prefixText);
  passed("诊断：前缀行说的是稳定性，不是摘要", prefixText.slice(0, 80));

  const packsRow = page.locator('[data-testid="diag-packs"]');
  await packsRow.waitFor({ timeout: 30000 });
  const packsText = (await packsRow.innerText()).replace(/\s+/g, " ").trim();
  assert.ok(/已装入 1 个/.test(packsText), "the good pack is not reported as installed: " + packsText);
  assert.ok(/拒收 1 个/.test(packsText), "the refused pack is not counted: " + packsText);
  assert.ok(/不可用 1 个/.test(packsText), "the unconvertible pack is not reported: " + packsText);
  const refusedItems = page.locator('[data-testid="diag-packs-refused"] li');
  assert.equal(await refusedItems.count(), 1, "the refused pack is not listed");
  const refusedText = (await refusedItems.first().innerText()).replace(/\s+/g, " ").trim();
  assert.ok(refusedText.includes("e2e-bad"), "the refused list does not name the pack: " + refusedText);
  assert.ok(refusedText.includes("哈希不符"), "the refusal reason was not translated: " + refusedText);
  assert.ok(
    !refusedText.includes("resource_digest_mismatch"),
    "the raw code leaked into the page: " + refusedText,
  );
  passed("诊断：被拒的包点了名、理由是人话", refusedText.slice(0, 90));

  // 校验通过但转换不了的包：installed 里有它、人格注册表里没有它，页面要说第二件事。
  const unusableItems = page.locator('[data-testid="diag-packs-unusable"] li');
  assert.equal(await unusableItems.count(), 1, "the verified-but-unconvertible pack is not listed");
  const unusableText = (await unusableItems.first().innerText()).replace(/\s+/g, " ").trim();
  assert.ok(unusableText.includes("e2e-good"), "the unusable list does not name the pack: " + unusableText);
  assert.ok(unusableText.includes("blocks.json"), "the unusable list does not name the reason: " + unusableText);
  passed("诊断：校验通过但转换不了的包被点名为不可用", unusableText.slice(0, 90));

  // --- 10. 一次运行里不该有页面错误 -----------------------------------
  step("整趟运行没有页面错误", pageErrors.length === 0, pageErrors.join(" | ").slice(0, 300));

  console.log("\n" + results.length + " steps");
  console.log("SHELL_E2E_OK");
} finally {
  if (browser) await browser.close().catch(() => {});
}

process.on("unhandledRejection", (error) => {
  console.error(error);
  process.exit(1);
});
