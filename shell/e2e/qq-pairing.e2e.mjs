// QQ pairing adoption E2E: real browser, real Core, real shell wiring.
//
// 为什么有这条旅程
// ----------------
// 配对窗口让人拿到自己的 openid，再把它采纳为本人。`adopt()` 写
// SORA_QQ_ALLOWED_SENDERS / SORA_QQ_PAIRING，而 QQ 适配器只在 Core 启动时读一次配置
// （app.py 的 QqBotConfig.from_env()，由 CoreProcess::start() 重新读 provider-env.json）。
// 所以写完配置对**正在运行的**适配器没有影响：它带着启动时的空名单继续拒绝刚刚采纳
// 了自己的那个人。
//
// tests/test_qq_adapter.py::test_the_adopted_openid_then_reaches_core 覆盖的是名单语义，
// 但它自己重建了一个适配器——重启那一步是它自己做的。所以那条测试一直是绿的，而线上
// 界面写着「重启 Core 后生效」，把重启留给了用户。没有被测到的一环在壳里。
//
// 面板现在住在管理端那一页（Core 自己托管的 /admin，ADR-06a）。这条旅程因此：
//   * 打开真人会打开的那一页（/admin#channels），不启动 vite、不替换桥；
//   * 采纳写下的配置读磁盘核对（数据根下的 config/provider-env.json）；
//   * 「采纳必须触发重启」用一次真实的 POST /admin/restart 观察，而不是自己假装重启。
//
// 用法：ADMIN_URL=http://127.0.0.1:<port> ADMIN_DATA_ROOT=<根目录> node e2e/qq-pairing.e2e.mjs
//
// 运行前需要有已构建的管理端（core/scripts/shell_build.py），并且 Core 由
// core/scripts/e2e_qq_pairing.py 的受监督启动器提供——采纳之后 Core 会被重启。

import assert from "node:assert/strict";
import { chromium } from "playwright";
import { mkdirSync, readFileSync } from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

const HERE = path.dirname(fileURLToPath(import.meta.url));
const REPO = path.resolve(HERE, "../..");
const RUN_ROOT = path.join(REPO, "core", "dist", "qq-pairing-e2e");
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
const CONFIG_FILE = path.join(DATA_ROOT, "config", "provider-env.json");

// 一个 Core 会报告出来的配对候选：不透明的 openid 字符串。
const CANDIDATE = "openid-e2e-adopt-7f3a";

const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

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

/** Core 写下的配置；文件不存在时返回空对象。 */
function readConfig() {
  try {
    return JSON.parse(readFileSync(CONFIG_FILE, "utf-8"));
  } catch {
    return {};
  }
}

/** 页面当前持有的管理端令牌：Core 重启后它必变。 */
async function sessionToken() {
  const response = await fetch(BASE + "/admin/session");
  if (!response.ok) return null;
  const body = await response.json();
  return typeof body.token === "string" ? body.token : null;
}

let browser;
try {
  browser = await chromium.launch({ headless: true });
  const context = await browser.newContext({ viewport: { width: 1280, height: 900 } });
  const page = await context.newPage();
  page.on("pageerror", (err) => pageErrors.push(String(err)));

  // 配对候选只活在一条 WS 应答里：`gateway.state` 的 payload 由这里改写，其余帧
  // 原样通过真实 Core。管理端页面打开的就是同源的 /ws，所以两条投递路径
  // （onmessage 的广播与 addEventListener 的应答）都要改写——只补一条时
  // `gateway.status` 会以真实（空）载荷 resolve，面板渲染「未绑定身份」，配对区不出现。
  await page.addInitScript(({ candidate }) => {
    const RealWebSocket = window.WebSocket;
    const rewrite = (data) => {
      let payload = null;
      try {
        payload = JSON.parse(data);
      } catch {
        return data;
      }
      if (!payload || payload.type !== "gateway.state") return data;
      return JSON.stringify({
        ...payload,
        payload: {
          enabled: false,
          state: "disabled",
          platforms: [],
          binding_count: 0,
          endpoint: null,
          inflight: 0,
          error: null,
          native_adapters: ["qq"],
          adapters: {
            qq: {
              state: "connected",
              connected: true,
              error: null,
              accepted_messages: 0,
              sent_messages: 0,
              configured: true,
              authorized_senders: 0,
              pairing: true,
              pairing_candidates: [candidate],
            },
          },
        },
      });
    };
    window.WebSocket = function (url, protocols) {
      const socket = protocols ? new RealWebSocket(url, protocols) : new RealWebSocket(url);
      let propertyHandler = null;
      socket.addEventListener("message", (event) => {
        const data = rewrite(event.data);
        if (propertyHandler) propertyHandler({ ...event, data });
      });
      Object.defineProperty(socket, "onmessage", {
        get: () => propertyHandler,
        set: (handler) => {
          propertyHandler = handler;
        },
        configurable: true,
      });
      const realAdd = socket.addEventListener.bind(socket);
      socket.addEventListener = (type, listener, options) => {
        if (type !== "message") return realAdd(type, listener, options);
        return realAdd(type, (event) => listener({ ...event, data: rewrite(event.data) }), options);
      };
      return socket;
    };
    window.WebSocket.prototype = RealWebSocket.prototype;
    window.WebSocket.OPEN = RealWebSocket.OPEN;
    window.WebSocket.CONNECTING = RealWebSocket.CONNECTING;
  }, { candidate: CANDIDATE });

  // 「采纳会请求重启」这件事由一次真实的 POST /admin/restart 观察。放行它会让
  // 正在被测量的 Core 退出，所以这里只记下它发生、给出一个成功应答——与真实主机
  // 在这个时刻的行为一致（Rust 的 core_restart 也是先记录下来再回答状态）。
  const restarts = [];
  await page.route("**/admin/restart", async (route) => {
    restarts.push(Date.now());
    await route.fulfill({ status: 200, contentType: "application/json", body: "{}" });
  });
  // 配置写入放行：它要真的落到 Core 的配置文件里，断言才有东西可读。
  const writes = [];
  page.on("request", (request) => {
    if (request.method() !== "POST") return;
    if (!request.url().endsWith("/admin/provider-config")) return;
    try {
      const body = JSON.parse(request.postData() || "{}");
      writes.push(body.values ?? {});
    } catch {
      writes.push({});
    }
  });

  await page.goto(BASE + "/admin#channels", { waitUntil: "domcontentloaded" });
  await page.locator("[data-admin-app]").waitFor({ timeout: 30000 });
  await page.locator('[data-admin-authed="true"]').waitFor({ timeout: 60000 });
  step("管理端页面在真人会打开的那一页上打开", BASE + "/admin#channels");

  const panel = page.locator('[data-testid="qq-pairing"]');
  await panel.waitFor({ timeout: 30000 });
  step("配对窗口渲染出可采纳的候选", CANDIDATE);

  const candidateShown = await page.locator(".pairing-candidate code").first().innerText();
  assert.equal(candidateShown.trim(), CANDIDATE, "the candidate openid is not what Core sent");

  await page.locator(".adopt-button").first().click();
  // 这一条就是当年那个回归：采纳必须请求重启，因为名单只在 Core 启动时读。
  const deadline = Date.now() + 30000;
  while (Date.now() < deadline && restarts.length === 0) await sleep(100);
  step("采纳触发一次重启请求，好让新名单被读到", "POST /admin/restart x" + restarts.length);

  assert.equal(writes.length, 1, "adopt must write the config exactly once, got " + writes.length);
  assert.equal(
    writes[0].SORA_QQ_ALLOWED_SENDERS,
    JSON.stringify([CANDIDATE]),
    "adopt must write the candidate as the allowlist",
  );
  assert.equal(writes[0].SORA_QQ_PAIRING, "", "adopt must close the pairing window in the same write");
  step("采纳一次写入名单并关掉配对窗口", "1 次 POST /admin/provider-config");

  // 配置真的落到了 Core 的文件里：名单是那个候选，配对键被删掉（空串=删除）。
  const config = readConfig();
  assert.equal(
    config.SORA_QQ_ALLOWED_SENDERS,
    JSON.stringify([CANDIDATE]),
    "the allowlist did not reach the config file",
  );
  assert.equal("SORA_QQ_PAIRING" in config, false, "the pairing key survived a delete write");
  step("名单进了 Core 的配置文件，配对键被删掉", JSON.stringify(config.SORA_QQ_ALLOWED_SENDERS));

  const notice = await page.locator('[data-testid="qq-pairing-notice"]').innerText();
  assert.ok(
    !/重启 Core 后生效/.test(notice),
    `the "restart it yourself" copy is back, so adopt is a dead end again: ${notice}`,
  );
  assert.ok(/已重启|生效/.test(notice), `adoption notice must describe what happened; got: ${notice}`);
  step("采纳后的提示描述的是已生效的状态", notice.slice(0, 60));

  step("整趟运行没有页面错误", pageErrors.length === 0, pageErrors.join(" | ").slice(0, 300));

  console.log("\nQQ_PAIRING_E2E_OK " + results.length + " step(s), restarts=" + restarts.length);
} finally {
  if (browser) await browser.close().catch(() => {});
}

process.on("unhandledRejection", (error) => {
  console.error("QQ_PAIRING_E2E_FAILED: " + (error?.message ?? error));
  process.exit(1);
});
