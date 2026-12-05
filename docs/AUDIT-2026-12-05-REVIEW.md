# 2026-12-04 十个 PR 的外部评审：逐条研判台账

本文件记录"外部评审提出的每一条，我们怎么判的、凭什么"。
**不是待办清单**，是决策留痕——将来有人问"XX 为什么没改 / 为什么这么改"，
答案在这里，不用再重新争论一遍。

判据只有一条：**会不会改坏游戏、会不会静默骗用户**。
省体积是次要目标；"看起来成功其实失败"比"明确失败"更坏。

图例：✅ 已修 ｜ 🔧 已修（改了口径）｜ ❌ 不采纳 ｜ 📌 已确认无问题 ｜ ⏸ 待决策

---

## 一、会静默改坏游戏 —— 全部采纳

| ID | 问题 | 处置 |
|---|---|---|
| H1 | 降采样把多帧动画压成单帧（实测 3 帧→1 帧且返回 ok=True） | ✅ 识别 n_frames>1 直接跳过 |
| H2 | JPEG/WebP 降采样用库默认质量重编码，等于叠加一次不可逆有损 | ✅ 带质量档 + 4:4:4 采样 |
| H4 | Live2D/Spine 纹理保护写好了但没接线 | ✅ 接进 project/dist 两条换格式路径 |
| M1 | RPA add_file 用 stat 长度当写入长度，文件变大即截断（实测 100→200 只读回 100） | ✅ 索引按实际写入字节，并挡住被污染的去重登记 |
| （新） | remap v2 键保留大小写，引擎回调给小写名 → 查表永远落空 | ✅ 统一 lower()，与 v1 对齐 |

## 二、会静默骗用户 —— 全部采纳

| ID | 问题 | 处置 |
|---|---|---|
| H3 | cache.store_hash 抛 UnboundLocalError，逃出静默守卫，把成功优化判成 failed | ✅ tmp 预置 None |
| （新） | /api/reveal 改 Popen 后不看返回码，"命令起来但失败"当成功 | ✅ 0.6s 启动确认 + 失败换候选 + 回收进程 |
| （新） | 前端取裸 canceled 键，八语都没有，界面显示英文键名 | ✅ 改用 st_cancelled |
| （新） | 极简模式只折叠一个 details，另两处不动；.expert-only 零使用点 | ✅ 收起全部 details.advgroup，并注明该 CSS 规则当前无挂载 |

## 三、语义不一致 / 加了一半 —— 采纳

| ID | 问题 | 处置 |
|---|---|---|
| M2 | is_excluded 与 resolve_for_asset 对同一配置给出相反答案 | ✅ 收敛为一处判定，后匹配覆盖先匹配 |
| M3 | 配置：BOM 报错、[[rules]] 拼错字段静默忽略、显式路径不存在静默跑默认 | ✅ 三者都改为明确报错 |
| M4a | archive_strategy='none' 实际落成 single（mobile 预设用的正是 none） | ✅ 返回空脚本 |
| L2 | _PRUNE_LOCK 声明后从未使用，限频判据是读-改-写 | ✅ 真正加锁（临界区只保住判定） |
| M6 | dir_size 用 rglob 穿链接，freed_bytes 虚高（实测 5000 报成 5001000） | ✅ 与 os.walk 同口径 |
| M7 | clean_junk / decompile 不校验 root 自身是软链，静默在树外删/写 | ✅ 记警告说明真实路径 |
| M8 | 权限注释写着旧行为（0444 会变只读），与实现相反 | 🔧 只改注释：实际是 (mode & 0o755) OR 0o600，用户读写恒开；并写明连带变化（Windows 上 0444 不再只读） |
| （新） | analyzer.find_case_mismatches 用 rglob 穿链接 | ✅ 改 os.walk |
| （新） | pyproject 一旦被 pip 读到就构建失败（flat-layout 多顶层目录） | ✅ 补发现规则 + data-files |
| （新） | spec 重构丢 assets（托盘图标静默降级）+ 丢 cli 等 hiddenimports | ✅ 补回并加语义化守护 |
| （新） | 三条新测试在 Windows 恒红（裸 python3 / Windows 无执行位 / 无建链接特权） | ✅ sys.executable / 平台分段 / 按仓库既有口径 skip |
| （新） | 测试收集数基线 240 的 2.5x 上限正好 600，新增用例被误判漂移 | ✅ 抬到 610 |

## 四、不采纳 —— 附理由

### 不采纳：给 build.classify 加 game/**.rpy -> None（"官方默认排除源码"）

评审给的依据是"Ren'Py 官方默认把 .rpy 排除在发行物外"。**这个前提是错的。**
核对 renpy/common/00build.rpy 的默认 base_patterns：官方对 game/ 只有
saves / bytecode.rpyb / cache 等少数排除项，**没有任何一条把 game/**.rpy
分类为 None**（全文搜零命中）。

后果：擅自加这条会改变官方行为——开源游戏、以及靠 .rpy 支持 mod 的游戏，
打包后会**悄悄丢掉剧本源码**，用户毫不知情。真要做也应该是显式开关 +
用户知情，不能藏在归档策略的副作用里。已在代码注释里写明"别加，以及为什么"。

（strategy='none' 落成 single 那条是真缺陷，已修。）

### 不采纳：因"引号风格变了"就把 spec 改回单引号

真正该修的是测试写法（按字面量 grep），不是把实现改回去。
已把断言改成语义匹配，并补了"丢 assets / 丢 cli 导入"的守护。

### 不采纳：给三个 Windows 恒红测试加 skipif(os.name == "nt") 了事

skip 会把"平台差异"变成"永远不验"。实测分因处置更好：
python3 -> sys.executable（真能验）；执行位 -> 平台分段断言（POSIX 段仍验）；
只有"建符号链接要特权"这一条确实不可自给，才按仓库既有口径 skip。

### 不采纳：删掉未接线的能力函数

分辨率降采样 / Opus / toml / RPA 分包 / Remap v2 / HTML 报告这些函数都有单测、
逻辑正确，是后续接线的地基；删掉等于把已做的工作扔了。

**但**它们暴露了一个真问题：OptimizeOptions 里 9 个新字段**全仓零读取点**，
CLI/Web 也没有入口能设——改它们不改变任何行为。已在字段上方显著标注
"尚未接进流水线"，并写明"别因为字段在这儿就以为功能已生效"。

### 已确认无问题（复核后明确排除）

- guard_local_only 不误伤本机访问：真起 uvicorn + curl 验过 200/403 矩阵。
- /api/probe 只读：_local_path(must_exist=True) + 后缀判断 + detect_mode 只做 is_dir/rglob。
- _local_path 剥引号不引入绕过：UNC 带引号仍被拒（实测）。
- nautilus/dolphin --select、zenity/kdialog 参数拼写：对过上游文档并实测。
- spec 的 Windows 分支仍产出两个 exe、形态未变（桩模块逐平台 exec 验证）。
- api_slimapk 剥 password 不破坏前端（前端只读 keystore/memo）。
- RPA 去重的读取端兼容性：用独立实现按 Ren'Py loader 语义重放，6/6 条目逐字节一致。

### 曾挂账、现已完成（2026-12-05 下午）

**① 会话令牌 —— 已实现，只保护写操作**

设计（每条都是为了不弄坏现有用法）：
- 只校验 POST/PUT/PATCH/DELETE。GET 全是只读查询，拦它既没有安全收益
  （拿不到改动能力），又会打断 CI 的 `curl /api/env` 探活、发版 .app 的
  urllib 探活、以及浏览器地址栏直连。
- 令牌由 `main.py` 启动 GUI 时生成（`secrets.token_urlsafe(32)`），
  经 URL 的 `?t=...` 交给浏览器；前端存进 sessionStorage 后立刻
  `history.replaceState` 从地址栏抹掉（别留在历史记录/截图里），
  之后每次写请求带 `X-RenPySlim-Token`。
  不用 Cookie：Cookie 会被同机其它进程从浏览器之外的通道拿到，
  而这里防的正是"同机另一个进程冒充本页面"。
- 比较用 `secrets.compare_digest`，避免按字节短路泄漏时序。
- **未设 `RENPYSLIM_TOKEN` 时不校验**（旧行为）：裸跑 `uvicorn web.app:app`
  与现有全部 TestClient 用例都不用改，只有 main.py 真正拉起 GUI 才启用。

实测（真起 uvicorn，不是只跑 TestClient）：GET `/api/env` 无令牌 200、
POST 无令牌 403、带对令牌 200。

**② lockfile 增补 sha256 —— 已实现，并修掉一个会炸发版的连带问题**

- 每个 pin 都列出该版本在 PyPI 上**全部制品**的 sha256（44 个包 / 近千条）。
  必须列全：实测只改单个 hash 时 pip 会退回到"没被列出的那个制品"（sdist）
  照样装成功；把某包所有 hash 都改错才会被拒。所以"列全"是防篡改生效的前提。
- 实测：干净 venv 里 `pip install -r requirements-lock.txt` 成功，全部依赖可 import。
- **连带发现（不修会炸发版）**：pip 见到任一 hash 就全局进入 `--require-hashes`，
  而该模式要求所有需求都 pin 到 ==。release.yml 原来的写法是
  `pip install -c requirements-lock.txt -r requirements.txt ... pyinstaller`，
  内联的 pyinstaller 没 pin → 实测报
  `In --require-hashes mode, all requirements must have their versions pinned with ==`。
  已把 release.yml / release-macos.yml 改成 `pip install -r requirements-lock.txt`
  （该文件已含 PyInstaller 及全部传递依赖），并加了一条守护测试防止改回去。
- 顺带修正：原注释写"release.yml 以 -c 消费"已过时，四处文档同步更新。

### 仍然没做（诚实记录）

- lock 目前没有按平台拆分（Windows 专用的 pywin32-ctypes / colorama 也在里面）。
  实测它们在 PyPI 都有 sdist，Linux/macOS 上 `-r` 全量安装不会因缺制品失败；
  但如果你以后遇到"在 macOS 上装 lock 报某个 Windows-only 包"，
  那就是该按平台拆 requirements 的信号（用 `platform_system` 标记或分成多份）。

### 补记：safe_join 的冒号口径（本轮调整）

旧版对任何含冒号的路径段一律拒绝。在 POSIX 上 "12:30.png" 是合法文件名，
属误杀；但 Windows 上冒号还有 NTFS 备用数据流的含义，必须继续拒。
现按平台分流：盘符形态（X:）与 UNC 跨平台一律拒，文件名中部的冒号只在
Windows 上拒。Windows 行为与改动前完全一致。

---

## 五、这轮最值得记住的两条

1. **"设计出来"不等于"有保护"**。Live2D/Spine 保护写了函数、写了测试，
   但没有任何调用点——护栏根本没装。以后新增保护性能力，验收标准必须是
   "在一次真实的端到端跑批里观察到它生效"，不是"函数有单测"。
2. **"字段存在"不等于"功能可用"**。9 个配置字段全是默认值、无人读取，
   却以"v0.20 扩展配置"的名义躺在数据结构里。新增配置项时，同一次改动里
   必须包含：读取点 + 用户入口 + 端到端用例，三者缺一就不要加字段。
