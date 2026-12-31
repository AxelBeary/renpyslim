# RenPySlim 架构说明书（面向维护者与 AI agent）

> 读完本文件应能回答：每个模块干什么、数据怎么流、哪些红线不能碰、
> 加新功能从哪下手、怎么测试和打包。需求与待办见 [BACKLOG.md](BACKLOG.md)。

## 1. 项目定位与形态

Ren'Py 游戏资源瘦身与打包工具。**一台引擎、两个入口**：

- 图形界面：`main.py` 启动本地服务（uvicorn + FastAPI）→ 浏览器打开 `web/static/index.html`
- 无头模式：`cli.py`，全程 JSON 输出（stdout），日志走 stderr

设计公理（一切决策的根）：**默认安全、可反悔、没变小不动手、原件优先**。

### CLI 输出契约（含中断）

结果 JSON 走 stdout、过程日志走 stderr，两者不混。所有结果顶层有 `ok`，
失败带 `error`；**三种出口都守这条**：

| 出口 | stdout | 退出码 |
|---|---|---|
| 成功 | `{"ok": true, ...}` | 0 |
| 失败 / 参数错误 | `{"ok": false, "error": "...", "usage": ...}` | 1 |
| 用户中断（Ctrl+C） | `{"ok": false, "error": "用户已中断", "interrupted": true, "kind": ..., "command": ...}` | 130 |

中断也是 JSON 出口（issue #40）：`cli.main` 捕获 `KeyboardInterrupt`，流水线
取消标志触发的 `PipelineCancelled` 在各命令处单独收口，二者都由
`cli._fail_interrupted` 落一份结果 JSON 后返回 130（128 + SIGINT）；
`full` 进打包段前把 SIGINT 交还默认处理器，否则 Ctrl+C 会被取消标志的
处理器静默吞掉。中断路径不吞清理逻辑——子进程（`procutil.kill_children`）、
临时目录、部分清单与任务历史照旧收尾；历史仍按既有约定记 `status=error`
（`tests/test_cli_history.py` / `test_cli_job_history.py` 锁住），也不写崩溃转储。

## 2. 目录与模块职责

```
main.py            GUI 入口：端口选择、单实例转发、托盘、浏览器拉起
cli.py             无头入口：argparse 子命令 → 同一套引擎
web/
  app.py           FastAPI：API 层（薄），任务队列（JOBS 内存表 + jobstore 历史）
  static/index.html 三件套宿主页：HTML 结构 + 首屏防闪内联脚本
  static/styles.css 样式：设计令牌、亮暗主题、可访问性（焦点/减动效/对比度）
  static/i18n.js   八语字典、日志句式翻译、语言/主题注册表
  static/app.js    业务逻辑：导航、分析/优化/APK/字体流程、结果渲染
rtools/            核心引擎（不依赖 Web/CLI，可独立调用与测试）
  models.py        数据结构：AssetInfo/Issue/AnalysisReport/ChangeRecord/Progress
  config.py        档位（conservative/balanced/aggressive）、保底字符集、选项
  scanner.py       资源扫描（两步：先数总数再逐个报进度），ffprobe 元数据
  analyzer.py      报告生成：问题/建议/优先级/预计节省
  analysis.py      `analyze` 命令的唯一实现：解压/模式判定/多成品拒绝/只读扫描
                   （CLI 与 Web 都只做外壳，分析口径改这里一处即可；
                   interfaces 里不准再出现第二份扫描-分析-字符集流程）
  charset.py       字符集提取（工程/成品/独立三种来源）、缺字对账、健壮编码；
                   按翻译语言分桶与引擎内置界面安全字（多语言感知，v0.16.0）；
                   `.rpy` 字符串转义还原与 PUA/图标码位保留（is_text_char）
  font_guard.py    图标/符号字体识别与字形审计（cmap 图标/兼容表意符/符号占比，
                   或 displayable 的 font 属性引用且低正文覆盖；前后字形核对）
  font_optimizer.py 字体瘦身（临时文件策略 + 空壳防御 _sanity_check）
  font_tool.py     独立字体瘦身流程（TTC/OTC 拆分、字符清单导出）
  image_optimizer.py 图片优化（临时文件策略，没变小不替换）
  audio_optimizer.py FFmpeg 转码（run_quiet 无窗口）
  video_optimizer.py 视频重编码（实验性，默认关；同编码安全重编，AV1 实验选项）
  refs.py          RefIndex：引用查找与改写（左右守卫、长路径优先、编码往返）
  cleanup.py       垃圾清理（限已知安全位置）、重复检测、无引用检测、隔离区
  verifier.py      官方 lint 验证（全分支 suspects 键、cp936 解码回退）
  rpa.py           RPA 封包读写（白名单反序列化，新旧格式自适应，改名替换重建）
  sdk.py           SDK 启动器解析（renpy.exe / renpy.sh 统一口径、执行位人话提示）
  toolpath.py      外部工具统一发现（PATH → App Paths → 注册表 → 常见安装位）；
                    受管目录 ~/.renpyslim/tools 也纳入 ffmpeg/ffprobe 查找
  depinstall.py    设置页一键下载依赖（仅 Windows：Ren'Py SDK / FFmpeg）：
                    内置白名单；Ren'Py 官方 checksums 的 OpenPGP 验签；
                    FFmpeg 的 WinGet 安装清单哈希 + GitHub 摘要互核；逐跳主机校验
                    + 体积上限 + 安全解压 + Defender 扫描（可用时）+ 版本自检
                    + Mark-of-the-Web 后整体落位；结构化错误码；
                    只装到工具数据目录，不改 PATH / 注册表
  openpgp.py       极窄 OpenPGP clearsign 验签器（RSA + SHA-2，固定公钥指纹）
  renpy_release.py 内嵌 Ren'Py 发布公钥/指纹与 checksums 校验入口
  winget_manifest.py WinGet installer YAML 的窄解析器（只取校验所需字段）
  pillow_guard.py  Pillow <13.1.0 的 ImageMath 过渡屏蔽（GHSA-rr9w-vmjp-9cg9）；
                    修复版发布后随下限抬升一起删除（当前源码不使用 ImageMath）
  archives.py      zip/7z/RAR/tar 系解压（GBK 中文名还原、密码编码重试、安全解压）、
                   成品定位、回包（跟随输入格式）、zip/tar 执行位往返（POSIX）
  packager.py      SDK 发现、官方打包调度（平台非空/合法校验）、RPA 归档配置注入、用户配置
  apk.py           APK 瘦身（x- 前缀体系、重打包保字节、重映射注入、三种签名）
                   与只读预分析 analyze_apk（读 ZIP 条目表，不解包不改原包）
  remap.py         运行时重映射脚本生成（B9，py2/3 双兼容）
  decompile.py     脚本反编译封装（unrpyc，解锁无源码成品的格式转换）
  vendor/unrpyc/   内嵌第三方源码：unrpyc v2.x（MIT，署名见 THIRD_PARTY_NOTICES）
  cache.py         增量缓存（SHA-256 + 动作键，原子写入，2GB 淘汰）
  backup.py        工作副本与强制备份 + ensure_free_space 磁盘预检（含 10% 余量）
  jobstore.py      任务历史持久化（~/.renpyslim/jobs.json，心跳 + 进程判活）
  crashdump.py     崩溃转储（~/.renpyslim/crashes/，保留 20 份）
  updater.py       GitHub Releases 自更新检查（失败静默）
  pipeline.py      编排层：run_project（A线）/ run_dist（B线）/ run_dist_smart；
                   并行任务调度（_run_jobs）与取消支持
  utils.py         fmt_size 等公共小工具
  runtime.py       端口登记文件、干净退出
  procutil.py      run_quiet：外部调用统一收口（Windows 不弹黑框；
                   POSIX 独立会话 + 进程组终止）；任务 scope 的取消标记
                   与落盘前检查点（cancel_scope / check_cancelled / TaskCancelled）
tests/             pytest：conftest.py 统一 sys.path；按功能分文件
docs/              BACKLOG.md（需求事实源）、本文件
assets/            图标资源（icon.ico/icon.png，exe 与托盘共用）
```

依赖方向（只许从上层指向下层）：
`main.py / cli.py / web/app.py → rtools.pipeline → 各功能模块 → models/config/procutil`
**rtools 内部禁止反向依赖 pipeline**；新增模块放在功能层。

**"同一件事只写一份"的硬约束**（血泪教训，均为实际发生过的口径分叉）：

| 一件事 | 唯一实现 | 曾经重复导致 |
|---|---|---|
| 分析一个输入 | `rtools.analysis.analyze_input` | 多成品压缩包在 GUI 里被静默取第一个、各平台内容丢失 |
| 工程/成品判定 | `rtools.analysis.detect_mode` | 同一条 zip 在 GUI 判 project、CLI 判 dist |
| remap 预检 | `rtools.remap.check_remap_support` | APK 与成品两套版本文件识别规则各自漂移 |
| 权限位归一化 | `rtools.archives._set_unix_mode` / `_member_write_mode` | tar 与 zip 会得到两套权限 |
| 安全遍历目录树 | `rtools.archives.walk_tree` | junction 穿透后备份包泄漏工程外文件 |
| 记账 | `_ChangelogFlush.absorb`（经调用方 aggregate） | 同一条记录被并两次，saved_bytes 翻倍 |

新增功能时先在这张表里找一遍：能挂到既有实现上就别再开一份。

## 3. 两条主流程

### A 线（工程）run_project
复制工作副本（或 in_place 先强制备份）→ 扫描 → 字符集+缺字对账 →
附加检测（废资源/重复/缺字，只报告）→ 图片/音频/字体优化 →
引用改写（仅转换成功的进 rename_map）→ 垃圾清理 → 可选隔离 →
官方 lint → 输出 analysis.json / changelog.json / charlist.txt / validation.txt
→（full 模式续接 packager 打包，可注入 RPA 归档配置）

### B 线（成品）run_dist / run_dist_smart
压缩包输入先解压定位 → 复制工作副本 → 扫描（散落 + RPA 解包）→
rpy 检测（有源码解锁格式转换）→ 优化（默认同名；RPA 内资源优化后重建封包）→
引用改写（仅带源码时）→ 垃圾清理 → 无引用检测（默认只标记）→
报告 →（smart 模式回包成 zip）

**实验性重映射（v0.23.1）**。成品和 APK 共用 `remap.build_remap_files`。
仅显式开启且通过引擎和回调预检才会转换。累计至少 256 条且无同名数据文件时，
脚本在初始化时读取 `rtools_remap.json`。成品预检读取旧表，写入前再核对，
先落数据再换脚本。外置表损坏、未知版本或带手工目录规则时停止追加。
APK 只在编译成功时写入脚本和对应的 `x-rtools_remap.json`。
完整回滚请使用原包或备份。

**RPA 记账事务（issue #37 / #38）**——封包内资产先在解包目录里优化，
再靠重建封包换进交付物，所以它们的收益与改动记录都只是**暂记**：

- `_RpaLedger`：每个封包一本账。资产优化完 `stage()` 挂账（不进
  `saved`、不进 `records`）；封包重建成功且确实变小才 `commit()`
  ——该封包的资产记录过账，而**节省按封包净变化记账**，暂记的资产收益
  作废（索引/格式开销可能吃掉甚至反超资产收益，两者相加会重复记账）。
  没变小 / 重建失败 / 同名封包多份 / 找不到原包一律 `discard()`。
- 选**丢弃**而不是标 `reverted`：`records` 记的是"改过什么"，没落地的
  改动本就不该出现；标一条 reverted 反而要读者自己再减一遍，且
  `saved_bytes` 与记录条数仍然是错的。
- `_ChangelogFlush`：取消/异常出口的落清单视图。`absorb()` 把异常带出来
  的本批成果折进清单（封包内资产只转交账本），`saved` 在**落盘那一刻**
  现取——旧版在调用方汇总/扣减之前就写盘，写出去的是过时的数字。
  成功出口与部分出口共用同一个视图，保证一次运行只有一个记账口径。
- 恒等式：`saved_bytes = 散落资产收益 + 已提交封包的净变化`，在
  成功 / 部分成功 / 取消 / 异常四个出口都成立。取消时账本里还没提交的
  收益单列在 `changelog.json` 的 `rpa_pending_bytes`，只报数不计入节省。
  回归测试见 `tests/test_rpa_changelog_accounting.py`。

### C 线（APK）apk.slim_apk（实验性）
解开 APK zip 清单 → 只提取 assets/x-game/ 下的图/音/字体（x-renpy 引擎不碰）→
从包内 rpyc 提字符集 → 逐个优化；开了 --remap 则图转 WebP/音转 OGG，
用 SDK 编译重映射脚本（rpyc）注入 x-scripts → 重打包（未动条目逐字节保留，
旧签名移除）→ zipalign 对齐 → 三种姿势签名（原钥匙/自有钥匙/--gen-key 现场造）

### C 线前置：APK 只读预分析（apk.analyze_apk）
`analyze` 识别 `.apk`（CLI 自动识别或 `--mode apk`；Web 的 `/api/analyze`
按后缀路由）→ 只读 ZIP 条目表：统计条目数、可优化资源、脚本数、签名与
Ren'Py 结构 → 复用 analyzer 分别按“默认档”和“开启重映射”算两套预估 →
`report.mode = "apk"`，顶层 `apk` 汇总（apk_size/total_entries/optimizable/
size/script_count/signed/est_saving/est_saving_remap/remap_gain/
has_renpy_layout）。全程不解包、不建工作目录、不改原包；CLI 对非 APK 路径传
`--mode apk` 直接失败。

### 接口层与横切（web/app.py）
- 任务模型：重任务同一时刻只跑一个（JOBS 内存表 + 排队），只读分析不排队；
  `/api/job/{id}` 轮询日志，日志条目含 `stage` / `message` 与可选的
  `code` / `params`（稳定 snake_case 键 + 数值/名称上下文，前端按 code 做
  八语翻译，未覆盖项回退原文/旧句式）。`Progress.emit` 对旧两参回调保持兼容。
- 任务历史：Web 与 CLI 任务命令由 `jobstore` 落盘 `~/.renpyslim/jobs.json`
  （`RENPYSLIM_HOME` 可改目录），最多 50 条；`GET/DELETE /api/history` 与
  CLI `history` 读写同一份记录；`env` / `history` 等查询命令不记录；运行态靠心跳
  （>180 秒判陈旧）+ 进程判活改判 interrupted；只存摘要字段。
- 请求路径：所有接口的路径参数先过 `web/app.py::_local_path`——realpath
  归一化（折叠 `..`）、要求绝对路径、按需校验存在性、拒绝 NUL；文件操作只用
  归一化后的路径，避免“校验的路径”和“使用的路径”不一致。
- 安全动作：`POST /api/reveal` 只接受“绝对 + 存在”的本机路径，拒绝 UNC/
  网络共享；目录用 Windows Shell 打开，文件用 Shell 定位选中（不拼
  explorer 命令行、不执行文件本身）。
- 平台校验：`packager.validate_platforms` 是 CLI 与 Web 的唯一口径；空列表
  或未知平台在查 SDK、建工作目录、跑优化之前报错（CLI JSON 失败，Web 400）。
- 磁盘预检：`backup.ensure_free_space` 在复制工作副本、写 in_place 备份、
  APK 解包/回写前检查目标盘空间（另加 10% 余量），不足时抛人话错误。

### AV1 引擎门控（issue #42，工程/成品同一口径）

`--av1` 只在**目标引擎确认 >= 8.0** 时才真正生效，判定是 fail-closed 的：

1. 有 `game/script_version.txt` → 按它判定（文件存在但解析不出来，**不**回退
   到 SDK——那份文件说的就是引擎版本，拿本机 SDK 猜只会掩盖问题）；
2. 没有该文件 → 用 SDK 版本兜底（工程模式多半还没生成版本文件，而实际
   打包用的就是那个 SDK，所以它的版本即目标引擎版本）。SDK 优先取调用方
   显式指定的那个（CLI `--sdk` / Web 设置里的 SDK 目录）；工程模式在打包前
   就判定 AV1，此时显式 SDK 还没被 `find_sdk` 记住，必须由调用方传进
   `run_project(..., sdk=)`，否则首跑会误判成"拿不到 SDK"；
3. 两者都拿不到 → **停用 AV1**，按普通编码处理，并在 warnings 里给出
   `AV1_DISABLED_WARNING`（说明为何停用 + 怎么解除：写 `game/script_version.txt`
   或指定 `--sdk`）。

实现在 `rtools/packager.py`：`av1_decision()` 是唯一下定论的地方（返回
`(是否生效, 版本来源)`），内部用私有 `_av1_engine_version()` 取版本；常量
`AV1_MIN_ENGINE_VERSION` / `AV1_DISABLED_WARNING` 供两条线共用。`run_project`
与 `run_dist` 都只调 `packager.av1_decision`——**两条线禁止各写一份 if**，
也不允许再有只读版本文件的旁路判定（取版本的函数刻意保持私有）。

视频缓存键 `vid|preset|{0,1}|ext` 里的那一位取的是**最终生效值**（`use_av1`），
门控停用时缓存不会与 AV1 产物串用。

判定只依赖本机文件与 SDK，**不做任何网络查询**；开关关着时不必调用
`sdk_version()`（会起一次 `renpy --version`），避免为已关的功能付外部进程开销。

### 平台分层（Windows / POSIX，v0.18.0 / issue #26 第一阶段）

口径：**Windows 仍是一等公民**（发行版 exe 只有 Windows 一份，签名与分发形态不变），
**Linux 源码运行已支持**；macOS 的代码层通用化已在 GitHub macOS runner 上跑通
全量测试与 .app 构建（2026-12-05），**真机与公证仍未验证**。
所有平台差异集中在下面三处，业务模块不再各写一套 if：

- **SDK 启动器解析：`rtools/sdk.py`**——唯一的"先找启动器再执行"入口。
  候选顺序按平台：Windows 是 `renpy.exe → renpy.sh`（行为零变化），POSIX 反过来
  `renpy.sh → renpy.exe`。官方 Linux SDK 目录里两个文件并存，固定 exe 优先会选中
  Linux 上跑不起来的 Windows exe（EACCES）。`find_launcher()` 只判"存在"（discovery 口径），
  `require_launcher()` 才判 renpy.sh 的执行位并抛人话错误（提示 `chmod +x`）——
  把"有没有 SDK"和"能不能执行"分开，避免跨平台备份目录里的 renpy.exe 被误判成无 SDK。
  lint（verifier）、distribute / android_build（packager）、APK remap（apk）全部收口。
- **进程组：`rtools/procutil.py`**——POSIX 上外部工具普遍是"壳脚本 + 真进程"
  （`renpy.sh`→python、`gradle`→java、`apksigner`→java），只杀直接子进程会留下孙进程
  继续占管道与文件，表现为"超时/取消后卡住不返回"。因此 `run_quiet` 在 POSIX 上默认
  `start_new_session=True` 让子进程自成进程组，终止时对**整个进程组**发 SIGTERM，
  宽限期后 SIGKILL；只对"本模块自己起的会话"按组杀（`_OWN_SESSION_PIDS` 登记，
  拿不准就单杀，绝不误伤自己所在的进程组）。Windows 侧保持 `taskkill /T` 不变。
- **压缩包：`rtools/archives.py`**——zip / 7z / RAR 之外新增 tar 系
  （`.tar` / `.tar.bz2` / `.tbz2` / `.tar.gz` / `.tgz` / `.tar.xz`），
  后缀按**最长匹配**识别（`Path("x.tar.bz2").suffix` 只是 `.bz2`，不能直接用）。
  两条策略值得记：
  - **解压按"不信任包内容"**：成员名先拒绝对路径 / `..` / NUL，再用 realpath 收敛、
    按**路径分量**比对是否仍在目标目录内（不用 `str.startswith`，否则 `dest_evil`
    这种同前缀兄弟目录会被放过去）；不创建设备文件 / FIFO；3.12+ 额外先过标准库
    `data_filter` 做双层校验，3.11 只跑自家校验。
  - **链接落成普通文件**：符号链接与硬链接都不创建链接，而是复制目标内容
    （`_tar_write_link_as_file`）。这样从根上没有"跟随包外链接写出去"这条路，
    同时保住官方 Linux 包里常见的解释器/库软链，不会解出跑不起来的半成品；
    目标不在包内或尚未解出时告警跳过，绝不猜内容。
  - **执行位与空目录保留**：0755 启动脚本往返仍是 0755，空目录不丢；
    回包**跟随输入格式**，zip 进 zip 出、`.tar.bz2` 进 `.tar.bz2` 出。
  - **zip 同样往返执行位（Issue #41）**：解压侧按
    `mode = (external_attr >> 16) & 0o777` 取 mode，**只认 `create_system=3`**
    （Unix 打包工具；Windows 工具留 0，那 16 位里没有 Unix 语义），非零才应用；
    回包侧每个普通文件成员写 `external_attr = mode << 16` 并置 `create_system=3`。
    归一化（剥 setuid/setgid/sticky、只留 `0o755` 集合内的位）与 tar 系**共用**
    `_set_unix_mode` / `_member_write_mode`，不存在第二份实现。
    **Windows 行为零变化**：zip 的还原平台判断单点收在 `_zip_extract_member`
    （`os.name != "posix"` 直接不 chmod），回包固定 0644——与改动前一致，
    NTFS 上执行位本就无从体现。`_set_unix_mode` 本身**不带**平台判断：
    tar 系在 Windows 上照旧会跑一遍 `os.chmod`（`0444` 会真的设成只读），
    那是 issue #26 起就有的行为，不因 zip 的新需求去动它。

Web 侧另有两处平台分支，都在 `web/app.py`：`_local_path` 的 POSIX 分支以 `/`
为根（相对路径 / NUL / 网络路径照旧拒绝）；`_open_in_desktop` 在 macOS 用
`open -R` / `open`、Linux 按桌面环境挑文件管理器再退回 `xdg-open` / `gio open`，
无 `DISPLAY` / `WAYLAND_DISPLAY` 时明确失败。两者都**只走参数列表、不经 shell**。

**安全红线不因平台分层而改变**——工作副本、没变小不替换、引用门控、引擎目录保护
（`renpy/`、`lib/`、`assets/x-renpy/`）四条的判定与实现与平台无关，
POSIX 分支只是把"根"和"怎么调用外部程序"换了个写法，没有放宽任何一条。

### 环境状态一键下载依赖（Windows，2026-12-28）

设置页「环境状态」的**一键下载安装**只覆盖 Ren'Py SDK 与 FFmpeg 两项，仅 Windows 开放；
7-Zip、Java 提供下载页（7-Zip 另有 winget 命令），oxipng、pngquant 只在环境统计里显示是否就绪，
没有安装入口。边界与实现：

- **免责声明门禁**：每次点击下载前弹出八语免责声明；初始焦点在正文且卡片滚回顶部、勾选默认
  未选中、确认按钮默认禁用、焦点在弹窗内循环；Esc/遮罩/取消关闭并恢复原焦点。正文写明 SDK
  来自 Ren'Py 官方、FFmpeg 来自 ffmpeg.org 清单里的第三方 Gyan.dev 构建、安装时会先在临时目录
  运行下载包的版本命令确认可启动、不运行安装器。API 要求 `disclaimer_ack=true`，但这是调用方
  自报的确认位，只防误调用，不能证明有人阅读；服务端不保存“弹窗已展示”的证据。
- **入口与互斥**：`POST /api/env/install` 与 `/api/env/uninstall` 只收 `id ∈ {sdk, ffmpeg}`，
  不接受 URL；写接口走同一套本机 Host/Origin 校验与会话令牌中间件。安装登记与卸载删除由
  `_ENV_OP_LOCK` 互斥；同一依赖已有运行/排队中的安装任务时，安装接口返回既有 job id（不重复
  排队）；`/api/env` 返回 `active_installs`，页面刷新/多标签后前端重新接上轮询。卸载在任何任务
  运行或排队（含不入队的只读分析）时拒绝。
- **来源与完整性（不靠本仓库逐版本 pin）**：
  SDK 从 GitHub 官方 `renpy/renpy` Release API 取最新稳定版的 `renpy-<版本>-sdk.zip` 资产；
  `renpy.org/dl/<版本>/checksums.txt` 先由 `openpgp.py` 用内置 Ren'Py 发布公钥验签（指纹固定，
  来源见 `renpy_release.py`），再从签名保护的正文取 SDK 的 SHA-256。GitHub 资产摘要若存在也必须
  一致；缺失不阻断，因为信任锚是签名。下载优先 renpy.org，失败退回 GitHub 资产地址。
  FFmpeg 从 ffmpeg.org 下载页列出的第三方 Gyan.dev 构建（`GyanD/codexffmpeg` Release）取最新
  稳定版 `ffmpeg-<版本>-full_build.zip`；哈希来自 `microsoft/winget-pkgs` 的 `Gyan.FFmpeg`
  installer 清单（`winget_manifest.py` 的窄解析器），并且必须等于该 Release 的 GitHub 资产摘要。
  两个来源不一致、清单结构不符或 GitHub 摘要缺失都拒绝。WinGet 清单由该仓库维护者随版本更新，
  所以不用在本仓库登记每个版本；WinGet 尚未收录的新版会被明确拒绝（`dep_manifest_missing`），
  不会静默装旧版。只有 Ren'Py 轮换签名公钥、WinGet 清单结构或发布路径变化时才需要改代码。
  Ren'Py 信任其发布签名私钥；FFmpeg 信任发布方与 WinGet 清单维护方两个来源；没有绝对安全。
  元数据与下载的每一跳跳转都由自定义 redirect handler 校验（不是只看最终 URL），只允许白名单
  HTTPS 主机（api.github.com / raw.githubusercontent.com / github.com / GitHub 下载 CDN / renpy.org）；
  元数据与暂时性下载失败自动重试一轮，重试退避和建立连接都可被取消。
- **落位**：`~/.renpyslim/tools`（`RENPYSLIM_HOME` 可隔离）——`tools/ffmpeg/` 放
  `ffmpeg.exe`/`ffprobe.exe`/许可文件，`tools/sdk/` 放版本目录。下载进同盘临时 staging →
  SHA-256 校验 → `archives.extract_archive` 安全解压 → 本机有可用 Windows Defender 时扫描
  （报威胁中止，扫描器不可用/出错则跳过并记 `dep_scan_skip`）→ 实际试跑版本命令 → 给最终
  payload 的 exe/dll/pyd 等写 Mark-of-the-Web（`ZoneId=3`，写入失败只记日志不阻断）→ 旧目录
  先改名备份、新目录换入（失败尽力改回旧目录）→ 清 staging；FFmpeg 的 exe 采用移动进 payload，
  不再复制第二份。若换入失败且自动恢复旧目录也失败，错误文本会给出备份路径；`.old-*` 目录不再
  按时间自动清理，留给用户手工恢复。取消/失败不会留下新的正式目录；若取消落在换入已完成的
  瞬间，任务按成功（`done`）收尾，不能把已装好的依赖报成“已取消”。
- **下载边界与校验**：单个包下载上限 600 MiB；下载前按压缩包 4 倍估算初始所需空间，解压前
  读 zip 中央目录：条目数上限 6 万、解压后总量上限 2 GiB，并按解压后总量复核磁盘空间；解压后
  版本自检输出必须包含源元数据里的版本号（FFmpeg 只接受稳定版本号；Gyan zip 的版本自检通过
  后只保留 ffmpeg/ffprobe 与许可文件）。超 6 小时的残留 staging 自动清理。
- **卸载范围**：FFmpeg 只删 `tools/ffmpeg`；SDK 安装时在 `tools/sdk` 根部写
  `.renpyslim-sdk.json` 记录本次版本目录，卸载只删清单记录的目录和标记（旧布局无清单且
  只有一个 SDK 目录时才删该目录），根下其他文件/目录保留，最后只在空目录时 `rmdir` 根；
  拒绝符号链接/越界子目录。POSIX 上受管 SDK 候选用当前平台可执行的启动器校验（无执行位的
  共享 Windows SDK 不会遮蔽原生 SDK）。
- **任务与前端**：复用重任务队列（`kind=install`）与 `/api/job/{id}` 的进度、取消、历史；
  预期失败（`DepInstallError`，网络/校验/磁盘/来源变化）只出人话错误，不写崩溃转储。安装历史
  标题只存产品名，由任务历史的种类标签本地化；`DepInstallError` 带稳定 `code`（必要参数在
  `params`），接口返回 `error_code`/`error_params`，任务对象与 `jobs.json` 同步保存，安装任务
  取消使用 `dep_cancelled`。前端 `trError()` 用八语 `ERROR_CODES` 翻译；中文界面保留后端原文，
  其他语言用模板，缺 code 时回退原文。下载轮询只原地更新进度文本/进度条/取消按钮，不重建
  整块环境卡（避免焦点与点击丢失）；队列轮询发现其他标签页的安装任务出现/结束时会刷新环境
  状态。
- **发现**：`toolpath.find_ffmpeg/find_ffprobe` 的候选目录与 `packager.find_sdk()`
  （`_managed_sdk_candidates()`，只读不写配置）纳入受管目录；装完后 Web 层清掉
  `scanner` 的 ffprobe 缓存与 `audio_optimizer` 的编码器缓存，避免"灯亮了任务还说没有工具"。
- **局限在界面写明**：仅 Windows、仅两项、下载与解压占用、网络访问 GitHub/renpy.org 可能慢、
  最新稳定版不保证适配老工程、第三方软件不保证绝对安全无毒、不写 PATH/注册表、可删除
  本工具下载的那份；已安装受管版本要更新须先删除再重新下载（卡片文案已注明）；下载失败
  退回下载页，7-Zip/FFmpeg 另有 winget 命令。FFmpeg 依赖 WinGet 仓库已收录该版本，刚发布的新版
  可能要等清单更新；Ren'Py 签名公钥轮换或 WinGet 清单格式变化时需要更新工具；Defender 扫描是
  best-effort，失败/不可用会跳过。

## 4. 安全红线（修改任何代码前先读这里）

1. **原件不动**：一切改动先落在工作副本；in_place 必须先强制备份 zip
2. **没变小不替换**：所有优化器先写临时文件，比较后才 replace
3. **引用门控**：查不到字面引用的资源绝不改名（图片因引擎自动加载机制
   永远不参与废资源判定与改名）
4. **引擎目录保护**：成品模式 `renpy/`、`lib/` 一律不碰；APK 模式 `assets/x-renpy/` 同样不碰
5. **隔离不删除**：无引用文件只移入 `_rtools_quarantine`，永不直接删
6. **空壳防御**：字体瘦身结果与预期字形数偏差过大即拒绝，原字体保留
7. **编码无损往返**：脚本读写用 utf-8 → gb18030 降级链，禁止 errors="replace" 后回写
8. **pickle 白名单**：RPA 索引反序列化只放行基础类型 + _codecs.encode
9. **外部调用无窗口**：所有 subprocess 走 procutil.run_quiet
10. **空间不足不动手**：工作副本/备份/APK 解包回写前先过 `ensure_free_space`
11. **预分析只读**：APK 预分析只读 ZIP 条目表，不解包、不建工作目录、不改原包
12. **路径动作不执行文件**：`/api/reveal` 只接受绝对存在本机路径（拒绝 UNC/
    网络共享），只用 Windows Shell API 打开/定位（不拼命令行）
13. **中断也是 JSON 出口**：CLI 的 Ctrl+C 不许裸退出（-2 / 无输出），必须经
    `cli._fail_interrupted` 输出 `ok:false` + `interrupted:true` 并返回 130；
    中断路径不得吞掉子进程 kill、临时目录清理与历史收尾
14. **图标字体不误瘦**：`.rpy` 字符串类转义（`\uXXXX` 等）必须还原进字符集，
    私用区/图标码位不得被 `str.isprintable()` 过滤；图标/符号字体默认整字保留、
    不做子集化（工程/成品/APK 同口径），删掉 PUA/图标码位或保留字形骤减必须告警

### 2026-11-27 交叉审计加固（与上面红线配套）

13. **包内名字不触发删除**：压缩包顶层目录名不可信，交付目录撞名时只用
    `_unique_dir` 换序号，绝不 `rmtree` 已存在目录；无 wrapper 的包里也
    不会删掉刚产出的工作副本。
14. **取消按任务隔离**：外部进程登记时带任务令牌（`procutil.task_scope()`），
    取消只杀本任务的子进程；Web 每个 job、直接调用 `_run_jobs` 的流水线
    各自持令牌，并发只读分析不受影响。
15. **工作副本/备份不跟随链接**：符号链接与目录联接不复制、不备份，
    与扫描「不跟链接」和体积预检口径一致，避免工程外数据进入产物。
16. **任务历史跨进程串行**：`jobs.json` 的读-改-写用 `jobs.json.lock`
    建议锁串行化，Web 与 CLI 并发写不再丢记录（进程内 `_LOCK` 保留）。
17. **只读格式回包降级**：7z/RAR 只能解不能写，回包统一降级 zip 并提示，
    不再等优化跑完才在最后一步失败。
18. **不可信包的权限位**：tar 解压只还原 0755 以内的位，剥离
    setuid/setgid/sticky（与 3.12 `data_filter` 口径一致）。
19. **取消不留账外产物**（issue #39）：取消是协作式的，且两条腿都要落地——
    - **外部进程**：`kill_children()` 先给任务令牌落下持久取消标记
      （`procutil.cancel_scope`），再由 `run_quiet` 在 `Popen` 之前与登记
      `_ACTIVE` 之后各查一次，已取消就拒绝启动/立即终止。旧版只对
      `_ACTIVE` 拍一次快照，取消瞬间还没轮到起子进程的 worker 之后照样
      会起 ffmpeg/renpy，跑完谁也说不清。
    - **纯 Python 优化器**：Pillow/fontTools 中途打断不了，就在**落盘点**
      之前查一次（`procutil.check_cancelled`，图片/音频/视频/字体/缓存
      复制都有）。于是口径统一为"要么不留痕，要么留痕且记账"：取消后
      替换/删除不再发生；一旦发生过（取消前）就必然进 `partial_results`
      与 `changelog`。
    - **收尾顺序**：`_run_jobs` 取消后先 `shutdown(wait=True,
      cancel_futures=True)`（未开始的撤掉、已开始的等退出），再收集**全部**
      已完成的 future，最后抛携带完整 `partial_results` 的
      `PipelineCancelled`；调用方（工程线 `_run_batch` / 成品线 `_aggregate`）
      把这批结果记进 records/saved/failed/skipped 后再上抛，落清单只走
      一个入口，不会重复计数。
    - 代价：取消要等正在跑的纯 Python 任务退出（不可中断）。这是有意的
      取舍——"等一会儿但账目对得上"胜于"立刻返回但清单与产物打架"。

## 5. 扩展指南

### 新增一种优化器（如视频压缩，见 BACKLOG B7）
1. 建 `rtools/video_optimizer.py`，遵循"临时文件+没变小不替换"范式；
   在 `replace`/`unlink` 之前调 `procutil.check_cancelled()`，并把
   `TaskCancelled` 原样上抛（别被 `except Exception` 归成 failed），
   取消才不会留下账外产物（见第 4 节第 19 条）
2. `config.py` 加选项字段（默认关 = 安全）
3. `pipeline.py` 两条线的优化循环各接一个分支
4. CLI/Web 加对应开关，tests/ 加回归测试
5. 更新 BACKLOG 状态

### 新增一个界面区块
前端是零构建三件套：`index.html` 只放结构与 `data-i18n` 标记，
`styles.css` 放样式，`i18n.js` 放八语字典与日志句式，`app.js` 放业务逻辑。
卡片（card）+ switchMode 控制显隐；任务类操作统一走“POST 提交 →
`/api/job/{id}` 轮询日志”模式，勿改回同步阻塞。新增文案必须八语齐全
（`tests/test_i18n.py` 与 `tests/test_frontend_v017.py` 会拦缺键）；
新增交互请继续用原生按钮 + aria 属性，并给危险动作套 `confirmDanger`。
装 Node 的环境可跑 `node --check web/static/i18n.js web/static/app.js` 做语法闸
（CI 不强制，测试在无 Node 时自动跳过）。

### 修改 RPA/封包格式相关代码前
必须读 rtools/rpa.py 头部注释（官方格式对照），改后必须补
"非空前缀条目 + 多段条目"两类用例的测试。

## 6. 测试与构建

```
.venv\Scripts\python -m pytest tests -q      # 全量回归（提交前必跑）
.venv\Scripts\python -m compileall -q rtools cli.py web/app.py   # 快速语法检查
node --check web/static/i18n.js && node --check web/static/app.js  # 可选：装 Node 时查前端语法
build_exe.bat                                # 产出 dist\RenPySlim.exe
```

- 前端三件套的语法闸是可选的：`tests/test_frontend_syntax.py` 在 PATH 里
  没有 Node 时自动 skip，有 Node 时必须通过 `node --check`；CI 不额外装 Node。
- 构建配方**只有 `RenPySlim.spec` 一份**（旧名遗留的 RenPyToolbox.spec 已于 2026-10-13
  删除）；build_exe.bat 与 release.yml 都走 `-m PyInstaller --noconfirm RenPySlim.spec`
  （bat 用 `.venv\Scripts\python.exe` 同一条命令，CI 用流水线解释器），
  不得在任何一方内联重复参数（防配方分叉）。
- 依赖双口径：`ci.yml` 按下限装最新（上游破坏性发布的 canary）+ `pip check`；
  `release.yml`（Windows，发版产物）额外以 `-r requirements-lock.txt` 整份安装
  （该文件带 sha256，pip 会自动进 `--require-hashes`；直接拿它当 `-c` 也触发 hash
  模式，会与内联包冲突）。`release-macos.yml` 用从 lock 派生的纯版本约束
  （`-c _constraints.txt`），因为 pyobjc-* 只发 macOS wheel、进不了跨平台 hash 清单；
  macOS 产物只作构建产物、不进 Release。改依赖的四步仪式与
  下限口径见 `docs/CONTRIBUTING.md`「依赖更新」，由 `tests/test_deps_lock.py` 机械对账。
- 测试文件按功能命名：test_core（RPA/引用/字体/图片）、test_features（第二批功能）、
  test_archives、test_font_tool、test_progress、test_empty_shell、test_rpy_dist；
  v0.17 批次另有 test_jobstore、test_cli_history、test_apk_analysis、
  test_backup_space、test_packager_platforms、test_web_v017、test_frontend_*、
  test_log_codes；v0.18.0（issue #26）新增 test_posix_support（启动器解析、本地路径
  POSIX 分支、桌面文案与 reveal、进程组终止）与 test_archives_tar（tar 系解压/回包、
  执行位、越界与特殊条目拦截）；issue #41 新增 test_archives_zip_mode（zip 执行位
  往返、setuid 剥离、Windows 写的条目不被凭空加执行位）。测试数量以
  `pytest tests -q` 实际收集为准，文档不写死。
- 平台 CI 编排（2026-12-10 按“少烧服务器”重排，口径看下表）：
  `ci.yml` 覆盖 Windows 主流程（`pip check` + ruff + 前端 `node --check` + 全量
  pytest）；`ci-linux.yml` 在 ubuntu-latest 上跑 `pip check` + ruff + 全量 pytest +
  CLI 冒烟 + 无头 Web 启动；`ci-macos.yml` 装 Homebrew ffmpeg/7-Zip 后跑全量测试与
  最小 PATH 冒烟（macOS 侧 2026-12-05 才首次全绿）；`ci-nightly.yml` 每日 3.12 ×
  三平台兜底；两个 release 工作流按标签构建产物。
  2026-12-31 起 macOS 夜跑、试构建使用 `macos-26-intel`，PR 和手动 CI 保留
  `macos-latest` 的 arm64 验证。Intel 夜跑用隔离的 conda-forge 环境提供
  FFmpeg、FFprobe 和 7-Zip，避免在没有 Homebrew 预编译包时从源码构建。
  Linux 3.13 另外运行 [扩展检查](CONTRIBUTING.md#extended)。

  | 流水线 | PR | 直推 main | 夜跑 | 计费权重 |
  |---|---|---|---|---|
  | CI（Windows 3.13） | ✓ | ✓ | − | 2x |
  | CI (Linux) | ✓ 3.12+3.13 | ✓ 3.13 | ✓ 3.12 | 1x |
  | CI (macOS) | ✓ 3.13 | − | ✓ 3.12 | 10x |
  | CI (Nightly) | − | − | ✓ 3.12 × 3 平台 | 2x+1x+10x |

  三条成本规则：①只改文档（`docs/**`、`**/*.md`、LICENSE）的推送不触发任何流水线；
  ②同分支新推送取消上一次未跑完的（`concurrency + cancel-in-progress`），排队中的
  任务不再继续计费；③10x 的 macOS 不逐提交跑，直推 main 由当日夜跑兜底——代价是
  macOS 回归最多晚 24 小时被发现，这一条是**有意接受**的取舍，不是遗漏。
  2026-12-10 删掉了 `ci-pr.yml`：它跑的全量 pytest 与 `ci.yml`/`ci-linux.yml`
  完全重复（`-m "not e2e"` 的 e2e 标记当时一条都没有），唯一独占的 `node --check`
  已并入上面三条。
  Linux 的源码运行说明见 AGENTS.md「Linux / macOS 源码运行」；
  打包路径尚未在装有官方 Linux SDK 的真机上实跑过，别把 CI 绿灯当成打包已验证。
- 真实样本 E2E 惯例：优化 → lint/启动验证 → 对比体积，产物路径在 _sample/
- exe 首次启动慢属杀软扫描正常现象，勿误判为卡死

## 7. 已知技术债与重构触发器

| 债务 | 触发重构的条件 |
|---|---|
| pipeline.py 中工程/成品两套优化循环存在重复 | 新增第三类优化器或第三种模式时，抽取统一 optimize_asset 层 |
| 运行态任务表仍存内存（JOBS），重启后只剩 jobstore 的历史摘要 | 要做断点续跑/跨重启接管时，把运行态也落盘或引入外部队列 |
| Web 日志翻译依赖 code 覆盖度；未覆盖的 code 与警告回退原文（中文） | 前端翻译层扩键，或后端给新日志补稳定 code 时 |
| app.js 仍偏大（已从 index.html 拆出，零构建不引打包器） | 超过 ~2500 行或出现明显模块边界时，再按视图拆文件 |

## 8. 约定

- 用户面向文案：人话，错误必须带"下一步怎么办"
- 新文件必须有模块 docstring；公开函数写明安全语义
- 版本号在 `rtools/__init__.py`（__version__），API /api/env 与 CLI --version 暴露
- 任何拍板结论（做/不做）当天回写 BACKLOG.md
