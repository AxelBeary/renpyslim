"use strict";

// 无浏览器、无网络。运行生产脚本的状态转换，用可控 Promise 复现响应乱序。
const assert = require("node:assert/strict");
const fs = require("node:fs");
const vm = require("node:vm");
const read = name => fs.readFileSync("web/static/" + name, "utf8");

function element() {
  const classes = new Set();
  return {
    value: "", textContent: "", checked: false, style: { setProperty() {} },
    setAttribute() {}, removeAttribute() {}, focus() {}, scrollIntoView() {},
    querySelectorAll: () => [],
    classList: {
      add: name => classes.add(name), remove: name => classes.delete(name),
      contains: name => classes.has(name),
      toggle(name, on = !classes.has(name)) {
        if (on) classes.add(name);
        else classes.delete(name);
        return on;
      },
    },
  };
}

const nodes = new Map(Array.from(read("index.html").matchAll(/\bid="([^"]+)"/g),
  m => [m[1], element()]));
const el = id => nodes.get(id);
const ctx = vm.createContext({
  document: { getElementById: el, querySelectorAll: () => [], body: element() },
  navigator: { language: "zh" }, matchMedia: () => ({ matches: true, addEventListener() {} }),
  setTimeout: () => 1, clearTimeout() {}, setInterval: () => 1, clearInterval() {},
});
const run = src => vm.runInContext(src, ctx);
run(read("i18n.js"));
run(read("app.js").split("(function bootstrap()")[0]);

async function checkWorkflows() {
  // 推荐档不缩图，切换方案清理高危操作，关闭所有类别时不能回退到报告的总预估。
  for (const id of ["opt_remap", "opt_quant", "in_place", "q_unused", "opt_decompile"]) {
    el(id).checked = true;
  }
  ctx.resetToDefaultScene();
  const opts = ctx.collectOptions();
  assert.equal(opts.max_image_dim, 0);
  assert.equal(opts.preset, "conservative");
  assert.equal(opts.in_place || opts.experimental_remap || opts.experimental_decompile ||
    opts.png_quant || opts.quarantine_unused, false);
  const report = { entries: [{ asset: { kind: "image", size: 1000 }, est_saving: 400 }] };
  assert.equal(ctx.estimateReportSaving(report, {}), 0);

  // A 探测晚于 B 返回，不得覆盖 B。重复点击扫描只创建一次任务。
  let finishA;
  ctx.api = (_, {path}) => path === "A" ? new Promise(r => { finishA = r; })
    : Promise.resolve({ok: true, kind: "dist"});
  el("path").value = "A";
  const pendingA = ctx.probeAndRoute("A");
  el("path").value = "B";
  ctx.pathChanged();
  await ctx.probeAndRoute("B");
  finishA({ok: true, kind: "project"});
  await pendingA;
  assert.equal(run("MODE"), "dist");

  let created;
  const requests = [];
  ctx.api = url => {
    requests.push(url);
    if (url === "/api/analyze") return new Promise(r => { created = r; });
    return Promise.resolve({ok: true, kind: "dist"});
  };
  const scan = ctx.analyze();
  await ctx.analyze();
  await ctx.cancelAnalyze();
  created({ok: true, job: "current"});
  await scan;
  assert.deepEqual(requests, ["/api/probe", "/api/analyze", "/api/job/current/cancel"]);
  assert.equal(el("analyzebtn").disabled, false);

  // 工作台回放只恢复基础参数。修改路径后，旧方案和旧战报都不可执行。
  run('MODE = "project"; REPORT = {input:"B", mode: MODE, report: {entries:[]}}');
  ctx.setWbStage(2);
  ctx.resetToDefaultScene();
  ctx.restoreSetup({preset: "balanced", max_image_dim: 1600});
  assert.equal(ctx.collectOptions().preset, "balanced");
  assert.equal(ctx.collectOptions().max_image_dim, 1600);

  // JPEG 禁用 PNG 专属选项，试压成功才可采用。图片微调不改变音频档位。
  ctx.api = async () => ({ok: true, preview: {
    before_size: 100, after_size: 80, before_dim: [10,10], after_dim: [10,10], psnr: 40,
  }});
  ctx.openImagePreview("photo.jpg");
  ctx.setCmpFormat("quant");
  assert.equal(run("CMP_FMT"), "original");
  assert.equal(el("prev_q").disabled, false);
  ctx.setCmpQQuick(71);
  assert.equal(el("cmpapplybtn").disabled, true);
  await ctx.refreshImagePreview();
  ctx.applyPreviewToStrategy();
  const after = ctx.collectOptions();
  assert.equal(after.image_quality_override, 71);
  assert.equal(after.max_image_dim, 1600);
  assert.equal(after.preset, "balanced");
  assert.equal(after.convert_png_webp || after.png_quant, false);

  let finishPackage;
  let count = 0;
  ctx.api = () => new Promise(r => { count++; finishPackage = r; });
  run('RUN_VIEW = "project"; LAST_RESULT = {working_dir: "copy"}');
  const first = ctx.continuePackageFromWorkdir("copy");
  await ctx.continuePackageFromWorkdir("copy");
  assert.equal(count, 1);
  finishPackage({ok: false, error: "SDK unavailable"});
  await first;
  assert.equal(run("RUN_TIMER"), null);
  assert.equal(run("JOB_RUNNING"), false);
  assert.equal(el("progressbar").classList.contains("ind"), false);
  assert.equal(el("runstatus").textContent, ctx.t("st_failed"));
  el("path").value = "C";
  ctx.pathChanged();
  assert.equal(el("wbst2").disabled, true);
  assert.equal(el("wbst3").disabled, true);
  run('VIEW = "apk"');
  ctx.beginRun("apk", "apk");
  ctx.go("project");
  assert.equal(el("wbst3").disabled, true);
  assert.equal(el("runcard").classList.contains("hidden"), true);
  ctx.finishRun();

  // RPA 只选中实际列出的文件。旧预览不能替换新档案的内容。
  run('RPA_ARCHIVE = {path:"a", total_files:801, entries:Array.from({length:801}, (_,i)=>({name:String(i), size:i}))}');
  ctx.rpaSelectVisible(true);
  assert.equal(run("RPA_SELECTED.size"), 800);
  assert.equal(run('RPA_SELECTED.has("0")'), false);
  ctx.toggleRpaSort("size");
  assert.equal(ctx.rpaVisibleEntries()[0].size, 0);
  ctx.api = async () => ({ok: true, preview: {name:"old", kind:"text", text:"old"}});
  const old = ctx.previewRpaEntry("1");
  run('RPA_ARCHIVE = {path:"b", entries:[]}');
  el("rpapreview").innerHTML = "new";
  await old;
  assert.equal(el("rpapreview").innerHTML, "new");
}

checkWorkflows().catch(error => { console.error(error); process.exitCode = 1; });
