# RenPySlim 需求存档（BACKLOG）

> 本文件是项目唯一的需求/待办事实源。任何新功能想法先记录到这里，
> 注明来源、价值、风险、状态，再决定是否实施。
> 状态：✅ 已完成 ｜ 📅 已排期 ｜ 💡 待评估 ｜ ❌ 明确不做

## 一、已完成的核心能力（基线）

| 能力 | 说明 |
|---|---|
| 资源分析报告 | 体积/问题/建议/优先级，工程与成品两种模式 |
| 图片优化 | PNG 无损优化、JPG/WebP 重编码、PNG→WebP 转换（引用门控） |
| 音频优化 | WAV/MP3→OGG（工程模式）、OGG/MP3 降码率（成品模式） |
| 字体瘦身 | fontTools subset，保底字符集四层防线，空壳防御；多语言感知（按翻译语言分桶 + 字体三档定向瘦身，v0.16.0） |
| 引用改写 | 长路径优先、左守卫防误伤、编码无损往返 |
| RPA 封包 | 纯 Python 拆/建，RPA-2.0/3.0 新旧写法自适应，pickle 白名单 |
| 官方打包 | 委托 SDK：distribute（PC/Mac）、android_build（APK）、封 RPA 配置注入 |
| 成品瘦身 | 同名压缩 + 封包重建 + 垃圾清理 + 无引用检测；带 .rpy 源码自动解锁格式转换 |
| 压缩包直进 | zip/7z 原生，RAR 依赖 7-Zip 并给指引；瘦身后自动回包 |
| 独立字体瘦身 | 选字体+文本来源，TTC/OTC 拆分输出，字符清单导出 |
| 轻松操作 | 拖拽到图标、浏览选择框、最近路径、托盘常驻、退出按钮、扫描进度 |

## 二、借鉴清单（来自五个参考项目的侦察结论）

### 第一批（低风险高收益，已完成）

| # | 需求 | 来源 | 结果记录 | 状态 |
|---|---|---|---|---|
| B1 | RPA 头部多密钥兼容 | renpak | rpa.py 头部密钥字段全部异或，新增双密钥构造测试 | ✅ |
| B2 | 重建封包沿用原密钥 | renpak | rebuild_archive 透传源包 key，新增测试 | ✅ |
| B3 | 报告口径诚实化 | Rentool | 失败/压不动文件计数（failed 字段）+ 警告文案，不计入节省 | ✅ |
| B4 | 音频/图片并行处理 | Alenia-Porter | 工程线与成品线均已并行（ThreadPool，并行度 = 核心数-2，上限 16；视频每任务分半核，音频每任务 1 线程靠多路并发）；28 核机实测 514MB 成品全流程 48 秒。工程线字体瘦身也于 2026-08-25 并行化（复用同款任务框架，计划预先定好任务只执行），并行残余债清零 | ✅ |
| B5 | PNG 深度压缩档 | ultra-tinypng 思路 | quantize_png（本地量化，同名安全），界面/CLI 实验开关，新增测试 | ✅ |

### 第二批（中等工作量，已完成）

| # | 需求 | 来源 | 结果记录 | 状态 |
|---|---|---|---|---|
| B6 | 增量缓存 | Alenia-Porter | cache 模块（内容哈希+动作键），图片/音频命中跳过，界面可禁用 | ✅ |
| B7 | 视频压缩 | Alenia-Porter / Rentool | video_optimizer（mp4/webm 同名重编码分档 CRF），默认关闭实验项，新增测试 | ✅ |

### 待实战触发 / 实验性

| # | 需求 | 来源 | 说明 | 状态 |
|---|---|---|---|---|
| B8 | 安卓打包补丁 | renpybox | 实战已通过：用测试工程 JIGSAW_PUZZLES 成功打出 release 签名 APK（271MB）。此前 the_question 失败的根因是该项目没配密钥；四个补丁均未用上，暂不引入 | ✅ |
| B9 | 动态拼名运行时兜底 | renpak | 实验项已真实验收：无源码成品 Jigsaw_Puzzles-1.5.5 开启后 16 张图透明转 WebP，共省 160MB，游戏启动正常。原图须从原包或备份还原，详见 D12 | ✅（已验收） |

### 远期想法（部分已实现）

| # | 想法 | 来源 | 状态 |
|---|---|---|---|
| F1 | APK 本体瘦身（拆包→同名压缩/图转WebP音转OGG重映射→重打包保字节→三种姿势重签名） | Rentool | ✅ 已实现（cli slimapk）；--remap：图转 WebP、音转 OGG + SDK 编译重映射脚本注入（B9 的 APK 版）；签名三姿势含 --gen-key；签名路径已防乱码坑 | 
| F2 | 自更新检查（GitHub Releases 对比 + 界面提示） | Alenia-Porter | ✅ 已实现 |
| F3 | 崩溃转储（~/.renpyslim/crashes/，保留 20 份） | Alenia-Porter | ✅ 已实现 |
| F4 | 任务取消按钮（扫描/优化均可停，已完成成果保留） | Alenia-Porter | ✅ 已实现 |
| F5 | lint 输出驱动的自动修复闭环 | renpybox | ✅ v1 已实现（2026-12-10，实验性 `--lint-fix`）：优化后 lint 报错时，只回滚本次换名登记过的资源（恢复原件 + 撤销引用改写），复跑最多 3 轮；CLI/Web 双入口；直接修改原件模式跳过。已知边界：RPA 内资源无散文件可回滚；解析基于 lint 输出末尾 6000 字符 |
| F6 | 进度字节级（处理中 x/y · 累计已省 X MB） | Rentool | ✅ 已实现 |
| F7 | Ren'Py TextMate 语法资产（若未来加脚本查看器） | Rentool | 💡 无排期 |
| F8 | 压缩包内直接装 APK 时自动转入 APK 瘦身流程 | Cadaver 复测发现 | ✅ v0.11 已实现（安全档自动转，全力档引导用 APK 专页） |
| F9 | 多语言感知字体瘦身（语言识别 + 按语言分桶 + 字体处数统计 + 行内标签字体精确瘦身 + 语言定向瘦身） | 2026-08-25 用户拍板：属字体瘦身第一天起的设计缺口；同日二次拍板：删除单语言发行过滤（用本工具的就是发多语言大包），只保留多语言口径下的定向优化 | ✅ v0.16.0 已实现：按语言分桶扫描（无开关，自动生效）；字体三档瘦身（行内标签精确 / 语言定向 / 全量兜底）；缺字提醒按字体实际生效字符集对账；报告含 languages / font_usage（含语言归属）/ font_slim_modes；拿不准一律回退全量字符集；已移除早期的 --language 选项与界面语言下拉框 |

## 三、明确不做（红线与取舍记录）

| 项 | 原因 |
|---|---|
| rpyc 反编译重建成品 | 用户拍板不做：还原失真风险不可控，违背"不动成品脚本"安全底线；将来改主意可重启评估 |
| AVIF 图片路线 | 引擎不原生支持，需注入解码器，风险大于收益；WebP 路线已足够 |
| 在线压缩服务 | 与"全本地处理"定位冲突；绕限额手段违反服务条款 |
| 翻译/本地化功能 | 偏离瘦身打包使命（renpybox 的主业不是我们的方向） |
| 照抄参考项目代码 | 多处代码质量差（如文件名清洗会毁掉中日文文件名），只借鉴思路 |

## 四、维护约定

- 新需求先落到本文件，注明状态，再动代码
- 每批完成后把 📅 改为 ✅ 并补一行结果记录
- 红线变更必须由用户拍板，拍板结论记录在"明确不做"或移回待办
- 已知残余债：工程/成品全线并行与字体瘦身并行已清零；v0.17 批次遗留的
  “运行态任务表仍内存”“日志翻译覆盖度”边界见第六节

## 五、维护研判存档（防下次重复研判）

### 依赖与供应链（2026-10-13 v0.16.2）

| # | 事项 | 研判结论 | 状态 |
|---|---|---|---|
| D1 | 内嵌 unrpyc 从 v2.0.3 同步到上游 v2.0.4 | 上游 2.0.4 只做了两件事：把 corrupy 从内嵌子模块改成外部 PyPI 依赖 + 修 `un.rpyc` 构建路径的回归。本工具只程序化调用反编译内核、不用 un.rpyc 那条路径；同步的代价是新增运行时依赖 corrupy 并扩大 exe 体积。已查清后判为“价值低、代价真实”，不同步 | 💡 待评估（下次上游有反编译内核修正时一并抬） |
| D2 | starlette TestClient 提示“用 httpx 已弃用，请装 httpx2” | 先实测再采纳：本机**卸掉 httpx、只留 httpx2** 后全量测试依旧绿，且仓里没有任何代码直接 `import httpx`（只有 starlette 的 TestClient 在用）——说明 httpx 已可直接汰。换后 StarletteDeprecationWarning 消失，测试仅余一条由用例故意造的 zipfile 重名告警 | ✅ v0.16.2 后续补债已修：dev 清单 httpx → httpx2（实测无 httpx 环境跑绿后才换） |
| D3 | 要不要给 CI 加“按下限装最旧依赖”的第二路矩阵 | 能暴露“下限写了但从没测过”的问题，但本仓已把下限抬到实测通过版、又有 lock 冻结与 test_deps_lock 对账，收益下降；个人项目一台 windows runner 的开销不便宜 | 💡 待评估（出现“用户装不到可用依赖”的真实反馈再开） |

## 六、2026-10-21 v0.17.0 全量功能批次（已完成）

用户拍板“值得加入的全部加入”：项目要同时服务**开发者**（发布前优化 + 打包）与
**普通用户**（拖入成品/APK 即可瘦身），CLI 与 GUI 两条能力面都要做完整；新增能力
两头都要有入口、口径一致。本批次按“底层先合、前端后叠、最后统一验收”三波施工，
每个工包独立 worktree、分支与文件所有权不重叠。

| # | 能力 | CLI 口径 | GUI 口径 | 结果记录 | 状态 |
|---|---|---|---|---|---|
| G1 | 工程“只优化不打包” | `optimize` 工程模式即此用途（不需要 SDK）；`full` / `package` 空平台与未知平台在查 SDK、建目录、跑优化之前报错 | 项目页 `opt_only` 走 `/api/optimize`；平台全空前端拦一次、后端 `/api/package`、`/api/full` 再拦一次（400） | `packager.validate_platforms` 为 CLI/Web 唯一口径；`cli._validated_platforms` 前置调用；回归 test_cli_v017 / test_packager_platforms / test_web_v017 | ✅ |
| G2 | 结果与报告动作 | 现有 JSON / 清单文件格式不变 | 结果区与报告区可打开输出目录、资源管理器定位文件、复制路径；分析报告导出 JSON / CSV（全量，不受表格 300 行截断影响）；超 300 行显示截断提示；APK 预分析同样可导出 | `/api/reveal` + `revealPath` / `copyPath` / `exportReport` / `reportToCSV`；导出遍历全量 `entries`，表格只渲染前 300 行；test_frontend_v017 锁住 | ✅ |
| G3 | APK 只读预分析 | `analyze <apk>` 自动识别（或 `--mode apk`）；`report.mode=apk`，顶层 `apk` 含 apk_size / total_entries / optimizable / size / script_count / signed / est_saving / est_saving_remap / remap_gain / has_renpy_layout；非 APK 传 `--mode apk` 直接失败 | APK 页新增“扫描分析”卡，先看可优化资源与两套预计节省再开跑 | `apk.analyze_apk` 只读 ZIP 条目表，不解包、不建工作目录、不改原包；Web `/api/analyze` 按后缀路由；test_apk_analysis / test_cli_v017 / test_web_v017。数字是估算，实际节省以瘦身结果为准 | ✅ |
| G4 | 危险操作与磁盘安全 | 复制工作副本、in_place 备份、APK 解包/回写前统一空间预检，不足抛人话错误 | `in_place` 执行前二次确认弹窗（默认焦点在取消） | `backup.ensure_free_space`（另加 10% 余量，读不到磁盘信息只告警）；`apk.slim_apk` 解包/写回前调用；`confirmDanger` 模态；test_backup_space / test_frontend_v017 | ✅ |
| G5 | 任务历史持久化 | 新增 `history [--limit 1..50] [--clear]`；analyze / optimize / full / package / slimapk / slimfont 六类任务命令也写入同一份历史，`env` / `history` 不记录 | 设置页任务历史卡（默认 20 条、刷新、清空、定位产物）；重启后可查已完成/中断任务 | `rtools/jobstore.py` 落盘 `~/.renpyslim/jobs.json`（`RENPYSLIM_HOME` 可改目录），最多 50 条；心跳 >180 秒判陈旧 + 进程判活改判 interrupted；CLI 摘要只抽 saved_bytes/产物路径/APK stats 等小字段；Web `/api/history` GET/DELETE；test_jobstore / test_cli_history / test_cli_job_history / test_web_v017 | ✅ |
| G6 | 结构化日志翻译 | 保持人话中文日志；`Progress.emit` 宽签名回调兼容，旧两参回调行为不变 | Web 日志携带 `code` + `params`，前端按结构化 code 做八语翻译；未覆盖项回退原文/旧句式 | pipeline / apk / font_tool 核心 code 清单由 test_log_codes 锁定（snake_case、不跨模块/跨 stage 重复）；test_progress_events、test_web_v017 覆盖；**边界：警告与未被翻译层覆盖的日志仍可能显示中文原文** | ✅ |
| G7 | 可访问性 | — | 导航改原生按钮 + `aria-current`、焦点可见、读屏标签与 `aria-live` 状态播报、尊重 reduced-motion、亮色主题对比度修正 | index.html / styles.css / app.js 落地；test_frontend_v017 校验关键 aria 钩子；styles.css 提供 `:focus-visible`、`prefers-reduced-motion` 与亮色对比度令牌 | ✅ |
| G8 | 前端完成度 | — | 三件套拆分、首屏三步引导条、主区宽度放宽（max-width 1120px）、窄窗口侧边栏图标化、版本/i18n 文案细节统一 | index.html 只留结构与 `data-i18n`；styles.css 负责响应式与引导条；test_frontend_syntax 校验拆分引用与加载顺序 | ✅ |
| G9 | 代码优雅度 | — | 前端拆成零构建 styles.css / i18n.js / app.js，不引入打包器 | 三件套拆分完成；`node --check` 通过（无 Node 时 test_frontend_syntax 自动跳过）；拆分后缺键/语法漂移有测试兜底 | ✅ |
| G10 | 验收与文档 | 新命令进 AGENTS / README（中英同步） | 八语界面键齐全 | AGENTS 中英双节同步 `history` / APK 预分析 / 只优化 / 平台校验 / 磁盘预检 / 历史隐私 / 结构化日志；README、ARCHITECTURE、STATUS、CONTRIBUTING 收口；版本号 0.17.0；issue 模板版本示例同步；七份翻译 README（英/俄/西/葡/土/德/法）已同步 v0.17.0，断链 0 | ✅ |

批次验收线：`python -m pytest tests -q` 全绿（数量以实际收集为准）；ruff F/E9 全绿；
`python -m pip check` 无冲突；前端三件套 `node --check` 通过（无 Node 环境自动跳过）；
文档中的命令、路径与参数逐条对照实现。

## 七、2026-10-23 v0.17.1 安全补丁（Web 请求路径统一校验）

来源：GitHub CodeQL 在 v0.17.0 的 Web 层报出路径注入类告警。本批次只做安全加固与
文档收口，不加功能。

| # | 事项 | 结果记录 | 状态 |
|---|---|---|---|
| S1 | Web 所有接口路径参数统一归一化校验 | `web/app.py::_local_path`：realpath 折叠 `..`、要求绝对路径、按需校验存在性、拒 NUL 与 UNC/网络共享，并核对结果仍在自身盘符根之下；文件操作只用归一化后的路径。覆盖面逐处核过：analyze / optimize（含 work_root、output）/ package / full（含 destination、sdk）/ reveal / 设置页 SDK 目录 / slimfont（字体与每个文本来源）/ slimapk（含 keystore）；test_web_v017、test_web_api_regressions 锁住 | ✅ |
| S2 | `/api/reveal` 不再拼 explorer 命令行 | 改用 Windows Shell API（`_open_in_explorer`）打开目录或选中文件，用户路径不进命令行、绝不执行文件；失败只回人话提示，堆栈只进服务端日志 | ✅ |
| S3 | 平台校验不靠异常传消息 | 新增 `packager.platform_error` 返回给人看的文案，`validate_platforms` 复用同一判据（CLI 仍抛 ValueError，口径不变），异常细节不进 HTTP 响应 | ✅ |
| S4 | 日志防伪造 | 用户可控值经 `_log_safe` 压成单行再写日志，防换行伪造日志条目 | ✅ |
| S5 | 文档同步（用户要求"及时更新文档"） | 版本号 0.17.1；STATUS 新增对应章节并把 v0.17.0 资产校验记录降为"上一版"；SECURITY 支持版本表抬到 0.17.x、防护清单补"请求路径归一化 + Shell API 打开定位"；README.md 与七份翻译 README 的"打开/定位安全"行同步；issue 模板版本示例同步，并去掉 APK 瘦身那条已过期的"(CLI)"标注（v0.17.0 起界面已有 APK 页） | ✅ |

批次验收线：本机 venv 全量 `python -m pytest tests -q` 全绿；ruff F/E9 全绿；
`python -m pip check` 无冲突；`gh api` 查 CodeQL 开放告警 0；main 上 CI 全绿。

## 八、2026-11-28 issue #41：zip 往返保留 Unix 执行位

来源：issue #41 报告——tar 系（issue #26）早就把执行位往返做对了，zip 没有：
解压侧读不到 `ZipInfo.external_attr`，回包侧也不写权限位，于是 Linux 发布包里
0755 的 `renpy.sh` 走一趟 zip 就变成不可执行。

**拍板：支持，但只在 POSIX 生效。** 理由：

1. zip 本身不是"存不住"权限位，而是标准库里没有一个环节替你做——Unix 打包工具
   一直把 `st_mode` 写进 `external_attr` 高 16 位（`create_system=3`），信息在包
   里，只是没人读、也没人写；
2. Windows 上执行位在 NTFS 上无从体现，写了也没意义，所以**不还原、回包固定
   0644**，与改动前逐字节一致（实测同一目录打出来的 zip 只有 `create_system`
   与 `external_attr` 两处不同）；
3. 安全口径必须与 tar 系一致：剥掉 setuid/setgid/sticky、只留 `0o755` 集合内的
   位，且**共用同一份 helper**（`_set_unix_mode` / `_member_write_mode`），
   避免两套实现日后各自漂移。

| # | 事项 | 实现 | 验证 |
|---|---|---|---|
| Z1 | 解压还原执行位 | `_zip_member_mode` 取 `(external_attr >> 16) & 0o777`，**只认 `create_system=3`**（Windows 写的条目高 16 位没有 Unix 语义，实测 Windows 的 `zipfile` 写出来就是 0），非零才应用；归一化走与 tar 共用的 `_set_unix_mode` | `tests/test_archives_zip_mode.py`：0755 往返仍 0755、0644 往返仍 0644、setuid 被剥离、Windows 写的条目不被凭空加执行位 |
| Z2 | 回包写回 mode | `_zip_write_file` 自己造 `ZipInfo`（`from_file` 算其余字段）+ `external_attr = mode << 16` + `create_system=3`，压缩方式/等级沿用原设置 | 同上：往返用例断言包内 `external_attr >> 16` 与解压后的实际权限 |
| Z3 | Windows 零变化 | zip 的还原平台判断单点收在 `_zip_extract_member`（`os.name != "posix"` 不 chmod）；`_member_write_mode` 在 Windows 固定 0644。`_set_unix_mode` 保持 tar 原语义（Windows 上仍会 chmod，0444 会设只读），不为 zip 改动 | 同一目录在 Windows 上打包，改动前后 zip 字节数一致、只差上述两个字段；tar/zip 解压在 Windows 上逐文件比对权限与改动前一致 |
| Z4 | 文档口径 | ARCHITECTURE「压缩包」节与 AGENTS.md 中英双节改写"压缩包往返"边界，明确 zip 也保留执行位、POSIX-only | 文档逐条对照实现 |

批次验收线：`python -m pytest tests -q` 全绿（数量以实际收集为准）；ruff F/E9 全绿；
`python -m pip check` 无冲突。
## 九、2026-12-04/05 v0.19.0 + v0.19.1 批次（外部审查十项 + 补丁版）

来源：2026-12-04 全量代码审计（十项 PR）+ 2026-12-05 外部评审闭环。本批次已全部落地并随 **v0.19.1** 发版；逐条判据与修法留痕见 `docs/AUDIT-2026-12-05-REVIEW.md`，状态汇总见 `docs/STATUS.md`。

| # | 事项 | 结果 | 状态 |
|---|---|---|---|
| P1 | 配置规则 `renpyslim.toml` + `pyproject` 可 `pip install .`（含 data-files 资产） | 规则可被 pip 读取，补齐 data-files | ✅ |
| P2 | 图片分辨率降采样 | 分辨率上限已接入工程与成品，默认关闭 | ✅（带单测） |
| P3 | Opus 音频 | 已接入音频编解码器选择，见 D40 | ✅（带单测） |
| P4 | RPA 内容寻址去重 + by-type 分包 | 按类型分包见 D40，去重可用 RPA 工具箱 | ✅（带单测） |
| P5 | AST / pickletools 混合引用扫描 | 已实现并接进 project/dist 两条路径 | ✅ |
| P6 | Live2D / Spine 纹理保护 | 已接进 project/dist 两条路径 | ✅ |
| P7 | Remap v2 链式回调 | v0.23.1 已接入成品与 APK，见 D70 | ✅（带单测） |
| P8 | 离线 HTML 差异报告 | 已接入成品和工程报告，见 D42、D74 | ✅（带单测） |
| P9 | `/api/probe` + 极简/专家 UI 切换 + SDK 浏览按钮 | 界面与接口已落地 | ✅ |
| P10 | macOS `.app` 助手与构建脚本 | ad-hoc 签名 + 产物仅作 build artifact 上传 | ✅ |
| S1 | 会话令牌（只校验写接口） | POST/PUT/PATCH/DELETE 校验，GET 放行 | ✅ |
| S2 | `requirements-lock.txt` 逐条 pin + sha256 | release.yml 改 `-r` 整份安装 | ✅ |

批次验收线：`python -m pytest tests -q` 600 passed / 23 skipped；ruff F,E9 全绿；Windows / Linux / macOS / PR Fast Gate / Release 五条流水线全绿。v0.19.1 另修 procutil 会话登记、macOS 发版流程与 5 条平台假设。

外部评审未采纳项（如给 `build.classify` 加 `game/**.rpy -> None`）均附理由，不在本表重复。

## 十、2026-12-10 外部工具发现统一（v0.20.0）

来源：用户现场报告"7-Zip 装了却报未找到"（实际装在 `D:\小厂\7-Zip`）。
侦察发现不是个例：ffmpeg / ffprobe / java / keytool / 体检各自写了一份
"which + 写死 C:\Program Files"，装到非默认盘就是五处一起误报。

| # | 事项 | 结果 | 状态 |
|---|---|---|---|
| D1 | 统一外部工具查找口径 | 新增 `rtools/toolpath.py`：PATH → App Paths → 注册表安装目录（HKCU/HKLM × 32/64）→ 常见安装位；6 处调用全部收口 | ✅（带单测） |
| D2 | 7-Zip 装非默认盘 | 实测 `find_7zip()` → `D:\小厂\7-Zip\7z.exe`；两个真实 RAR（RAR5 stored / 压缩）解包成功 | ✅ |
| D3 | App Paths 图形版陷阱 | 登记的是 `7zFM.exe`，取父目录再找命令行 `7z.exe`；单测钉住 | ✅ |
| D4 | ffprobe 与 ffmpeg 同捆 | ffmpeg 找得到时去它旁边找 ffprobe | ✅（带单测） |
| D5 | macOS 发版 Python 版本 | `Release (macOS)` 构建从 3.12 抬到 3.13，与 CI（macOS）同版本 | ✅（workflow_dispatch 实跑 success，2m08s） |

口径取舍：没有做"扫 Uninstall 注册表按产品名猜目录"——7-Zip 安装器本来就写
`Path`/`Path64`，JDK 有 JAVA_HOME 与厂商目录，ffmpeg 无安装登记；再叠一层
按名字模糊匹配只会变慢且更容易猜错。

## 十一、2026-12-10 CI 节流（v0.20.0）

来源：用户"优化 CI 路线，减少对 GitHub 服务器的性能浪费"。
改造前一次代码推送要跑 6 份全量测试（Windows 与 Linux 3.12 各重复一遍），
macOS 一条按 10x 计费；只改文档也照样全跑。

| # | 事项 | 结果 | 状态 |
|---|---|---|---|
| D6 | 文档推送不触发流水线 | `paths-ignore` 覆盖 docs / *.md / LICENSE / screenshots / issue 模板 | ✅ |
| D7 | 删除重复流水线 | `ci-pr.yml` 的测试项与主 CI 完全重复（e2e 标记实际为空）；独占的 `node --check` 并入主 CI 与 Linux CI | ✅ |
| D8 | macOS 不再逐提交跑 | 只在 PR / 手工 / 夜跑；直推 main 由当日夜跑兜底（有意取舍） | ✅ |
| D9 | 取消与超时 | 四条流水线 `concurrency + cancel-in-progress`；`timeout-minutes` 15–40 | ✅ |
| D10 | Linux 矩阵按事件取 | PR 3.12+3.13，直推 main 只 3.13 | ✅ |

口径：合并前的 PR 保留完整门禁（Windows + Linux 双版本 + macOS），
合并后的 main 只做一次快速确认；**没有砍掉任何一项被测能力**，
砍掉的是同一件事重复做。

## 十二、2026-12-10 成品转 WebP 撞上游戏自读图片头（现场事故）

来源：《青芽季遇》0.0.4 成品瘦身（in_place + 成品转 WebP + 反编译）产物启动即报
`cannot read image size`，游戏打不开。根因是游戏 `bgfit.rpy::_bg_size` 只认 PNG/JPEG 头，
换 WebP 后返回 `(0,0)`，触发发行态硬失败。详细复盘见 STATUS「2026-12-10 晚」。

| # | 事项 | 结果 | 状态 |
|---|---|---|---|
| D11 | 游戏侧 `_bg_size` 认 WebP | VP8 / VP8L / VP8X 三种子头；465 张实图与 Pillow 逐一比对 0 不一致；缺件仍 `(0,0)` | ✅ |
| D12 | 纠正「删脚本即还原」 | `i18n.js` 八语 + `index.html` + `pipeline.py` 警告改为「原图已替换，删脚本只还原引用，回滚用备份包/原始成品」 | ✅ |
| D13 | 机器判定「游戏是否自读图片字节」 | 不做：真阳性靠猜、假阴性更误导；改为运行警告里硬要求「转换后启动一次成品」 | ⬜ 有意不做 |
| D14 | 成品转 WebP 的默认状态 | 维持默认关闭（实验项），不改 | ✅ 不变 |

## 十三、2026-12-10 KSRE 开源成品首测：两条口径修正

来源：用户「去网上下一些开源的 renpy 项目测试压缩能力」。样本 = KSRE v2.0.5
（Katawa Shoujo Re-Engineered，Ren'Py 8.5.3；代码 MPL-2.0 / 素材 CC-BY-NC-ND，
只在本机跑，不进仓库、不进 CI、不分发），1.4GB Windows 成品，2198 个资源里
2183 个封在 6 个 `.rpa` 里。复盘见 STATUS「2026-12-10 深夜」。

| # | 事项 | 结果 | 状态 |
|---|---|---|---|
| D15 | 预估按「默认档真能拿到」算 | 成品模式改按同名重压实测比例（PNG 15% / JPG 8%）；工程模式维持 60%（有源码可改写引用） | ✅ |
| D16 | 目录输入补交付 | 工作副本搬进输出目录（同名、同盘 rename 瞬时），输出目录一定有可交付物；重跑原地复用不漂移 | ✅ |
| D17 | 实验项在异质成品上验证 | KSRE 上跑 `--remap` / `--decompile` / `--png-quant` 并做启动冒烟 | ✅ 1080p 备份复测，关闭转场到主菜单。对照限制见 [STATUS](STATUS.md) |
| D18 | 视频提示指向真实开关 | 旧文案说「本版本暂不自动处理（二期功能）」——`--videos` 早就在了；改成「默认档不动，要压得开实验项『压缩视频』，兼容风险最高」，`est_saving` 仍留 0（默认档确实不动） | ✅ |
| D19 | 成品转 WebP 与画质档的关系 | **已定：不改默认。** 保守档 q95 转出的 WebP 常比原图大 → 全部 skipped（KSRE 抽样 20/20）。落地：界面八语文案 + `--remap` 文档写明「只在均衡/极限档有体积收益」；运行结果新增「N 张转了反而更大，已保留原图」告警 | ✅ |
| D20 | 引用查找性能悬崖 | 已修：脚本文本并一份 + C 级子串预筛，未引用资产 ≈ 0 成本（`4eab509`） | ✅ |
| D21 | remap 空转告警 | 已修：开了开关却 0 转换时明说原因与解法（`cd08cfa`） | ✅ |
| D22 | 转换不可达时要说清 | KSRE 316 个脚本、1897 张图，`ref_index` 命中 **0**（脚本用字符串拼路径）⇒ 转换整条不可达。已加告警：说明「没找到可静态识别的引用、只做了同名压缩与字体瘦身」，并指路工程模式 | ✅ |

## 十四、2026-12-10 商业成品达标：三条新路 + 一张实测阶梯

目标：KSRE 这类「资源全封 rpa + 脚本动态拼名」的商业成品，体积压到 ≤60%。

| # | 事项 | 结果 | 状态 |
|---|---|---|---|
| D23 | `--max-image-dim` 接线 | 降采样同名写回，rpa 内也生效；1920=9.1%、1280=26.3% | ✅ |
| D24 | 视频支持 `.mkv` | 商业成品视频几乎全是 mkv；同容器重编约 0.75 | ✅ |
| D25 | 封包内换 WebP | 放开 remap 的 `not a.in_rpa`；改名重建；images.rpa 595→188MB | ✅ |
| D26 | 转换目标目录不存在导致静默失败 | rpa 内路径在盘上没建，转换写不进去且不计失败；已先 mkdir | ✅ |
| D27 | 降采样 + 换格式串行叠加 | 已做：缩过的图继续转 WebP，两笔收益都记账（images.rpa 595→52.5MB） | ✅ |
| D28 | 视频并行度 | 已按同一批素材比较并发数与混合队列（D35）；本轮保留现有共享队列。 | ✅ |

## 十五、2026-12-11 晚：交接前的流水线复核（已完成）

开工第一件事查流水线，发现白天那批把 CI 跑红了。修完顺带把「按机器算的量」
这条规矩写进项目，不留口头约定。

| # | 事项 | 结果 | 状态 |
|---|---|---|---|
| D29 | 视频线程数按核心数分档 | 原来是 `cpu//6`、最小 1 线程：2 核的 CI runner 上算出 1，撞红老测试（本机 28 核算 4，所以本地全绿、流水线全红）。改成纯函数 `_video_threads()`：≤4 核→2、≤8 核→3、更多→4。下限 2 是硬约束（单线程 VP9 编码大文件会超时），上限 4 保留 | ✅ |
| D30 | 分档逻辑的回归覆盖 | 新增 `tests/test_video_threads.py`：三档取值 + 下限恒 ≥2 + 上限恒 ≤4 + 「把 cpu_count 换成 2 后重算仍 ≥2」。原老测试只在导入时断言一次，换机器就测不到分档 | ✅ |
| D31 | 八语 WebP 选项指引 | 已同步八语与首页默认说明，见 D34。 | ✅ |
| D32 | APK 路径对齐新能力 | 2026-12-14 已接通：`slim_apk` 支持 `--max-image-dim`（含 gui/雪碧图/动图/Live2D 豁免）、`--videos`（含 AV1 8.0+ 门控）、`--png-quant`、`.flac`/`.m4a` remap、`zipalign -p` 页对齐与 `saved_by_kind`，CLI 与 Web APK 页同步上线 | ✅ |

## 十六、2026-12-11 夜：1920 档实测对照 + 界面错话订正（实测完成，门禁例外见 STATUS）

上一轮（38.2% 那档）是**手机画质**（长边 1080 + q≈70 + 视频重编码）。
用户明确要求补**保 PC 画质那一档**（长边 1920）的真实数字——此前只有推算、
没有实测，不能当承诺用。

| # | 事项 | 结果 | 状态 |
|---|---|---|---|
| D33 | 1920 档实测 | 1469.5 → 590.2 MiB，节省 59.84%。逐图检查 1,890 张，应缩未缩 0；8 张背景的画质指标均优于 1080。启动到界面；严格零异常未通过，原包对照有相同 Discord 异常。 | 实测完成，启动例外见 STATUS |
| D34 | 八语 WebP 选项指引 | 工程开关只管工程。无脚本源码的成品可使用各语言对应的「成品强行转 WebP」；带字面引用的源码成品可自动转换。八语、默认中文与两种成品行为均已通过专项。 | ✅ |
| D35 | 视频并行度实测（D28） | 单独编码 20 段视频，4/8/16 路耗时中位数为 171.24/158.67/162.22 秒。152 图加 16 视频时，独立双队列比共享队列少用 4.12 秒，但图片全部完成晚约 40 秒。保留现有默认值。 | ✅ |
| D38 | 成品内回滚说明 | 已在最终交付脚本回读确认：完整回滚须使用原始成品或备份。 | ✅ |
| D37 | 工程转格式、量化、小文件与增大的封包遵守尺寸上限 | 工程与成品、冷热缓存、小于 1 KiB 的图片及增长的 RPA 均已用合成产物验证。RPA 实际增加 6,111 字节，清单如实记录为负节省。 | ✅ |
| D36 | JPEG 缩小后字节增加时仍应遵守尺寸上限 | 显式设置尺寸时保留缩小结果。旧 1920 成品有 69 张应缩未缩，另有 3 张符合豁免；首次修复后只剩 5 张被小文件门槛漏过，见 D37。 | ✅ |

## 十七、v0.20.0 发布后验证

<a id="d39"></a>

### D39 Windows 正式版在默认临时目录下启动失败（根因已确证）

2026-12-12 下载正式版复测时，一台 Windows 机器上的两个程序均无法正常启动。仅为测试进程指定独立临时目录后，版本查询通过。详见[交接单](HANDOFF-2026-12-12.md)。

- **2026-12-14 复核确证根因**：实测 `icacls %LOCALAPPDATA%\Temp` 显示本机用户 `%TEMP%` 目录继承了 30 余条沙箱/外部 SID 写入 ACE（如 `<Host>\CodexSandboxUsers:(OI)(CI)(M)`）。PyInstaller 6.22.3 单文件引导器会对 `%TEMP%` 做安全校验，发现非本用户/非管理员的可写权限后主动拒绝创建 `_MEI*` 并报 `Could not create temporary directory!`。属**宿主机共享临时目录 ACL 触发上游引导器安全拦截**，非 RenPySlim 代码缺陷；按安全原则不修改宿主机系统临时目录 ACL，遇到此环境的机器只需将 `TEMP`/`TMP` 指向独立私人目录即可正常运行。

## 十八、2026-12-14 完美成品全面升级（已完成）

| # | 事项 | 结果 | 状态 |
|---|---|---|---|
| D40 | 压缩能力全面补齐 | 假透明剥离（WebP/PNG）、PNG 数学无损 8 位索引色降深、Vorbis VBR 动态质量、Opus 音频 + 7.4+ fail-closed 门控 + 单声道、`.flac`/`.m4a`/`.opus`、工程 `.mkv`、成品音频 remap、成品 RPA 内 PNG 量化、视频无损/高码率音轨重压缩、`renpyslim.toml` 分目录规则、按类型分包 RPA、APK D32 全部接进主流程 | ✅ |
| D41 | 兼容性与智能校验 | `remap.build_remap_script` 升级为链式回调 + 线程递归保护 + `RENPYSLIM_DISABLE_REMAP` 熔断（保兼容 `parse_remap_mapping` 与 Python 语法）；`ast_scanner.scan_script_patterns` 动态模板保护正式接入；成品模式接入同大版本 SDK 智能软 lint；APK `zipalign -p` 自动回退 | ✅ |
| D42 | 前端小白级打磨与报表 | 网页防误拖放与路径拖拽、选路自动切模式、工程/成品场景一键预设卡、保守档+remap 防空转联动条、“只优化不打包”提到主区、结果页前后对比 + `.bar-stack` 分类条 + 离线 `report.html` + 成品 lint 结果、APK 高级抽屉、原生弹窗换自绘组件、设置页 7-Zip 灯与一键复制命令、八语 `i18n.js` 齐全 | ✅ |
| D43 | Ren'Py 专属 7-Zip（RPA 封包箱） | `rtools/rpa.py` + CLI `rpa inspect/extract/pack/dedup` + Web `/api/rpa/*` 与侧边栏「RPA 封包箱」：免解压浏览、按类型/搜索筛选、纯内存图片/脚本预览、SHA-256 重复块分析与一键无损去重重建、`safe_join` 防 zip-slip | ✅ |
| D44 | 实景画质试压对比器 + 旗舰压缩/洞察 | `#previewmodal` 拖动分屏前后对比（字节/尺寸/PSNR dB）；PNG→WebP 智能无损抉择、JPEG 元数据剥离、`oxipng`/`pngquant` 自动发现加速；Opus 语音目录自动 `voip`+单声道；工程大小写不一致隐患扫描（`case_mismatches`）；分析洞察卡+搜索/类型过滤；执行 5 步流水线状态+计时；高管级离线 `report.html` | ✅ |

## 十九、2026-12-28 图标/符号字体兼容（青芽季遇现场，已完成）

现场：RenPySlim 0.21.0 对《青芽季遇》发布工程跑 `optimize --mode project --preset balanced --no-cache`
时，`game/fonts/tabler-icons.ttf`（1,964,868 B / 5,469 字形）被剃成 3,052 B / 7 个全角标点，
邮件信封等 Tabler 图标全部空白。根因是 `.rpy` 字符串里的 `"\uf93f"`、`"\ueae4"` 未按转义还原，
扫描字符集里没有图标码位；图标字体又走了 global 档，且缺少图标/符号字体保护与告警。

| # | 事项 | 结果 | 状态 |
|---|---|---|---|
| D45 | `.rpy` 转义与 PUA 字符正确进入字符集 | 扫描 `.rpy/.rpym/.py` 字符串字面量时还原 `\uXXXX`/`\UXXXXXXXX`/`\xXX` 等转义（原始字符串与转义反斜杠按 Python 语义处理），标签归属用还原后的文本；新增 `is_text_char` 把私用区/兼容表意符纳入字符集（修掉 `isprintable()` 滤掉 U+EAE4 的隐藏 bug）；工程/成品/APK/独立字体工具共用同一实现 | ✅ |
| D46 | 图标/符号字体默认保护 | 按 cmap 的私用区/兼容表意符/符号占比识别图标/符号字体，或「经 displayable 的 font 属性引用且几乎不覆盖游戏文本」判定；默认跳过字体瘦身、保留全部字形；支持 `renpyslim.toml` 的 `exclude` 排除与 `--no-font-subset` 全局关闭；工程/成品/APK 同口径 | ✅ |
| D47 | 字体瘦身诊断 | 报告/结果新增 `font_glyph_audit`（瘦身前后的总字形、图标/私用区码位）；删除 PUA/图标码位或保留字形骤减时写入 warnings；图标/符号字体不再报「缺普通字母/标点」的误导性警告 | ✅ |
| D48 | 回归测试 | 新增 `tests/test_icon_fonts.py` 10 条：displayable `font` 属性引用 + `"\uf93f"` 转义 + 无 `.rpyc` 输入，断言输出字体保留图标码位；覆盖 `exclude`、`--no-font-subset`、PUA 删除/字形骤减告警、displayable 判定、APK/成品/独立字体工具路径；全量 814 passed / 23 skipped | ✅ |

## 二十、2026-12-28 环境状态一键下载依赖（v0.23.0 已发布）

> 说明：以下 D49–D59 为当日此前几轮的工作记录，其中逐版本固定哈希、未 pin 日志和 BtbN/checksums.sha256 口径已被本轮替换；当前信任模型见下一节以及 README/STATUS/ARCHITECTURE/SECURITY。

| # | 事项 | 结果 | 状态 |
|---|---|---|---|
| D49 | 受管依赖下载安装核心 | 新增 `rtools/depinstall.py`：白名单 `sdk` / `ffmpeg`；SDK 用 GitHub 官方 Release 资产 digest + renpy.org `checksums.txt` 双源交叉核对（不一致拒绝），FFmpeg 用 ffmpeg.org 列出的第三方 BtbN Release 资产 digest + 同 Release `checksums.sha256` 互核（同一发布方，非独立双源）；下载进同盘 staging → 校验 → 安全解压 → 版本自检 → 换入；失败/取消清理、回滚失败保留并告知备份路径 | ✅ |
| D50 | 受管目录与发现/接口集成 | 只装到 `~/.renpyslim/tools`，不写 PATH/注册表；`toolpath` 纳入 managed FFmpeg，`packager.find_sdk` 只读扫描 managed SDK，装完清 ffprobe/编码器缓存；`POST /api/env/install`、`/api/env/uninstall`（令牌+本机校验），复用重任务队列 `kind=install`；`/api/env` 增加 `installable`/`tools_dir`/`environment.managed`/`active_installs`；同一依赖活动安装返回既有 job，刷新后前端接回轮询，安装登记与卸载删除互斥 | ✅ |
| D51 | 设置页交互、免责声明与八语 | 缺 SDK / FFmpeg 显示一键下载、进度/取消、下载页与 winget 命令兜底；受管项显示“由本工具下载”与删除确认（检查全局任务忙闲）；每次下载弹出独立免责声明：初始焦点在正文、默认未勾选、确认禁用、焦点陷阱、Esc/遮罩取消；正文写明 SDK 官方来源、FFmpeg 第三方 BtbN 构建、安装时会运行下载包版本命令自检；下载轮询原地更新不重建环境卡；安装历史标题去中文化；5 个进度日志 code、任务种类、4 个免责声明文案与嵌套键补齐 8 语 | ✅ |
| D52 | 安全与鲁棒性加固 | 下载/元数据仅允许白名单主机（含最终跳转主机）；单包下载上限 600 MiB；下载前按压缩包 4 倍估空间；暂时性失败重试一轮；zip 解压前条目数 ≤6 万、解压后 ≤2 GiB 并复核磁盘空间；版本自检输出须匹配源版本（master 快照例外）；只清理超 6 小时 staging，不按时间删 `.old-*`；FFmpeg exe 移动进 payload | ✅ |
| D53 | 回归测试与真实联网验收 | `tests/test_depinstall.py` 40 条 + `tests/test_dep_disclaimer.py` 4 条离线用例全过，另有免责声明 Node DOM 行为测试与 i18n 嵌套键校验；真实下载验收 FFmpeg 9.1（205,918,044 B，18.0s）与 Ren'Py SDK 8.6.2（164,555,105 B，14.5s）均通过校验、落位与运行自检；全量 857 passed / 23 skipped / 2 failed（限制沙箱 `taskkill /T` 既有环境问题）/ 1 warning；ruff、node --check、pip check 通过 | ✅（v0.23.0） |
| D54 | 三席子代理交叉审查与修复 | sec/logic/ux 只读审计；已修 P1 三项（弹窗焦点、自检披露、FFmpeg 来源口径）与 P2（磁盘峰值、回滚备份、安装/卸载竞态、刷新恢复、轮询焦点、历史标题、测试假绿等）；残余（后端错误未本地化、中间跳转未逐跳校验、无 PGP/pin/MotW、无真实浏览器验证）记入 [审查台账](AUDIT-2026-12-28-DEPINSTALL-REVIEW.md) | ✅ |
| D55 | 依赖错误码与八语本地化 | `DepInstallError` 带 `code`/`params`；安装/卸载接口返回 `error_code`/`error_params`，任务对象与 `jobs.json` 同步保存；前端 `trError()` 按 20 个 `ERROR_CODES` 翻译，中文保留后端原文；安装任务取消用 `dep_cancelled`。三条新日志（扫描开始/跳过、未 pin）也补齐八语 | ✅（v0.23.0） |
| D56 | 取消语义与跳转校验 | 解析来源、下载连接都可在连接/退避中立即取消；取消落在换入完成后按成功收尾；逐跳校验重定向（非白名单/非 HTTPS 在下一步前拒绝）；固定哈希 pin（SDK 8.6.2、FFmpeg 9.1），同版本不一致拒绝、新版本记未 pin。真实联网复验命中 pin（FFmpeg 10.97s、SDK 13.39s） | ✅（v0.23.0） |
| D57 | 扫描与来源标记 | 自检前可用 Windows Defender 扫描（报毒中止；不可用/出错则跳过）；自检后给最终 exe/dll/pyd 等写 Mark-of-the-Web（ZoneId=3）；真实联网落位的 FFmpeg/ffprobe 与 SDK 可执行文件均读到标记；沙箱内 Defender 不可用按设计跳过 | ✅（v0.23.0） |
| D58 | SDK 卸载范围、POSIX 过滤与更新提示 | 安装写 `.renpyslim-sdk.json`，卸载只删本版本目录与标记、保留其他内容；无清单旧布局仅唯一 SDK 目录时可删；POSIX 受管候选跳过不可执行启动器；八语环境卡写明更新需先删除再重新下载 | ✅（v0.23.0） |
| D59 | 无头浏览器验收与最终门禁 | Chromium 无头实测真实页面 22/22 通过（焦点/勾选/禁用、无障碍树、焦点陷阱、Esc 恢复、小屏滚动、下载进度、受管态、英文错误码），证据见 [浏览器验收](evidence/2026-12-28-depinstall-ui/README.md)；定向 86 条；全量 **875 passed / 23 skipped / 1 warning / 0 failed**（收集 898 条，本轮完整执行）；ruff、node --check、node tests/ui_workflows.cjs、pip check 通过。读屏器实机与 PGP 验签仍是明确边界 | ✅（v0.23.0） |

## 二十一、2026-12-28 依赖校验免维护整改（v0.23.0 已发布）

| # | 事项 | 结果 | 状态 |
|---|---|---|---|
| D60 | Ren'Py SDK OpenPGP 验签 | 新增 `rtools/openpgp.py`（窄范围、fail-closed 的 clearsign 验签器：RSA + SHA-256/512、强制固定公钥指纹与签名签发者）和 `rtools/renpy_release.py`（内嵌 Ren'Py 发布公钥，指纹 `FAFD149844CD47EA464BA5C810B3CD3B7EB31D66`）。SDK 现在先验证 `renpy.org` checksums.txt 的 PGP 签名，再按签名保护的 SHA-256 下载核对；GitHub Release 摘要若存在必须一致，缺失不阻断（信任锚是签名）。新增 `dep_signature_failed` 错误码。 | ✅ |
| D61 | FFmpeg 切换到 Gyan.dev + WinGet 清单 | FFmpeg 改取 ffmpeg.org 列出的 Gyan.dev 完整构建（`GyanD/codexffmpeg` Release 的 `ffmpeg-<版本>-full_build.zip`，稳定数字版本）；哈希必须同时等于 GitHub 资产摘要与 `microsoft/winget-pkgs` 的 `Gyan.FFmpeg` installer 清单哈希。新增 `rtools/winget_manifest.py` 窄解析器（不引入 PyYAML），逐项校验 PackageVersion、x64、zip、安装 URL 与 SHA-256；清单未收录/结构不符分别报 `dep_manifest_missing`/`dep_manifest_invalid`。 | ✅ |
| D62 | 移除逐版本 pin 并同步错误码/文案 | 删除 `_PINNED_SHA256`、`_verify_pinned_hash`、`dep_pin_mismatch`、`dep_unpinned` 与 master 静态回退；依赖进度日志 code 由 8 变 7，依赖错误码由 20 变 22。八语 `dep_disc_body` 改写为 Gyan.dev / OpenPGP / WinGet 口径，`env_install_limits` 下载体积估为 150–300 MB；旧 BtbN/checksums.sha256 文案已清除。 | ✅ |
| D63 | 离线测试与真实联网复验 | 新增 `tests/test_openpgp.py` 6 条、`tests/test_winget_manifest.py` 8 条，更新/扩充 `tests/test_depinstall.py`（54 条）与免责声明/错误码测试；依赖相关定向共 82 条通过。真实联网（临时 HOME）：FFmpeg 9.1 完整构建 264,268,459 B，12.65s 安装并通过 WinGet/GitHub 双源核对、MotW、卸载；SDK 8.6.2 164,555,105 B，12.99s 安装并通过 PGP、MotW、卸载。Defender 在本机受限环境不可用，按设计跳过。 | ✅ |
| D64 | 浏览器与系统无障碍复验 | 无头 Chromium 真实页面 25/25 通过（新免责声明文案、令牌、焦点/禁用、ariaSnapshot、完整 `Accessibility.getFullAXTree`、小屏滚动、进度、受管态、英文错误码、无 JS 错误）；另以离屏有头 Chromium + PowerShell UIAutomationClient 读取 Windows 系统无障碍树，3/3 通过（环境卡片按钮、弹窗 Window/dialog、CheckBox、Button 及初始禁用）。Windows Narrator 语音未启动；UIA 是读屏器消费的同一系统接口。 | ✅ |
| D65 | 文档与门禁 | README/STATUS/ARCHITECTURE/SECURITY/审查台账/证据 README 已写入新信任模型与边界；全量 **889 passed, 23 skipped, 1 warning, 0 failed**（收集 912 条），ruff F/E9、node --check、node tests/ui_workflows.cjs、pip check 全部通过。 | ✅（v0.23.0） |

## 二十二、2026-12-28 安全告警排查（v0.23.0 已发布）

| # | 事项 | 结果 | 状态 |
|---|---|---|---|
| D66 | Dependabot #48（Pillow ImageMath） | `GHSA-rr9w-vmjp-9cg9` / `CVE-2026-137940`，影响 `pillow<=13.0.0`。2026-12-28 临时新增 `rtools/pillow_guard.py` 屏蔽未使用的 ImageMath 入口；2027-01-02 Pillow 13.1.0 发布后，已抬高 `requirements.txt` 下限、`requirements-lock.txt`（84 个制品 SHA-256）、`SECURITY_BASELINE["pillow"]` 与 `pyproject.toml` 下限至 `13.1.0`，删除 `rtools/pillow_guard.py` 及其三处调用，并用 `tests/test_pillow_security.py` 验证修复版本与 `INT32_MIN` 边界。 | ✅（2027-01-02 已升级 13.1.0 并移除过渡防护） |
| D67 | CodeQL #44（异常文本回传） | `POST /api/env/uninstall` 不再把 `str(DepInstallError)` 回传；异常只写服务端日志，响应固定中文文案 + `error_code=dep_uninstall_failed`（其他语言沿用模板）。新增回归测试 `test_api_uninstall_error_hides_exception_detail`。 | ✅（已推送，CodeQL 重扫关闭） |
| D68 | CodeQL #45（URL 子串判断） | `tests/test_depinstall.py` 的下载回退桩改用 `urllib.parse.urlsplit(req.full_url).hostname == "www.renpy.org"`；运行时代码无同类写法。 | ✅（已推送，CodeQL 重扫关闭） |
| D69 | 复核、证据与文档 | 全量 **902 passed, 23 skipped, 1 warning, 0 failed**（收集 925 条，新增 13 条安全回归）；`uvx pip-audit -r requirements-lock.txt` 只有 Pillow 这一条且无修复版本；ruff、node --check、ui_workflows、pip check 通过。新增 [安全告警排查记录](AUDIT-2026-12-28-SECURITY-ALERTS.md)，同步 SECURITY / STATUS / ARCHITECTURE / requirements 备注。 | ✅（v0.23.0） |

## 二十三、2026-12-31 v0.23.1（已发布）

#49 与 #50 已合并，涵盖依赖安装、校验及回滚、归档读写、引用查找、任务与界面性能。D66 已于 2027-01-02 Pillow 13.1.0 发布后完成升级并移除过渡防护。

| # | 事项 | 处理结果 |
|---|---|---|
| D70 | 大映射表接入 Remap v2 | 仅在开启重映射时使用，兼容旧映射、成品二次运行与 APK 编译失败回退，保护同名文件 |
| D71 | 补齐持续集成 | Intel 全量测试步骤与试构建通过，夜跑收尾异常见 D77。Linux 属性测试、无头浏览器离线报告验收和类型检查通过 |
| D72 | 补丁发布与回归 | 已复核 #49、#50 与 D17、D39、D66。两个 Windows 程序和清单均已下载核验，见 [发布记录](STATUS.md) |
| D73 | D17 复测发现反编译统计遗漏 RPA | 合并散文件与封包内脚本的成功、跳过、失败统计和警告 |
| D74 | 同名压缩缺少 HTML 明细 | 正常处理与缓存命中均记录压缩前后字节数 |
| D75 | D17 复测发现重复翻译 | 只保留实际改写引用的反编译副本，不删用户源码。原有 1,813 条与新增 49 条映射均已在游戏自带引擎读通 |
| D76 | 字体未缩小误记失败 | 工程、成品和 APK 保留原文件并按跳过处理，真正的异常仍报失败 |
| D77 | 暂停 macOS 自动检查 | 移出每日夜跑，取消 PR 自动测试和版本标签试构建，保留两个手动工作流。Windows 和 Linux 照常运行 |

## 二十四、2027-01-02 CLI CI/CD 体积预算闸门与 Markdown 摘要

| # | 事项 | 结果 | 状态 |
|---|---|---|---|
| D78 | `analyze` CI/CD 闸门与 Markdown 摘要（路线图 §2.2.5） | 抽取 `charset.plan_font_charset` 为唯一实现（`pipeline._font_slim_plan` 改为别名）；工程只读分析 `AnalysisReport` 补齐 `missing_glyphs`（跳过图标/符号字体与 `renpyslim.toml` 排除字体）；新增通过 Pyright 严格检查的 `rtools/ci_gate.py`（已并入 Linux 3.13 CI Pyright 检查）；CLI `analyze` 接入 `--max-total-mb`、`--fail-on-missing-glyphs`、`--fail-on-case-mismatch`、`--markdown-summary`（未传时输出字段完全兼容旧版，失败保留完整报告并置 `gate_failed: true`、exit 1、历史记 `failed`；`dist`/`apk` 下仅工程可用项诚实标 `skipped`；Markdown 表格单元格转义防注入）。回归测试见 `tests/test_ci_gates.py`。 | ✅ |
