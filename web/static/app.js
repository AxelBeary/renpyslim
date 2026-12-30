"use strict";

/* ======================================================================
   RenPySlim UI v2 — 业务逻辑层
   统一工作台三阶段流、预设/专家单一状态同步、实景画质直拖与回写、
   RPA 可排序双栏、一级任务历史、安全令牌与断线重连。
   文案与日志翻译在 i18n.js，设计系统与动效在 styles.css。
   ====================================================================== */

/* ===================== 全局状态 ===================== */
let MODE = "project";          // 工作流模式：project / dist
let VIEW = "project";          // 当前视图：project / rpa / apk / font / history / settings
let WB_STAGE = 1;              // 智能工作台阶段：1 导入 / 2 体检与方案 / 3 执行与战报
let RUN_VIEW = null;           // 共享进度卡只属于发起任务的页面
let PROBE_GEN = 0;
let PENDING_SETUP = null;
let IS_ARCHIVE_INPUT = false;

let REPORT = null;             // 最近一次分析报告 {report, mode, root}
let LAST_RESULT = null;        // 最近一次执行结果（切语言时重渲染）
let LAST_CHARLIST = null;
let APK_REPORT = null;         // APK 预分析结果 {report, apk, root}
let JOB = null, LOGIDX = 0, JOB_GEN = 0, JOB_RUNNING = false;
let ANALYZE_JOB = null, ANALYZE_IDX = 0, ANALYZE_START = 0,
    ANALYZE_GEN = 0, ANALYZE_BUSY = false;
let APK_ANALYZE_JOB = null, APK_ANALYZE_IDX = 0, APK_ANALYZE_START = 0,
    APK_ANALYZE_GEN = 0, APK_ANALYZE_BUSY = false, APK_LOG_LINES = [];
let FS_JOB = null, FS_IDX = 0, FS_RESULT = null, FS_GEN = 0;
let HISTORY = null;            // null = 未加载；[] = 空
let HIST_FILTER = "all";       // all / done / fail
let MODAL = { resolve: null, lastFocus: null };
let TOAST_TIMER = null;

let ACTIVE_SCENE = null;
let CUSTOM_MODIFIED = false;
let IMAGE_QUALITY_OVERRIDE = null; // 试压回写或专家滑块微调后的显式质量值
let REPORT_KIND_FILTER = "all";

let RPA_ARCHIVE = null;
let RPA_GEN = 0;
const RPA_ROW_LIMIT = 800;
let RPA_KIND_FILTER = "all";
let RPA_SORT_BY = "size";      // size / name
let RPA_SORT_DESC = true;
let RPA_SELECTED = new Set();
let RPA_ACTIVE_ENTRY = null;

let PREV_CTX = null;
let PREV_TIMER = null;
let PREV_REQ_GEN = 0;
let CMP_SPLIT = 50;
let CMP_ZOOM = 1;
let CMP_PAN_X = 0;
let CMP_PAN_Y = 0;
let CMP_FMT = "webp";          // webp / quant / original

let RUN_TIMER = null;
let RUN_START_MS = 0;
let RUN_STATUS_KEY = null;     // 当前进度卡状态文案的 i18n 键（切语言时全语种重渲染）

/* ===================== 会话令牌（仅写操作携带） ===================== */
const TOKEN_KEY = "rps-token";
function takeTokenFromUrl() {
  try {
    const u = new URL(location.href);
    const t = u.searchParams.get("t");
    if (t) {
      sessionStorage.setItem(TOKEN_KEY, t);
      u.searchParams.delete("t");
      history.replaceState(null, "", u.pathname + (u.search || "") + u.hash);
      return t;
    }
    return sessionStorage.getItem(TOKEN_KEY) || "";
  } catch (_) { return ""; }
}
const API_TOKEN = takeTokenFromUrl();

async function api(url, body, method) {
  try {
    let opts;
    if (body !== undefined || method) {
      opts = { method: method || "POST" };
      if (body !== undefined) {
        opts.headers = { "Content-Type": "application/json" };
        opts.body = JSON.stringify(body);
      }
      if (API_TOKEN) {
        opts.headers = opts.headers || {};
        opts.headers["X-RenPySlim-Token"] = API_TOKEN;
      }
    }
    const r = await fetch(url, opts);
    return await r.json();
  } catch (e) {
    return { ok: false, error: "与后台服务的连接已断开", _conn_lost: true };
  }
}

function apiErr(d, fallback) {
  if (d && d.need_token) return t("need_token_hint");
  if (d && typeof d.error === "string" && d.error) {
    return trError({ code: d.error_code, params: d.error_params, message: d.error });
  }
  if (d && d.ok === undefined) return t("api_too_old");
  if (d && typeof d.detail === "string" && d.detail) return d.detail;
  return fallback || t("unknown_error");
}

/* ===================== 主题与语言 ===================== */
// 以文本节点插入文件名、路径、日志和翻译。按钮仍走原有的事件委托。
function uiNode(tag, className, ...children) {
  const el = document.createElement(tag);
  if (className) el.className = className;
  if (tag === "button") el.type = "button";
  el.append(...children);
  return el;
}

function debounce(fn, ms) {
  let timer = null;
  return function (...args) {
    if (timer) clearTimeout(timer);
    timer = setTimeout(() => { timer = null; fn.apply(this, args); }, ms);
  };
}

function appendLogBatch(el, text) {
  if (!el || !text) return;
  if (typeof document.createTextNode === "function" && typeof el.append === "function") {
    el.append(document.createTextNode(text));
  } else {
    el.textContent += text;
  }
}

function showMessage(target, kind, message, hint) {
  const box = uiNode("div", "box " + kind, message || "");
  if (hint) box.append(uiNode("br"), hint);
  target.replaceChildren(box);
}

function applyThemeBtn() {
  const dark = document.documentElement.getAttribute("data-theme") === "dark";
  const btn = document.getElementById("themebtn");
  const sun = document.getElementById("iconsun");
  const moon = document.getElementById("iconmoon");
  if (sun) sun.classList.toggle("hidden", dark);
  if (moon) moon.classList.toggle("hidden", !dark);
  if (btn) {
    const label = t(dark ? "theme_to_light" : "theme_to_dark");
    btn.setAttribute("aria-label", label);
    btn.title = label;
  }
}

function toggleTheme() {
  const root = document.documentElement;
  const next = root.getAttribute("data-theme") === "dark" ? "light" : "dark";
  root.classList.add("theme-switching");
  root.setAttribute("data-theme", next);
  try { localStorage.setItem("rps-theme", next); } catch (e) {}
  applyThemeBtn();
  setTimeout(() => root.classList.remove("theme-switching"), 280);
}

matchMedia("(prefers-color-scheme: dark)").addEventListener("change", e => {
  if (!localStorage.getItem("rps-theme")) {
    document.documentElement.setAttribute("data-theme", e.matches ? "dark" : "light");
    applyThemeBtn();
  }
});

function setLang(l) {
  LANG = l;
  try { localStorage.setItem("rps-lang", l); } catch (e) {}
  applyLang();
}

function applyLang() {
  document.documentElement.setAttribute("lang", ({ zh: "zh-CN", pt: "pt-BR" })[LANG] || LANG);
  document.querySelectorAll("[data-i18n]").forEach(el => {
    const v = I18N[LANG][el.getAttribute("data-i18n")];
    if (v !== undefined) el.innerHTML = v;
  });
  document.querySelectorAll("[data-i18n-ph]").forEach(el => {
    const v = I18N[LANG][el.getAttribute("data-i18n-ph")];
    if (v !== undefined) {
      el.placeholder = v;
      el.setAttribute("aria-label", v);
    }
  });
  const sel = document.getElementById("langsel");
  if (sel && sel.value !== LANG) sel.value = LANG;
  const langLabel = t("lang_switch");
  if (sel) { sel.setAttribute("aria-label", langLabel); sel.title = langLabel; }
  const quitBtn = document.getElementById("quitnarrow");
  if (quitBtn) { quitBtn.setAttribute("aria-label", t("quit")); quitBtn.title = t("quit"); }
  document.querySelectorAll(".nav-item").forEach(n => {
    const span = n.querySelector(".nav-txt");
    if (!span) return;
    const label = span.textContent.trim();
    n.setAttribute("aria-label", label);
    n.title = label;
  });
  applyThemeBtn();
  applyViewText();
  syncTargetBadge();
  renderSceneCards();
  syncRemapPresetHint();
  updateStickyBar();
  renderEnv();
  renderRecent();
  const rs = document.getElementById("runstatus");
  if (rs && RUN_STATUS_KEY) rs.textContent = t(RUN_STATUS_KEY);
  if (REPORT) renderReport(REPORT.report, REPORT.mode);
  if (APK_REPORT) renderApkReport();
  if (RPA_ARCHIVE) renderRpaView();
  if (HISTORY) renderHistory();
  if (LAST_RESULT) renderResult(LAST_RESULT);
  if (FS_RESULT) renderFontResult(FS_RESULT);
}

/* ===================== 导航与智能工作台三阶段 ===================== */
function shortNameFromPath(p) {
  const s = String(p || "").trim().replace(/[\\/]+$/, "");
  if (!s) return "";
  const parts = s.split(/[\\/]/).filter(Boolean);
  if (parts.length >= 2 && parts[parts.length - 1].toLowerCase() === "game") {
    return parts[parts.length - 2];
  }
  return parts[parts.length - 1] || s;
}

function middleTruncate(str, maxLen) {
  const s = String(str || "");
  if (s.length <= maxLen) return s;
  const keep = Math.max(8, Math.floor((maxLen - 1) / 2));
  return s.slice(0, keep) + "…" + s.slice(-(maxLen - keep - 1));
}

function applyViewText() {
  const key = {
    project: "nav_workbench", dist: "nav_workbench",
    rpa: "nav_rpa", apk: "title_apk", font: "title_font",
    history: "nav_history", settings: "title_settings",
  }[VIEW] || "nav_workbench";
  const vt = document.getElementById("viewtitle");
  if (vt) vt.textContent = t(key);

  const crumb = document.getElementById("topbarcrumb");
  if (crumb) {
    let txt = "";
    if ((VIEW === "project" || VIEW === "dist") && WB_STAGE >= 2) {
      txt = shortNameFromPath((document.getElementById("path") || {}).value || (REPORT && REPORT.input));
    } else if (VIEW === "rpa" && RPA_ARCHIVE) {
      txt = shortNameFromPath(RPA_ARCHIVE.path) + " · " + RPA_ARCHIVE.total_files;
    } else if (VIEW === "apk" && APK_REPORT) {
      txt = shortNameFromPath(APK_REPORT.root);
    }
    crumb.textContent = txt;
    crumb.classList.toggle("hidden", !txt);
  }
}

function syncTopbarContext() {
  const isWf = VIEW === "project" || VIEW === "dist";
  const showModeSeg = (isWf && WB_STAGE === 2) || VIEW === "apk";
  const seg = document.getElementById("uimodeseg");
  if (seg) seg.classList.toggle("hidden", !showModeSeg);
  const sticky = document.getElementById("stickybar");
  if (sticky) {
    const showSticky = isWf && WB_STAGE === 2 && !document.getElementById("optcard").classList.contains("hidden");
    sticky.classList.toggle("is-hidden", !showSticky);
    sticky.inert = !showSticky;
  }
  applyViewText();
}

function setWbStage(stage) {
  if (stage === 2 && !REPORT) return;
  if (stage === 3 && RUN_VIEW !== "project") return;
  if (stage !== 3 && RUN_VIEW === "project" && JOB_RUNNING) return;
  WB_STAGE = stage;
  const pick = document.getElementById("pickcard");
  const s2 = document.getElementById("stage2wrap");
  const run = document.getElementById("runcard");
  const tbar = document.getElementById("stage2targetbar");
  if (pick) pick.classList.toggle("hidden", stage !== 1);
  if (s2) s2.classList.toggle("hidden", stage !== 2);
  if (tbar) tbar.classList.toggle("hidden", stage !== 2);
  if (run && (VIEW === "project" || VIEW === "dist")) {
    run.classList.toggle("hidden", stage !== 3);
  }
  const b1 = document.getElementById("wbst1");
  const b2 = document.getElementById("wbst2");
  const b3 = document.getElementById("wbst3");
  if (b1) { b1.disabled = JOB_RUNNING && RUN_VIEW === "project"; b1.classList.toggle("active", stage === 1); b1.classList.toggle("done", stage > 1); }
  if (b2) {
    b2.disabled = !REPORT || (JOB_RUNNING && RUN_VIEW === "project");
    b2.classList.toggle("active", stage === 2);
    b2.classList.toggle("done", stage > 2);
  }
  if (b3) {
    b3.disabled = RUN_VIEW !== "project";
    b3.classList.toggle("active", stage === 3);
  }
  syncTopbarContext();
}

function go(v) {
  const isWf = v === "project" || v === "dist";
  const prevWf = VIEW === "project" || VIEW === "dist";
  if (v === "dist") MODE = "dist";
  else if (v === "project" && !REPORT) MODE = "project";
  VIEW = isWf ? "project" : v;

  document.querySelectorAll(".nav-item").forEach(n => {
    const dv = n.getAttribute("data-view");
    const on = dv === VIEW;
    n.classList.toggle("active", on);
    if (on) n.setAttribute("aria-current", "page");
    else n.removeAttribute("aria-current");
  });

  document.getElementById("view-workflow").classList.toggle("hidden", !isWf);
  document.getElementById("view-apk").classList.toggle("hidden", VIEW !== "apk");
  document.getElementById("view-font").classList.toggle("hidden", VIEW !== "font");
  const rpaV = document.getElementById("view-rpa");
  if (rpaV) rpaV.classList.toggle("hidden", VIEW !== "rpa");
  const histV = document.getElementById("view-history");
  if (histV) histV.classList.toggle("hidden", VIEW !== "history");
  document.getElementById("view-settings").classList.toggle("hidden", VIEW !== "settings");

  const runCard = document.getElementById("runcard");
  if (runCard) {
    if (isWf) runCard.classList.toggle("hidden", WB_STAGE !== 3);
    else if (VIEW === "apk") runCard.classList.toggle("hidden", RUN_VIEW !== "apk");
    else runCard.classList.add("hidden");
  }

  if (isWf) {
    applyModeUI();
    renderSceneCards();
    syncRemapPresetHint();
    updateStickyBar();
    if (!prevWf) setWbStage(WB_STAGE);
  }
  if (VIEW === "history") loadHistory();
  syncTopbarContext();
}

function syncTargetBadge() {
  const p = (REPORT && REPORT.input) || (document.getElementById("path") || {}).value || "";
  const elPath = document.getElementById("activetargetpath");
  const badgeWrap = document.getElementById("targetpathbadge");
  if (elPath) elPath.textContent = middleTruncate(p, 42);
  if (badgeWrap) badgeWrap.title = p;

  const badge = document.getElementById("detectedbadge");
  if (badge) {
    badge.textContent = MODE === "project"
      ? t("kind_project_badge")
      : (IS_ARCHIVE_INPUT ? t("kind_archive_badge") : t("kind_dist_badge"));
  }
  const ov = document.getElementById("overridemodelink");
  if (ov) {
    ov.classList.toggle("hidden", IS_ARCHIVE_INPUT);
    ov.textContent = t(MODE === "project" ? "switch_to_dist" : "switch_to_project");
  }
}

function toggleDetectedMode() {
  if (IS_ARCHIVE_INPUT) return;
  const mode = MODE === "project" ? "dist" : "project";
  // 两种扫描的资源根目录与字符集不同，必须重新体检。
  analyze(mode);
}

/* ===================== 环境检测 / 顶栏弹窗 / 更新提醒 ===================== */
let ENV = null;
let DEP_ACTIVE = null;          // 正在进行的依赖下载 {id, jobId, status, message, pct, cancelling}
let DEP_ERRORS = {};            // 依赖 id -> 上次失败的说明
let DEP_SEQ = 0;                // 轮询代际：新下载开始时让旧轮询自动退出
let DEP_DISC_RESOLVE = null;    // 免责声明弹窗的 Promise resolve
let DEP_DISC_LAST = null;       // 打开弹窗前的焦点元素
let QUEUE_ACTIVE = false;       // 队列面板当前是否有运行/排队任务（卸载按钮也要看它）
let QUEUE_HAD_INSTALL = false;  // 上一轮是否看到安装任务（结束瞬间刷新环境状态）

function toggleEnvPopover(e) {
  if (e) e.stopPropagation();
  const pop = document.getElementById("envpopover");
  if (pop) {
    const hidden = pop.classList.toggle("hidden");
    document.getElementById("envpillbtn").setAttribute("aria-expanded", String(!hidden));
  }
}
function closeEnvPopover() {
  const pop = document.getElementById("envpopover");
  if (pop) pop.classList.add("hidden");
  document.getElementById("envpillbtn").setAttribute("aria-expanded", "false");
}

async function loadEnv() {
  const prevSdk = (ENV && ENV.environment && ENV.environment.sdk_path) || "";
  const d = await api("/api/env");
  ENV = d;
  if (d && d.token_required && !API_TOKEN) {
    const w = document.getElementById("tokwarn");
    if (w) w.classList.remove("hidden");
  }
  const fv = document.getElementById("footver");
  if (fv) fv.textContent = "v" + (d.version || "?");
  const sdkInput = document.getElementById("sdkpath");
  if (d.environment && d.environment.sdk_path) {
    if (sdkInput) sdkInput.value = d.environment.sdk_path;
  } else if (sdkInput && prevSdk && sdkInput.value === prevSdk) {
    // 受管 SDK 被删掉后，别让输入框继续显示已经不存在的路径
    sdkInput.value = "";
  }
  renderEnv();
  syncDepInstallJob();
  api("/api/update").then(u => {
    if (u && u.info && u.info.update_available) {
      const info = u.info || {};
      const url = typeof info.url === "string" && /^https?:\/\//i.test(info.url) ? info.url : "";
      const text = tf("upd_found", { v: info.latest });
      const chip = document.getElementById("updchip");
      if (chip) {
        if (url) chip.href = url;
        chip.textContent = text + " ↗";
        chip.classList.remove("hidden");
      }
      const box = document.getElementById("updbox");
      if (box) {
        const wrap = document.createElement("div");
        wrap.className = "box warn";
        const link = document.createElement("a");
        if (url) link.href = url;
        link.target = "_blank";
        link.rel = "noopener noreferrer";
        link.style.color = "inherit";
        link.textContent = text;
        wrap.appendChild(link);
        box.textContent = "";
        box.appendChild(wrap);
      }
    }
  }).catch(() => {});
}

function renderEnv() {
  if (!ENV || !ENV.environment) return;
  const e = ENV.environment;
  const coreReady = [!!e.sdk_version, !!e.ffmpeg, !!e.java, !!e.sevenzip];
  const readyCnt = coreReady.filter(Boolean).length;
  const pillDot = document.getElementById("envpilldot");
  const pillTxt = document.getElementById("envpilltxt");
  if (pillDot) pillDot.className = "dot " + (readyCnt === 4 ? "ok" : "miss");
  if (pillTxt) pillTxt.textContent = (readyCnt === 4 ? t("env_tools_ok") : t("env_tools_miss")) + ` ${readyCnt}/4`;

  const row = (dotCls, label, detail) =>
    uiNode("div", "envlight",
      uiNode("span", "envlight-left", uiNode("i", "dot " + dotCls), label),
      uiNode("span", "envlight-detail", detail));
  document.getElementById("envlights").replaceChildren(
    row(e.sdk_version ? "ok" : "miss", t("env_sdk"), e.sdk_version || t("env_sdk_miss")),
    row(e.ffmpeg ? "ok" : "miss", t("env_ffmpeg"), e.ffmpeg ? t("env_ready") : t("env_ff_miss")),
    row(e.java ? "ok" : "miss", t("env_java"), e.java ? t("env_ready") : t("env_java_miss")),
    row(e.sevenzip ? "ok" : "miss", t("env_7z"), e.sevenzip ? t("env_ready") : t("env_7z_miss")),
    row(e.oxipng ? "ok" : "opt", "oxipng", t(e.oxipng ? "env_opt_accel" : "env_opt_miss")),
    row(e.pngquant ? "ok" : "opt", "pngquant", t(e.pngquant ? "env_opt_accel" : "env_opt_miss")));

  const st = (ok, name, detail) =>
    `<div class="stat"><b style="color:${ok ? "var(--ok-ink)" : "var(--warn-ink)"}">` +
    `${ok ? "✓" : "✗"}</b><span>${esc(name)}${detail ? " · " + esc(detail) : ""}</span></div>`;
  const optStat = (ok, name) =>
    `<div class="stat"><b style="color:${ok ? "var(--ok-ink)" : "var(--muted)"}">` +
    `${ok ? "✓" : "○"}</b><span>${esc(name)} · ${esc(t(ok ? "env_opt_accel" : "env_opt_miss"))}</span></div>`;
  document.getElementById("envstats").innerHTML =
    st(!!e.sdk_version, "Ren'Py SDK", e.sdk_version || t("env_sdk_miss")) +
    st(!!e.ffmpeg, "FFmpeg", e.ffmpeg ? t("env_ready") : t("env_ff_miss")) +
    st(!!e.java, "Java", e.java ? t("env_ready") : t("env_java_miss")) +
    st(!!e.sevenzip, "7-Zip", e.sevenzip ? t("env_ready") : t("env_7z_miss")) +
    optStat(!!e.oxipng, "oxipng") +
    optStat(!!e.pngquant, "pngquant");

  renderEnvInstall();
}

/* ===================== 环境状态：依赖一键下载（仅 Windows / 仅 SDK + FFmpeg） ===================== */
const DEP_PAGES = {
  sdk: "https://www.renpy.org/latest.html",
  ffmpeg: "https://ffmpeg.org/download.html",
  java: "https://adoptium.net/temurin/releases/",
  "7zip": "https://www.7-zip.org/download.html",
};
const DEP_NAMES = { sdk: "Ren'Py SDK", ffmpeg: "FFmpeg", java: "Java", "7zip": "7-Zip" };

function depName(id) { return DEP_NAMES[id] || id; }
function depAnyActive() { return !!(DEP_ACTIVE && DEP_ACTIVE.jobId); }
function depActive(id) { return !!(DEP_ACTIVE && DEP_ACTIVE.jobId && DEP_ACTIVE.id === id); }

function depPageLink(id) {
  const a = document.createElement("a");
  a.href = DEP_PAGES[id] || "#";
  a.target = "_blank";
  a.rel = "noopener noreferrer";
  a.textContent = t("env_official_link");
  a.setAttribute("aria-label", t("env_official_link") + " · " + depName(id));
  a.style.color = "inherit";
  return a;
}
function depCopyButton(cmd, name) {
  const b = uiNode("button", "btn ghost small", t("copy_cmd"));
  b.type = "button";
  b.setAttribute("data-copy", cmd);
  b.title = cmd;
  if (name) b.setAttribute("aria-label", t("copy_cmd") + " · " + name);
  return b;
}
function depProgressNode() {
  const wrap = uiNode("div", "row");
  wrap.style.flexWrap = "wrap";
  wrap.style.gap = "8px";
  wrap.style.marginTop = "8px";
  const bar = uiNode("div", "progress");
  bar.id = "depprogbar";
  bar.style.flex = "1 1 180px";
  const fill = document.createElement("i");
  fill.id = "depprogfill";
  if (typeof DEP_ACTIVE.pct === "number" && !DEP_ACTIVE.cancelling) {
    fill.style.width = Math.max(0, Math.min(100, DEP_ACTIVE.pct)) + "%";
  } else {
    bar.classList.add("ind");
  }
  bar.append(fill);
  wrap.append(bar);
  const status = uiNode("span", "note", DEP_ACTIVE.message || t("st_preparing"));
  status.id = "depprogmsg";
  status.setAttribute("role", "status");
  status.setAttribute("aria-live", "polite");
  wrap.append(status);
  const btn = uiNode("button", "btn ghost small", t("btn_cancel"));
  btn.id = "depprogcancel";
  btn.setAttribute("aria-label", t("btn_cancel") + " · " + depName(DEP_ACTIVE.id));
  btn.type = "button";
  btn.disabled = !!DEP_ACTIVE.cancelling;
  btn.onclick = cancelDep;
  wrap.append(btn);
  return wrap;
}

function updateDepProgress() {
  const msg = document.getElementById("depprogmsg");
  if (!msg || !DEP_ACTIVE) return;
  msg.textContent = DEP_ACTIVE.message || t("st_preparing");
  const bar = document.getElementById("depprogbar");
  const fill = document.getElementById("depprogfill");
  const pct = DEP_ACTIVE.pct;
  if (bar && fill) {
    const determinate = typeof pct === "number" && !DEP_ACTIVE.cancelling;
    bar.classList.toggle("ind", !determinate);
    fill.style.width = determinate ? Math.max(0, Math.min(100, pct)) + "%" : "";
  }
  const btn = document.getElementById("depprogcancel");
  if (btn) btn.disabled = !!DEP_ACTIVE.cancelling;
}

function renderEnvInstall() {
  const inst = document.getElementById("envinstall");
  if (!inst || !ENV || !ENV.environment) return;
  const e = ENV.environment;
  const installable = Array.isArray(ENV.installable) ? ENV.installable : [];
  const win = installable.length > 0;
  const managed = (e.managed && typeof e.managed === "object") ? e.managed : {};
  const canInstall = id => win && installable.indexOf(id) >= 0;

  // 已检测到可用，就清掉之前的失败提示
  if (e.sdk_version) delete DEP_ERRORS.sdk;
  if (e.ffmpeg) delete DEP_ERRORS.ffmpeg;

  const nodes = [];
  const note = uiNode("div", "note", win
    ? tf("env_install_limits", { dir: ENV.tools_dir || "—" })
    : t("env_install_nonwin"));
  note.style.marginTop = "8px";
  note.style.lineHeight = "1.65";
  nodes.push(note);

  const addWarn = (id, hint) => {
    const box = uiNode("div", "box warn");
    box.style.marginTop = "8px";
    const err = DEP_ERRORS[id];
    if (err) {
      // 错误行放在链接/命令上方，文案里的“下方链接”才与实际一致；去掉
      // 后端错误自带句末标点，避免模板再拼一个句号变成两个。
      const errText = String(err).trim().replace(/[。.!！?？]+$/u, "");
      const errLine = uiNode("div", "note", tf("env_install_fail_hint", { err: errText }));
      errLine.style.marginTop = "6px";
      errLine.style.whiteSpace = "pre-wrap";
      errLine.style.color = "var(--err-ink)";
      errLine.setAttribute("role", "alert");
      box.append(errLine);
    }
    const row = uiNode("div", "row");
    row.style.flexWrap = "wrap";
    row.style.gap = "8px";
    row.append(uiNode("span", "", hint));
    if (canInstall(id) && !depActive(id)) {
      const btn = uiNode("button", "btn primary small", t("env_install_btn"));
      btn.type = "button";
      btn.disabled = depAnyActive();
      btn.setAttribute("aria-label", t("env_install_btn") + " · " + depName(id));
      if (btn.disabled) btn.title = t("env_install_busy");
      btn.onclick = () => installDep(id);
      row.append(btn);
    }
    if (win && (id === "ffmpeg" || id === "7zip")) {
      row.append(depCopyButton(id === "ffmpeg" ? "winget install Gyan.FFmpeg" : "winget install 7zip.7zip", depName(id)));
    }
    row.append(depPageLink(id));
    box.append(row);
    if (depActive(id)) box.append(depProgressNode());
    nodes.push(box);
  };

  if (!e.sdk_version) addWarn("sdk", t("install_sdk_hint"));
  if (!e.ffmpeg) addWarn("ffmpeg", t("install_ffmpeg_hint"));
  if (!e.java) {
    const jbox = uiNode("div", "box warn");
    jbox.style.marginTop = "8px";
    const jrow = uiNode("div", "row");
    jrow.style.flexWrap = "wrap";
    jrow.style.gap = "8px";
    jrow.append(uiNode("span", "", "Java · " + t("env_java_miss")));
    jrow.append(depPageLink("java"));
    jbox.append(jrow);
    nodes.push(jbox);
  }
  if (!e.sevenzip) addWarn("7zip", t("install_7z_hint"));

  for (const id of ["sdk", "ffmpeg"]) {
    if (!managed[id]) continue;
    const row = uiNode("div", "row");
    row.style.marginTop = "8px";
    row.style.flexWrap = "wrap";
    row.style.gap = "8px";
    row.append(uiNode("span", "note", depName(id) + " · " + t("env_install_managed")));
    const rem = uiNode("button", "btn ghost small", t("env_install_remove"));
    rem.type = "button";
    rem.disabled = depAnyActive() || QUEUE_ACTIVE;
    rem.setAttribute("aria-label", t("env_install_remove") + " · " + depName(id));
    if (rem.disabled) rem.title = t("env_install_busy");
    rem.onclick = () => uninstallDep(id);
    row.append(rem);
    nodes.push(row);
  }

  inst.replaceChildren(...nodes);
}

async function installDep(id) {
  if (depAnyActive()) { toast(t("env_install_busy")); return; }
  const agreed = await depDisclaimerPromise();
  if (!agreed) return;
  delete DEP_ERRORS[id];
  const d = await api("/api/env/install", { id, disclaimer_ack: true });
  if (!d || d.ok !== true || typeof d.job !== "string" || !d.job) {
    DEP_ERRORS[id] = apiErr(d, t("unknown_error"));
    await loadEnv();
    renderEnvInstall();
    return;
  }
  DEP_ACTIVE = { id, jobId: d.job, status: "queued", message: t("st_queued"),
                 pct: null, cancelling: false };
  renderEnvInstall();
  pollDepInstall(d.job, id);
}

async function pollDepInstall(jobId, id) {
  const seq = ++DEP_SEQ;
  let since = 0;
  while (DEP_ACTIVE && DEP_ACTIVE.jobId === jobId && DEP_ACTIVE.id === id && seq === DEP_SEQ) {
    const d = await api("/api/job/" + encodeURIComponent(jobId) + "?since=" + since, undefined, "GET");
    if (seq !== DEP_SEQ || !DEP_ACTIVE || DEP_ACTIVE.jobId !== jobId) return;
    if (!d || d.ok !== true) {
      DEP_ACTIVE = null;
      DEP_ERRORS[id] = apiErr(d, t("unknown_error"));
      await loadEnv();
      renderEnvInstall();
      return;
    }
    if (typeof d.next === "number") since = d.next;
    if (Array.isArray(d.logs)) {
      for (const l of d.logs) {
        if (!l || typeof l !== "object") continue;
        const text = trLog(l);
        if (text) DEP_ACTIVE.message = text;
        if (l.params && typeof l.params.pct === "number") {
          DEP_ACTIVE.pct = Math.max(0, Math.min(100, l.params.pct));
        } else if (l.code && l.code !== "dep_download") {
          DEP_ACTIVE.pct = null;
        }
      }
    }
    const status = String(d.status || "");
    if (status === "done") {
      DEP_ACTIVE = null;
      toast(tf("env_install_done", { name: depName(id) }));
      await loadEnv();
      return;
    }
    if (status === "error" || status === "canceled" || (status !== "running" && status !== "queued")) {
      DEP_ACTIVE = null;
      if (status === "error") {
        DEP_ERRORS[id] = trError({
          code: d.error_code, params: d.error_params,
          message: (typeof d.error === "string" && d.error) ? d.error : t("unknown_error"),
        });
        await loadEnv();
        renderEnvInstall();
      } else {
        toast(t("st_cancelled"));
        renderEnvInstall();
      }
      return;
    }
    DEP_ACTIVE.status = status;
    updateDepProgress();
    await new Promise(resolve => setTimeout(resolve, 700));
  }
}

async function cancelDep() {
  const jobId = DEP_ACTIVE && DEP_ACTIVE.jobId;
  if (!jobId || DEP_ACTIVE.cancelling) return;
  const prevMessage = DEP_ACTIVE.message;
  DEP_ACTIVE.cancelling = true;
  DEP_ACTIVE.message = t("st_stopping");
  updateDepProgress();
  const d = await api("/api/job/" + encodeURIComponent(jobId) + "/cancel", {});
  if (!d || d.ok !== true) {
    if (DEP_ACTIVE && DEP_ACTIVE.jobId === jobId) {
      DEP_ACTIVE.cancelling = false;
      DEP_ACTIVE.message = prevMessage;
      toast(apiErr(d, t("unknown_error")));
      updateDepProgress();
    }
  }
}

async function uninstallDep(id) {
  if (depAnyActive() || QUEUE_ACTIVE) { toast(t("env_install_busy")); return; }
  const name = depName(id);
  const okay = await confirmDanger({
    title: tf("env_install_remove_title", { name }),
    message: t("env_install_remove_msg"),
    confirmText: t("env_install_remove"),
  });
  if (!okay) return;
  const d = await api("/api/env/uninstall", { id });
  if (!d || d.ok !== true) { toast(apiErr(d, t("unknown_error"))); return; }
  delete DEP_ERRORS[id];
  toast(tf("env_install_removed", { name }));
  await loadEnv();
}

/* 下载前必须先看清楚免责声明：每次下载都弹出，勾选确认后才放行 */
function depDisclaimerPromise() {
  return new Promise(resolve => {
    const root = document.getElementById("depdisclaimermodal");
    if (!root || !document.getElementById("depdisclaimercheck")
        || !document.getElementById("depdisclaimerok")) {
      resolve(false);
      return;
    }
    if (DEP_DISC_RESOLVE) { resolve(false); return; }
    DEP_DISC_RESOLVE = resolve;
    const chk = document.getElementById("depdisclaimercheck");
    const ok = document.getElementById("depdisclaimerok");
    const body = document.getElementById("depdisclaimerbody");
    const card = root.querySelector(".modal-card");
    chk.checked = false;
    chk.disabled = false;
    ok.disabled = true;
    DEP_DISC_LAST = document.activeElement;
    root.classList.remove("hidden");
    root.setAttribute("aria-hidden", "false");
    // 先把滚动位置放回顶部，焦点给正文而不是最底部的复选框：
    // 长译文/小窗口下，聚焦复选框会把正文自动滚出视野，用户可能没读就勾选。
    if (card) card.scrollTop = 0;
    if (body && typeof body.focus === "function") {
      body.focus({ preventScroll: true });
      if (card) card.scrollTop = 0;
    } else {
      chk.focus();
    }
  });
}

function initDepDisclaimerBindings() {
  const discModal = document.getElementById("depdisclaimermodal");
  if (!discModal) return;
  const discChk = document.getElementById("depdisclaimercheck");
  const discOk = document.getElementById("depdisclaimerok");
  const discCancel = document.getElementById("depdisclaimercancel");
  if (discChk && discOk) {
    discChk.addEventListener("change", () => { discOk.disabled = !discChk.checked; });
  }
  if (discCancel) discCancel.addEventListener("click", () => closeDepDisclaimer(false));
  if (discOk) discOk.addEventListener("click", () => closeDepDisclaimer(true));
  discModal.querySelectorAll("[data-dep-disc-cancel]").forEach(el =>
    el.addEventListener("click", () => closeDepDisclaimer(false)));
}

function syncDepInstallJob() {
  if (DEP_ACTIVE && DEP_ACTIVE.jobId) return;
  const active = (ENV && ENV.active_installs && typeof ENV.active_installs === "object")
    ? ENV.active_installs : {};
  for (const id of Object.keys(active)) {
    if (id !== "sdk" && id !== "ffmpeg") continue;
    const info = active[id];
    if (!info || typeof info.job !== "string" || !info.job) continue;
    DEP_ACTIVE = { id, jobId: info.job, status: info.status || "running",
                   message: t(info.status === "queued" ? "st_queued" : "st_resumed"),
                   pct: null, cancelling: false };
    renderEnvInstall();
    pollDepInstall(info.job, id);
    return;
  }
}

function closeDepDisclaimer(okay) {
  const root = document.getElementById("depdisclaimermodal");
  if (!root || root.classList.contains("hidden")) return;
  const chk = document.getElementById("depdisclaimercheck");
  if (okay && !(chk && chk.checked)) return;
  root.classList.add("hidden");
  root.setAttribute("aria-hidden", "true");
  const resolve = DEP_DISC_RESOLVE;
  DEP_DISC_RESOLVE = null;
  const last = DEP_DISC_LAST;
  DEP_DISC_LAST = null;
  if (last && typeof last.focus === "function") { try { last.focus(); } catch (e) {} }
  if (resolve) resolve(!!okay);
}

/* ===================== 路径浏览 / 探测 / 最近路径 ===================== */
function isArchiveName(s) { return /\.(zip|7z|rar|tar|tar\.bz2|tbz2|tar\.gz|tgz|tar\.xz)$/i.test(String(s || "").trim()); }
function isApkName(s) { return /\.apk$/i.test(String(s || "").trim()); }
function isRpaName(s) { return /\.rpa$/i.test(String(s || "").trim()); }

function syncArchivePwdVisibility() {
  const p = (document.getElementById("path") || {}).value || "";
  const isArc = isArchiveName(p);
  IS_ARCHIVE_INPUT = isArc;
  const row = document.getElementById("pwdrow");
  if (row) row.classList.toggle("hidden", !isArc);
}

function resetApkReport() {
  APK_ANALYZE_GEN++;
  APK_ANALYZE_BUSY = false;
  APK_REPORT = null;
  document.getElementById("apkanalyze").disabled = false;
  document.getElementById("apkanalyzeinfo").classList.add("hidden");
  document.getElementById("apkreportcard").classList.add("hidden");
  if (RUN_VIEW === "apk" && !JOB_RUNNING) {
    RUN_VIEW = null;
    LAST_RESULT = null;
    document.getElementById("runcard").classList.add("hidden");
  }
  applyViewText();
}

function selectApk(path) {
  if (JOB_RUNNING && RUN_VIEW === "apk") { toast(t("st_running")); return; }
  go("apk");
  document.getElementById("apk_path").value = path;
  resetApkReport();
}

function routePath(p) {
  if (isApkName(p)) { selectApk(p); return true; }
  if (isRpaName(p)) {
    go("rpa");
    const rEl = document.getElementById("rpa_path");
    if (rEl) { rEl.value = p; inspectRpa(); }
    return true;
  }
  return false;
}

const PROBE_KEYS = {
  project: "probe_dir",
  dist: "probe_dist",
  apk: "probe_apk",
  rpa: "probe_rpa",
  archive: "probe_archive",
  file: "probe_file",
};

function invalidatePlan() {
  PROBE_GEN++;
  if (ANALYZE_BUSY) cancelAnalyze();
  ANALYZE_GEN++;
  REPORT = null;
  LAST_CHARLIST = null;
  if (RUN_VIEW === "project" && !JOB_RUNNING) {
    RUN_VIEW = null;
    LAST_RESULT = null;
  }
  document.getElementById("analyzewarn").innerHTML = "";
  document.getElementById("probenote").classList.add("hidden");
  setWbStage(1);
}

function pathChanged() {
  invalidatePlan();
  PENDING_SETUP = null;
  document.getElementById("arc_pwd").value = "";
  syncArchivePwdVisibility();
}

async function probeAndRoute(p) {
  const clean = (p || "").trim();
  if (ANALYZE_BUSY || REPORT || !clean) return;
  const gen = ++PROBE_GEN;
  try {
    const probe = await api("/api/probe", { path: clean });
    if (gen !== PROBE_GEN || clean !== document.getElementById("path").value.trim() || VIEW !== "project") return;
    const note = document.getElementById("probenote");
    if (!probe || !probe.ok) {
      if (note) note.classList.add("hidden");
      return;
    }
    if (note) {
      note.textContent = tf(PROBE_KEYS[probe.kind] || "probe_dir", { name: probe.name || "" });
      note.classList.remove("hidden");
    }
    if (probe.kind === "apk") {
      selectApk(clean);
      return;
    }
    if (probe.kind === "rpa") {
      go("rpa");
      const rEl = document.getElementById("rpa_path");
      if (rEl) { rEl.value = clean; inspectRpa(); }
      return;
    }
    const targetMode = probe.kind === "project" ? "project"
      : (probe.kind === "dist" || probe.kind === "archive") ? "dist" : null;
    if (probe.kind === "archive") IS_ARCHIVE_INPUT = true;
    if (targetMode && MODE !== targetMode) {
      MODE = targetMode;
      applyModeUI();
      renderSceneCards();
      syncTargetBadge();
    }
  } catch (_) {}
}

async function browse(kind) {
  const d = await api("/api/browse?kind=" + kind);
  if (!d.ok) { toast(d.error || t("browse_fail")); return; }
  if (!d.path) return;
  if (routePath(d.path)) return;
  document.getElementById("path").value = d.path;
  pathChanged();
  await probeAndRoute(d.path);
}

async function browseFor(inputId, kind, append = false) {
  const d = await api("/api/browse?kind=" + kind);
  if (!d || !d.ok) { toast((d && d.error) || t("browse_fail")); return; }
  if (!d.path) return;
  if (inputId === "apk_path") { selectApk(d.path); return; }
  const el = document.getElementById(inputId);
  const shouldAppend = append || inputId === "fs_src";
  el.value = (el.value && shouldAppend) ? el.value + "," + d.path : d.path;
  if (inputId === "fs_src") renderFontSrcTags();
}

let RECENT = [];
async function loadRecent() {
  const d = await api("/api/recent");
  RECENT = (d && d.ok) ? d.recent : [];
  renderRecent();
}
function renderRecent() {
  const row = document.getElementById("recentrow");
  if (!row) return;
  if (!RECENT.length) { row.classList.add("hidden"); return; }
  row.classList.remove("hidden");
  document.getElementById("recentbox").replaceChildren(...RECENT.map(p => {
    const chip = uiNode("span", "chip", middleTruncate(p, 38));
    chip.title = p;
    chip.dataset.path = p;
    return chip;
  }));
}
function useRecent(el) {
  const p = el.getAttribute("data-path");
  if (routePath(p)) return;
  document.getElementById("path").value = p;
  pathChanged();
  probeAndRoute(p);
}

/* ===================== 分析流程（含取消与实时进度） ===================== */
function finishAnalyze() {
  ANALYZE_BUSY = false;
  ANALYZE_JOB = null;
  document.getElementById("analyzebtn").disabled = false;
}

async function cancelAnalyze() {
  if (!ANALYZE_BUSY) return;
  const job = ANALYZE_JOB;
  ANALYZE_GEN++;
  finishAnalyze();
  document.getElementById("analyzewarn").textContent = t("st_cancelled");
  if (job) await api(`/api/job/${job}/cancel`, {});
}

async function analyze(forcedMode) {
  if (ANALYZE_BUSY || (JOB_RUNNING && RUN_VIEW === "project")) return;
  const path = document.getElementById("path").value.trim();
  if (!path) { toast(t("fill_path")); return; }
  if (routePath(path)) return;
  invalidatePlan();
  syncArchivePwdVisibility();
  const gen = ANALYZE_GEN;
  ANALYZE_BUSY = true;
  document.getElementById("analyzebtn").disabled = true;
  const state = uiNode("div", "", t("analyzing"));
  state.id = "analystate";
  const cancel = uiNode("button", "btn ghost small", t("cancel"));
  cancel.onclick = cancelAnalyze;
  const header = uiNode("div", "row", state, cancel);
  header.style.justifyContent = "space-between";
  const fill = uiNode("i");
  fill.style.width = "35%";
  const progress = uiNode("div", "progress ind", fill);
  progress.style.margin = "8px 0";
  const log = uiNode("div", "logbox");
  log.id = "anlog";
  log.style.maxHeight = "110px";
  document.getElementById("analyzewarn").replaceChildren(uiNode("div", "box ok", header, progress, log));

  // 自动探测路径形态（工程/成品/压缩包）
  try {
    const probe = await api("/api/probe", { path });
    if (gen !== ANALYZE_GEN) return;
    const note = document.getElementById("probenote");
    if (probe && probe.ok) {
      if (note) {
        note.textContent = tf(PROBE_KEYS[probe.kind] || "probe_dir", { name: probe.name || "" });
        note.classList.remove("hidden");
      }
      if (probe.kind === "project") { MODE = "project"; IS_ARCHIVE_INPUT = false; }
      else if (probe.kind === "dist") { MODE = "dist"; IS_ARCHIVE_INPUT = false; }
      else if (probe.kind === "archive") { MODE = "dist"; IS_ARCHIVE_INPUT = true; }
    } else if (note) {
      note.classList.add("hidden");
    }
  } catch (_) {}

  if (gen !== ANALYZE_GEN) return;
  const mode = forcedMode || PENDING_SETUP?.mode;
  if (!IS_ARCHIVE_INPUT && (mode === "dist" || mode === "project")) MODE = mode;
  const d = await api("/api/analyze", {
    path, mode: MODE,
    password: (document.getElementById("arc_pwd") || {}).value || null,
  });
  if (gen !== ANALYZE_GEN) {
    // 用户在创建任务期间取消或换了路径，拿到 ID 后补发取消。
    if (d?.job) await api("/api/job/" + d.job + "/cancel", {});
    return;
  }
  if (!d || d.ok !== true || !d.job) {
    finishAnalyze();
    showMessage(document.getElementById("analyzewarn"), "err", apiErr(d || {}));
    return;
  }
  ANALYZE_JOB = d.job; ANALYZE_IDX = 0; ANALYZE_START = Date.now();
  pollAnalyze(path, gen);
}

async function pollAnalyze(path, gen) {
  if (gen !== ANALYZE_GEN) return;
  const d = await api(`/api/job/${ANALYZE_JOB}?since=${ANALYZE_IDX}`);
  if (gen !== ANALYZE_GEN) return;
  if (!d.ok) {
    finishAnalyze();
    showMessage(document.getElementById("analyzewarn"), "err", apiErr(d));
    return;
  }
  const logEl = document.getElementById("anlog");
  const stateEl = document.getElementById("analystate");
  const lines = [];
  for (const l of d.logs) {
    ANALYZE_IDX++;
    lines.push(`[${t("stages")[l.stage] || l.stage}] ${trLog(l)}`);
    if (stateEl) stateEl.textContent = trLog(l);
  }
  if (logEl && lines.length) {
    const all = (logEl.textContent + lines.join("\n") + "\n").split("\n").filter(Boolean);
    logEl.textContent = all.slice(-6).join("\n");
    logEl.scrollTop = logEl.scrollHeight;
  }
  if (d.status === "running" || d.status === "queued") {
    setTimeout(() => pollAnalyze(path, gen), 300);
    return;
  }
  if (d.status === "canceled" || d.status === "error") finishAnalyze();
  if (d.status === "canceled") {
    showMessage(document.getElementById("analyzewarn"), "warn", d.error || t("st_cancelled"));
    return;
  }
  if (d.status === "error") {
    showMessage(document.getElementById("analyzewarn"), "err", d.error, t("analyze_err_next"));
    return;
  }
  const stateEl2 = document.getElementById("analystate");
  if (stateEl2) stateEl2.textContent = t("analyze_done");
  const wait = Math.max(0, 650 - (Date.now() - ANALYZE_START));
  setTimeout(() => {
    if (gen !== ANALYZE_GEN) return;
    finishAnalyze();
    api("/api/recent", { path }).then(r => { if (r && r.ok) { RECENT = r.recent; renderRecent(); } });
    MODE = d.result.mode === "dist" ? "dist" : "project";
    IS_ARCHIVE_INPUT = isArchiveName(path);
    // 压缩包的临时解包目录已在后台清理，定位与导出必须指向输入文件。
    if (IS_ARCHIVE_INPUT) d.result.report.root = path;
    REPORT = { report: d.result.report, mode: MODE, input: path };
    LAST_CHARLIST = d.result.charlist || null;
    applyModeUI();
    syncTargetBadge();
    resetToDefaultScene();
    if (PENDING_SETUP) restoreSetup(PENDING_SETUP);
    PENDING_SETUP = null;
    renderReport(d.result.report, MODE);
    document.getElementById("analyzewarn").innerHTML = "";
    document.getElementById("optcard").classList.remove("hidden");
    setWbStage(2);
  }, wait);
}

/* ===================== 报告与体检仪表盘 ===================== */
function estimateReportSaving(r, optsOverride) {
  if (!r || !Array.isArray(r.entries)) return 0;
  if (!optsOverride) return r.entries.reduce((s, e) => s + (e.est_saving || 0), 0);
  const o = optsOverride;
  let est = 0;
  for (const e of r.entries) {
    const a = e.asset || {};
    const sz = Number(a.size || 0);
    if (!sz) continue;
    // 常规档沿用分析器逐项估算，避免给已压缩音频、小图和无需处理的字体虚增收益。
    const base = Number(e.est_saving || 0);
    if (a.kind === "image" && o.do_images) {
      if (!o.png_quant && !o.experimental_remap && !o.max_image_dim &&
          !o.image_quality_override && o.preset === "conservative" &&
          (MODE === "dist" || o.convert_png_webp)) {
        est += base;
        continue;
      }
      const q = o.image_quality_override || (o.preset === "aggressive" ? 70 : (o.preset === "balanced" ? 85 : 95));
      const canWebp = MODE === "project" ? o.convert_png_webp : o.experimental_remap;
      let ratio = canWebp ? (q <= 74 ? 0.72 : (q <= 88 ? 0.58 : 0.34)) : (o.png_quant ? 0.45 : 0.14);
      if (o.max_image_dim === 1280) ratio = Math.min(0.86, ratio + 0.14);
      else if (o.max_image_dim === 1920) ratio = Math.min(0.82, ratio + 0.06);
      est += Math.round(sz * ratio);
    } else if (a.kind === "audio" && o.do_audio) {
      if (o.audio_codec !== "opus" && o.audio_channels !== 1) {
        est += base;
        continue;
      }
      let ratio = o.audio_codec === "opus" ? 0.55 : 0.38;
      if (o.audio_channels === 1) ratio = Math.min(0.76, ratio + 0.18);
      est += Math.round(sz * ratio);
    } else if (a.kind === "font" && o.do_fonts) {
      est += base;
    } else if (a.kind === "video" && o.do_videos) {
      est += Math.round(sz * 0.35);
    }
  }
  return est;
}

function defaultReportStats(r) {
  const est = estimateReportSaving(r, collectOptions());
  const pct = (r.total_size > 0 && est > 0) ? Math.min(99, (est / r.total_size) * 100).toFixed(1) : null;
  let stats =
    `<div class="stat"><b>${r.entries.length}</b><span>${t("stat_assets")}</span></div>` +
    `<div class="stat"><b>${fmtSize(r.total_size)}</b><span>${t("stat_size")}</span></div>` +
    `<div class="stat big"><b id="kpiestval">${est ? "-" + fmtSize(est) : "0 KB"}</b>` +
    `<span id="kpiestsub">${esc(t("stat_est"))}${pct ? ` (-${pct}%)` : ""}</span></div>`;
  if (r.charset_size) {
    stats += `<div class="stat"><b>${r.charset_size}</b><span>${t("stat_chars")}</span></div>`;
  } else {
    const cm = (r.case_mismatches || []).length;
    stats += `<div class="stat"><b style="color:${cm ? "var(--warn-ink)" : "var(--ok-ink)"}">${cm ? cm : "✓"}</b>` +
      `<span>${esc(cm ? tf("insight_case_title", { n: cm }) : t("pledge_engine"))}</span></div>`;
  }
  return stats;
}

function warnBox(list) {
  if (!list || !list.length) return "";
  const shown = list.slice(0, 10);
  return `<div class="box warn">${warnNote()}${shown.map(esc).join("<br>")}` +
    (list.length > 10 ? `<div class="note" style="margin-top:6px">${t("warn_more")}</div>` : "") +
    `</div>`;
}

function joinLocalPath(base, rel) {
  const sep = String(base || "").includes("\\") ? "\\" : "/";
  const b = String(base || "").replace(/[\\/]+$/, "");
  const r = String(rel || "").replace(/^[\\/]+/, "").replace(/[\\/]+/g, sep);
  return b ? b + sep + r : r;
}

function findLargestPreviewableImage(r) {
  if (!r || !r.root || isArchiveName(r.root)) return null;
  const imgs = (r.entries || []).filter(e =>
    e.asset && e.asset.kind === "image" && /\.(png|jpe?g|webp)$/i.test(e.asset.rel || "")
  );
  if (!imgs.length) return null;
  imgs.sort((a, b) => ((b.asset && b.asset.size) || 0) - ((a.asset && a.asset.size) || 0));
  const top = imgs[0].asset;
  return {
    path: top.in_rpa && top.rpa_name ? joinLocalPath(r.root, "game/" + top.rpa_name) : joinLocalPath(r.root, top.rel),
    rpa: top.in_rpa ? top.rel : "",
  };
}

function renderReportInsights(r, mode) {
  const box = document.getElementById("reportinsights");
  if (!box) return;
  const entries = r.entries || [];
  if (!entries.length && !(r.case_mismatches && r.case_mismatches.length)) {
    box.innerHTML = "";
    const slot = document.getElementById("reporthogslot");
    if (slot) slot.innerHTML = "";
    return;
  }
  const byKind = { image: 0, audio: 0, video: 0, font: 0, other: 0 };
  for (const e of entries) {
    const k = e.asset && e.asset.kind;
    const sz = Math.max(0, Number((e.asset && e.asset.size) || 0));
    byKind[k in byKind ? k : "other"] += sz;
  }
  const total = Object.values(byKind).reduce((a, b) => a + b, 0);
  const segDefs = [
    ["image", "bar-seg-img", t("kinds").image],
    ["audio", "bar-seg-aud", t("kinds").audio],
    ["video", "bar-seg-vid", t("kinds").video],
    ["font", "bar-seg-fnt", t("kinds").font],
    ["other", "bar-seg-oth", t("filter_other")],
  ].map(([k, cls, label]) => ({ cls, label, val: byKind[k] })).filter(x => x.val > 0);

  box.replaceChildren();
  if (total > 0) {
    const stack = uiNode("div", "bar-stack");
    const legend = uiNode("div", "bar-legend");
    for (const s of segDefs) {
      const segment = uiNode("span", s.cls);
      segment.style.width = (s.val / total * 100).toFixed(1) + "%";
      segment.title = s.label + ": " + fmtSize(s.val);
      stack.append(segment);
      legend.append(uiNode("span", "bar-legend-item", uiNode("i", "bar-dot " + s.cls),
        s.label + " " + fmtSize(s.val)));
    }
    const toolbar = uiNode("div", "insights-toolbar", legend);
    const topImg = findLargestPreviewableImage(r);
    if (topImg) {
      const button = uiNode("button", "btn soft-primary small", t("btn_try_cmp_short"));
      button.dataset.previewPath = topImg.path;
      if (topImg.rpa) button.dataset.previewRpa = topImg.rpa;
      toolbar.append(button);
    }
    box.append(stack, toolbar);
  }
  if (r.case_mismatches && r.case_mismatches.length) {
    const title = tf("insight_case_title", { n: r.case_mismatches.length });
    const warning = uiNode("div", "box warn", uiNode("b", "", title), " ", t("insight_case_desc"), uiNode("br"));
    warning.style.marginTop = "8px";
    r.case_mismatches.slice(0, 4).forEach((m, i) => {
      if (i) warning.append(" · ");
      warning.append(uiNode("code", "", m.ref), " ≠ ", uiNode("code", "", m.actual));
    });
    box.append(warning);
  }

  // Top 体积大户放进详情卡前部（默认折叠保首屏紧凑，点开立现）
  const hogs = entries.slice().sort((a, b) => ((b.asset && b.asset.size) || 0) - ((a.asset && a.asset.size) || 0)).slice(0, 5);
  const maxHog = Math.max(1, ...hogs.map(e => (e.asset && e.asset.size) || 0));
  const canPrev = r.root && !isArchiveName(r.root);
  const rows = hogs.map(e => {
    const a = e.asset || {};
    const name = uiNode("span", "hog-name", a.rel || "");
    name.title = a.rel || "";
    let action;
    if (canPrev && a.kind === "image" && /\.(png|jpe?g|webp)$/i.test(a.rel || "")) {
      action = uiNode("button", "btn ghost small", t("btn_preview"));
      action.style.cssText = "height:24px;padding:0 8px;font-size:11.5px";
      const inArchive = a.in_rpa && a.rpa_name;
      action.dataset.previewPath = joinLocalPath(r.root, inArchive ? "game/" + a.rpa_name : a.rel);
      if (inArchive) action.dataset.previewRpa = a.rel;
    } else {
      action = uiNode("span", "note", t("kinds")[a.kind] || a.kind || "");
    }
    const fill = uiNode("i");
    fill.style.width = Math.max(4, Math.round(((a.size || 0) / maxHog) * 100)) + "%";
    return uiNode("div", "hog-row", name, uiNode("span", "hog-size", fmtSize(a.size)),
      action, uiNode("div", "hog-bar", fill));
  });

  const det = document.getElementById("reportdetails");
  if (det) {
    let slot = document.getElementById("reporthogslot");
    if (!slot) {
      slot = document.createElement("div");
      slot.id = "reporthogslot";
      const inner = det.querySelector("div");
      if (inner) inner.insertBefore(slot, inner.firstChild);
    }
    if (rows.length) {
      const card = uiNode("div", "insight-card", uiNode("div", "insight-title", t("insight_hogs")),
        uiNode("div", "hog-list", ...rows));
      card.style.marginTop = "10px";
      slot.replaceChildren(card);
    } else {
      slot.replaceChildren();
    }
  }
}

function renderReport(r, mode, targets) {
  const tg = Object.assign({
    card: "reportcard", stats: "reportstats", table: "reporttable",
    warn: "reportwarn", count: "reportcount", actions: "reportactions",
  }, targets || {});
  document.getElementById(tg.card).classList.remove("hidden");
  document.getElementById(tg.stats).innerHTML = tg.statsHtml || defaultReportStats(r);
  if (tg.card === "reportcard") renderReportInsights(r, mode);

  const baseSlice = r.entries.slice(0, 300);
  const isMainReport = tg.card === "reportcard";
  const q = isMainReport ? ((document.getElementById("reportsearch") || {}).value || "").trim().toLowerCase() : "";
  const kf = isMainReport ? REPORT_KIND_FILTER : "all";
  const rows = (q || kf !== "all")
    ? (r.entries || []).filter(e => {
        const a = e.asset || {};
        if (kf !== "all" && String(a.kind) !== kf) return false;
        if (q && !String(a.rel || "").toLowerCase().includes(q)) return false;
        return true;
      }).slice(0, 300)
    : baseSlice;
  const canPreview = isMainReport && r.root && !isArchiveName(r.root);

  let html = `<tr><th>${t("th_pri")}</th><th>${t("th_kind")}</th><th>${t("th_file")}</th>` +
    `<th class="num">${t("th_size")}</th><th>${t("th_issue")}</th></tr>`;
  for (const e of rows) {
    const a = e.asset;
    const issues = e.issues.map(i => tf("issue_tpl", { m: esc(i.message), s: esc(i.suggestion) })).join("<br>");
    const pri = String(e.priority);
    const kind = String(a.kind);
    let prevBtn = "";
    if (canPreview && kind === "image" && /\.(png|jpe?g|webp)$/i.test(a.rel || "")) {
      const fPath = a.in_rpa && a.rpa_name
        ? joinLocalPath(r.root, "game/" + a.rpa_name)
        : joinLocalPath(r.root, a.rel);
      const rpaAttr = a.in_rpa ? ` data-preview-rpa="${esc(a.rel)}"` : "";
      prevBtn = ` <button type="button" class="btn ghost small" style="height:22px;padding:0 7px;font-size:11px;margin-left:4px" ` +
        `data-preview-path="${esc(fPath)}"${rpaAttr}>${esc(t("btn_preview"))}</button>`;
    }
    html += `<tr><td class="pri-${esc(pri)}">${esc(t("pri")[pri] || pri)}</td>` +
      `<td><span class="badge">${esc(t("kinds")[kind] || kind)}${a.in_rpa ? t("kind_rpa") : ""}</span></td>` +
      `<td class="mono" style="word-break:break-all">${esc(a.rel)}${prevBtn}</td><td class="num">${fmtSize(a.size)}</td>` +
      `<td>${issues || "—"}</td></tr>`;
  }
  document.getElementById(tg.table).innerHTML = html;

  const countEl = document.getElementById(tg.count);
  if (countEl) {
    countEl.textContent = r.entries.length > 300 ? tf("report_truncated", { n: r.entries.length }) : "";
  }

  let warnHtml = tg.extraWarn || "";
  warnHtml += warnBox(r.warnings);
  if (mode === "project" && r.charset_size && LAST_CHARLIST) {
    warnHtml += `<div class="row" style="margin-top:8px">` +
      `<button type="button" class="btn ghost small" onclick="downloadCharlist()">${t("r_charlist")}</button></div>`;
  }
  document.getElementById(tg.warn).innerHTML = warnHtml;

  if (tg.actions) {
    const root = isMainReport && REPORT ? REPORT.input : r.root;
    const acts = [];
    if (root) {
      const isFile = isApkName(root) || isArchiveName(root);
      acts.push(isFile
        ? { kind: "file", path: root, label: t(mode === "apk" ? "locate_apk" : "locate_input") }
        : { kind: "dir", path: root });
      acts.push({ kind: "copy", path: root });
    }
    const box = document.getElementById(tg.actions);
    box.innerHTML = pathActionButtons(acts);
    box.setAttribute("aria-label", t("path_actions"));
    box.classList.toggle("hidden", !box.innerHTML);
  }
}

/* ===================== 路径动作（打开/定位/复制）与导出 ===================== */
function pathActionGroup(items) {
  const group = uiNode("div", "row actions");
  group.setAttribute("role", "group");
  group.setAttribute("aria-label", t("path_actions"));
  for (const it of items || []) {
    if (!it || !it.path) continue;
    const label = it.label || t(it.kind === "copy" ? "copy_path" : it.kind === "file" ? "locate_file" : "open_dir");
    const attr = it.kind === "copy" ? "data-copy" : it.kind === "file" ? "data-locate" : "data-open-dir";
    const button = uiNode("button", "btn ghost small", label);
    button.setAttribute(attr, it.path);
    button.setAttribute("aria-label", label);
    group.append(button);
  }
  return group;
}

function pathActionButtons(items) {
  const group = pathActionGroup(items);
  return group.childElementCount ? uiNode("div", "", group).innerHTML : "";
}

async function revealPath(path, reveal) {
  if (!path) return;
  const d = await api("/api/reveal", { path, reveal: !!reveal });
  if (!d || d.ok !== true) toast(apiErr(d, t("reveal_fail")));
}

async function copyPath(text) {
  if (!text) return;
  let ok = false;
  try {
    if (navigator.clipboard && navigator.clipboard.writeText) {
      await navigator.clipboard.writeText(text);
      ok = true;
    }
  } catch (e) { ok = false; }
  if (!ok) {
    try {
      const ta = document.createElement("textarea");
      ta.value = text;
      ta.setAttribute("readonly", "");
      ta.style.position = "fixed";
      ta.style.left = "-9999px";
      document.body.appendChild(ta);
      ta.select();
      ok = document.execCommand("copy");
      document.body.removeChild(ta);
    } catch (e) { ok = false; }
  }
  toast(ok ? t("copy_ok") : t("copy_fail"));
}

function toast(msg) {
  const el = document.getElementById("toast");
  if (!el) return;
  el.textContent = msg;
  el.classList.remove("hidden");
  clearTimeout(TOAST_TIMER);
  TOAST_TIMER = setTimeout(() => el.classList.add("hidden"), 2800);
}

function csvCell(v) {
  const s = v == null ? "" : String(v);
  return /[",\r\n]/.test(s) ? `"${s.replace(/"/g, '""')}"` : s;
}

function reportToCSV(r) {
  const head = ["priority", "kind", "rel", "size", "est_saving", "issues"];
  const rows = [head.join(",")];
  for (const e of r.entries || []) {
    const a = e.asset || {};
    const issues = (e.issues || [])
      .map(i => [i.message, i.suggestion].filter(Boolean).join(" ")).join(" | ");
    rows.push([
      e.priority, a.kind, a.rel, a.size,
      e.est_saving == null ? "" : e.est_saving, issues,
    ].map(csvCell).join(","));
  }
  return rows.join("\r\n");
}

function downloadText(text, filename, mime) {
  const blob = new Blob([text], { type: mime + ";charset=utf-8" });
  const a = document.createElement("a");
  a.href = URL.createObjectURL(blob);
  a.download = filename;
  document.body.appendChild(a);
  a.click();
  a.remove();
  setTimeout(() => URL.revokeObjectURL(a.href), 1000);
}

function reportFor(scope) {
  if (scope === "apk") return APK_REPORT ? APK_REPORT.report : null;
  return REPORT ? REPORT.report : null;
}

function exportReport(scope, format) {
  const r = reportFor(scope);
  if (!r || !Array.isArray(r.entries)) { toast(t("export_fail")); return; }
  const d = new Date();
  const pad = n => String(n).padStart(2, "0");
  const stamp = `${d.getFullYear()}${pad(d.getMonth() + 1)}${pad(d.getDate())}-${pad(d.getHours())}${pad(d.getMinutes())}`;
  const base = t(scope === "apk" ? "export_name_apk" : "export_name_report") + "-" + stamp;
  if (format === "json") {
    downloadText(JSON.stringify(r, null, 2), base + ".json", "application/json");
  } else {
    downloadText("\ufeff" + reportToCSV(r), base + ".csv", "text/csv");
  }
}

function downloadCharlist() {
  if (!LAST_CHARLIST) return;
  downloadText(LAST_CHARLIST, LANG === "zh" ? "使用字符清单.txt" : "charset-used.txt", "text/plain");
}

/* ===================== 场景预设与单一事实源同步 ===================== */
const SCENE_DEFS = {
  dist: [
    // 成品模式默认推荐零风险安全原味压缩（避免默认暗开实验项 Remap）
    { id: "safe", title: "scene_safe_t", desc: "scene_safe_d", rec: true,
      cfg: { preset: "conservative", q: 95, max_dim: 0, remap: false, videos: false, opus: false, mono: false, quant: false } },
    { id: "pc_slim", title: "scene_pc_t", desc: "scene_pc_d", exp: true,
      cfg: { preset: "balanced", q: 85, max_dim: 1920, remap: true, videos: false, opus: false, mono: false, quant: false } },
    { id: "extreme", title: "scene_ext_t", desc: "scene_ext_d", exp: true,
      cfg: { preset: "aggressive", q: 70, max_dim: 1280, remap: true, videos: true, opus: true, mono: true, quant: false } },
  ],
  project: [
    { id: "steam", title: "scene_steam_t", desc: "scene_steam_d", rec: true,
      cfg: { preset: "conservative", q: 95, max_dim: 0, videos: false, opus: false, mono: false, rpa: true, strat: "by-type" } },
    { id: "itch", title: "scene_itch_t", desc: "scene_itch_d",
      cfg: { preset: "balanced", q: 85, max_dim: 1920, videos: false, opus: false, mono: false, rpa: true, strat: "single" } },
    { id: "mobile", title: "scene_mob_t", desc: "scene_mob_d",
      cfg: { preset: "aggressive", q: 70, max_dim: 1280, videos: true, opus: true, mono: true, rpa: false, strat: "none" } },
  ],
};

function renderSceneCards() {
  const box = document.getElementById("scenecards");
  if (!box) return;
  const items = SCENE_DEFS[MODE] || SCENE_DEFS.dist;
  box.replaceChildren(...items.map(s => {
    const head = uiNode("div", "scene-head", uiNode("b", "", t(s.title)));
    if (s.rec) head.append(uiNode("span", "scene-tag", t("scene_rec")));
    else if (s.exp) head.append(uiNode("span", "scene-tag warn", "Exp"));
    const card = uiNode("button", "scene-card", head);
    card.classList.toggle("on", !CUSTOM_MODIFIED && ACTIVE_SCENE === s.id);
    card.dataset.scene = s.id;
    if (REPORT && REPORT.report) {
      const simOpts = {
        do_images: true, do_audio: true, do_fonts: true,
        convert_png_webp: MODE === "project",
        preset: s.cfg.preset,
        image_quality_override: null,
        max_image_dim: s.cfg.max_dim || 0,
        do_videos: !!s.cfg.videos,
        audio_codec: s.cfg.opus ? "opus" : "vorbis",
        audio_channels: s.cfg.mono ? 1 : 0,
        experimental_remap: !!s.cfg.remap,
        png_quant: !!s.cfg.quant,
      };
      const est = estimateReportSaving(REPORT.report, simOpts);
      const tot = Number(REPORT.report.total_size || 0);
      if (tot > 0) {
        const pct = Math.min(99, (est / tot) * 100).toFixed(1);
        const percent = uiNode("span", "", "(-" + pct + "%)");
        percent.style.cssText = "font-size:12px;font-weight:600";
        card.append(uiNode("div", "scene-est", "-" + fmtSize(est) + " ", percent));
      }
    }
    card.append(uiNode("small", "", t(s.desc)));
    return card;
  }));

  const badge = document.getElementById("customdiffbadge");
  const reset = document.getElementById("resetpresetbtn");
  if (badge) badge.classList.toggle("hidden", !CUSTOM_MODIFIED);
  if (reset) reset.classList.toggle("hidden", !CUSTOM_MODIFIED);
}

function applyScene(id, silent) {
  const items = SCENE_DEFS[MODE] || [];
  const item = items.find(x => x.id === id);
  if (!item) return;
  ACTIVE_SCENE = id;
  CUSTOM_MODIFIED = false;
  IMAGE_QUALITY_OVERRIDE = null;
  const c = item.cfg;
  document.getElementById("preset").value = c.preset;
  const qSlider = document.getElementById("opt_quality");
  if (qSlider) { qSlider.value = c.q; document.getElementById("opt_q_val").textContent = c.q; }
  document.getElementById("do_images").checked = true;
  document.getElementById("do_audio").checked = true;
  document.getElementById("do_fonts").checked = true;
  document.getElementById("convert_webp").checked = (MODE === "project");
  setMaxDimQuick(c.max_dim || 0, true);
  document.getElementById("opt_videos").checked = !!c.videos;
  document.getElementById("opt_opus").checked = !!c.opus;
  document.getElementById("opt_mono").checked = !!c.mono;
  for (const id of ["del_unref", "q_unused", "opt_decompile", "opt_lintfix", "opt_av1", "in_place"]) {
    document.getElementById(id).checked = false;
  }
  document.getElementById("inplacewarn").classList.add("hidden");
  document.getElementById("opt_remap").checked = !!c.remap;
  document.getElementById("opt_quant").checked = !!c.quant;
  if (MODE === "project") {
    document.getElementById("rpa_pack").checked = !!c.rpa;
    const strat = document.getElementById("archive_strategy");
    if (strat && c.strat && c.strat !== "none") strat.value = c.strat;
    syncRpaStrategyWrap();
  }
  syncOptionDependencies();
  syncRemapPresetHint();
  renderSceneCards();
  updateStickyBar();
  if (!silent && REPORT) updateReportLiveKpi();
}

function resetToDefaultScene() {
  applyScene(SCENE_DEFS[MODE].find(s => s.rec).id);
}

function markCustomModified() {
  CUSTOM_MODIFIED = true;
  ACTIVE_SCENE = null;
  syncOptionDependencies();
  syncRemapPresetHint();
  renderSceneCards();
  updateReportLiveKpi();
  updateStickyBar();
}

function setQualityQuick(q, presetName) {
  const slider = document.getElementById("opt_quality");
  if (slider) slider.value = q;
  document.getElementById("opt_q_val").textContent = q;
  document.getElementById("preset").value = presetName;
  IMAGE_QUALITY_OVERRIDE = q;
  markCustomModified();
}

function setMaxDimQuick(val, fromScene) {
  const v = Math.max(0, Number(val) || 0);
  const inp = document.getElementById("opt_max_dim");
  if (inp) inp.value = v;
  document.querySelectorAll("#dimseg button").forEach(b =>
    b.classList.toggle("on", Number(b.getAttribute("data-dim")) === v));
  if (!fromScene) markCustomModified();
}

function setDeliveryOnly(only) {
  const cb = document.getElementById("opt_only");
  if (cb) cb.checked = !!only;
  document.getElementById("deliv_full").classList.toggle("on", !only);
  document.getElementById("deliv_opt").classList.toggle("on", !!only);
  updatePlatWarn();
  updateStickyBar();
}

function switchExpertTab(tab) {
  document.querySelectorAll(".exp-tab").forEach(b => b.classList.toggle("on", b.getAttribute("data-etab") === tab));
  document.querySelectorAll(".exp-pane").forEach(p => p.classList.toggle("hidden", p.id !== "etab-" + tab));
}

function switchPresetBalanced() {
  setQualityQuick(85, "balanced");
}

function syncRemapPresetHint() {
  const box = document.getElementById("remapwarn");
  if (!box) return;
  const presetVal = (document.getElementById("preset") || {}).value;
  const qVal = Number((document.getElementById("opt_quality") || {}).value || 95);
  const remapOn = !!(document.getElementById("opt_remap") || {}).checked;
  box.classList.toggle("hidden", !(MODE === "dist" && remapOn && (presetVal === "conservative" || qVal >= 92)));
}

function syncOptionDependencies() {
  const lintFix = document.getElementById("opt_lintfix");
  lintFix.disabled = MODE !== "project" || document.getElementById("in_place").checked;
  if (lintFix.disabled) lintFix.checked = false;
  document.getElementById("lintfixwrap").classList.toggle("hidden", MODE !== "project");
  document.getElementById("lintfixwrap").classList.toggle("disabled-card", lintFix.disabled);

  const doAud = document.getElementById("do_audio").checked;
  const doVid = document.getElementById("opt_videos").checked;
  document.getElementById("opt_opus").disabled = !doAud;
  document.getElementById("opt_mono").disabled = !doAud;
  const ow = document.getElementById("opuswrap");
  const mw = document.getElementById("monowrap");
  if (ow) ow.classList.toggle("disabled-card", !doAud);
  if (mw) mw.classList.toggle("disabled-card", !doAud);

  const av1 = document.getElementById("opt_av1");
  if (av1) {
    av1.disabled = !doVid;
    if (!doVid) av1.checked = false;
  }
  const aw = document.getElementById("av1wrap");
  if (aw) aw.classList.toggle("disabled-card", !doVid);

  syncRpaStrategyWrap();
}

function updateReportLiveKpi() {
  if (!REPORT || !REPORT.report) return;
  const est = estimateReportSaving(REPORT.report, collectOptions());
  const tot = Number(REPORT.report.total_size || 0);
  const pct = (tot > 0 && est > 0) ? Math.min(99, (est / tot) * 100).toFixed(1) : null;
  const kv = document.getElementById("kpiestval");
  const ks = document.getElementById("kpiestsub");
  if (kv) kv.textContent = est ? "-" + fmtSize(est) : "0 KB";
  if (ks) ks.textContent = t("stat_est") + (pct ? ` (-${pct}%)` : "");
}

function updateStickyBar() {
  const planEl = document.getElementById("stickyplan");
  const saveEl = document.getElementById("stickysave");
  const safeEl = document.getElementById("stickysafety");
  const runBtn = document.getElementById("runbtn");
  if (!planEl) return;

  const items = SCENE_DEFS[MODE] || [];
  const cur = items.find(x => x.id === ACTIVE_SCENE);
  const sceneName = CUSTOM_MODIFIED ? t("custom_modified") : (cur ? t(cur.title) : t("s3_title"));
  const onlyOpt = MODE === "project" && document.getElementById("opt_only").checked;
  const plats = [];
  if (document.getElementById("pl_pc").checked) plats.push("PC");
  if (document.getElementById("pl_mac").checked) plats.push("Mac");
  if (document.getElementById("pl_android").checked) plats.push("Android");

  const needPlat = MODE === "project" && !onlyOpt;
  planEl.textContent = needPlat
    ? `${sceneName} · ${t("deliv_full")}${plats.length ? " (" + plats.join("+") + ")" : ""}`
    : `${sceneName} · ${MODE === "project" ? t("deliv_opt") : t("kind_dist_badge")}`;

  if (saveEl && REPORT && REPORT.report) {
    const est = estimateReportSaving(REPORT.report, collectOptions());
    const tot = Number(REPORT.report.total_size || 0);
    const pct = (tot > 0 && est > 0) ? Math.min(99, (est / tot) * 100).toFixed(1) : null;
    saveEl.textContent = est ? `-${fmtSize(est)}${pct ? " (-" + pct + "%)" : ""}` : "—";
  }

  const inPlace = document.getElementById("in_place").checked;
  if (safeEl) {
    safeEl.className = "pill " + (inPlace ? "err" : "neutral");
    safeEl.textContent = inPlace ? "⚠ " + t("sticky_inplace") : "✓ " + t("sticky_safe");
  }
  if (runBtn) runBtn.disabled = JOB_RUNNING || (needPlat && plats.length === 0);
}

function revertInPlace() {
  document.getElementById("in_place").checked = false;
  syncOptionDependencies();
  document.getElementById("inplacewarn").classList.add("hidden");
  updateStickyBar();
}

/* ===================== 选项收集 ===================== */
function collectOptions() {
  const qSlider = document.getElementById("opt_quality");
  const qVal = qSlider ? Number(qSlider.value) : null;
  const useCacheEl = document.getElementById("opt_usecache");
  const noCacheEl = document.getElementById("opt_nocache");
  const useCache = useCacheEl ? useCacheEl.checked : !(noCacheEl && noCacheEl.checked);
  const opts = {
    preset: document.getElementById("preset").value,
    do_images: document.getElementById("do_images").checked,
    do_audio: document.getElementById("do_audio").checked,
    do_fonts: document.getElementById("do_fonts").checked,
    convert_png_webp: MODE === "project" && document.getElementById("convert_webp").checked,
    in_place: document.getElementById("in_place").checked,
    delete_unreferenced: MODE === "dist" && document.getElementById("del_unref").checked,
    quarantine_unused: MODE === "project" && document.getElementById("q_unused").checked,
    png_quant: document.getElementById("opt_quant").checked,
    do_videos: document.getElementById("opt_videos").checked,
    max_image_dim: Number((document.getElementById("opt_max_dim") || {}).value || 0),
    audio_codec: (document.getElementById("opt_opus") || {}).checked ? "opus" : "vorbis",
    audio_channels: (document.getElementById("opt_mono") || {}).checked ? 1 : 0,
    experimental_av1: document.getElementById("opt_av1").checked,
    experimental_remap: MODE === "dist" && document.getElementById("opt_remap").checked,
    experimental_decompile: MODE === "dist" && document.getElementById("opt_decompile").checked,
    use_cache: useCache,
    charset: {
      base_latin: document.getElementById("cs_latin").checked,
      cjk_punct: document.getElementById("cs_cjk").checked,
      fullwidth: document.getElementById("cs_full").checked,
      kana: document.getElementById("cs_kana").checked,
      extra_chars: document.getElementById("cs_extra").value,
    },
  };
  if (MODE === "project" && !opts.in_place) {
    opts.lint_fix = document.getElementById("opt_lintfix").checked;
  }
  if (IMAGE_QUALITY_OVERRIDE != null && qVal) {
    opts.image_quality_override = qVal;
  }
  return opts;
}

/* ===================== 执行流程与结果渲染 ===================== */
function scrollToRunCard() {
  const reduce = matchMedia("(prefers-reduced-motion: reduce)").matches;
  const el = document.getElementById("runcard");
  if (el) el.scrollIntoView({ behavior: reduce ? "auto" : "smooth" });
}

function toggleRunLog(forceOpen) {
  const log = document.getElementById("log");
  const btn = document.getElementById("runlogtoggle");
  if (!log || !btn) return;
  const shouldShow = forceOpen !== undefined ? !!forceOpen : log.classList.contains("hidden");
  log.classList.toggle("hidden", !shouldShow);
  btn.textContent = t(shouldShow ? "toggle_log_hide" : "toggle_log_show");
}

function setRunStatus(key, rawText) {
  RUN_STATUS_KEY = key || null;
  const el = document.getElementById("runstatus");
  if (el) el.textContent = key ? t(key) : String(rawText || "");
}

function beginRun(view, stage) {
  RUN_VIEW = view;
  JOB_RUNNING = true;
  document.getElementById("apk_path").readOnly = view === "apk";
  JOB = null;
  LAST_RESULT = null;
  LOGIDX = 0;
  JOB_GEN++;
  if (view === "project") setWbStage(3);
  else setWbStage(WB_STAGE === 3 ? (REPORT ? 2 : 1) : WB_STAGE);
  document.getElementById("runbtn").disabled = true;
  document.getElementById("apkrunbtn").disabled = true;
  document.getElementById("cancelbtn").style.display = "none";
  document.getElementById("runcard").classList.toggle("hidden", VIEW !== view);
  document.getElementById("log").textContent = "";
  toggleRunLog(!document.body.classList.contains("ui-simple"));
  document.getElementById("resultarea").innerHTML = "";
  setRunStatus("st_preparing");
  document.getElementById("backplanbtn").classList.add("hidden");
  resetProgress();
  startRunTimer();
  updateRunStepper(stage);
  if (view === "apk") scrollToRunCard();
  return JOB_GEN;
}

function finishRun() {
  JOB_RUNNING = false;
  document.getElementById("apk_path").readOnly = false;
  JOB = null;
  stopRunTimer();
  clearSavedJob();
  document.getElementById("cancelbtn").style.display = "none";
  document.getElementById("backplanbtn").classList.toggle("hidden", RUN_VIEW !== "project" || !REPORT);
  document.getElementById("progressbar").classList.remove("ind");
  document.getElementById("apkrunbtn").disabled = false;
  setWbStage(WB_STAGE);
  updateStickyBar();
}

function followRun(gen, d) {
  if (gen !== JOB_GEN) return;
  if (!d?.ok || !d.job) {
    finishRun();
    setRunStatus("st_failed");
    document.getElementById("resultarea").innerHTML = `<div class="box err">${esc(apiErr(d))}</div>`;
    return;
  }
  JOB = d.job;
  saveJob(JOB);
  const cb = document.getElementById("cancelbtn");
  cb.style.display = RUN_VIEW === "apk" ? "none" : "";
  cb.disabled = false;
  pollJob(gen);
}

async function runJob() {
  if (JOB_RUNNING || VIEW !== "project" || WB_STAGE !== 2) return;
  const path = document.getElementById("path").value.trim();
  if (!path) { toast(t("fill_path")); return; }
  const plan = REPORT;
  if (!plan || plan.input !== path || plan.mode !== MODE) { invalidatePlan(); return; }
  const opts = collectOptions();
  const onlyOpt = MODE === "project" && document.getElementById("opt_only").checked;

  const platforms = [];
  if (MODE === "project" && !onlyOpt) {
    if (document.getElementById("pl_pc").checked) platforms.push("pc");
    if (document.getElementById("pl_mac").checked) platforms.push("mac");
    if (document.getElementById("pl_android").checked) platforms.push("android");
    if (!platforms.length) {
      updatePlatWarn();
      toast(t("plat_none"));
      return;
    }
  }

  if (opts.in_place) {
    const okay = await confirmDanger({
      title: t("inplace_confirm_title"),
      message: t("inplace_confirm_msg"),
      confirmText: t("inplace_confirm_ok"),
    });
    if (!okay) return;
  }

  if (JOB_RUNNING || REPORT !== plan || VIEW !== "project") return;
  const gen = beginRun("project", "copy");
  let d;
  const pwd = (document.getElementById("arc_pwd") || {}).value || null;
  if (MODE === "project") {
    if (onlyOpt) {
      d = await api("/api/optimize", { path, mode: "project", options: opts });
    } else {
      d = await api("/api/full", {
        path, platforms, options: opts,
        archive_rpa: document.getElementById("rpa_pack").checked,
        archive_strategy: (document.getElementById("archive_strategy") || {}).value || "single",
      });
    }
  } else {
    d = await api("/api/optimize", { path, mode: "dist", options: opts, password: pwd });
  }
  followRun(gen, d);
}

/* 仅优化完成后一键继续用官方 SDK 打包该优化副本 */
async function continuePackageFromWorkdir(workDir) {
  if (JOB_RUNNING || RUN_VIEW !== "project" || !workDir || LAST_RESULT?.working_dir !== workDir) return;
  const platforms = [];
  if (document.getElementById("pl_pc").checked) platforms.push("pc");
  if (document.getElementById("pl_mac").checked) platforms.push("mac");
  if (document.getElementById("pl_android").checked) platforms.push("android");
  if (!platforms.length) platforms.push("pc");

  const gen = beginRun("project", "package");
  const d = await api("/api/package", {
    path: workDir,
    platforms,
    archive_rpa: document.getElementById("rpa_pack").checked,
    archive_strategy: (document.getElementById("archive_strategy") || {}).value || "single",
  });
  followRun(gen, d);
}

function startRunTimer() {
  stopRunTimer();
  RUN_START_MS = Date.now();
  const el = document.getElementById("runelapsed");
  const st = document.getElementById("runstepper");
  if (st) st.classList.remove("hidden");
  if (!el) return;
  el.classList.remove("hidden");
  const fmtClock = () => {
    const sec = Math.max(0, Math.floor((Date.now() - RUN_START_MS) / 1000));
    el.textContent = `${String(Math.floor(sec / 60)).padStart(2, "0")}:${String(sec % 60).padStart(2, "0")}`;
  };
  fmtClock();
  RUN_TIMER = setInterval(fmtClock, 1000);
}
function stopRunTimer() { if (RUN_TIMER) { clearInterval(RUN_TIMER); RUN_TIMER = null; } }

function stageStepIdx(stage) {
  if (stage === "done") return 4;
  if (stage === "rpa" || stage === "repack" || stage === "verify" || stage === "package") return 3;
  if (stage === "optimize" || stage === "rewrite" || stage === "junk" || stage === "clean"
      || stage === "quarantine" || stage === "font" || stage === "apk") return 2;
  if (stage === "scan" || stage === "analyze" || stage === "decompile") return 1;
  return 0;
}
function updateRunStepper(stage) {
  const st = document.getElementById("runstepper");
  if (!st) return;
  const idx = stageStepIdx(stage);
  st.querySelectorAll(".step-node").forEach(node => {
    const n = Number(node.getAttribute("data-step") || 0);
    node.classList.toggle("done", n < idx || (idx === 4 && n === 4));
    node.classList.toggle("active", n === idx && idx < 4);
  });
}

function resetProgress() {
  const bar = document.getElementById("progressbar");
  bar.classList.remove("done");
  bar.classList.add("ind");
  document.getElementById("progressfill").style.width = "0";
}
function setProgress(pct) { document.getElementById("progressfill").style.width = pct + "%"; }
function tickProgress(msg) {
  const m = msg.match(/(\d+)\s*\/\s*(\d+)/);
  if (m) {
    const cur = parseInt(m[1], 10), tot = parseInt(m[2], 10);
    if (tot > 0 && cur <= tot) {
      document.getElementById("progressbar").classList.remove("ind");
      setProgress(Math.round(cur / tot * 100));
    }
  }
}

async function pollJob(gen) {
  if (gen !== JOB_GEN) return;
  const d = await api(`/api/job/${JOB}?since=${LOGIDX}`);
  if (gen !== JOB_GEN) return;
  if (!d.ok) {
    finishRun();
    loadHistory();
    if (d._conn_lost) setRunStatus(null, d.error);
    else setRunStatus("st_failed");
    document.getElementById("resultarea").innerHTML = `<div class="box err">${esc(d.error || "")}</div>`;
    return;
  }
  const log = document.getElementById("log");
  const nearBottom = (log.scrollHeight - log.scrollTop - log.clientHeight) < 36;
  if (d.logs && d.logs.length) {
    const lines = [];
    for (const l of d.logs) {
      const translated = trLog(l);
      lines.push(`[${t("stages")[l.stage] || l.stage}] ${translated}\n`);
      LOGIDX++;
      tickProgress(l.message);
      updateRunStepper(l.stage);
    }
    appendLogBatch(log, lines.join(""));
  }
  if (nearBottom) log.scrollTop = log.scrollHeight;
  if (d.status === "running") {
    if (RUN_VIEW === "apk") document.getElementById("cancelbtn").style.display = "none";
    setRunStatus(d.cancel_requested ? "st_stopping" : "st_running");
    setTimeout(() => pollJob(gen), 800);
    return;
  }
  if (d.status === "queued") {
    JOB_RUNNING = true;
    setRunStatus("st_queued");
    document.getElementById("cancelbtn").style.display = "";
    document.getElementById("cancelbtn").disabled = false;
    setTimeout(() => pollJob(gen), 800);
    return;
  }
  finishRun();
  loadHistory();
  const bar = document.getElementById("progressbar");
  if (d.status === "canceled") {
    setRunStatus("st_cancelled");
    document.getElementById("resultarea").innerHTML = `<div class="box warn">${esc(d.error || "")}</div>`;
    return;
  }
  if (d.status === "error") {
    setRunStatus("st_failed");
    toggleRunLog(true);
    document.getElementById("resultarea").innerHTML = `<div class="box err">${esc(d.error)}<br>${t("err_next")}</div>`;
    return;
  }
  bar.classList.add("done");
  updateRunStepper("done");
  setRunStatus("st_done");
  setProgress(100);
  LAST_RESULT = d.result;
  renderResult(d.result);
}

async function cancelJob() {
  if (!JOB) return;
  document.getElementById("cancelbtn").disabled = true;
  await api(`/api/job/${JOB}/cancel`, {});
}

/* ===================== 任务队列与断线重连 ===================== */
function saveJob(id) { try { localStorage.setItem("rps-job", id); } catch (e) {} }
function clearSavedJob() { try { localStorage.removeItem("rps-job"); } catch (e) {} }
function kindName(k) { const d = t("q_kinds"); return (d && d[k]) || k; }

async function refreshQueue() {
  const panel = document.getElementById("queuepanel");
  const d = await api("/api/jobs");
  if (!d.ok) { panel.classList.add("hidden"); return; }
  const active = (d.jobs || []).filter(j => j.status === "running" || j.status === "queued");
  const hasInstall = active.some(j => j.kind === "install");
  const wasActive = QUEUE_ACTIVE;
  QUEUE_ACTIVE = active.length > 0;
  // 别的标签页/刷新前启动的安装任务：发现它结束就刷新环境状态；
  // 发现它在跑而本页还没接上轮询，也刷新一次让 syncDepInstallJob 接回。
  if (QUEUE_HAD_INSTALL && !hasInstall) loadEnv();
  QUEUE_HAD_INSTALL = hasInstall;
  if (hasInstall && !DEP_ACTIVE) loadEnv();
  if (wasActive !== QUEUE_ACTIVE) renderEnvInstall();
  if (!active.length) { panel.classList.add("hidden"); return; }
  panel.classList.remove("hidden");
  const states = t("q_states");
  document.getElementById("queuelist").replaceChildren(...active.map(j => {
    const cancel = uiNode("button", "btn ghost small", t("cancel"));
    cancel.dataset.qid = j.id;
    return uiNode("div", "qitem", uiNode("span", "", kindName(j.kind) + " · ",
      uiNode("span", "qstate", states[j.status] || j.status)), cancel);
  }));
}

const RESUMABLE_KINDS = ["optimize", "full", "package", "slimapk"];
async function tryResumeJob() {
  const d = await api("/api/jobs");
  if (!d.ok) return;
  const alive = j => RESUMABLE_KINDS.includes(j.kind) && (j.status === "running" || j.status === "queued");
  const jobs = d.jobs || [];
  let saved = null;
  try { saved = localStorage.getItem("rps-job"); } catch (e) {}
  const job = jobs.find(j => j.id === saved && alive(j)) ||
              jobs.find(j => alive(j) && j.status === "running") ||
              jobs.find(j => alive(j));
  if (JOB_RUNNING || RUN_VIEW || ANALYZE_BUSY) return;
  if (!job) { if (saved) clearSavedJob(); return; }
  const apk = job.kind === "slimapk";
  if (apk) go("apk");
  else { go("project"); invalidatePlan(); }
  const gen = beginRun(apk ? "apk" : "project", apk ? "apk" : "copy");
  saveJob(job.id);
  JOB = job.id;
  setRunStatus(job.status === "queued" ? "st_queued" : "st_resumed");
  document.getElementById("cancelbtn").style.display = (job.kind === "slimapk" && job.status === "running") ? "none" : "";
  document.getElementById("cancelbtn").disabled = false;
  pollJob(gen);
}

/* ===================== 战报结果渲染 ===================== */
function renderSavingsOverview(res) {
  if (!res) return "";
  const before = Number(res.total_before_bytes || 0);
  const saved = Number(res.saved_bytes || 0);
  const byKind = res.saved_by_kind || {};
  let html = "";
  if (before > 0 && saved > 0) {
    const after = Math.max(0, before - saved);
    const pct = Math.min(100, (saved / before) * 100).toFixed(1);
    html += `<div class="victory-hero"><div class="victory-pct">-${pct}%</div>` +
      `<div class="size-compare-txt" style="margin:6px 0">${esc(tf("r_compare", { before: fmtSize(before), after: fmtSize(after), pct }))}</div>` +
      `<div class="note" style="color:var(--ok-ink);font-weight:600">${esc(t("victory_playtest_tip"))}</div>`;
  } else if (Object.values(byKind).some(v => v > 0)) {
    html += `<div class="size-compare">`;
  } else {
    return "";
  }
  const segs = [
    ["image", "bar-seg-img", t("kinds").image],
    ["audio", "bar-seg-aud", t("kinds").audio],
    ["video", "bar-seg-vid", t("kinds").video],
    ["font", "bar-seg-fnt", t("kinds").font],
    ["other", "bar-seg-oth", t("r_kind_other")],
  ].map(([k, cls, label]) => ({ k, cls, label, val: Math.max(0, Number(byKind[k] || 0)) }))
   .filter(s => s.val > 0);
  const segTotal = segs.reduce((acc, s) => acc + s.val, 0);
  if (segTotal > 0) {
    html += `<div class="bar-stack">` +
      segs.map(s => `<span class="${s.cls}" style="width:${(s.val / segTotal * 100).toFixed(1)}%" title="${esc(s.label)}: ${esc(fmtSize(s.val))}"></span>`).join("") +
      `</div><div class="bar-legend">` +
      segs.map(s => `<span class="bar-legend-item"><i class="bar-dot ${s.cls}"></i>${esc(s.label)} ${esc(fmtSize(s.val))}</span>`).join("") +
      `</div>`;
  }
  return html + `</div>`;
}

function optimizeActions(o, only) {
  const acts = [];
  if (!o) return "";
  if (o.working_dir) {
    acts.push({ kind: "dir", path: o.working_dir });
    acts.push({ kind: "copy", path: o.working_dir });
  }
  if (o.changelog) acts.push({ kind: "file", path: o.changelog, label: t("locate_changelog") });
  if (o.report) acts.push({ kind: "file", path: o.report, label: t("locate_report") });
  if (o.html_report) acts.push({ kind: "file", path: o.html_report, label: t("locate_html_report") });
  let html = pathActionButtons(acts);
  if (only && o.working_dir) {
    html += `<div class="row" style="margin-top:10px"><button type="button" class="btn soft-primary small" data-continue-pkg="${esc(o.working_dir)}">${esc(t("continue_pack_btn"))}</button></div>`;
  }
  return html;
}

function renderOptimizeBody(o, only) {
  const label = t("r_opt_done").split("：")[0].split(": ")[0];
  let html = renderSavingsOverview(o);
  html += `<div class="stats" style="grid-template-columns:repeat(3,1fr);margin-top:12px">` +
    `<div class="stat big"><b>${fmtSize(o.saved_bytes)}</b><span>${esc(label)}</span></div>` +
    `<div class="stat"><b class="mono" style="font-size:12.5px">${esc(o.working_dir)}</b><span>${t("r_workdir")}</span></div>` +
    `<div class="stat"><b class="mono" style="font-size:12.5px">${esc(String(o.changelog))}</b><span>${t("r_changelog")}</span></div></div>`;
  if (o.validation && o.validation.ran) {
    html += o.validation.ok
      ? `<div class="box ok">${t("r_lint_ok")}</div>`
      : `<div class="box warn">${t("r_lint_head")}${esc(o.validation.summary)}` +
        (o.validation.suspects && o.validation.suspects.length
          ? "<br>" + o.validation.suspects.slice(0, 5).map(s => "· " + esc(s)).join("<br>") : "") + `</div>`;
  }
  const extra = [];
  if (o.junk && o.junk.removed.length)
    extra.push(tf("r_junk", { n: o.junk.removed.length, s: fmtSize(o.junk.freed_bytes) }));
  if (o.unused && o.unused.length)
    extra.push(tf("r_unused", { n: o.unused.length }) +
      (o.quarantined && o.quarantined.length ? tf("r_unused_q", { n: o.quarantined.length }) : t("r_unused_rep")));
  if (o.duplicates && o.duplicates.length) extra.push(tf("r_dup", { n: o.duplicates.length }));
  if (o.missing_glyphs && Object.keys(o.missing_glyphs).length)
    extra.push(tf("r_glyph", { n: Object.keys(o.missing_glyphs).length }));
  if (extra.length) html += `<div class="box ok">${t("r_extra_head")}${extra.map(esc).join("<br>")}</div>`;
  html += warnBox(o.warnings);
  if (only) html += `<div class="box warn">${t("r_only_opt")}</div>`;
  return html;
}

function renderPackageBody(p) {
  let html = "";
  if (p.built && p.built.length) {
    html += `<div class="box ok">${t("r_pkg_ok")}${esc(p.built.join("、"))}<br>` +
      (p.artifacts || []).map(a => `· ${esc(a.name)}（${fmtSize(a.size)}）`).join("<br>") +
      `<br>${t("r_pkg_out")}：${esc(p.destination)}</div>`;
  }
  for (const e of (p.errors || [])) html += `<div class="box err">${esc(e)}</div>`;
  const acts = [];
  if (p.destination) {
    acts.push({ kind: "dir", path: p.destination });
    acts.push({ kind: "copy", path: p.destination });
  }
  return html + pathActionButtons(acts);
}

function renderResult(res) {
  let html = "";
  if (res.saved_bytes !== undefined && res.changes !== undefined && !res.optimize) {
    html += renderSavingsOverview(res);
    html += `<div class="stats" style="grid-template-columns:repeat(3,1fr);margin-top:12px">` +
      `<div class="stat big"><b>${fmtSize(res.saved_bytes)}</b><span>${t("r_apk_saved")}</span></div>` +
      `<div class="stat"><b>${res.changes}</b><span>${t("r_apk_changes")}</span></div>` +
      `<div class="stat"><b style="font-size:13px;color:${res.signed ? "var(--ok-ink)" : "var(--warn-ink)"}">` +
      `${res.signed ? t("r_apk_signed_yes") : t("r_apk_signed_no")}</b><span>${t("r_apk_signed")}</span></div></div>`;
    html += `<div class="box ok">${t("r_apk_out")}：${esc(res.output)}` +
      (res.keystore
        ? `<br>${t("r_apk_ks")}：${esc(res.keystore.keystore)}<br>${t("r_apk_ks_memo")}：${esc(res.keystore.memo)}`
        : "") + `</div>`;
    const acts = [];
    if (res.output) { acts.push({ kind: "file", path: res.output, label: t("locate_output") }); acts.push({ kind: "copy", path: res.output }); }
    if (res.keystore) {
      if (res.keystore.keystore) acts.push({ kind: "file", path: res.keystore.keystore, label: t("locate_keystore") });
      if (res.keystore.memo) acts.push({ kind: "copy", path: res.keystore.memo });
    }
    html += pathActionButtons(acts);
    html += warnBox(res.warnings);
    document.getElementById("resultarea").innerHTML = html;
    return;
  }
  if (res.optimize) {
    html += renderOptimizeBody(res.optimize, false);
    html += optimizeActions(res.optimize, false);
  } else if (res.mode === "project" && res.saved_bytes !== undefined) {
    html += renderOptimizeBody(res, true);
    html += optimizeActions(res, true);
  } else if (res.saved_bytes !== undefined) {
    const label = t("r_dist_done").split("：")[0].split(": ")[0];
    html += renderSavingsOverview(res);
    html += `<div class="stats" style="grid-template-columns:repeat(3,1fr);margin-top:12px">` +
      `<div class="stat big"><b>${fmtSize(res.saved_bytes)}</b><span>${esc(label)}</span></div>` +
      `<div class="stat"><b class="mono" style="font-size:12.5px">${esc(res.working_dir)}</b><span>${t("r_outdir")}</span></div>` +
      (res.archive_output
        ? `<div class="stat"><b class="mono" style="font-size:12.5px">${esc(res.archive_output)}</b><span>${t("r_deliver")}</span></div>`
        : `<div class="stat"><b class="mono" style="font-size:12.5px">${esc(String(res.changelog))}</b><span>${t("r_changelog")}</span></div>`) +
      `</div>`;
    if (res.validation && res.validation.ran) {
      html += res.validation.ok
        ? `<div class="box ok">${t("r_lint_ok")}</div>`
        : `<div class="box warn">${t("r_lint_head")}${esc(res.validation.summary)}` +
          (res.validation.suspects && res.validation.suspects.length
            ? "<br>" + res.validation.suspects.slice(0, 5).map(s => "· " + esc(s)).join("<br>") : "") + `</div>`;
    }
    if (res.has_rpy) html += `<div class="box ok">${t("r_has_rpy")}</div>`;
    html += warnBox(res.warnings);
    const acts = [];
    if (res.working_dir) { acts.push({ kind: "dir", path: res.working_dir }); acts.push({ kind: "copy", path: res.working_dir }); }
    if (res.archive_output) acts.push({ kind: "file", path: res.archive_output, label: t("locate_deliver") });
    if (res.changelog) acts.push({ kind: "file", path: res.changelog, label: t("locate_changelog") });
    if (res.report) acts.push({ kind: "file", path: res.report, label: t("locate_report") });
    if (res.html_report) acts.push({ kind: "file", path: res.html_report, label: t("locate_html_report") });
    html += pathActionButtons(acts);
  }
  const pkg = res.package || (res.built && res.destination ? res : null);
  if (pkg) html += renderPackageBody(pkg);
  document.getElementById("resultarea").innerHTML = html || `<div class="box ok">${t("st_done")}</div>`;
}

/* ===================== 模式显隐与平台检查 ===================== */
function applyModeUI() {
  const isP = MODE === "project";
  document.getElementById("platarea").classList.toggle("hidden", !isP);
  document.getElementById("delwrap").classList.toggle("hidden", isP);
  document.getElementById("qwrap").classList.toggle("hidden", !isP);
  document.getElementById("onlywrap").classList.toggle("hidden", !isP);
  const ww = document.getElementById("webpwrap");
  if (ww) ww.classList.toggle("hidden", !isP);
  const rw = document.getElementById("remapwrap");
  const dw = document.getElementById("decompwrap");
  if (rw) rw.classList.toggle("hidden", isP);
  if (dw) dw.classList.toggle("hidden", isP);
  syncArchivePwdVisibility();
  syncOptionDependencies();
  updatePlatWarn();
}

function updatePlatWarn() {
  const isP = MODE === "project";
  const only = document.getElementById("opt_only").checked;
  const any = ["pl_pc", "pl_mac", "pl_android"].some(id => document.getElementById(id).checked);
  document.getElementById("platwarn").classList.toggle("hidden", !(isP && !only && !any));
  document.getElementById("platarea").classList.toggle("is-off", isP && only);
  document.querySelectorAll(".plat-chip[data-plchip]").forEach(lbl => {
    const id = lbl.getAttribute("data-plchip");
    const cb = document.getElementById(id);
    if (cb) lbl.classList.toggle("on", cb.checked);
  });
  updateStickyBar();
}

function syncRpaStrategyWrap() {
  const wrap = document.getElementById("rpastratwrap");
  const cb = document.getElementById("rpa_pack");
  if (wrap && cb) wrap.classList.toggle("hidden", !(MODE === "project" && cb.checked));
}

/* ===================== 独立字体瘦身（多源标签列表） ===================== */
function renderFontSrcTags() {
  const inp = document.getElementById("fs_src");
  const box = document.getElementById("fssrc_tags");
  if (!inp || !box) return;
  const parts = inp.value.split(/[,，]/).map(s => s.trim()).filter(Boolean);
  box.replaceChildren(...parts.map((p, idx) => {
    const remove = uiNode("button", "", "×");
    remove.dataset.rmFsrc = idx;
    remove.setAttribute("aria-label", "Remove");
    const tag = uiNode("span", "src-tag", middleTruncate(p, 42), remove);
    tag.title = p;
    return tag;
  }));
}

async function runFontSlim() {
  const font = document.getElementById("fs_font").value.trim();
  const srcRaw = document.getElementById("fs_src").value.trim();
  if (!font || !srcRaw) { toast(t("fill_font")); return; }
  const sources = srcRaw.split(/[,，]/).map(s => s.trim()).filter(Boolean);
  const log = uiNode("div", "logbox");
  log.id = "fslog";
  log.style.cssText = "margin-top:8px;max-height:140px";
  document.getElementById("fsresult").replaceChildren(uiNode("div", "box ok", t("font_running"), log));
  document.getElementById("fsrun").disabled = true;
  FS_GEN++;
  const gen = FS_GEN;
  const d = await api("/api/slimfont", {
    font, sources,
    charset: {
      base_latin: document.getElementById("fs_latin").checked,
      cjk_punct: document.getElementById("fs_cjk").checked,
      fullwidth: document.getElementById("fs_full").checked,
      kana: document.getElementById("fs_kana").checked,
      extra_chars: document.getElementById("fs_extra").value,
    },
  });
  if (gen !== FS_GEN) return;
  if (!d.ok) {
    document.getElementById("fsresult").innerHTML = `<div class="box err">${esc(d.error)}</div>`;
    document.getElementById("fsrun").disabled = false;
    return;
  }
  FS_JOB = d.job; FS_IDX = 0;
  pollFontSlim(gen);
}

async function pollFontSlim(gen) {
  if (gen !== FS_GEN) return;
  const d = await api(`/api/job/${FS_JOB}?since=${FS_IDX}`);
  if (gen !== FS_GEN) return;
  if (!d.ok) {
    document.getElementById("fsrun").disabled = false;
    document.getElementById("fsresult").innerHTML = `<div class="box err">${esc(d.error || "")}</div>`;
    return;
  }
  const logEl = document.getElementById("fslog");
  if (d.logs && d.logs.length) {
    const lines = [];
    for (const l of d.logs) {
      FS_IDX++;
      lines.push(`[${t("stages")[l.stage] || l.stage}] ${trLog(l)}\n`);
    }
    appendLogBatch(logEl, lines.join(""));
  }
  if (d.status === "running" || d.status === "queued") {
    setTimeout(() => pollFontSlim(gen), 500);
    return;
  }
  document.getElementById("fsrun").disabled = false;
  loadHistory();
  if (d.status === "canceled") {
    FS_RESULT = null;
    document.getElementById("fsresult").innerHTML = `<div class="box warn">${esc(d.error || t("st_cancelled"))}</div>`;
    return;
  }
  if (d.status === "error" || !d.result) {
    FS_RESULT = null;
    document.getElementById("fsresult").innerHTML = `<div class="box err">${esc(d.error || "执行失败")}</div>`;
    return;
  }
  FS_RESULT = d.result;
  renderFontResult(d.result);
}

function renderFontResult(r) {
  let html = `<div class="box ok">${tf("font_done", { n: r.charset_size })}<br>`;
  for (const o of r.outputs) {
    const sizeTxt = o.old_size ? `${fmtSize(o.old_size)} → ${fmtSize(o.new_size)}` : fmtSize(o.new_size);
    const glyphTxt = o.glyphs_before != null ? tf("font_glyphs", { a: o.glyphs_before, b: o.glyphs_after }) : "";
    html += `· ${esc(o.src)}：${glyphTxt}${sizeTxt}<br>&nbsp;&nbsp;${t("font_out")}：${esc(o.out)}<br>`;
  }
  html += `${t("font_charlist")}：${esc(r.charlist)}</div>`;
  const acts = [];
  for (const o of (r.outputs || [])) if (o.out) acts.push({ kind: "file", path: o.out, label: t("locate_font") });
  if (r.charlist) acts.push({ kind: "file", path: r.charlist, label: t("locate_charlist") });
  html += pathActionButtons(acts);
  if (r.warnings && r.warnings.length) html += warnBox(r.warnings);
  document.getElementById("fsresult").innerHTML = html;
}

/* ===================== APK 瘦身与只读预分析 ===================== */
function sigMode() { return document.querySelector("input[name=sigmode]:checked").value; }
function syncApkSigUI() {
  const m = sigMode();
  document.querySelectorAll(".sig-card[data-sigcard]").forEach(c =>
    c.classList.toggle("on", c.getAttribute("data-sigcard") === m));
  const own = m === "own";
  document.getElementById("ownkeyrow").classList.toggle("hidden", !own);
  document.getElementById("ownkeyrow2").classList.toggle("hidden", !own);
  const warn = document.getElementById("apknewkeywarn");
  if (warn) warn.classList.toggle("hidden", m !== "gen");
}

async function runApkSlim() {
  if (JOB_RUNNING) return;
  const path = document.getElementById("apk_path").value.trim();
  if (!path) { toast(t("fill_apk")); return; }
  const sig = sigMode();
  const body = {
    path,
    preset: document.getElementById("apk_preset").value,
    remap: document.getElementById("apk_remap").checked,
    max_image_dim: Number((document.getElementById("apk_max_dim") || {}).value || 0),
    do_videos: !!(document.getElementById("apk_videos") || {}).checked,
    png_quant: !!(document.getElementById("apk_quant") || {}).checked,
    use_av1: !!(document.getElementById("apk_av1") || {}).checked,
    gen_key: sig === "gen",
    keystore: sig === "own" ? document.getElementById("apk_ks").value.trim() : null,
    ks_pass: sig === "own" ? document.getElementById("apk_kspass").value : null,
    key_alias: sig === "own" ? (document.getElementById("apk_ksalias").value.trim() || null) : null,
  };
  if (sig === "own" && (!body.keystore || !body.ks_pass)) { toast(t("sig_own_need")); return; }
  const gen = beginRun("apk", "apk");
  followRun(gen, await api("/api/slimapk", body));
}

async function analyzeApk() {
  if (APK_ANALYZE_BUSY) return;
  const path = document.getElementById("apk_path").value.trim();
  if (!path) { toast(t("fill_apk")); return; }
  const info = document.getElementById("apkanalyzeinfo");
  info.classList.remove("hidden");
  info.innerHTML = `<div class="box ok">` +
    `<div id="apkstate" role="status" aria-live="polite">${t("apk_analyzing")}</div>` +
    `<div class="progress ind" id="apkprogress"><i id="apkprogressfill"></i></div>` +
    `<div class="logbox" id="apklog" style="margin-top:8px;max-height:110px"></div></div>`;
  const btn = document.getElementById("apkanalyze");
  btn.disabled = true;
  APK_ANALYZE_BUSY = true;
  APK_LOG_LINES = [];

  const gen = ++APK_ANALYZE_GEN;
  const d = await api("/api/analyze", { path, mode: "apk" });
  if (gen !== APK_ANALYZE_GEN) return;
  if (!d || d.ok !== true) {
    APK_ANALYZE_BUSY = false;
    btn.disabled = false;
    info.innerHTML = `<div class="box err">${esc(apiErr(d))}<br>${t("apk_analyze_err")}</div>`;
    return;
  }
  APK_ANALYZE_JOB = d.job;
  APK_ANALYZE_IDX = 0;
  APK_ANALYZE_START = Date.now();
  pollApkAnalyze(path, gen);
}

async function pollApkAnalyze(path, gen) {
  if (gen !== APK_ANALYZE_GEN) return;
  const d = await api(`/api/job/${APK_ANALYZE_JOB}?since=${APK_ANALYZE_IDX}`);
  if (gen !== APK_ANALYZE_GEN) return;
  const info = document.getElementById("apkanalyzeinfo");
  const btn = document.getElementById("apkanalyze");
  if (!d.ok) {
    APK_ANALYZE_BUSY = false;
    btn.disabled = false;
    info.innerHTML = `<div class="box err">${esc(apiErr(d))}<br>${t("apk_analyze_err")}</div>`;
    return;
  }
  const logEl = document.getElementById("apklog");
  const stateEl = document.getElementById("apkstate");
  for (const l of d.logs) {
    APK_ANALYZE_IDX++;
    const line = `[${t("stages")[l.stage] || l.stage}] ${trLog(l)}`;
    if (APK_LOG_LINES[APK_LOG_LINES.length - 1] !== line) APK_LOG_LINES.push(line);
    if (stateEl) stateEl.textContent = trLog(l);
  }
  if (logEl && d.logs.length) {
    APK_LOG_LINES = APK_LOG_LINES.slice(-6);
    logEl.textContent = APK_LOG_LINES.join("\n");
    logEl.scrollTop = logEl.scrollHeight;
  }
  if (d.status === "running" || d.status === "queued") {
    setTimeout(() => pollApkAnalyze(path, gen), 300);
    return;
  }
  APK_ANALYZE_BUSY = false;
  btn.disabled = false;
  const prog = document.getElementById("apkprogress");
  if (prog) { prog.classList.remove("ind"); document.getElementById("apkprogressfill").style.width = "100%"; }
  if (d.status === "error") {
    info.innerHTML = `<div class="box err">${esc(d.error || "")}<br>${t("apk_analyze_err")}</div>`;
    return;
  }
  const res = d.result || {};
  if (!res.apk || !res.report) {
    info.innerHTML = `<div class="box err">${t("api_too_old")}<br>${t("apk_analyze_err")}</div>`;
    return;
  }
  if (stateEl) stateEl.textContent = t("analyze_done");
  const wait = Math.max(0, 650 - (Date.now() - APK_ANALYZE_START));
  setTimeout(() => {
    if (gen !== APK_ANALYZE_GEN) return;
    APK_REPORT = { report: res.report, apk: res.apk, root: res.report.root || path };
    info.classList.add("hidden");
    renderApkReport();
    applyViewText();
    api("/api/recent", { path }).then(r => { if (r && r.ok) { RECENT = r.recent; renderRecent(); } });
  }, wait);
}

function renderApkReport() {
  if (!APK_REPORT) return;
  const a = APK_REPORT.apk || {};
  const r = APK_REPORT.report || { entries: [], warnings: [] };
  const statsHtml =
    `<div class="stat"><b>${fmtSize(a.apk_size)}</b><span>${t("apk_stat_size")}</span></div>` +
    `<div class="stat"><b>${a.optimizable != null ? a.optimizable : (r.entries || []).length}</b><span>${t("apk_stat_optimizable")}</span></div>` +
    `<div class="stat big"><b>-${fmtSize(a.est_saving)}</b><span>${t("apk_stat_est")}</span></div>` +
    `<div class="stat"><b style="color:var(--accent-ink)">-${fmtSize(a.est_saving_remap)}</b><span>${t("apk_stat_est_remap")}</span></div>`;
  let extraWarn = "";
  if (a.signed === false) extraWarn += `<div class="box warn">${t("apk_signed_warn")}</div>`;
  if (a.has_renpy_layout === false) extraWarn += `<div class="box err">${t("apk_not_renpy")}</div>`;
  let warns = (r.warnings || []).slice();
  if (a.signed === false) warns = warns.filter(w => !w.includes("未签名"));
  if (a.has_renpy_layout === false) warns = warns.filter(w => !w.includes("x-game"));
  const report = Object.assign({}, r, { warnings: warns });
  renderReport(report, "apk", {
    card: "apkreportcard", stats: "apkreportstats", table: "apkreporttable",
    warn: "apkreportwarn", count: "apkreportcount", actions: "apkreportactions",
    statsHtml, extraWarn,
  });
  const meta = document.getElementById("apkreportmeta");
  if (meta) {
    meta.textContent = tf("apk_stat_meta", {
      entries: a.total_entries != null ? a.total_entries : "—",
      scripts: a.script_count != null ? a.script_count : "—",
    });
  }
}

/* ===================== 一级任务历史视图 ===================== */
function historyStatus(job) {
  const states = t("hist_states") || {};
  return states[job.status] || job.status || states.unknown || "—";
}
function historyKind(k) { const d = t("q_kinds"); return (d && d[k]) || k || "—"; }
function historyTime(ts) {
  if (!ts) return "";
  const dt = new Date(ts * 1000);
  if (isNaN(dt.getTime())) return "";
  const locale = ({ zh: "zh-CN", pt: "pt-BR" })[LANG] || LANG;
  try { return dt.toLocaleString(locale); } catch (e) { return dt.toLocaleString(); }
}
function jobSummary(job) { return (job && typeof job.summary === "object" && job.summary) || {}; }
function jobSaved(job) {
  const s = jobSummary(job);
  for (const v of [s.saved_bytes, s.optimize && s.optimize.saved_bytes, s.apk && s.apk.saved_bytes]) {
    if (typeof v === "number" && isFinite(v)) return v;
  }
  return null;
}
function jobArtifact(job) {
  const s = jobSummary(job);
  for (const c of [s.output, s.archive_output, s.artifact, s.working_dir, s.output_dir, s.keystore,
                   s.package && s.package.destination, s.optimize && s.optimize.working_dir]) {
    if (typeof c === "string" && c.trim()) return c.trim();
  }
  return "";
}
function looksLikeFile(p) { return isApkName(p) || isArchiveName(p) || /\.[A-Za-z0-9]{1,8}$/.test(p); }
function historyTitle(job) {
  const s = jobSummary(job);
  return job.title || s.title || s.path || s.input || t("hist_untitled");
}

function setHistFilter(f) {
  HIST_FILTER = f;
  document.querySelectorAll("#histfilterchips .chip-btn").forEach(b =>
    b.classList.toggle("on", b.getAttribute("data-hfilt") === f));
  renderHistory();
}

// 历史只回填已记录的基础选项，不能从档位推断重映射、视频、覆盖或隔离等操作。
function restoreSetup(setup) {
  const q = { conservative: 95, balanced: 85, aggressive: 70 }[setup.preset];
  if (!Number.isInteger(q)) return;
  const dim = Number.isInteger(setup.max_image_dim) && setup.max_image_dim > 0 ? setup.max_image_dim : 0;
  if (setup.mode === "apk") {
    document.getElementById("apk_preset").value = setup.preset;
    document.getElementById("apk_max_dim").value = dim;
    return;
  }
  document.getElementById("preset").value = setup.preset;
  document.getElementById("opt_quality").value = q;
  document.getElementById("opt_q_val").textContent = q;
  setMaxDimQuick(dim, true);
  markCustomModified();
}

function reloadHistoryJob(id) {
  const job = (HISTORY || []).find(j => j.id === id);
  if (!job) return;
  const setup = jobSummary(job);
  const inputPath = setup.input_path;
  if (!inputPath) return;
  if (JOB_RUNNING) { toast(t("st_running")); return; }
  if (job.kind === "slimapk" || setup.mode === "apk" || isApkName(inputPath)) {
    selectApk(inputPath);
    for (const id of ["apk_remap", "apk_quant", "apk_videos", "apk_av1"]) {
      document.getElementById(id).checked = false;
    }
    document.getElementById("apk_av1").disabled = true;
    restoreSetup({preset: "conservative", ...setup, mode: "apk"});
  } else if (job.kind === "slimfont") {
    go("font");
    document.getElementById("fs_font").value = inputPath;
  } else {
    go("project");
    document.getElementById("path").value = inputPath;
    pathChanged();
    PENDING_SETUP = setup;
    if (job.kind === "optimize" || job.kind === "full") setDeliveryOnly(job.kind === "optimize");
    probeAndRoute(inputPath);
  }
  toast(t("hist_reloaded"));
}

async function loadHistory() {
  const state = document.getElementById("histstate");
  const list = document.getElementById("histlist");
  if (state && !HISTORY) state.textContent = t("hist_loading");
  const d = await api("/api/history?limit=20", undefined, "GET");
  if (!d || d.ok !== true || !Array.isArray(d.jobs)) {
    HISTORY = [];
    const reason = apiErr(d, "");
    if (state) state.textContent = (!d || d.ok === undefined) ? reason : (reason ? t("hist_fail") + " " + reason : t("hist_fail"));
    if (list) list.innerHTML = "";
    return;
  }
  HISTORY = d.jobs;
  const navCnt = document.getElementById("histnavcount");
  if (navCnt) {
    navCnt.textContent = String(HISTORY.length);
    navCnt.classList.toggle("hidden", !HISTORY.length);
  }
  renderHistory();
}

function renderHistory() {
  const state = document.getElementById("histstate");
  const list = document.getElementById("histlist");
  const totEl = document.getElementById("histtotalsaved");
  if (!state || !list) return;
  const allJobs = HISTORY || [];
  const totalSaved = allJobs.reduce((acc, j) => acc + Math.max(0, jobSaved(j) || 0), 0);
  if (totEl) totEl.textContent = totalSaved > 0 ? fmtSize(totalSaved) : "0 KB";

  const jobs = allJobs.filter(j => {
    const st = String(j.status || "");
    if (HIST_FILTER === "done") return st === "done";
    if (HIST_FILTER === "fail") return st === "error" || st === "interrupted" || st === "canceled";
    return true;
  });
  if (!jobs.length) {
    state.textContent = t("hist_empty");
    list.innerHTML = "";
    return;
  }
  state.textContent = "";
  list.replaceChildren(...jobs.map(job => {
    const status = String(job.status || "unknown");
    const saved = jobSaved(job);
    const artifact = jobArtifact(job);
    const s = jobSummary(job);
    const inputPath = typeof s.input_path === "string" ? s.input_path : "";
    let err = "";
    if (job.error) {
      err = trError({ code: job.error_code, params: job.error_params,
                      message: String(job.error).split("\n")[0] });
    }
    const sub = [];
    if (inputPath) sub.push(middleTruncate(inputPath, 54));
    if (s.lint_ok === true) sub.push("Lint ✓");
    const dotColor = status === "done" ? "var(--ok)" : (status === "running" || status === "queued" ? "var(--warn)" : "var(--err)");
    const actions = uiNode("div", "hist-actions");
    if (artifact) {
      actions.append(pathActionGroup([{kind: looksLikeFile(artifact) ? "file" : "dir",
        path: artifact, label: t("hist_locate")}]));
    }
    if (inputPath) {
      const reload = uiNode("button", "btn subtle small", t("hist_reload"));
      reload.dataset.reloadId = job.id;
      actions.append(reload);
    }
    const dot = uiNode("span", "dot");
    dot.style.background = dotColor;
    const head = uiNode("div", "hist-head", uiNode("span", "hist-title", historyTitle(job)),
      uiNode("span", "hist-badge st-" + status, historyStatus(job)),
      uiNode("span", "pill neutral", historyKind(job.kind)));
    if (saved > 0) head.append(uiNode("span", "pill ok tnum", tf("hist_saved", {s: fmtSize(saved)})));
    const main = uiNode("div", "hist-main", head);
    if (sub.length) main.append(uiNode("div", "hist-sub", sub.join(" · ")));
    if (err) main.append(uiNode("div", "hist-sub hist-error", err.length > 160 ? err.slice(0, 157) + "…" : err));
    const row = uiNode("div", "histrow", dot, main,
      uiNode("span", "hist-time", historyTime(job.finished || job.created)), actions);
    row.setAttribute("role", "listitem");
    return row;
  }));
}

async function clearHistory() {
  const okay = await confirmDanger({
    title: t("hist_clear_title"),
    message: t("hist_clear_msg"),
    confirmText: t("hist_clear_ok"),
  });
  if (!okay) return;
  const d = await api("/api/history", undefined, "DELETE");
  if (!d || d.ok !== true) { toast(apiErr(d, t("hist_fail"))); return; }
  HISTORY = [];
  const navCnt = document.getElementById("histnavcount");
  if (navCnt) navCnt.classList.add("hidden");
  renderHistory();
  const state = document.getElementById("histstate");
  if (state) state.textContent = tf("hist_cleared", { n: d.cleared != null ? d.cleared : 0 });
}

/* ===================== SDK 设置 / 危险确认弹窗 / 退出 ===================== */
async function saveSdk() {
  const d = await api("/api/sdk", { sdk_path: document.getElementById("sdkpath").value.trim() });
  const msg = document.getElementById("sdkmsg");
  msg.textContent = d.ok ? t("saved") : d.error;
  msg.style.color = d.ok ? "var(--ok-ink)" : "var(--err-ink)";
  if (d.ok) loadEnv();
}

function confirmDanger(opts) {
  return new Promise(resolve => {
    const root = document.getElementById("modalroot");
    if (!root) { resolve(false); return; }
    MODAL.lastFocus = document.activeElement;
    MODAL.resolve = resolve;
    document.getElementById("modaltitle").textContent = (opts && opts.title) || "";
    document.getElementById("modalmsg").textContent = (opts && opts.message) || "";
    document.getElementById("modalconfirm").textContent = (opts && opts.confirmText) || t("confirm");
    document.getElementById("modalcancel").textContent = t("btn_cancel");
    root.classList.remove("hidden");
    root.setAttribute("aria-hidden", "false");
    document.getElementById("modalcancel").focus();
  });
}

function closeModal(result) {
  const root = document.getElementById("modalroot");
  if (!root || root.classList.contains("hidden")) return;
  root.classList.add("hidden");
  root.setAttribute("aria-hidden", "true");
  const resolve = MODAL.resolve;
  MODAL.resolve = null;
  const last = MODAL.lastFocus;
  MODAL.lastFocus = null;
  if (resolve) resolve(!!result);
  if (last && typeof last.focus === "function") { try { last.focus(); } catch (e) {} }
}

async function shutdownTool() {
  const okay = await confirmDanger({
    title: t("quit"),
    message: t("quit_confirm"),
    confirmText: t("quit"),
  });
  if (!okay) return;
  document.getElementById("runstate").textContent = t("quit_ing");
  try {
    await api("/api/shutdown", {});
    document.getElementById("runstate").textContent = t("quit_done");
  } catch (e) {
    document.getElementById("runstate").textContent = t("quit_sent");
  }
}

/* ===================== RPA 封包箱（可排序 + 仅选可见 + 独立打包弹窗） ===================== */
function openPackRpaModal() {
  const m = document.getElementById("packrpamodal");
  if (m) { m.classList.remove("hidden"); m.setAttribute("aria-hidden", "false"); }
}
function closePackRpaModal() {
  const m = document.getElementById("packrpamodal");
  if (m) { m.classList.add("hidden"); m.setAttribute("aria-hidden", "true"); }
}

function rpaVisibleEntries() {
  if (!RPA_ARCHIVE || !Array.isArray(RPA_ARCHIVE.entries)) return [];
  const q = ((document.getElementById("rpasearch") || {}).value || "").trim().toLowerCase();
  const list = RPA_ARCHIVE.entries.filter(e => {
    if (RPA_KIND_FILTER === "dup") { if (!e.duplicate) return false; }
    else if (RPA_KIND_FILTER !== "all" && e.kind !== RPA_KIND_FILTER) return false;
    if (q && !String(e.name || "").toLowerCase().includes(q)) return false;
    return true;
  });
  list.sort((a, b) => {
    const diff = RPA_SORT_BY === "size"
      ? (Number(a.size || 0) - Number(b.size || 0))
      : String(a.name || "").localeCompare(String(b.name || ""));
    return RPA_SORT_DESC ? -diff : diff;
  });
  return list;
}

function toggleRpaSort(col) {
  if (RPA_SORT_BY === col) RPA_SORT_DESC = !RPA_SORT_DESC;
  else { RPA_SORT_BY = col; RPA_SORT_DESC = (col === "size"); }
  renderRpaTable();
}

function resetRpa() {
  RPA_GEN++;
  RPA_ARCHIVE = null;
  RPA_ACTIVE_ENTRY = null;
  RPA_SELECTED.clear();
  document.getElementById("rpabody").classList.add("hidden");
  document.getElementById("rpainspectbtn").disabled = false;
  document.getElementById("rpaactionres").innerHTML = "";
  applyViewText();
}

async function inspectRpa() {
  resetRpa();
  const gen = RPA_GEN;
  const path = (document.getElementById("rpa_path") || {}).value.trim();
  if (!path) { toast(t("rpa_need_path")); return; }
  const btn = document.getElementById("rpainspectbtn");
  if (btn) btn.disabled = true;
  const resBox = document.getElementById("rpaactionres");
  if (resBox) resBox.innerHTML = "";
  const d = await api("/api/rpa/inspect", { path });
  if (gen !== RPA_GEN) return;
  if (btn) btn.disabled = false;
  if (!d || !d.ok || !d.archive) {
    if (resBox) resBox.innerHTML = `<div class="box err">${esc(apiErr(d))}</div>`;
    return;
  }
  RPA_ARCHIVE = d.archive;
  RPA_SELECTED = new Set();
  RPA_ACTIVE_ENTRY = null;
  document.getElementById("rpabody").classList.remove("hidden");
  document.getElementById("rpadedupbtn").classList.toggle("hidden", !(RPA_ARCHIVE.dedup_potential_bytes > 0));
  const pv = document.getElementById("rpapreview");
  if (pv) pv.innerHTML = `<div class="note">${esc(t("rpa_preview_hint"))}</div>`;
  renderRpaView();
  applyViewText();
}

function renderRpaView() {
  if (!RPA_ARCHIVE) return;
  const arc = RPA_ARCHIVE;
  const dedupVal = (arc.dedup_potential_bytes || 0) > 0
    ? fmtSize(arc.dedup_potential_bytes)
    : ((arc.already_deduped_bytes || 0) > 0 ? fmtSize(arc.already_deduped_bytes) : "0 KB");
  const stat = (value, key, big = false) => uiNode("div", big ? "stat big" : "stat",
    uiNode("b", "", value), uiNode("span", "", t(key)));
  document.getElementById("rpastats").replaceChildren(
    stat(arc.total_files, "rpa_stat_files"),
    stat(fmtSize(arc.archive_size), "rpa_stat_arc"),
    stat(fmtSize(arc.total_bytes), "rpa_stat_raw"),
    stat(dedupVal, "rpa_stat_dedup", arc.dedup_potential_bytes > 0));

  const bk = arc.by_kind || {};
  const segs = [
    ["image", "bar-seg-img", t("filter_img")],
    ["audio", "bar-seg-aud", t("filter_aud")],
    ["video", "bar-seg-vid", t("filter_vid")],
    ["font", "bar-seg-fnt", t("filter_fnt")],
    ["script", "bar-seg-img", t("filter_script")],
    ["other", "bar-seg-oth", t("filter_other")],
  ].map(([k, cls, label]) => ({
    cls, label, val: (bk[k] && bk[k].bytes) || 0, count: (bk[k] && bk[k].count) || 0,
  })).filter(s => s.val > 0);
  const totB = segs.reduce((acc, s) => acc + s.val, 0);
  const barEl = document.getElementById("rpabar");
  if (barEl) {
    barEl.innerHTML = totB > 0
      ? `<div class="bar-stack">` +
        segs.map(s => `<span class="${s.cls}" style="width:${(s.val / totB * 100).toFixed(1)}%" title="${esc(s.label)}: ${esc(fmtSize(s.val))}"></span>`).join("") +
        `</div><div class="bar-legend" style="margin-bottom:8px">` +
        segs.map(s => `<span class="bar-legend-item"><i class="bar-dot ${s.cls}"></i>${esc(s.label)} ${s.count} (${esc(fmtSize(s.val))})</span>`).join("") +
        `</div>`
      : "";
  }
  renderRpaTable();
}

function renderRpaTable() {
  if (!RPA_ARCHIVE) return;
  const rows = rpaVisibleEntries().slice(0, RPA_ROW_LIMIT);
  const countEl = document.getElementById("rpacount");
  if (countEl) {
    countEl.textContent = RPA_ARCHIVE.truncated
      ? tf("rpa_truncated_hint", { n: RPA_ARCHIVE.total_files })
      : `${rows.length} / ${RPA_ARCHIVE.total_files}`;
  }
  const allVisChecked = rows.length > 0 && rows.every(e => RPA_SELECTED.has(e.name));
  const sizeArrow = RPA_SORT_BY === "size" ? (RPA_SORT_DESC ? " ▾" : " ▴") : "";
  const nameArrow = RPA_SORT_BY === "name" ? (RPA_SORT_DESC ? " ▾" : " ▴") : "";
  const kindLabel = k => t({
    image: "filter_img", audio: "filter_aud", video: "filter_vid",
    font: "filter_fnt", script: "filter_script", other: "filter_other",
  }[k] || "filter_other");

  let html = `<tr><th style="width:32px"><input type="checkbox" class="warm-check" id="rpachkall"${allVisChecked ? " checked" : ""}></th>` +
    `<th style="width:66px">${esc(t("th_kind"))}</th>` +
    `<th class="sortable" data-rpasort="name">${esc(t("th_file"))}${nameArrow}</th>` +
    `<th class="num sortable" style="width:94px" data-rpasort="size">${esc(t("th_size"))}${sizeArrow}</th></tr>`;
  for (const e of rows) {
    const chk = RPA_SELECTED.has(e.name) ? " checked" : "";
    const selCls = RPA_ACTIVE_ENTRY === e.name ? ' class="sel"' : "";
    const badge = e.duplicate
      ? `<span class="dup-pill">${esc(t("rpa_dup_badge"))}</span>`
      : (e.shared ? `<span class="dup-pill shared">${esc(t("rpa_shared_badge"))}</span>` : "");
    html += `<tr${selCls} data-rpa-entry="${esc(e.name)}">` +
      `<td><input type="checkbox" class="rpachk" data-rpa-chk="${esc(e.name)}"${chk}></td>` +
      `<td><span class="badge${e.kind === "audio" ? " plain" : ""}">${esc(kindLabel(e.kind))}</span></td>` +
      `<td class="mono" style="word-break:break-all">${esc(e.name)}${badge}</td>` +
      `<td class="num">${fmtSize(e.size)}</td></tr>`;
  }
  document.getElementById("rpatable").innerHTML = html;
  const selInfo = document.getElementById("rpaselinfo");
  const selBtn = document.getElementById("rpaextselbtn");
  if (selInfo) selInfo.textContent = `${RPA_SELECTED.size} / ${RPA_ARCHIVE.total_files}`;
  if (selBtn) selBtn.disabled = RPA_SELECTED.size === 0;
}

function updateRpaSelectionUI() {
  if (!RPA_ARCHIVE) return;
  const selInfo = document.getElementById("rpaselinfo");
  const selBtn = document.getElementById("rpaextselbtn");
  if (selInfo) selInfo.textContent = `${RPA_SELECTED.size} / ${RPA_ARCHIVE.total_files}`;
  if (selBtn) selBtn.disabled = RPA_SELECTED.size === 0;
  const chkAll = document.getElementById("rpachkall");
  if (chkAll) {
    const rows = rpaVisibleEntries().slice(0, RPA_ROW_LIMIT);
    chkAll.checked = rows.length > 0 && rows.every(e => RPA_SELECTED.has(e.name));
  }
}

function rpaSelectVisible(selectAll) {
  for (const e of rpaVisibleEntries().slice(0, RPA_ROW_LIMIT)) {
    if (selectAll) RPA_SELECTED.add(e.name);
    else RPA_SELECTED.delete(e.name);
  }
  renderRpaTable();
}

async function extractSingleRpaEntry(name) {
  if (!RPA_ARCHIVE || !name) return;
  const dest = (document.getElementById("rpa_dest") || {}).value.trim() || null;
  const d = await api("/api/rpa/extract", { path: RPA_ARCHIVE.path, dest, entries: [name] });
  const box = document.getElementById("rpaactionres");
  if (!d || !d.ok || !d.result) {
    if (box) box.innerHTML = `<div class="box err">${esc(apiErr(d))}</div>`;
    return;
  }
  const r = d.result;
  if (box) {
    showMessage(box, "ok", tf("rpa_extract_done", { n: r.extracted, s: fmtSize(r.total_bytes), dir: r.output_dir }));
    box.append(pathActionGroup([{ kind: "dir", path: r.output_dir }, { kind: "copy", path: r.output_dir }]));
  }
}

async function previewRpaEntry(name) {
  if (!RPA_ARCHIVE || !name) return;
  RPA_ACTIVE_ENTRY = name;
  const rpaTable = document.getElementById("rpatable");
  if (rpaTable && typeof rpaTable.querySelectorAll === "function") {
    rpaTable.querySelectorAll("tr[data-rpa-entry]").forEach(tr => {
      tr.classList.toggle("sel", tr.getAttribute("data-rpa-entry") === name);
    });
  } else {
    renderRpaTable();
  }
  const pv = document.getElementById("rpapreview");
  if (pv) pv.innerHTML = `<div class="note">${esc(t("prev_loading"))}</div>`;
  const archive = RPA_ARCHIVE;
  const d = await api("/api/rpa/preview", { path: archive.path, entry: name });
  if (archive !== RPA_ARCHIVE || name !== RPA_ACTIVE_ENTRY) return;
  if (!d || !d.ok || !d.preview) {
    if (pv) pv.innerHTML = `<div class="box err">${esc(apiErr(d))}</div>`;
    return;
  }
  const p = d.preview;
  let html = `<div style="display:flex;justify-content:space-between;gap:8px;align-items:baseline">` +
    `<b class="mono" style="font-size:12.5px;word-break:break-all">${esc(p.name)}</b>` +
    `<span class="note tnum" style="white-space:nowrap">${fmtSize(p.size)}${p.width && p.height ? ` · ${p.width}×${p.height}` : ""}</span></div>`;
  if (p.kind === "image" && p.data_uri) {
    html += `<img class="rpa-preview-img" src="${p.data_uri}" alt="${esc(p.name)}">`;
    if (/\.(png|jpe?g|webp)$/i.test(p.name)) {
      html += `<div class="row" style="margin-top:auto"><button type="button" class="btn soft-primary small" style="flex:1" ` +
        `data-preview-path="${esc(RPA_ARCHIVE.path)}" data-preview-rpa="${esc(p.name)}">${esc(t("btn_try_cmp_short"))}</button>` +
        `<button type="button" class="btn ghost small" data-rpa-extract-one="${esc(p.name)}">${esc(t("rpa_extract_one"))}</button></div>`;
    }
  } else if (p.kind === "text") {
    html += `<pre class="rpa-preview-text">${esc(p.text || "")}</pre>` +
      (p.truncated ? `<div class="note">${esc(t("rpa_preview_trunc"))}</div>` : "") +
      `<div class="row" style="margin-top:auto"><button type="button" class="btn ghost small" data-rpa-extract-one="${esc(p.name)}">${esc(t("rpa_extract_one"))}</button></div>`;
  } else if (p.kind === "too_large") {
    html += `<div class="box warn">${esc(tf("rpa_preview_large", { size: fmtSize(p.size) }))}</div>` +
      `<div class="row" style="margin-top:auto"><button type="button" class="btn soft-primary small" ` +
      `data-preview-path="${esc(RPA_ARCHIVE.path)}" data-preview-rpa="${esc(p.name)}">${esc(t("btn_try_cmp_short"))}</button>` +
      `<button type="button" class="btn ghost small" data-rpa-extract-one="${esc(p.name)}">${esc(t("rpa_extract_one"))}</button></div>`;
  } else {
    html += `<div class="note">${esc(tf("rpa_preview_bin", { ext: p.ext || "?", size: fmtSize(p.size) }))}</div>` +
      `<div class="row" style="margin-top:auto"><button type="button" class="btn ghost small" data-rpa-extract-one="${esc(p.name)}">${esc(t("rpa_extract_one"))}</button></div>`;
  }
  if (pv) pv.innerHTML = html;
}

async function extractRpa(selectedOnly) {
  const path = (document.getElementById("rpa_path") || {}).value.trim();
  if (!path) { toast(t("rpa_need_path")); return; }
  const dest = (document.getElementById("rpa_dest") || {}).value.trim() || null;
  const entries = selectedOnly ? Array.from(RPA_SELECTED) : null;
  if (selectedOnly && (!entries || !entries.length)) { toast(t("rpa_sel_all")); return; }
  const d = await api("/api/rpa/extract", { path, dest, entries });
  const box = document.getElementById("rpaactionres");
  if (!d || !d.ok || !d.result) {
    if (box) box.innerHTML = `<div class="box err">${esc(apiErr(d))}</div>`;
    return;
  }
  const r = d.result;
  if (box) {
    showMessage(box, "ok", tf("rpa_extract_done", { n: r.extracted, s: fmtSize(r.total_bytes), dir: r.output_dir }));
    box.append(pathActionGroup([{ kind: "dir", path: r.output_dir }, { kind: "copy", path: r.output_dir }]));
  }
}

async function dedupRpa() {
  const path = (document.getElementById("rpa_path") || {}).value.trim();
  if (!path) { toast(t("rpa_need_path")); return; }
  const btn = document.getElementById("rpadedupbtn");
  if (btn) btn.disabled = true;
  const d = await api("/api/rpa/dedup", { path });
  if (btn) btn.disabled = false;
  const box = document.getElementById("rpaactionres");
  if (!d || !d.ok || !d.result) {
    if (box) box.innerHTML = `<div class="box err">${esc(apiErr(d))}</div>`;
    return;
  }
  const r = d.result;
  if (box) {
    showMessage(box, "ok", tf("rpa_dedup_done", {
      old: fmtSize(r.old_size), neu: fmtSize(r.new_size), s: fmtSize(r.saved_bytes),
    }), r.output);
    box.append(pathActionGroup([{ kind: "file", path: r.output, label: t("locate_output") }, { kind: "copy", path: r.output }]));
  }
}

async function packRpa() {
  const src = (document.getElementById("rpa_pack_src") || {}).value.trim();
  if (!src) { toast(t("rpa_need_src")); return; }
  const dest = (document.getElementById("rpa_pack_dest") || {}).value.trim() || null;
  const dedup = !!(document.getElementById("rpa_pack_dedup") || {}).checked;
  const btn = document.getElementById("rpapackbtn");
  if (btn) btn.disabled = true;
  const d = await api("/api/rpa/pack", { src, dest, dedup });
  if (btn) btn.disabled = false;
  const box = document.getElementById("rpapackres");
  if (!d || !d.ok || !d.result) {
    if (box) box.innerHTML = `<div class="box err">${esc(apiErr(d))}</div>`;
    return;
  }
  const r = d.result;
  if (box) {
    showMessage(box, "ok", tf("rpa_pack_done", {
      n: r.total_files, raw: fmtSize(r.total_bytes), arc: fmtSize(r.archive_bytes), dedup: fmtSize(r.dedup_saved_bytes),
    }), r.output);
    box.append(pathActionGroup([{ kind: "file", path: r.output, label: t("locate_output") }, { kind: "copy", path: r.output }]));
  }
}

/* ===================== 旗舰画质试压对比弹窗（200% 零错位平移 + 一键回写策略） ===================== */
function applyCmpTransform() {
  const tr = `translate(${CMP_PAN_X}px, ${CMP_PAN_Y}px) scale(${CMP_ZOOM})`;
  const b = document.getElementById("prevbeforeimg");
  const a = document.getElementById("prevafterimg");
  if (b) b.style.transform = tr;
  if (a) a.style.transform = tr;
}

function setCmpSplit(pct) {
  CMP_SPLIT = Math.max(2, Math.min(98, pct));
  const st = document.getElementById("cmpstage");
  if (st) st.style.setProperty("--split", CMP_SPLIT + "%");
  const sl = document.getElementById("prevslider");
  if (sl) sl.value = Math.round(CMP_SPLIT);
}

function toggleCmpZoom() {
  CMP_ZOOM = CMP_ZOOM > 1 ? 1 : 2;
  if (CMP_ZOOM === 1) { CMP_PAN_X = 0; CMP_PAN_Y = 0; }
  const st = document.getElementById("cmpstage");
  if (st) st.classList.toggle("zoomed", CMP_ZOOM > 1);
  const txt = document.getElementById("cmpzoomtxt");
  if (txt) txt.textContent = t(CMP_ZOOM > 1 ? "cmp_zoom_out" : "cmp_zoom_in");
  applyCmpTransform();
}

function setCmpFormat(fmt) {
  if (!PREV_CTX) return;
  const { png, webp, plan } = PREV_CTX;
  if ((fmt === "quant" && !png) || (fmt === "webp" && webp)) fmt = "original";
  CMP_FMT = fmt;
  document.querySelectorAll("#cmpfmtseg button").forEach(b => {
    const f = b.getAttribute("data-cfmt");
    b.classList.toggle("hidden", (f === "quant" && !png) || (f === "webp" && webp));
    b.classList.toggle("on", f === fmt);
  });
  document.getElementById("cmpremapwarn").classList.toggle("hidden",
    !(plan && plan.mode === "dist" && fmt === "webp"));
  const wEl = document.getElementById("prev_webp");
  const pEl = document.getElementById("prev_quant");
  if (wEl) wEl.checked = (fmt === "webp");
  if (pEl) pEl.checked = (fmt === "quant");
  const qEl = document.getElementById("prev_q");
  const qWrap = document.getElementById("prevqwrap");
  const adjustable = !png || fmt === "webp";
  if (qEl) qEl.disabled = !adjustable;
  if (qWrap) qWrap.style.opacity = adjustable ? "1" : ".48";
  refreshImagePreview();
}

function setCmpQQuick(val) {
  const qEl = document.getElementById("prev_q");
  if (!qEl || qEl.disabled) return;
  qEl.value = val;
  document.getElementById("prevqval").textContent = val;
  refreshImagePreview();
}

function setCmpDimQuick(dim) {
  const dEl = document.getElementById("prev_dim");
  if (dEl) dEl.value = String(dim);
  document.querySelectorAll("#cmpdimseg button").forEach(b =>
    b.classList.toggle("on", Number(b.getAttribute("data-cdim")) === Number(dim)));
  refreshImagePreview();
}

function openImagePreview(path, rpaEntry) {
  const modal = document.getElementById("previewmodal");
  if (!modal || !path) return;
  const name = rpaEntry || path;
  const plan = VIEW === "project" && WB_STAGE === 2 ? REPORT : null;
  PREV_CTX = { path, rpaEntry: rpaEntry || null, plan, png: /\.png$/i.test(name), webp: /\.webp$/i.test(name) };
  document.getElementById("cmpapplybtn").classList.toggle("hidden", !plan);
  for (const id of ["prevbeforeimg", "prevafterimg"]) document.getElementById(id).removeAttribute("src");
  document.getElementById("prevleftbadge").textContent = t("prev_before");
  document.getElementById("prevrightbadge").textContent = t("prev_after");
  document.getElementById("prevtitle").textContent = rpaEntry || path.split(/[\\/]/).pop() || t("prev_title");
  const qEl = document.getElementById("prev_q");
  const curQ = Number((document.getElementById("opt_quality") || {}).value || 85);
  if (qEl) { qEl.value = curQ; document.getElementById("prevqval").textContent = curQ; }
  CMP_ZOOM = 1; CMP_PAN_X = 0; CMP_PAN_Y = 0;
  const st = document.getElementById("cmpstage");
  if (st) st.classList.remove("zoomed", "panning", "splitting");
  const zt = document.getElementById("cmpzoomtxt");
  if (zt) zt.textContent = t("cmp_zoom_in");
  const hint = document.getElementById("cmphintbar");
  if (hint) hint.classList.remove("faded");
  setCmpSplit(50);
  applyCmpTransform();
  const curDim = Number((document.getElementById("opt_max_dim") || {}).value || 0);
  const customDim = document.getElementById("cmpcustomdim");
  customDim.classList.toggle("hidden", [0, 1920, 1280].includes(curDim));
  customDim.textContent = customDim.value = String(curDim);
  customDim.setAttribute("data-cdim", String(curDim));
  document.getElementById("prevcustomdim").value = String(curDim);
  document.getElementById("prev_dim").value = String(curDim);
  document.querySelectorAll("#cmpdimseg button").forEach(b =>
    b.classList.toggle("on", Number(b.getAttribute("data-cdim")) === curDim));
  const convert = document.getElementById(MODE === "project" ? "convert_webp" : "opt_remap").checked;
  const quant = PREV_CTX.png && document.getElementById("opt_quant").checked;

  modal.classList.remove("hidden");
  modal.setAttribute("aria-hidden", "false");
  if (st) st.focus();
  setCmpFormat(quant ? "quant" : (convert ? "webp" : "original"));
}

function closePreviewModal() {
  const modal = document.getElementById("previewmodal");
  if (!modal) return;
  modal.classList.add("hidden");
  modal.setAttribute("aria-hidden", "true");
  clearTimeout(PREV_TIMER);
  PREV_REQ_GEN++;
  PREV_CTX = null;
}

function scheduleImagePreview() {
  clearTimeout(PREV_TIMER);
  PREV_REQ_GEN++;
  document.getElementById("cmpapplybtn").disabled = true;
  PREV_TIMER = setTimeout(refreshImagePreview, 180);
}

async function refreshImagePreview() {
  if (!PREV_CTX) return;
  clearTimeout(PREV_TIMER);
  document.getElementById("cmpapplybtn").disabled = true;
  const gen = ++PREV_REQ_GEN;
  const meta = document.getElementById("prevmeta");
  if (meta) meta.innerHTML = `<span class="note">${esc(t("prev_loading"))}</span>`;
  const body = {
    path: PREV_CTX.path,
    rpa_entry: PREV_CTX.rpaEntry || null,
    quality: Number((document.getElementById("prev_q") || {}).value || 85),
    convert_webp: !!(document.getElementById("prev_webp") || {}).checked,
    max_image_dim: Number((document.getElementById("prev_dim") || {}).value || 0),
    png_quant: !!(document.getElementById("prev_quant") || {}).checked,
  };
  const d = await api("/api/preview-image", body);
  if (gen !== PREV_REQ_GEN || !PREV_CTX) return;
  if (!d || !d.ok || !d.preview) {
    if (meta) meta.innerHTML = `<span style="color:var(--err-ink)">${esc(apiErr(d))}</span>`;
    return;
  }
  const p = d.preview;
  document.getElementById("cmpapplybtn").disabled = false;
  document.getElementById("prevbeforeimg").src = p.before_b64;
  document.getElementById("prevafterimg").src = p.after_b64;
  const lb = document.getElementById("prevleftbadge");
  const rb = document.getElementById("prevrightbadge");
  if (lb) lb.textContent = `${t("prev_before")} · ${fmtSize(p.before_size)}`;
  if (rb) rb.textContent = `${p.out_format} · ${fmtSize(p.after_size)} (-${p.saved_pct}%)`;

  const cls = p.psnr >= 38 ? "good" : (p.psnr >= 34 ? "mid" : "low");
  const verdict = t(cls === "good" ? "cmp_verdict_good" : (cls === "mid" ? "cmp_verdict_mid" : "cmp_verdict_low"));
  const dims = `${p.before_dim[0]}×${p.before_dim[1]}` +
    ((p.before_dim[0] !== p.after_dim[0] || p.before_dim[1] !== p.after_dim[1])
      ? ` → ${p.after_dim[0]}×${p.after_dim[1]}` : "");
  let html = `<b>${fmtSize(p.before_size)} → ${fmtSize(p.after_size)}</b>` +
    `<span class="pill ok">-${p.saved_pct}%</span>` +
    `<span class="badge">${esc(p.out_format)} · ${esc(dims)}</span>` +
    `<span class="psnr-badge ${cls}" title="${esc(tf("prev_psnr", { db: p.psnr }))}">${esc(verdict)}</span>` +
    `<span class="note">${esc(tf("prev_psnr", { db: p.psnr }))}</span>`;
  if (p.kept_original) html += `<span class="pill warn">${esc(t("prev_kept"))}</span>`;
  if (meta) meta.innerHTML = html;
}

function applyPreviewToStrategy() {
  if (!REPORT || PREV_CTX?.plan !== REPORT || document.getElementById("cmpapplybtn").disabled) return;
  document.getElementById("do_images").checked = true;
  const q = Number((document.getElementById("prev_q") || {}).value || 85);
  const dim = Number((document.getElementById("prev_dim") || {}).value || 0);
  if (!document.getElementById("prev_q").disabled) {
    document.getElementById("opt_quality").value = q;
    document.getElementById("opt_q_val").textContent = q;
    IMAGE_QUALITY_OVERRIDE = q;
  }
  setMaxDimQuick(dim, true);
  // WebP 原图只调画质，不改变其余 PNG/JPEG 的转码策略。
  if (!PREV_CTX.webp) {
    if (PREV_CTX.png) document.getElementById("opt_quant").checked = CMP_FMT === "quant";
    document.getElementById(MODE === "project" ? "convert_webp" : "opt_remap").checked = CMP_FMT === "webp";
  }
  markCustomModified();
  closePreviewModal();
  toast(tf("cmp_applied", { q }));
}

/* ===================== 渐进式披露（标准 / 专家） ===================== */
function applyUiMode(mode) {
  const m = mode === "expert" ? "expert" : "simple";
  try { localStorage.setItem("rps-ui-mode", m); } catch (_) {}
  document.body.classList.toggle("ui-simple", m === "simple");
  const bs = document.getElementById("uimode_simple");
  const be = document.getElementById("uimode_expert");
  if (bs) bs.classList.toggle("on", m === "simple");
  if (be) be.classList.toggle("on", m === "expert");
  const expCol = document.getElementById("expertcollapse");
  if (expCol) expCol.classList.toggle("open", m === "expert");
  const stdHint = document.getElementById("stdexperthint");
  if (stdHint) stdHint.classList.toggle("hidden", m === "expert");
  const apkAdv = document.getElementById("apkadvgroup");
  if (apkAdv) apkAdv.open = (m === "expert");
}
function toggleUiMode() {
  const cur = document.body.classList.contains("ui-simple") ? "simple" : "expert";
  applyUiMode(cur === "simple" ? "expert" : "simple");
}

/* ===================== 事件绑定与启动 ===================== */
function initBindings() {
  // 全局委托：路径动作 / 最近项目 / 试压对比 / 单文件提取 / 历史重载 / 一键续接打包
  document.addEventListener("click", e => {
    if (!e.target.closest("#envpopover")) closeEnvPopover();
    const btn = e.target.closest("button[data-copy],button[data-open-dir],button[data-locate]");
    if (btn) {
      if (btn.hasAttribute("data-copy")) copyPath(btn.getAttribute("data-copy"));
      else if (btn.hasAttribute("data-open-dir")) revealPath(btn.getAttribute("data-open-dir"), false);
      else revealPath(btn.getAttribute("data-locate"), true);
      return;
    }
    const chip = e.target.closest("span[data-path]");
    if (chip) { useRecent(chip); return; }
    const pbtn = e.target.closest("button[data-preview-path]");
    if (pbtn) { openImagePreview(pbtn.getAttribute("data-preview-path"), pbtn.getAttribute("data-preview-rpa") || ""); return; }
    const extOne = e.target.closest("button[data-rpa-extract-one]");
    if (extOne) { extractSingleRpaEntry(extOne.getAttribute("data-rpa-extract-one")); return; }
    const relBtn = e.target.closest("button[data-reload-id]");
    if (relBtn) {
      reloadHistoryJob(relBtn.getAttribute("data-reload-id"));
      return;
    }
    const contPkg = e.target.closest("button[data-continue-pkg]");
    if (contPkg) { continuePackageFromWorkdir(contPkg.getAttribute("data-continue-pkg")); return; }
    const rmFsrc = e.target.closest("button[data-rm-fsrc]");
    if (rmFsrc) {
      const idx = Number(rmFsrc.getAttribute("data-rm-fsrc"));
      const inp = document.getElementById("fs_src");
      const parts = inp.value.split(/[,，]/).map(s => s.trim()).filter(Boolean);
      parts.splice(idx, 1);
      inp.value = parts.join(",");
      renderFontSrcTags();
    }
  });

  // 危险弹窗绑定
  document.getElementById("modalcancel").addEventListener("click", () => closeModal(false));
  document.getElementById("modalconfirm").addEventListener("click", () => closeModal(true));
  document.querySelector("#modalroot .modal-backdrop").addEventListener("click", () => closeModal(false));
  // 依赖下载免责声明弹窗：勾选后才允许确认
  initDepDisclaimerBindings();
  document.addEventListener("keydown", e => {
    if (e.key === "Escape") closeEnvPopover();
    const disc = document.getElementById("depdisclaimermodal");
    if (disc && !disc.classList.contains("hidden")) {
      if (e.key === "Escape") { e.preventDefault(); closeDepDisclaimer(false); return; }
      if (e.key === "Tab") {
        const nodes = [
          document.getElementById("depdisclaimercheck"),
          document.getElementById("depdisclaimercancel"),
          document.getElementById("depdisclaimerok"),
        ].filter(n => n && !n.disabled);
        if (nodes.length) {
          const idx = nodes.indexOf(document.activeElement);
          e.preventDefault();
          if (e.shiftKey) nodes[idx <= 0 ? nodes.length - 1 : idx - 1].focus();
          else nodes[(idx + 1) % nodes.length].focus();
        }
      }
      return;
    }
    const root = document.getElementById("modalroot");
    if (root && !root.classList.contains("hidden")) {
      if (e.key === "Escape") { e.preventDefault(); closeModal(false); return; }
      if (e.key === "Tab") {
        const nodes = [document.getElementById("modalcancel"), document.getElementById("modalconfirm")];
        const idx = nodes.indexOf(document.activeElement);
        if (e.shiftKey) { if (idx <= 0) { e.preventDefault(); nodes[1].focus(); } }
        else if (idx === -1 || idx === nodes.length - 1) { e.preventDefault(); nodes[0].focus(); }
      }
      return;
    }
    const pm = document.getElementById("previewmodal");
    if (e.key === "Escape" && pm && !pm.classList.contains("hidden")) { e.preventDefault(); closePreviewModal(); return; }
    const pr = document.getElementById("packrpamodal");
    if (e.key === "Escape" && pr && !pr.classList.contains("hidden")) { e.preventDefault(); closePackRpaModal(); }
  });

  // 详情折叠文案切换
  const rDet = document.getElementById("reportdetails");
  const rSum = document.getElementById("reportdetailsum");
  if (rDet && rSum) {
    rDet.addEventListener("toggle", () => {
      rSum.textContent = t(rDet.open ? "diag_details_hide" : "diag_details_show");
    });
  }

  // 工作台输入框回车与探测
  const pathInput = document.getElementById("path");
  if (pathInput) {
    pathInput.addEventListener("input", pathChanged);
    pathInput.addEventListener("change", () => probeAndRoute(pathInput.value));
    pathInput.addEventListener("keydown", e => { if (e.key === "Enter") analyze(); });
  }
  const rpaPath = document.getElementById("rpa_path");
  if (rpaPath) rpaPath.addEventListener("input", resetRpa);
  if (rpaPath) rpaPath.addEventListener("keydown", e => { if (e.key === "Enter") inspectRpa(); });
  const apkPath = document.getElementById("apk_path");
  if (apkPath) apkPath.addEventListener("input", resetApkReport);
  if (apkPath) apkPath.addEventListener("keydown", e => { if (e.key === "Enter") analyzeApk(); });
  const fsSrc = document.getElementById("fs_src");
  if (fsSrc) fsSrc.addEventListener("input", renderFontSrcTags);

  // 场景卡与所有专家开关联动
  const scBox = document.getElementById("scenecards");
  if (scBox) {
    scBox.addEventListener("click", e => {
      const btn = e.target.closest("button[data-scene]");
      if (btn) applyScene(btn.getAttribute("data-scene"));
    });
  }
  const qSlider = document.getElementById("opt_quality");
  if (qSlider) {
    const debouncedCustomMod = debounce(markCustomModified, 100);
    qSlider.addEventListener("input", () => {
      const v = Number(qSlider.value);
      document.getElementById("opt_q_val").textContent = v;
      document.getElementById("preset").value = v <= 74 ? "aggressive" : (v <= 89 ? "balanced" : "conservative");
      IMAGE_QUALITY_OVERRIDE = v;
      debouncedCustomMod();
    });
  }
  const dimInp = document.getElementById("opt_max_dim");
  if (dimInp) dimInp.addEventListener("change", () => setMaxDimQuick(dimInp.value));

  const useCacheCb = document.getElementById("opt_usecache");
  if (useCacheCb) {
    useCacheCb.addEventListener("change", () => {
      document.getElementById("opt_nocache").checked = !useCacheCb.checked;
      markCustomModified();
    });
  }
  for (const id of ["do_images", "convert_webp", "opt_quant", "do_audio", "opt_opus", "opt_mono",
                    "opt_videos", "opt_av1", "do_fonts", "rpa_pack", "archive_strategy",
                    "q_unused", "del_unref", "opt_remap", "opt_decompile", "opt_lintfix"]) {
    const el = document.getElementById(id);
    if (el) el.addEventListener("change", markCustomModified);
  }
  document.getElementById("in_place").addEventListener("change", e => {
    document.getElementById("inplacewarn").classList.toggle("hidden", !e.target.checked);
    syncOptionDependencies();
    updateStickyBar();
  });
  for (const id of ["pl_pc", "pl_mac", "pl_android", "cs_latin", "cs_cjk", "cs_full", "cs_kana",
                    "fs_latin", "fs_cjk", "fs_full", "fs_kana"]) {
    const el = document.getElementById(id);
    if (el) el.addEventListener("change", updatePlatWarn);
  }
  document.getElementById("opt_only").addEventListener("change", updatePlatWarn);

  // APK 签名与视频联动
  document.querySelectorAll("input[name=sigmode]").forEach(r => r.addEventListener("change", syncApkSigUI));
  syncApkSigUI();
  const avcb = document.getElementById("apk_videos");
  const aav1 = document.getElementById("apk_av1");
  if (avcb && aav1) {
    const syncApkAv1 = () => { aav1.disabled = !avcb.checked; if (!avcb.checked) aav1.checked = false; };
    avcb.addEventListener("change", syncApkAv1);
    syncApkAv1();
  }

  // 报告筛选
  const rSearch = document.getElementById("reportsearch");
  if (rSearch) rSearch.addEventListener("input", debounce(() => { if (REPORT) renderReport(REPORT.report, REPORT.mode); }, 150));
  const rChips = document.getElementById("reportkindchips");
  if (rChips) {
    rChips.addEventListener("click", e => {
      const btn = e.target.closest("button[data-rkind]");
      if (!btn) return;
      REPORT_KIND_FILTER = btn.getAttribute("data-rkind") || "all";
      rChips.querySelectorAll(".chip-btn").forEach(b => b.classList.toggle("on", b === btn));
      if (REPORT) renderReport(REPORT.report, REPORT.mode);
    });
  }

  // RPA 筛选、排序、全选可见与行预览
  const rpaSearch = document.getElementById("rpasearch");
  if (rpaSearch) rpaSearch.addEventListener("input", debounce(renderRpaTable, 150));
  const rpaChips = document.getElementById("rpakindchips");
  if (rpaChips) {
    rpaChips.addEventListener("click", e => {
      const btn = e.target.closest("button[data-rpakind]");
      if (!btn) return;
      RPA_KIND_FILTER = btn.getAttribute("data-rpakind") || "all";
      rpaChips.querySelectorAll(".chip-btn").forEach(b => b.classList.toggle("on", b === btn));
      renderRpaTable();
    });
  }
  const rpaTable = document.getElementById("rpatable");
  if (rpaTable) {
    rpaTable.addEventListener("change", e => {
      if (e.target.id === "rpachkall") { rpaSelectVisible(e.target.checked); return; }
      const chk = e.target.closest("input[data-rpa-chk]");
      if (!chk) return;
      const name = chk.getAttribute("data-rpa-chk");
      if (chk.checked) RPA_SELECTED.add(name); else RPA_SELECTED.delete(name);
      updateRpaSelectionUI();
    });
    rpaTable.addEventListener("click", e => {
      const th = e.target.closest("th[data-rpasort]");
      if (th) { toggleRpaSort(th.getAttribute("data-rpasort")); return; }
      if (e.target.closest("input[type=checkbox]")) return;
      const tr = e.target.closest("tr[data-rpa-entry]");
      if (tr) previewRpaEntry(tr.getAttribute("data-rpa-entry"));
    });
  }

  // 试压弹窗画布直拖分割 + 200% 平移 + 键盘左右微调
  const stage = document.getElementById("cmpstage");
  const hit = document.getElementById("cmpdividerhit");
  let dragKind = null, sx = 0, sy = 0, bpx = 0, bpy = 0;
  if (hit && stage) {
    hit.addEventListener("pointerdown", e => {
      e.stopPropagation();
      dragKind = "split";
      stage.classList.add("splitting");
      hit.setPointerCapture(e.pointerId);
      const hint = document.getElementById("cmphintbar");
      if (hint) hint.classList.add("faded");
    });
    hit.addEventListener("pointermove", e => {
      if (dragKind !== "split") return;
      const r = stage.getBoundingClientRect();
      setCmpSplit(((e.clientX - r.left) / r.width) * 100);
    });
    hit.addEventListener("pointerup", () => { dragKind = null; stage.classList.remove("splitting"); });

    stage.addEventListener("pointerdown", e => {
      const hint = document.getElementById("cmphintbar");
      if (hint) hint.classList.add("faded");
      if (CMP_ZOOM > 1) {
        dragKind = "pan";
        sx = e.clientX; sy = e.clientY; bpx = CMP_PAN_X; bpy = CMP_PAN_Y;
        stage.classList.add("panning");
        stage.setPointerCapture(e.pointerId);
      } else {
        dragKind = "split";
        stage.classList.add("splitting");
        stage.setPointerCapture(e.pointerId);
        const r = stage.getBoundingClientRect();
        setCmpSplit(((e.clientX - r.left) / r.width) * 100);
      }
    });
    stage.addEventListener("pointermove", e => {
      if (dragKind === "pan") {
        CMP_PAN_X = Math.max(-320, Math.min(320, bpx + (e.clientX - sx)));
        CMP_PAN_Y = Math.max(-220, Math.min(220, bpy + (e.clientY - sy)));
        applyCmpTransform();
      } else if (dragKind === "split") {
        const r = stage.getBoundingClientRect();
        setCmpSplit(((e.clientX - r.left) / r.width) * 100);
      }
    });
    stage.addEventListener("pointerup", () => { dragKind = null; stage.classList.remove("panning", "splitting"); });
    stage.addEventListener("dblclick", () => {
      CMP_ZOOM = 1; CMP_PAN_X = 0; CMP_PAN_Y = 0;
      stage.classList.remove("zoomed");
      document.getElementById("cmpzoomtxt").textContent = t("cmp_zoom_in");
      applyCmpTransform();
    });
    stage.addEventListener("keydown", e => {
      if (e.key === "ArrowLeft") setCmpSplit(CMP_SPLIT - 3);
      if (e.key === "ArrowRight") setCmpSplit(CMP_SPLIT + 3);
    });
  }
  const pq = document.getElementById("prev_q");
  if (pq) {
    pq.addEventListener("input", () => {
      document.getElementById("prevqval").textContent = pq.value;
      scheduleImagePreview();
    });
  }

  // 文本路径拖放支持（浏览器不支持本地文件拖放时给诚实提示）
  window.addEventListener("dragover", e => {
    e.preventDefault();
    const card = e.target.closest && e.target.closest("#pickcard, #view-apk .card:first-child, #rpaidcard");
    if (card) card.classList.add("drag-over");
  });
  window.addEventListener("dragleave", e => {
    const card = e.target.closest && e.target.closest("#pickcard, #view-apk .card:first-child, #rpaidcard");
    if (card) card.classList.remove("drag-over");
  });
  window.addEventListener("drop", async e => {
    e.preventDefault();
    document.querySelectorAll(".card.drag-over").forEach(el => el.classList.remove("drag-over"));
    const txt = (e.dataTransfer && e.dataTransfer.getData("text/plain") || "").trim();
    if (txt && (/^[A-Za-z]:[\\/]/.test(txt) || txt.startsWith("/"))) {
      if (JOB_RUNNING || routePath(txt)) return;
      go("project");
      document.getElementById("path").value = txt;
      pathChanged();
      await probeAndRoute(txt);
      return;
    }
    if (e.dataTransfer && e.dataTransfer.files && e.dataTransfer.files.length) {
      toast(t("drop_browser_hint"));
    }
  });

  // 任务队列取消点击
  document.getElementById("queuelist").addEventListener("click", async e => {
    const btn = e.target.closest("[data-qid]");
    if (!btn) return;
    btn.disabled = true;
    await api(`/api/job/${btn.dataset.qid}/cancel`, {});
    refreshQueue();
  });
}

/* ===================== 启动 ===================== */
async function handleOpenParam() {
  const open = new URLSearchParams(location.search).get("open");
  if (!open) return;
  if (isApkName(open)) { selectApk(open); }
  else if (isRpaName(open)) { go("rpa"); document.getElementById("rpa_path").value = open; inspectRpa(); }
  else { document.getElementById("path").value = open; syncArchivePwdVisibility(); }
  history.replaceState(null, "", location.pathname);
  if (!isApkName(open) && !isRpaName(open)) await analyze();
}

(function bootstrap() {
  const sel = document.getElementById("langsel");
  for (const [code, name] of Object.entries(LANGS)) {
    const o = document.createElement("option");
    o.value = code; o.textContent = name;
    sel.appendChild(o);
  }
  sel.value = LANG;

  let savedMode = "simple";
  try { savedMode = localStorage.getItem("rps-ui-mode") || "simple"; } catch (_) {}

  initBindings();
  applyModeUI();
  applyUiMode(savedMode);
  applyLang();
  applyThemeBtn();
  setWbStage(1);
  loadEnv();
  loadRecent();
  loadHistory();
  handleOpenParam();
  refreshQueue();
  setInterval(refreshQueue, 2000);
  tryResumeJob();
})();
