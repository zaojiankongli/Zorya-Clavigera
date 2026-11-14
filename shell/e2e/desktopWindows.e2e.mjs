// 真实桌面窗口验收：管理端、外观分区、推流层三扇窗都由壳自己创建。
//
// 全程接管真实 WebView2（远程调试端口），点的是真实按钮，断言的是真实窗口与真实鉴权。
// 注意：重复点「管理」会关掉旧窗再开新窗，所以每次都要重新找页面对象。
import assert from "node:assert/strict";
import { chromium } from "playwright";

const CDP = process.env.CDP_PORT || "9333";
const steps = [];
function pass(step, detail = "") {
  steps.push({ step, ok: true, detail });
  console.log("PASS " + step + (detail ? " | " + detail : ""));
}

const browser = await chromium.connectOverCDP("http://127.0.0.1:" + CDP);
const allPages = () => browser.contexts().flatMap((c) => c.pages());

// 主窗按结构认，不按地址认：开发态是 http://localhost:1420/，打包后是别的源。
const AUXILIARY = /float\.html|overlay\.html|\/admin/;
const isAuxiliary = (url) => AUXILIARY.test(url);

async function findMain() {
  for (const candidate of allPages()) {
    if (isAuxiliary(candidate.url())) continue;
    try {
      const hit = await candidate.locator(
        '[data-admin="open-admin"], button.send-button, .onboarding-backdrop',
      ).count();
      if (hit > 0) return candidate;
    } catch {
      // 页面正在导航时会抛错，下一轮再看。
    }
  }
  return null;
}

async function waitForReady(selector, finder, label, options = {}) {
  const { timeoutMs = 40000, state = "visible" } = options;
  const deadline = Date.now() + timeoutMs;
  let lastError = null;
  while (Date.now() < deadline) {
    const candidate = await finder();
    if (candidate) {
      try {
        // 主窗在就绪前是隐藏的，按 attached 认；其余窗口按可见认。
        await candidate.locator(selector).first().waitFor({ state, timeout: 1500 });
        return candidate;
      } catch (cause) {
        lastError = cause;
      }
    }
    await new Promise((resolve) => setTimeout(resolve, 300));
  }
  throw new Error("等不到" + label + "：" + String(lastError));
}

async function waitAuthed(target) {
  await target.waitForFunction(
    () => document.querySelector("[data-admin-authed]")?.getAttribute("data-admin-authed") === "true",
    undefined,
    { timeout: 25000 },
  );
}

const page = await waitForReady(
  '[data-admin="open-admin"], button.send-button, .onboarding-backdrop',
  findMain,
  "主窗",
  { state: "attached" },
);
pass("接管真实主窗", page.url());

if (await page.locator(".onboarding-backdrop").count()) {
  await page.getByText("便捷模式").click();
  await page.getByRole("button", { name: "创建保险库" }).click();
  await page.getByPlaceholder("例如：阿策").fill("阿策");
  await page.getByRole("button", { name: "保存", exact: true }).click();
  await page.getByRole("button", { name: "完成引导" }).click();
  await page.locator("button.send-button").waitFor({ timeout: 20000 });
  pass("走完真实用户引导");
}
await page.locator('.connection-state[data-state="authed"]').waitFor({ timeout: 20000 });

const windowOpenIsNull = await page.evaluate(() => window.open("about:blank", "_blank") === null);
assert.equal(windowOpenIsNull, true, "window.open 在这个窗口里应当返回 null");
pass("负对照：真实 WebView 里 window.open 返回 null");

// 1) 管理按钮。
await page.locator('[data-admin="open-admin"]').click();
const admin = await waitForReady(
  "[data-admin-app]",
  () => allPages().find((p) => /\/admin$/.test(p.url())),
  "管理端窗口",
);
assert.match(admin.url(), /^http:\/\/127\.0\.0\.1:\d+\/admin$/, admin.url());
await waitAuthed(admin);
assert.equal(await admin.locator("[data-admin-nav-item]").count(), 8, "分区数量不是 8");
assert.equal(await page.locator(".error").count(), 0, "打开管理端后主窗出现错误行");
pass("点「管理」开出管理端窗口并鉴权", admin.url());

// 2) 重复点击只留一扇窗。
await page.locator('[data-admin="open-admin"]').click();
await new Promise((resolve) => setTimeout(resolve, 3500));
assert.equal(allPages().filter((p) => /\/admin/.test(p.url())).length, 1, "窗口数量不对");
assert.equal(await page.locator(".error").count(), 0, "重复点击后主窗出现错误行");
const reopened = await waitForReady(
  "[data-admin-app]",
  () => allPages().find((p) => /\/admin$/.test(p.url())),
  "重新打开的管理端窗口",
);
await waitAuthed(reopened);
pass("重复点击后仍只有一扇管理端窗口，且重新鉴权");

// 3) 外观按钮直接落在 appearance 分区。
await page.getByRole("button", { name: "外观与主题", exact: true }).click();
const appearance = await waitForReady(
  "[data-admin-app]",
  () => allPages().find((p) => /\/admin#appearance$/.test(p.url())),
  "外观分区的管理端窗口",
);
await waitAuthed(appearance);
assert.equal(await page.locator(".error").count(), 0, "点外观后主窗出现错误行");
pass("点外观直接开在 appearance 分区", appearance.url());

// 4) 推流层窗口（同一处缺失的权限，之前也打不开）。
await page.locator('[data-testid="open-stream-overlay"]').click();
const overlay = await waitForReady(
  "[data-testid=\"stream-overlay\"]",
  () => allPages().find((p) => /overlay\.html/.test(p.url())),
  "推流层窗口",
);
assert.equal(await page.locator(".error").count(), 0, "打开推流层后主窗出现错误行");
pass("推流层窗口打开", overlay.url());

console.log("DESKTOP_WINDOWS_RESULT " + JSON.stringify(steps));
await browser.close();