// 逐个打开画廊里的模型，记录能不能加载，结果写进 models/health.json。
//
// 用法（先让画廊服务器跑起来）：
//   node tools/live2d-gallery/scripts/check_models.mjs --base http://127.0.0.1:8099
//
// Cubism 2 与 Cubism 3 两套运行库的判定方式不同：
//   Cubism 3/4/5 在页面里统计画出来的帧数，帧数停在 0 就是没画出来；
//   Cubism 2 的运行库把失败留在控制台与网络请求里，所以看 4xx 响应和页面报错。

import { existsSync } from "node:fs";
import { readFile, writeFile } from "node:fs/promises";
import { fileURLToPath, pathToFileURL } from "node:url";
import path from "node:path";
import process from "node:process";

const gallery = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const manifestPath = path.join(gallery, "models", "manifest.json");
const outputPath = path.join(gallery, "models", "health.json");

// playwright 装在 shell 的 node_modules 里，脚本自己找一次，找不到就按普通依赖解析。
async function loadChromium() {
  const candidates = [
    path.join(gallery, "node_modules", "playwright", "index.js"),
    path.join(gallery, "..", "..", "shell", "node_modules", "playwright", "index.js"),
  ];
  for (const candidate of candidates) {
    if (!existsSync(candidate)) continue;
    const loaded = await import(pathToFileURL(candidate).href);
    return loaded.chromium ?? loaded.default?.chromium;
  }
  const fallback = await import("playwright");
  return fallback.chromium ?? fallback.default?.chromium;
}

function parseArgs() {
  const args = process.argv.slice(2);
  const options = { base: "http://127.0.0.1:8099", only: null, limit: 0, onlyFailed: false };
  for (let index = 0; index < args.length; index += 1) {
    if (args[index] === "--base") options.base = args[index + 1];
    if (args[index] === "--only") options.only = args[index + 1];
    if (args[index] === "--limit") options.limit = Number(args[index + 1]);
    if (args[index] === "--only-failed") options.onlyFailed = true;
  }
  return options;
}

async function checkModel(page, base, item) {
  const failures = [];
  const onResponse = (response) => {
    if (response.status() < 400) return;
    const url = response.url();
    if (url.endsWith("/favicon.ico")) return;
    failures.push(response.status() + " " + url);
  };
  const onPageError = (error) => failures.push("pageerror " + error.message);
  page.on("response", onResponse);
  page.on("pageerror", onPageError);
  try {
    const page1 = item.type === "cubism2" ? "assets/cubism2.html" : "assets/cubism5.html";
    const modelPath = "/tools/live2d-gallery/" + item.entry;
    await page.goto(base + "/tools/live2d-gallery/" + page1 + "?model=" + encodeURIComponent(modelPath), { waitUntil: "load" });
    if (item.type === "cubism5") {
      await page.waitForFunction(() => Number(document.querySelector("canvas").dataset.frames || 0) > 5, null, { timeout: 20000 });
    } else {
      await page.waitForTimeout(2500);
    }
    const message = await page.evaluate(() => {
      const node = document.getElementById("message");
      return node && !node.hidden ? node.textContent : null;
    });
    if (message) failures.push(message);
    // 动作文件读不出来但画面已经画出来了：记为通过，把问题放进说明里。
    const warning = await page.evaluate(() => {
      const node = document.getElementById("warnings");
      if (!node || node.hidden) return null;
      return node.textContent.split("\n").slice(1).length + " 个动作文件读不出来";
    });
    if (warning && !failures.length) return { ok: true, note: warning };
  } catch (error) {
    failures.push(error.message.split("\n")[0]);
  } finally {
    page.off("response", onResponse);
    page.off("pageerror", onPageError);
  }
  return failures.length ? { ok: false, note: failures[0] } : { ok: true, note: "" };
}

async function main() {
  const options = parseArgs();
  const manifest = JSON.parse(await readFile(manifestPath, "utf8"));
  let models = manifest.models;
  if (options.only) models = models.filter((item) => item.type === options.only);
  if (options.onlyFailed) models = models.filter((item) => (item.health || {}).ok === false);
  if (options.limit > 0) models = models.slice(0, options.limit);

  const browser = await (await loadChromium()).launch();
  const context = await browser.newContext();
  const page = await context.newPage();
  // 只跑一部分（--only、--limit、--only-failed）时保留文件里其余模型的结果，
  // 否则一次抽查就会把整份记录缩成抽查的那几个。
  const previous = JSON.parse(await readFile(outputPath, "utf8").catch(() => "{}"));
  const results = { ...(previous.results ?? {}) };
  let failed = 0;
  try {
    await page.goto(options.base + "/tools/live2d-gallery/", { waitUntil: "load", timeout: 15000 });
  } catch (error) {
    throw new Error("打不开 " + options.base + "，先把 serve.py 跑起来：" + error.message);
  }
  for (const item of models) {
    const result = await checkModel(page, options.base, item);
    results[item.id] = result;
    if (!result.ok) failed += 1;
    console.log((result.ok ? "OK   " : "FAIL ") + item.id + (result.ok ? "" : " | " + result.note));
  }
  await browser.close();
  const allFailed = Object.values(results).filter((item) => !item.ok).length;
  await writeFile(outputPath, JSON.stringify({ checked: Object.keys(results).length, failed: allFailed, results }, null, 2), "utf8");
  console.log("检查 " + models.length + " 个模型，失败 " + failed + " 个，结果写入 " + outputPath);
}

await main();
