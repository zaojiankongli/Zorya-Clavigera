const GALLERY_BASE = new URL("./", location.href).href;
const FAVORITES_KEY = "sora-live2d-gallery-favorites";

const frame = document.getElementById("frame");
const list = document.getElementById("list");
const panel = document.getElementById("panel");
const summary = document.getElementById("summary");
const search = document.getElementById("search");
const facts = document.getElementById("facts");
const controls = document.getElementById("controls");
const modelName = document.getElementById("model-name");
const stageError = document.getElementById("stage-error");

let manifestBroken = 0;

const state = {
  models: [],
  type: "all",
  onlyFavorites: false,
  hideBroken: false,
  query: "",
  selected: null,
  favorites: new Set(JSON.parse(localStorage.getItem(FAVORITES_KEY) || "[]")),
  childReady: false,
  childInfo: null,
};

function saveFavorites() {
  localStorage.setItem(FAVORITES_KEY, JSON.stringify([...state.favorites]));
}

function modelUrl(entry) {
  return new URL(entry, GALLERY_BASE).pathname;
}

function visibleModels() {
  const query = state.query.trim().toLowerCase();
  return state.models.filter((item) => {
    if (state.type !== "all" && item.type !== state.type) return false;
    if (state.onlyFavorites && !state.favorites.has(item.id)) return false;
    if (state.hideBroken && item.health && item.health.ok === false) return false;
    if (!query) return true;
    const haystack = [item.name, item.originLabel, item.entry, ...(item.motionGroups || [])].join(" ").toLowerCase();
    return haystack.includes(query);
  });
}

function makeBadge(text) {
  const span = document.createElement("span");
  span.className = "badge";
  span.textContent = text;
  return span;
}

function renderList() {
  const items = visibleModels();
  list.replaceChildren();
  let lastGroup = "";
  for (const item of items) {
    const group = (item.type === "cubism2" ? "Cubism 2" : "Cubism 3 及以上") + " · " + item.originLabel;
    if (group !== lastGroup) {
      const title = document.createElement("div");
      title.className = "group-title";
      title.textContent = group;
      list.append(title);
      lastGroup = group;
    }
    const row = document.createElement("div");
    row.className = "item" + (state.selected && state.selected.id === item.id ? " selected" : "");
    row.dataset.id = item.id;

    const name = document.createElement("span");
    name.className = "name";
    name.textContent = item.name;
    row.append(name);

    if (state.favorites.has(item.id)) {
      const fav = document.createElement("span");
      fav.className = "fav";
      fav.textContent = "★";
      row.append(fav);
    }

    if (item.health && item.health.ok === false) {
      const broken = makeBadge("加载失败");
      broken.classList.add("broken");
      row.append(broken);
    } else if (item.health && item.health.note) {
      const warning = makeBadge("动作文件有问题");
      warning.classList.add("warn");
      row.append(warning);
    }
    row.append(makeBadge(item.sizeMB + " MB"));
    if (item.motionFiles) row.append(makeBadge(item.motionFiles + " 动作"));
    else if (item.motionGroups && item.motionGroups.length) row.append(makeBadge(item.motionGroups.length + " 组动作"));

    row.addEventListener("click", () => selectModel(item));
    list.append(row);
  }
  summary.textContent = "共 " + state.models.length + " 个模型，当前显示 " + items.length + " 个；" +
    "Cubism 2 有 " + state.models.filter((m) => m.type === "cubism2").length + " 个，" +
    "Cubism 3 及以上有 " + state.models.filter((m) => m.type === "cubism3").length + " 个" +
    (manifestBroken ? "；加载失败 " + manifestBroken + " 个" : "");
}

function factRow(label, value) {
  const dt = document.createElement("dt");
  dt.textContent = label;
  const dd = document.createElement("dd");
  dd.textContent = value;
  facts.append(dt, dd);
}

function controlButton(text, handler, className) {
  const button = document.createElement("button");
  button.type = "button";
  button.textContent = text;
  if (className) button.className = className;
  button.addEventListener("click", handler);
  return button;
}

function renderPanel() {
  facts.replaceChildren();
  controls.replaceChildren();
  const item = state.selected;
  if (!item) {
    modelName.textContent = "还没有选择模型";
    return;
  }
  modelName.textContent = item.name;
  factRow("形式", item.type === "cubism2" ? "Cubism 2（.moc）" : "Cubism 3 及以上（.moc3）");
  factRow("来源", item.originLabel);
  factRow("占用", item.sizeMB + " MB");
  factRow("入口文件", item.entry);
  if (item.variants.length > 1) factRow("可选服装", item.variants.length + " 套");
  if (item.motionGroups.length) {
    factRow("动作分组", item.motionGroups.map((group) => group || "默认").join("、"));
  }
  if (item.expressions.length) factRow("表情", item.expressions.join("、"));
  if (item.health) {
    factRow("加载检查", item.health.ok
      ? (item.health.note ? "可以加载；" + item.health.note : "可以加载")
      : "加载失败：" + item.health.note);
  }
  if (state.childInfo && state.childInfo.brokenMotions && state.childInfo.brokenMotions.length) {
    factRow("读不出的动作文件", state.childInfo.brokenMotions.length + " 个，详见预览画面左下角");
  }
  if (item.note) factRow("授权说明", item.note);

  controls.append(controlButton(state.favorites.has(item.id) ? "取消收藏" : "收藏", () => {
    if (state.favorites.has(item.id)) state.favorites.delete(item.id);
    else state.favorites.add(item.id);
    saveFavorites();
    renderList();
    renderPanel();
  }));

  controls.append(controlButton("复制入口路径", async () => {
    await navigator.clipboard.writeText(item.entry);
    controls.dataset.copied = item.entry;
  }));

  const openLink = document.createElement("a");
  openLink.href = frame.src;
  openLink.target = "_blank";
  openLink.rel = "noreferrer";
  openLink.textContent = "新窗口打开";
  styleAsButton(openLink);
  controls.append(openLink);

  if (item.type === "cubism2" && item.variants.length > 1) {
    const select = document.createElement("select");
    for (const variant of item.variants) {
      const option = document.createElement("option");
      option.value = variant;
      option.textContent = variant;
      option.selected = modelUrl(item.entry).endsWith("/" + variant);
      select.append(option);
    }
    select.addEventListener("change", () => {
      const url = new URL(item.directory + "/" + select.value, GALLERY_BASE).pathname;
      loadFrame({ model: url });
    });
    controls.append(select);
  }

  if (item.type === "cubism3" && state.childInfo && state.childInfo.motions) {
    for (const [group, count] of Object.entries(state.childInfo.motions)) {
      if (!count) continue;
      controls.append(controlButton("播放动作 " + (group || "默认"), () => {
        const index = Math.floor(Math.random() * count);
        frame.contentWindow.postMessage({ kind: "motion", group, index }, "*");
      }));
    }
  }

  if (item.type === "cubism3" && state.childInfo && state.childInfo.expressions) {
    for (const name of state.childInfo.expressions) {
      controls.append(controlButton("表情 " + name, () => {
        frame.contentWindow.postMessage({ kind: "expression", name }, "*");
      }));
    }
  }

  if (item.type === "cubism3") {
    controls.append(controlButton("重置", () => frame.contentWindow.postMessage({ kind: "reset" }, "*")));
  }
}

function styleAsButton(node) {
  node.style.padding = "5px 10px";
  node.style.border = "1px solid #2f3442";
  node.style.borderRadius = "6px";
  node.style.background = "#232732";
  node.style.color = "#e6e8ef";
  node.style.textDecoration = "none";
}

function loadFrame(query) {
  const item = state.selected;
  const page = item.type === "cubism2" ? "assets/cubism2.html" : "assets/cubism5.html";
  const params = new URLSearchParams(query);
  state.childReady = false;
  state.childInfo = null;
  stageError.hidden = true;
  frame.src = new URL(page, GALLERY_BASE).href + "?" + params.toString();
}

function selectModel(item) {
  state.selected = item;
  renderList();
  renderPanel();
  loadFrame({ model: modelUrl(item.entry) });
}

window.addEventListener("message", (event) => {
  const data = event.data;
  if (!data || typeof data !== "object") return;
  if (data.kind === "ready") {
    state.childReady = true;
    stageError.hidden = true;
  }
  if (data.kind === "info") {
    state.childInfo = data;
    renderPanel();
  }
  if (data.kind === "error") {
    stageError.hidden = false;
    stageError.textContent = data.message;
  }
});

document.getElementById("filters").addEventListener("click", (event) => {
  const button = event.target.closest("button");
  if (!button) return;
  if (button.dataset.type) {
    state.type = button.dataset.type;
  }
  if (button.dataset.only === "favorite") {
    state.onlyFavorites = !state.onlyFavorites;
    button.classList.toggle("active", state.onlyFavorites);
  }
  if (button.dataset.only === "broken") {
    state.hideBroken = !state.hideBroken;
    button.classList.toggle("active", state.hideBroken);
  }
  for (const other of button.parentElement.querySelectorAll("button[data-type]")) {
    other.classList.toggle("active", other.dataset.type === state.type);
  }
  renderList();
});

search.addEventListener("input", () => {
  state.query = search.value;
  renderList();
});

window.addEventListener("keydown", (event) => {
  if (event.target === search) return;
  const items = visibleModels();
  if (!items.length) return;
  const index = state.selected ? items.findIndex((item) => item.id === state.selected.id) : -1;
  if (event.key === "ArrowDown" || event.key === "ArrowUp") {
    event.preventDefault();
    const next = event.key === "ArrowDown"
      ? Math.min(index + 1, items.length - 1)
      : Math.max(index - 1, 0);
    selectModel(items[next < 0 ? 0 : next]);
  }
  if (event.key === "Enter" && state.selected && state.selected.type === "cubism3") {
    const groups = Object.entries(state.childInfo?.motions || {}).filter(([, count]) => count);
    if (groups.length) {
      const [group, count] = groups[Math.floor(Math.random() * groups.length)];
      frame.contentWindow.postMessage({ kind: "motion", group, index: Math.floor(Math.random() * count) }, "*");
    }
  }
  if (event.key === "f" || event.key === "F") {
    if (!state.selected) return;
    if (state.favorites.has(state.selected.id)) state.favorites.delete(state.selected.id);
    else state.favorites.add(state.selected.id);
    saveFavorites();
    renderList();
    renderPanel();
  }
});

const manifestResponse = await fetch(new URL("models/manifest.json", GALLERY_BASE));
if (!manifestResponse.ok) {
  summary.textContent = "还没有模型清单：先运行 tools/live2d-gallery/scripts/fetch_sources.py，再运行 scan_models.py，然后刷新本页";
  throw new Error("缺少 models/manifest.json");
}
const manifest = await manifestResponse.json();
state.models = manifest.models;
manifestBroken = manifest.broken || 0;
renderList();
renderPanel();
if (state.models.length) selectModel(state.models[0]);
