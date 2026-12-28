"use strict";

// 无浏览器、无网络。运行生产脚本的状态转换，用可控 Promise 复现响应乱序。
const assert = require("node:assert/strict");
const fs = require("node:fs");
const vm = require("node:vm");
const read = name => fs.readFileSync("web/static/" + name, "utf8");

function element() {
  const classes = new Set();
  const listeners = {};
  return {
    value: "", textContent: "", checked: false, style: { setProperty() {} },
    children: [], dataset: {}, attrs: {},
    append(...items) { this.children.push(...items); },
    replaceChildren(...items) { this.children = items; },
    setAttribute(key, value) { this.attrs[key] = value; },
    getAttribute(key) { return Object.prototype.hasOwnProperty.call(this.attrs, key) ? this.attrs[key] : null; },
    removeAttribute() {}, focus() {}, scrollIntoView() {},
    querySelectorAll: () => [],
    querySelector: () => null,
    addEventListener(type, fn) { (listeners[type] = listeners[type] || []).push(fn); },
    dispatch(type, ev = {}) {
      for (const fn of listeners[type] || []) fn({ target: this, preventDefault() {}, ...ev });
    },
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
  document: {
    createElement: element, getElementById: el, querySelectorAll: () => [],
    body: element(), documentElement: element(),
  },
  navigator: { language: "zh" }, matchMedia: () => ({ matches: true, addEventListener() {} }),
  setTimeout: () => 1, clearTimeout() {}, setInterval: () => 1, clearInterval() {},
});
const run = src => vm.runInContext(src, ctx);
run(read("i18n.js"));
run(read("app.js").split("(function bootstrap()")[0]);

async function checkWorkflows() {
  // 路径在最近项目、字体来源、历史中按原文字面显示，保留按钮委托所需的 ID。
  const path = "demo & draft (1)";
  run('RECENT = ["demo & draft (1)"]; HISTORY = [{id:"demo", status:"done", kind:"optimize", summary:{input_path: RECENT[0]}}]');
  ctx.renderRecent();
  assert.equal(el("recentbox").children[0].dataset.path, path);
  el("fs_src").value = path;
  ctx.renderFontSrcTags();
  assert.equal(el("fssrc_tags").children[0].title, path);
  ctx.renderHistory();
  const historyRow = el("histlist").children[0];
  assert.equal(historyRow.children[1].children[1].children[0], path);
  assert.equal(historyRow.children[3].children[0].dataset.reloadId, "demo");
  nodes.set("reporthogslot", element());
  ctx.renderReportInsights({root: "demo", entries: [{asset: {
    kind: "image", size: 1024, rel: "A & B.png", in_rpa: true, rpa_name: "art.rpa",
  }}], case_mismatches: [{ref: "A.png", actual: "a.png"}]}, "project");
  const preview = el("reportinsights").children[1].children[1];
  assert.equal(preview.dataset.previewPath, "demo/game/art.rpa");
  assert.equal(preview.dataset.previewRpa, "A & B.png");
  assert.equal(el("reporthogslot").children.length, 1);

  // 推荐档不缩图，切换方案清理高危操作，关闭所有类别时不能回退到报告的总预估。
  for (const id of ["opt_remap", "opt_quant", "in_place", "q_unused", "opt_decompile", "opt_lintfix"]) {
    el(id).checked = true;
  }
  ctx.resetToDefaultScene();
  const opts = ctx.collectOptions();
  assert.equal(opts.max_image_dim, 0);
  assert.equal(opts.preset, "conservative");
  assert.equal(opts.in_place || opts.experimental_remap || opts.experimental_decompile ||
    opts.png_quant || opts.quarantine_unused, false);
  assert.equal(opts.lint_fix, false);
  el("opt_lintfix").checked = true;
  assert.equal(ctx.collectOptions().lint_fix, true);
  el("in_place").checked = true;
  ctx.syncOptionDependencies();
  assert.equal(el("opt_lintfix").disabled, true);
  assert.equal("lint_fix" in ctx.collectOptions(), false);
  ctx.revertInPlace();
  assert.equal(el("opt_lintfix").disabled, false);
  assert.equal(ctx.collectOptions().lint_fix, false);
  el("opt_lintfix").checked = true;
  run('MODE = "dist"');
  ctx.applyModeUI();
  assert.equal(el("lintfixwrap").classList.contains("hidden"), true);
  assert.equal("lint_fix" in ctx.collectOptions(), false);
  run('MODE = "project"');
  ctx.applyModeUI();
  assert.equal(el("lintfixwrap").classList.contains("hidden"), false);
  assert.equal(ctx.collectOptions().lint_fix, false);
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

  // 免责声明弹窗：打开复位，未勾选点确认无效，勾选后才启用，取消/确认都会关闭并
  // resolve 对应结果。DOM 级行为由这里守，避免静态字符串测试假绿。
  const dm = el("depdisclaimermodal");
  const dchk = el("depdisclaimercheck");
  const dok = el("depdisclaimerok");
  dm.classList.add("hidden");
  const dbody = el("depdisclaimerbody");
  let bodyFocused = false;
  dbody.focus = () => { bodyFocused = true; };
  ctx.initDepDisclaimerBindings();
  dchk.checked = true;
  dok.disabled = false;
  const p1 = ctx.depDisclaimerPromise();
  assert.equal(dm.classList.contains("hidden"), false);
  assert.equal(dchk.checked, false);
  assert.equal(dok.disabled, true);
  assert.equal(bodyFocused, true);
  dok.dispatch("click");
  assert.equal(dm.classList.contains("hidden"), false);
  dchk.checked = true;
  dchk.dispatch("change");
  assert.equal(dok.disabled, false);
  el("depdisclaimercancel").dispatch("click");
  assert.equal(await p1, false);
  assert.equal(dm.classList.contains("hidden"), true);
  const p2 = ctx.depDisclaimerPromise();
  assert.equal(dok.disabled, true);
  assert.equal(dchk.checked, false);
  dchk.checked = true;
  dchk.dispatch("change");
  dok.dispatch("click");
  assert.equal(await p2, true);
  assert.equal(dm.classList.contains("hidden"), true);

  // 结构化依赖错误：中文保留后端原文，其他语言按 error_code 翻译。
  run('LANG = "zh"');
  assert.equal(ctx.trError({ code: "dep_checksum_failed", message: "后端中文原文" }),
    "后端中文原文");
  run('LANG = "en"');
  const enErr = ctx.trError({ code: "dep_checksum_failed", message: "后端中文原文" });
  assert.match(enErr, /SHA-256/);
  assert.notEqual(enErr, "后端中文原文");
  const diskErr = ctx.trError({
    code: "dep_disk_full", params: { need: "1 MB", free: "2 MB" },
  });
  assert.match(diskErr, /1 MB/);
  assert.match(diskErr, /2 MB/);
  assert.equal(ctx.trError({ message: "无代码原文" }), "无代码原文");

  // 进度卡状态文案：切换到任意非中英文语言再切回时仍能正确重译。
  ctx.setRunStatus("st_done");
  run('LANG = "fr"');
  ctx.applyLang();
  assert.equal(el("runstatus").textContent, run('I18N.fr.st_done'));
  run('LANG = "de"');
  ctx.applyLang();
  assert.equal(el("runstatus").textContent, run('I18N.de.st_done'));
  run('LANG = "zh"');
  ctx.applyLang();
  assert.equal(el("runstatus").textContent, run('I18N.zh.st_done'));
}

checkWorkflows().catch(error => { console.error(error); process.exitCode = 1; });
