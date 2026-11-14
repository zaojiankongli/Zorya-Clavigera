const params = new URLSearchParams(location.search);
const modelPath = params.get("model");
const canvas = document.getElementById("live2d");
const message = document.getElementById("message");

function report(text) {
  message.hidden = false;
  message.textContent = text;
  parent.postMessage({ kind: "error", message: text }, "*");
}

function sizeCanvas() {
  const dpr = Math.min(window.devicePixelRatio || 1, 2);
  canvas.width = Math.max(1, Math.round(window.innerWidth * dpr));
  canvas.height = Math.max(1, Math.round(window.innerHeight * dpr));
  canvas.style.width = window.innerWidth + "px";
  canvas.style.height = window.innerHeight + "px";
}

function load(model) {
  sizeCanvas();
  message.hidden = true;
  try {
    window.loadlive2d("live2d", model);
  } catch (error) {
    report("Cubism 2 运行库拒绝了这份模型：" + error.message);
    return;
  }
  parent.postMessage({ kind: "ready" }, "*");
  parent.postMessage({ kind: "info", engine: "cubism2", motions: {}, expressions: [] }, "*");
}

let resizeTimer = 0;
window.addEventListener("resize", () => {
  window.clearTimeout(resizeTimer);
  resizeTimer = window.setTimeout(() => load(modelPath), 400);
});

if (!modelPath) {
  report("没有给出模型地址");
} else {
  load(modelPath);
}
