# RenPySlim 交接状态（2026-12-31）

## 当前版本：v0.23.1

[下载与更新说明](https://github.com/AxelBeary/renpyslim/releases/tag/v0.23.1) · [本版自动检查](https://github.com/AxelBeary/renpyslim/actions?query=branch%3Av0.23.1) · [待办](BACKLOG.md)

- 合入 #49、#50。修复依赖安装、校验和回滚、归档处理与任务管理问题，减少封包读写、重复解压、引用查找及界面渲染耗时。
- 实验性重映射支持大表。成品或 APK 的映射累计满 256 条时优先使用外置 JSON，遇到同名游戏文件时保留内嵌格式。成品重跑合并旧表，APK 先编译后落包。还原原图仍需备份。
- 修复成品反编译遗漏封包统计、未改写脚本导致翻译重复注册、未缩小字体误计失败和离线报告缺压缩明细。只随成品保留实际改写过引用的反编译源码，用户原有源码保留。
- Linux 3.13 加入 [扩展检查](CONTRIBUTING.md#extended)。macOS 试构建按两个程序的实际架构命名，产物仅供验证。
- 本地 Windows 全量 **947 passed / 23 skipped / 1 warning**，警告来自重复 ZIP 条目测试。pip check、Ruff F/E9、Node 语法与交互回归、Pyright 四模块及两项扩展测试通过。Ren’Py 8.6.2 验证映射文件读取和脚本编译。
- [D17](BACKLOG.md) 使用已优化的 KSRE 1080p 备份进行本地复测，未取得原始发行包。三项实验选项联用后，量化 7 张，新增 49 条映射。保留旧表 1,813 条，四个未缩小字体原样跳过，资源处理失败 0。反编译成功 308 个、跳过 1 个，另有 1 个含样式翻译的脚本无法反编译，保留原编译脚本。8.6.2 lint 未通过，12,082 条疑似问题与输入副本逐条相同。游戏自带 8.5.3 在 SDL 虚拟显示的软件渲染下与对照同样遇到 Tile 转场异常。在独立测试副本关闭转场后进入主菜单，逐条检查 1,862 个映射的可加载性并比对完整文件内容，全部一致。未添加探针的输出副本沿用关闭转场的独立偏好，运行 27 秒无游戏异常。未覆盖硬件渲染与完整剧情。
- [D39](BACKLOG.md#d39) 已定位为宿主临时目录权限触发 PyInstaller 限制。冒烟使用独立 TEMP/TMP，不修改系统权限。D66 的 Pillow 13.1.0 在 2026-12-31 复核时仍未发布，保留过渡防护和 Dependabot #48。

### 2026-12-31 发布核验

- 标签 `v0.23.1` 指向 `46dd816`。[Windows 发布](https://github.com/AxelBeary/renpyslim/actions/runs/52982187208) 成功，GitHub 最新正式版已核对。下载三个附件并与 GitHub 资产摘要逐个比对，两个 exe 同时通过 `SHA256SUMS.txt` 校验。PE 产品版本均为 0.23.1，控制台程序在独立 TEMP/TMP 下通过 `--version`、`env` 和 `analyze`。
- [macOS 试构建](https://github.com/AxelBeary/renpyslim/actions/runs/52982187059) 完成 ad-hoc 签名、CLI 和本地服务冒烟，产物 `renpyslim-macos-x86_64` 仅上传 Actions。
- 标签之后的 `af225e4` 仅调整夜跑与文档。Intel 运行器上 Homebrew 在 13 分钟后仍在编译依赖，改用独立预编译工具环境后安装耗时 18 秒。FFmpeg、FFprobe 与 7-Zip 运行验证通过。[三平台 3.12 夜跑](https://github.com/AxelBeary/renpyslim/actions/runs/52983651546) 的三组全量测试步骤均通过，但 macOS 卡在 `Complete job` 超过 25 分钟，已请求强制取消该次运行。Windows / Linux 3.13 CI 和 CodeQL 通过。
- 同日暂停 macOS 自动检查。夜跑仅覆盖 Windows 和 Linux，PR 和版本标签均不再触发 macOS 任务。保留[手动测试与试构建](ARCHITECTURE.md#ci-platforms)。

| Windows 发行文件 | 字节数 | SHA-256 |
|---|---:|---|
| `RenPySlim-cli.exe` | 23,259,547 | `1039cae16642bdf5826c816510cf8bf429757326cf94101e807f40f2269c731a` |
| `RenPySlim.exe` | 32,750,524 | `5d0ba530a92768ee69c23d738ee14946d5ed71331f995b2677ca5882152aed01` |
| `SHA256SUMS.txt` | 166 | `f0897953c9d60ee15320db2370bc191b532a2b3f6bd88037d15b442423ef7491` |

### 2027-01-02 D66 闭环（Pillow 13.1.0 升级）

- PyPI 发布 `pillow==13.1.0`，修复 `GHSA-rr9w-vmjp-9cg9` / `CVE-2026-137940`（Dependabot #48）。已抬高 `requirements.txt` 下限、`requirements-lock.txt`（仅替换 Pillow 条目，含全部 84 个唯一制品 SHA-256）、`pyproject.toml` 运行时与开发依赖下限、`tests/test_deps_lock.py` 的 `SECURITY_BASELINE["pillow"]` 至 `13.1.0`，并新增 `pyproject.toml` 下限守卫测试。
- 删除过渡防护 `rtools/pillow_guard.py` 及其在 `image_optimizer.py`、`scanner.py`、`rpa.py` 的三处调用；以 `tests/test_pillow_security.py` 替代 `tests/test_pillow_guard.py`。同步更新 `SECURITY.md`（支持版本表抬至 `0.23.x` / `0.22.x`）、`BACKLOG.md`、`ARCHITECTURE.md`、`THIRD_PARTY_NOTICES.md` 与 [安全告警排查记录](AUDIT-2026-12-28-SECURITY-ALERTS.md)。
- 本地独立 venv（Linux / Python 3.12.16 / Pillow 13.1.0）验证：`pytest tests -q` **892 passed / 8 skipped / 1 warning**（既有重复 ZIP 告警）；`pip check`、Pillow `--require-hashes` 干跑、OSV 全量 45 包扫描（**0 漏洞**）、Ruff `F,E9`、`node --check`、`tests/ui_workflows.cjs` 及 CLI 冒烟均通过。尚未升版本号或打新标签。

## v0.23.0（2026-12-28）

本版在 v0.22.0 基础上新增：Windows 设置页 **Ren'Py SDK / FFmpeg 一键下载安装**（只装受管目录，不改 PATH/注册表；Ren'Py 官方 checksums 用内置 OpenPGP 公钥验签，FFmpeg 取 Gyan.dev 完整构建并与 GitHub 资产摘要、Microsoft WinGet 仓库安装清单互核，不再逐版本固定哈希；八语免责声明与错误码、任务队列、取消、Defender 扫描、Mark-of-the-Web、回滚）；并完成安全告警整改（Pillow ImageMath 过渡防护、卸载接口不泄露异常原文、测试 URL 主机解析）。

## 2026-12-28 安全告警排查（v0.23.0）

推送 `e29f4f5` 后默认分支出现 3 条未关闭告警，逐条排查与处置见[安全告警排查记录](AUDIT-2026-12-28-SECURITY-ALERTS.md)。

- **Dependabot #48（Pillow，medium）**：Pillow ≤13.0.0 的 `GHSA-rr9w-vmjp-9cg9` / `CVE-2026-137940`（ImageMath 对 mode-I 图像 `INT32_MIN / -1` 或 `% -1` 触发 32 位溢出，x86 上 SIGFPE 杀进程）。上游修复已合并但 **13.1.0 尚未发布到 PyPI**；锁文件当前 Pillow 13.0.0。已核对仓库运行时代码、已安装第三方包和 Pillow 内部均不使用 ImageMath，当前产品没有可达路径。新增 `rtools/pillow_guard.py`：Pillow <13.1.0 时在导入 PIL 的 `image_optimizer` / `rpa` / `scanner` 路径屏蔽 ImageMath 的两个公开入口，≥13.1.0 自动失效；升级到 13.1.0 后应抬 `requirements.txt` 下限、重生成 lock、抬 `SECURITY_BASELINE` 并删除防护。**#48 在上游发布前保持打开。**
- **CodeQL #44（`py/stack-trace-exposure`，`web/app.py`）**：`POST /api/env/uninstall` 原来会把 `DepInstallError` 原文作为响应 `error` 返回。现在异常只写服务端日志，响应为受控中文文案 + `error_code=dep_uninstall_failed`（其他语言继续按模板本地化），并加回归测试防止回传路径/Traceback。
- **CodeQL #45（`py/incomplete-url-substring-sanitization`，`tests/test_depinstall.py`）**：测试桩改用 `urlsplit().hostname == "www.renpy.org"`，不再用 URL 子串判断域名。
- **验证**：全量 `pytest tests -q` → **902 passed, 23 skipped, 1 warning, 0 failed**（收集 925 条；新增 13 条安全回归测试）；定向安全测试 67 条通过；`ruff --select F,E9`、`node --check`、`node tests/ui_workflows.cjs`、`python -m pip check` 通过。独立 `pip-audit -r requirements-lock.txt` 只报 Pillow 这一条、无其他已知漏洞；它没有可用修复版本。
- **当前状态**：CodeQL #44/#45 已在推送 `5d08d35` 后的重扫关闭（2026-12-28 核对 open 代码扫描告警为 0）；**仍待** Pillow 13.1.0 发布后升级依赖并删除过渡防护，Dependabot #48 继续保持 open。

## 2026-12-28 环境状态一键下载依赖（v0.23.0）

设置 → 环境状态新增对 **Ren'Py SDK** 与 **FFmpeg** 的一键下载安装（仅 Windows）。7-Zip、Java 提供下载页（7-Zip 另有 winget 命令）；oxipng、pngquant 只在环境统计里显示是否就绪，没有安装入口。这些局限与“SDK 只下最新稳定版、老工程需旧版请手动指定”“不改 PATH / 不需管理员权限 / 可删除本工具下载的那份”都在环境状态卡片里直接写明。每次点击下载前会弹出**免责声明**，必须勾选“我已阅读并理解”后才能继续。

1. **下载与安装核心**：新增 `rtools/depinstall.py`。只接受内置白名单 `sdk` / `ffmpeg` 两个 id（不接受 URL）。**SDK** 从 GitHub 官方 `renpy/renpy` Release API 取最新稳定版 `renpy-<版本>-sdk.zip`；`renpy.org/dl/<版本>/checksums.txt` 必须通过内置 Ren'Py 发布 OpenPGP 公钥的验签（`rtools/openpgp.py` + `rtools/renpy_release.py`，公钥指纹固定），再按签名保护的正文取 SHA-256；GitHub Release 资产摘要若存在也必须一致，缺失不阻断（信任锚是签名）。下载优先 renpy.org，失败可退到 GitHub Release 资产。**FFmpeg** 来自 ffmpeg.org 下载页列出的第三方 Gyan.dev 完整构建（GyanD/codexffmpeg Release，不是 FFmpeg 项目官方发布），版本须为稳定数字版本；SHA-256 必须同时等于 GitHub Release 资产摘要和 Microsoft WinGet 仓库（`microsoft/winget-pkgs`）的 `Gyan.FFmpeg` 安装清单哈希，清单用窄解析器 `rtools/winget_manifest.py` 读取（不引入 PyYAML）。WinGet 未收录该版本时明确报 `dep_manifest_missing` 并提示稍后重试，不静默装旧版。仓库内不再逐版本固定哈希；只有 Ren'Py 轮换签名公钥、WinGet 清单结构或发布路径变化时才需改代码。验签失败、清单无效、镜像/字段不一致或取不到校验值都拒绝，绝不降级为不校验。
2. **下载边界**：元数据与下载的每一跳跳转都只允许白名单 HTTPS 主机（api.github.com / raw.githubusercontent.com / github.com / GitHub 下载 CDN / renpy.org），由自定义 redirect handler 在发出下一步前拒绝；单个下载包上限 600 MiB；下载前按压缩包 4 倍估算初始空间；暂时性元数据/下载失败自动重试一轮。解析来源和建立下载连接都放到后台线程轮询取消，连接/重试退避期间点取消不必等 30–60 秒超时。解压前读取 zip 中央目录：条目上限 6 万、解压后总量上限 2 GiB，并按解压后总量复核磁盘空间（防异常大包/解压炸弹）；超 6 小时的残留 staging 自动清理；`.old-*` 旧安装备份不再按时间删除。
3. **落位与回滚**：装到 `~/.renpyslim/tools`（`RENPYSLIM_HOME` 可隔离）。下载进同盘临时 staging → 校验 → 复用 `archives.extract_archive` 安全解压 → 本机有可用 Windows Defender 时扫描（报威胁中止；扫描器不可用/出错则跳过并记 `dep_scan_skip`）→ 实际试跑版本命令（SDK 与 FFmpeg 输出都须包含源版本号）→ 给最终 payload 的 exe/dll/pyd 写 Mark-of-the-Web（`ZoneId=3`；失败只记日志）→ 旧目录改名备份、新目录换入。FFmpeg 的 exe 移动进 payload，不再复制第二份。换入失败尽力改回旧目录；自动恢复也失败时错误里给出备份路径并保留备份。取消/失败清 staging，不执行下载来的安装器，不写 PATH/注册表；取消若落在换入完成的瞬间，任务按 `done` 收尾，不误报“已取消”。
4. **工具发现与卸载范围**：`toolpath.find_ffmpeg/find_ffprobe` 候选纳入 `tools/ffmpeg`；`packager.find_sdk()` 通过 `_managed_sdk_candidates()` 只读发现 `tools/sdk/*`（不写配置；POSIX 上只认可当前平台能执行启动器的目录，避免共享 home 里 Windows SDK 的 `.exe` 遮蔽原生 SDK）。SDK 安装时在 `tools/sdk` 根部写 `.renpyslim-sdk.json` 记录版本目录，卸载只删清单记录的目录和标记，其他手工文件保留，根为空才 `rmdir`；旧布局无清单且只有一个 SDK 目录时才删该目录。安装/删除 FFmpeg 后清 `scanner` 的 ffprobe 缓存与 `audio_optimizer` 的编码器缓存。
5. **接口与任务**：新增 `POST /api/env/install`、`POST /api/env/uninstall`（自动经过本机来源/会话令牌中间件）；安装接口要求 `disclaimer_ack=true`（仅为调用方自报确认位，不证明有人阅读）。安装复用重任务队列（`kind=install`）与 `/api/job/{id}` 的进度、取消、历史；同一依赖已有安装任务时返回既有 job id，不重复排队；`/api/env` 返回 `active_installs`，刷新/多标签可重新接上轮询；安装登记与卸载删除由 `_ENV_OP_LOCK` 互斥，任意任务（含只读分析）运行/排队时拒绝卸载。`/api/env` 另外返回 `installable`、`tools_dir` 与 `environment.managed`。预期的 `DepInstallError` 只出人话错误，不写崩溃转储；`DepInstallError` 带稳定 `code` 与 `params`，接口返回 `error_code`/`error_params`，任务对象和 `jobs.json` 同步保存（安装取消用 `dep_cancelled`）。
6. **界面、免责声明与八语**：设置页为缺项显示“一键下载并安装”、进度条/取消、失败原因 + 下载页（7-Zip/FFmpeg 另有 winget 命令）；受管项显示“由本工具下载”与删除确认。每次下载弹出独立免责声明弹窗：初始焦点在正文、确认按钮默认禁用、勾选后才启用、焦点陷阱、Esc/遮罩可取消、关闭恢复焦点；八语正文写明 SDK 官方来源、FFmpeg 第三方 Gyan.dev（GyanD/codexffmpeg）构建、Ren'Py checksums 的 OpenPGP 验签、FFmpeg 与 WinGet 安装清单的哈希互核、安装时会运行下载包版本命令自检、不运行安装器、不保证安全无毒、风险自担。下载轮询只原地更新进度，不重建环境卡；队列轮询发现其他标签页安装任务出现/结束会刷新环境；安装历史标题只存产品名。依赖进度日志 code 7 个（`dep_unpinned` 已删），任务种类与 4 个免责声明文案补齐八语；另有 22 个依赖错误码（`ERROR_CODES`；新增 `dep_signature_failed`、`dep_manifest_missing`、`dep_manifest_invalid`，删除 `dep_pin_mismatch`）八语模板，前端 `trError()` 优先按 `error_code` 翻译，中文界面保留后端中文原文；环境卡片八语都写明受管版本要更新须先删除再重新下载。
7. **回归测试**：`tests/test_depinstall.py` 54 条离线用例（来源解析、PGP 成功/失败分支、WinGet 清单与 GitHub 摘要核对、下载校验/换源/重试/超限/重定向拒绝、解压预检、落位、回滚失败保留备份、取消、受管发现、缓存清理、Web 安装/卸载/令牌/占用/排队/幂等/`disclaimer_ack`）；`tests/test_openpgp.py` 6 条（真实 8.6.2 官方签名样本、篡改/缺签名/错指纹/Hash 头不符/坏 armor）；`tests/test_winget_manifest.py` 8 条（真实 WinGet Gyan.FFmpeg 9.1 清单、多安装项选择、错版本/错哈希/缺安装项/冲突）；`tests/test_dep_disclaimer.py` 4 条静态门禁（八语正文改查 Gyan.dev/OpenPGP/WinGet/checksums.txt，且不含 BtbN）+ `tests/ui_workflows.cjs` DOM 行为测试；`tests/test_i18n.py` 5 条（含 22 个依赖错误码八语与占位符）；`tests/test_log_i18n.py` 5 条；`tests/test_jobstore.py` 17 条（含错误码落盘）。本轮依赖相关定向 Python 用例共 **82** 条。新增官方 8.6.2 签名 checksums 与 WinGet Gyan.FFmpeg 9.1 installer 清单作为 `tests/fixtures/` fixture。

**真实联网验收（临时 `RENPYSLIM_HOME` / 系统临时目录，不写用户数据目录；本轮在 Ren'Py OpenPGP 验签与 FFmpeg WinGet 清单核对落地后复验）**：

- FFmpeg：解析到 Gyan.dev 9.1 完整构建 `ffmpeg-9.1-full_build.zip`（264,268,459 B；GitHub Release digest 与 WinGet 清单哈希一致，且清单内 x64 zip 安装项匹配同一 URL），本轮下载+解压+版本自检+落位耗时 **12.65s**；落位 `tools/ffmpeg`（`ffmpeg.exe` 231,078,400 B、`ffprobe.exe` 230,862,848 B、`LICENSE`/`README.txt`），版本自检通过。本机有 Defender CLI 但扫描在受限环境不可用（`dep_scan` 后 `dep_scan_skip`）；两个 exe 均实测读到 `ZoneId=3` 的 Mark-of-the-Web（HostUrl 为 GyanD 下载地址）；卸载成功。
- Ren'Py SDK：解析到 8.6.2 官方 zip（164,555,105 B；renpy.org `checksums.txt` 通过内置公钥 OpenPGP 验签，SHA-256 与 GitHub Release 资产摘要一致），本轮耗时 **12.99s** 落位 `tools/sdk/renpy-8.6.2-sdk`；版本自检通过；抽查落位后的 `renpy.exe`/`python.exe` 等带 `ZoneId=3` 标记；卸载后只删该版本目录并清空受管根。
- 门禁：`ruff --select F,E9` 通过、`node --check web/static/app.js` 与 `i18n.js` 通过、`node tests/ui_workflows.cjs` 通过、`python -m pip check` 通过；全量 `pytest tests -q` 为 **889 passed, 23 skipped, 1 warning, 0 failed**（收集 912 条；在最终代码上完整执行）。本功能定向 82 条通过；新增 `tests/test_openpgp.py`（6）与 `tests/test_winget_manifest.py`（8）。
- **无头浏览器与系统无障碍验收（Chromium）**：真实页面（本地临时静态服务）+ Playwright 路由桩（SDK 下载 35% 进度/完成、FFmpeg `dep_checksum_failed`）；**25 项浏览器检查全部通过**，覆盖会话令牌、更新提示、新免责声明文案（Gyan.dev/OpenPGP/WinGet）、初始焦点/未勾选/禁用、ariaSnapshot 与 `Accessibility.getFullAXTree`、焦点陷阱、Esc 恢复焦点、390×640 小屏滚回正文顶部与卡片可滚动、勾选、35% 进度、受管状态/删除按钮、英文错误码翻译和 role=alert；页面无未捕获 JS 错误。另用离屏有头 Chromium + PowerShell UIAutomationClient 读取 Windows 系统无障碍树：环境卡片一键安装按钮、弹窗 Window/dialog 名称、CheckBox、Button 及确认按钮初始禁用 **3/3 通过**。证据见 [浏览器与 UIA 证据](evidence/2026-12-28-depinstall-ui/README.md)。
- 限制：**真实 Windows Narrator 语音未启动**；本轮用 Windows UI Automation（读屏器消费的同一系统无障碍接口）验证角色、名称与禁用状态，并用 Chromium 无障碍树和实际键盘/焦点行为验证流程。FFmpeg 没有发布方签名，信任 Gyan 发布方 + WinGet 清单维护方两个来源；WinGet 未收录的新版需等待或手动安装；Ren'Py 公钥轮换时需要更新工具；Defender 扫描是 best-effort（不可用/出错会跳过），不能保证第三方软件绝对安全。

### 2026-12-28 三席交叉审查

对一键下载功能做了安全 / 逻辑鲁棒性 / 界面与文案三席独立只读审查（处置台账见
[AUDIT-2026-12-28-DEPINSTALL-REVIEW.md](AUDIT-2026-12-28-DEPINSTALL-REVIEW.md)）。
修复了 P1：弹窗初始焦点滚过正文、免责声明漏披露会运行下载包版本命令自检、
FFmpeg 第三方 BtbN 构建被写成官方/双源；以及 P2：FFmpeg 磁盘峰值预检、回滚失败保留备份、
安装/卸载竞态、刷新后接回安装任务、轮询重建环境卡丢焦点、安装历史标题硬编码、
免责声明与 i18n 测试假绿。原残余项已在本轮清零：后端错误码/八语本地化、逐跳主机校验、固定哈希、
Defender 扫描、Mark-of-the-Web、元数据/下载连接取消与换入后取消语义、受管 SDK 只删本版本、POSIX
受管 SDK 过滤、更新需先删除提示都有代码与测试；无头 Chromium 实机验收 22 项通过。以上为上一轮记录：本轮已实现 Ren'Py OpenPGP 验签与 FFmpeg WinGet 清单核对，并用 Windows UIA 补了读屏器同源的系统无障碍验收；Narrator 语音仍未实机启动。

## 2026-12-28 图标/符号字体兼容修复（《青芽季遇》tabler-icons 现场）

现场：v0.21.0 对《青芽季遇》工程跑 `optimize --mode project --preset balanced --no-cache` 时，
`game/fonts/tabler-icons.ttf` 从 1,964,868 B / 5,469 字形被剃成 3,052 B / 7 个全角标点，
信件按钮等 Tabler 图标全部空白。根因有三层：`.rpy` 字符串里的 `"\uf93f"`、`"\ueae4"`
未按转义还原；私用区码位在 Python `isprintable()` 下为 False，被字符集过滤整批丢掉；
字符集扫描漏图标后，图标字体仍走 global 档子集化，且没有图标字体保护与删除告警。

1. **字符集扫描**：`charset` 按 Python 字符串字面量语义还原 `.rpy/.rpym/.py` 的
   `\uXXXX` / `\UXXXXXXXX` / `\xXX` / `\N{…}` / 八进制转义（原始串与转义反斜杠不误还原），
   标签归属用还原后的文本；新增 `is_text_char` 把私用区/兼容表意符纳入字符集（工程/成品/
   APK/独立字体工具/字符清单统一使用），修掉 `isprintable()` 把 U+EAE4 这类图标码位滤掉的隐藏 bug。
2. **图标/符号字体保护**：新增 `rtools/font_guard.py`，按 cmap 的图标/私用区/兼容表意符/
   符号占比识别图标/符号字体；或「经 displayable 的 `font` 属性引用且几乎不覆盖游戏文本」
   判定（`RefIndex.font_attr_ref_count`）。工程/成品/APK 默认跳过子集化、保留全部字形；
   显式跳过方式：`--no-font-subset`（全局）或 `renpyslim.toml` 的 `exclude`（逐字体）。
3. **诊断**：报告与结果新增 `font_glyph_audit`（总字形/图标/私用区码位 before/after）；
   瘦身删除 PUA 码位、图标字体图标码位被删或保留字形骤减（≥256 且保留不足 5%）都会写入
   `warnings`（普通 CJK 字体的兼容表意符减少不误报）；图标/符号字体不再报「缺普通字母/标点」的
   误导性缺字警告；独立字体工具/APK 同样核对并告警。
4. **回归测试**：新增 `tests/test_icon_fonts.py` 10 条，覆盖 `font` 属性引用、`\uf93f` 转义、
   无 `.rpyc` 输入、输出字体保留图标码位、`--no-font-subset`、`renpyslim.toml exclude`、
   PUA 删除/字形骤减告警与 displayable 判定。
5. **用户文档**：README 中文版与七份译文补充图标字体说明（转义还原、默认整字保留、
   `--no-font-subset` / `renpyslim.toml` 的 `exclude`、`font_glyph_audit` 与告警口径）；
   AGENTS.md、ARCHITECTURE.md、BACKLOG.md 同步更新。

**实测（只读复现材料，工作副本/输出均放 `E:\tmp`，未写 `G:\QingYaJiYu`）**：
完整工程复跑 `optimize --mode project --preset balanced --no-cache` 成功（总分 228,972,882 B，
节省 126,270,075 B，官方 lint 通过）。`tabler-icons.ttf` 输出 1,964,868 B，与原件逐字节一致，
cmap 5,491 个含 U+F93F / U+EAE4 / U+EA99，`font_slim_modes=preserved`、
`reason=icon_glyphs`，审计图标码位 3,942 / PUA 3,472 前后一致；结果给出保护告警，
`missing_glyphs` 不再包含该字体；`charlist.txt` 4,087 个字符且含图标码位。其余 8 个文本字体
照常瘦身（如 ko 11,551→929、NotoSans 2,840→319、XiaolaiSC 44,846→4,015），其中 XiaolaiSC
被删 1 个 PUA 字形时如实告警。

门禁：`pytest tests -q` → **814 passed, 23 skipped, 1 warning, 0 failed**；
`ruff --select F,E9` 通过；`python -m pip check` 通过。发布包未改、跨仓零改动。

## 发版检查（v0.23.0，2026-12-28）

**结论：已发版。** 版本号已把 `rtools/__init__.py` 与 `pyproject.toml` 对齐到 0.23.0；标签 `v0.23.0` 指向 `934f4f9` 并已推送触发 Release。本版为 minor：新增环境状态一键下载安装（含 Ren'Py OpenPGP、FFmpeg WinGet/Gyan 信任链）与安全告警整改；v0.22.0 的 Web 界面 v2、`--lint-fix` 与图标字体修复仍在。

发版前本地核验（2026-12-28）：

- 全量回归：`pytest tests -q` → **902 passed, 23 skipped, 1 warning, 0 failed**（收集 925 条）；依赖/安全定向 76 条通过；`ruff --select F,E9`、`node --check`、`node tests/ui_workflows.cjs`、`python -m pip check` 通过。
- 版本元数据：`rtools/__init__.py`、`pyproject.toml` 均为 0.23.0，版本资源测试通过。
- 依赖安全：`uvx pip-audit -r requirements-lock.txt` 只报 Pillow 13.0.0 / CVE-2026-137940；修复版 13.1.0 尚未发布。`rtools/pillow_guard.py` 在 Pillow<13.1.0 时屏蔽未使用的 ImageMath，源码无 ImageMath 调用；#48 保持打开直到升级。
- 浏览器/UIA：无头 Chromium 25/25、Windows UIA 3/3，证据在 [浏览器与 UIA 证据](evidence/2026-12-28-depinstall-ui/README.md)（本轮代码未改动这些路径）。
- 发布结果（2026-12-28）：Release（Windows）成功（run `52278468932`）；main 的 CI、CI (Linux)、CodeQL 成功（`934f4f9`）；Release (macOS) 记录时仍在排队（run `52278468845`）。发布后 `releases/latest` 返回 `v0.23.0`。
- 线上 Release 已核对（非草稿、非预发布，2026-12-28T10:47:18Z）：三个资产已下载并逐个重算 SHA-256，与 `SHA256SUMS.txt` 一致：`RenPySlim.exe` 32,722,584 B（sha256 `ce45cbf7e6bc9b8b538e89ddf89081746874a5683f89ff16fb656d24b488a8d6`）、`RenPySlim-cli.exe` 23,235,209 B（`0e2299d73f54d8c7037050822007a0e04921077e19d91a1a100ef7fe1657e3ba`）、`SHA256SUMS.txt` 166 B（`8a80e300e50e938aa9485dcc15e0c3143be066e3f86a4ff2d6ba2e536add9b17`）。两个 exe 的 PE ProductVersion 均为 0.23.0；下载的 CLI 在独立 TEMP/TMP 下输出 `renpyslim 0.23.0`（默认 TEMP 触发已知 D39）。
- CodeQL #44/#45 推送后重扫关闭；Dependabot #48 仍在中危打开，等 Pillow 13.1.0。

## 发版记录（v0.22.0，2026-12-28）

图标字体修复与文档提交（`be4e806` / `8ff26b2`）已快进合入 `main`；`main` 自 v0.21.0 之后还合入了 Web 界面 v2（PR #48）与 lint 自动修复 `--lint-fix`（PR #47），因此本版定为 **v0.22.0**（发版提交 `5cb69f8`，标签 `v0.22.0` 已推送）。版本号已同步 `rtools/__init__.py` 与 `pyproject.toml`。

发版前本地核验（2026-12-28）：

- 全量回归：`pytest tests -q` → **814 passed, 23 skipped, 1 warning, 0 failed**（含 `tests/test_icon_fonts.py` 10 条）；`ruff --select F,E9` 通过；`python -m pip check` 通过。
- v0.22.0 版本元数据一致性：`rtools/__init__.py` 与 `pyproject.toml` 均为 0.22.0，版本资源测试通过。
- 0.21.0 时已做过 exe 构建冒烟（`.venv\Scripts\python.exe -m PyInstaller --noconfirm RenPySlim.spec` 成功，CLI `--version`/`optimize --help` 正常，冻结 exe 复跑真实 `tabler-icons.ttf` 结果与源码一致）；正式 v0.22.0 产物由本次标签触发的 Release workflow 构建。
- 用构建出的 exe 复跑真实 `tabler-icons.ttf` + credits/screens 脚本：输出字体 1,964,868 B 逐字节一致，cmap 5,491 含 U+F93F/U+EAE4，`font_slim_modes=preserved`，与源码运行一致。
- 发布流水线：Release（Windows）成功（run `52222282470`）；main 的 CI / CI (Linux) / Push on main 成功；Release (macOS) 记录时仍在 GitHub 队列中（run `52222282309`）。
- 线上 Release 已核对（非草稿、非预发布）：`RenPySlim.exe` 32,616,647 B（sha256 `9c35c2e32d2f8120626679180f2d5939f500e771ee640b542510de9c2ea6143d`）、`RenPySlim-cli.exe` 23,216,776 B（sha256 `13d9b3df4c230acbf9c921d42e57f547e9b20478d8d67d61aac0e4b50f3815f1`）、`SHA256SUMS.txt` 166 B（sha256 `d45277754326ea5063bc5b922f86790a779039e2d94bd92501b47d8c1bdedbf0`）。三个资产已下载并按 `SHA256SUMS.txt` 复核一致；CLI `--version` 为 `renpyslim 0.22.0`，GUI PE ProductVersion 为 0.22.0；下载的 CLI 复跑真实 `tabler-icons.ttf` 项目仍为 `preserved` 且字体逐字节一致。GitHub `releases/latest` 返回 `v0.22.0`。
- exe 冒烟在独立 TEMP/TMP 下运行，未复测 D39 的默认临时目录场景。

<a id="ksre-1920"></a>

### KSRE 1920 档实测（v0.20.0）

KSRE Windows 成品从 1,540,900,622 字节降到 618,829,318 字节（1469.5 → 590.2 MiB，启动前），节省 **59.84%**。采用极限档、长边 1920、视频重编码和运行时重映射。1080 档首次交付为 561.8 MiB，同口径相差约 28.4 MiB。

| 资源包 | 原包 MiB | 1920 档 MiB | 节省 |
|---|---:|---:|---:|
| 主图 | 595.0 | 70.1 | 88.2% |
| 其他场景图 | 170.3 | 20.6 | 87.9% |
| 视频 | 467.8 | 303.8 | 35.1% |
| 音频 | 77.6 | 75.1 | 3.3% |
| 字体 | 37.7 | 6.4 | 83.0% |
| 脚本 | 43.8 | 43.8 | 0.0% |

逐张读取封包和散图共 1,890 张，3 张符合尺寸豁免，应缩未缩为 0（修复前 69，第一轮修复后 5）。图片、视频、音频和字体处理失败均为 0。8 张背景以原图缩到长边 1920 作参考，1920 档的两项指标逐张高于 1080 档：像素信噪比中位数 38.59 对 35.19 dB，8×8 局部亮度结构相似度中位数 0.9744 对 0.9366（1 为完全一致）。取样仅覆盖背景静帧。

独立无头启动读到脚本初始化（230 ms）和界面启动（199 ms），无错误文件。严格的“日志无 traceback”未通过：原包副本与最终包均记录游戏的 Discord 后台线程找不到客户端。未实机通关。

提交前在 Windows 本机复跑全量测试，**673 通过、23 跳过、1 警告、0 失败**（v0.20.0 本机复测用时 63.97 秒）。此前在受限沙箱中，两项子进程时限测试失败，同一环境执行 `taskkill /T /F` 返回 `Access denied`；两项均在本次复跑通过。Ruff、依赖检查与三项前端语法检查通过。本段记录的是打标签前的本地测试。

视频并发在同一台 28 逻辑核机器实测。七类素材共抽取 20 个完整 VP9 视频，以相同顺序入队，4、8、16 路各跑两遍，第二遍反向切换档位。耗时中位数分别为 171.24、158.67、162.22 秒；每轮 20 个均成功，每个文件的输出大小跨轮一致，总计 37,890,310 字节。在这批视频上，8 路比 16 路快 2.2%。全部 176 个输入文件内容各不相同；三对简繁视频的音视频数据相同，但容器信息不同。

另以相同输入顺序运行 152 张图和 16 个视频，共四轮，策略顺序为共享、分开、分开、共享。共享 16 路总耗时中位数 112.47 秒，图片与视频各 8 路为 108.36 秒（少 4.12 秒，3.66%）；首个视频约从 49.57 秒提前至 26.91 秒，最后一张图片约从 68.02 秒延后至 108.35 秒。每轮成功处理 151 张图及全部 16 个视频，1 张图保留原件。图片字节、视频音画数据包和时间戳一致，MKV 容器标识随重复编码变化。基于这台机器的取舍，本轮保留现有共享队列。

## 版本与构建

> 版本号唯一来源是 `rtools/__init__.py` 的 `__version__`，`updater` 直接读它
> 与 GitHub 的 `releases/latest` 比对，没有第二处硬编码。
> `pyproject.toml` 的 `version` 由测试钉住必须与它一致（v0.19.0 起）。
> 发版：`git tag v0.23.0 && git push origin v0.23.0`，release.yml 自动构建
> 两个 exe 并发布（发布前会跑全量 pytest，红了不发版）。


### 2026-12-10：外部工具发现统一 + 发版元数据（v0.20.0）

用户现场报告：7-Zip 装在 `D:\小厂\7-Zip`，界面却显示"7-Zip（解 RAR 用）：未找到"。
根因不是没装，而是**五处工具查找各写一份"which + 写死 C:\Program Files"**，
装到非默认盘就集体误报。本批把这条口径收口。

1. **新增 `rtools/toolpath.py`（唯一查找口径）**：PATH → Windows App Paths →
   注册表记录的安装目录（`HKCU`/`HKLM` × 64/32 两个视图，7-Zip 装哪写哪）→
   常见安装位。全程只读注册表，缺键/目录已删/文件不存在一律静默跳过，不抛错。
2. **六处调用全部改走它**：`archives.find_7zip`、`audio_optimizer.find_ffmpeg`、
   `scanner.find_ffprobe`、`apk._find_java`、`apk.find_keytool`、
   `packager.check_environment`（原先它绕过 finder 直接 `shutil.which`，
   同一个工具在体检与实跑里会得出两种结论）。
3. **两个踩过的坑，别再踩回去**：
   - App Paths 里 7-Zip 登记的是图形版 `7zFM.exe`，直接拿来当解包器会让
     `7z x` 变成打开图形界面。正确做法是取它的父目录再找命令行版 `7z.exe`
     （`tests/test_toolpath.py::test_7zip_app_paths_yields_console_exe` 钉住）。
   - ffprobe 与 ffmpeg 同捆，ffmpeg 找得到时 ffprobe 通常就在旁边；新增这条退路，
     避免"有 ffmpeg 却读不到视频元数据"。
4. **macOS 流水线版本收敛**：`CI (macOS)` 只测 3.13 之后（`20573cd`），
   `Release (macOS)` 的构建版本也同步从 3.12 抬到 3.13——否则产物跑在
   没人验证过的解释器上。已 `workflow_dispatch` 实跑一次：
   **Release (macOS) success（2m08s）**，PyInstaller 按 3.13 打出 .app、
   ad-hoc 签名校验通过、内置 CLI 的 `--version`/`env` 正常、.app 起来后
   `/api/env` 有响应。
5. **CI 跳过守卫踩了一次**：新加的"7-Zip 冒烟"原先用 `skipif` 跳过 POSIX，
   Linux CI 的守卫把它判成"未登记的外部依赖跳过"直接红。改成"没装就放过"，
   不再占用 skip 名额——**这条守卫对新增用例是硬的，写测试时别顺手 `pytest.skip`**。

**验证（本机实测）**：`pytest tests -q` **624 passed / 23 skipped / 0 failed**；
ruff F,E9 全绿（含 `scripts/`）；`pip check` 无冲突；
`find_7zip()` → `D:\小厂\7-Zip\7z.exe`；两个真实 RAR
（RAR5 stored / RAR5 压缩，取自 libarchive 测试集）用本工具解包成功；
真起 GUI 打 `GET /api/env` 实测 `sevenzip: true`（此前为 false）。

**流水线（`c0fcb66`）**：CI / CI (Linux) / CI (macOS) / CI (PR Fast Gate) /
CodeQL / Release (macOS) 六条全绿。

同日更早推上去的两批（`a3239b9` exe 版本资源 + 发版 SHA256、`cde6677` 外部命令参数
列表化 + 前端去 `innerHTML`）不在此重复；它们已随 main 推送，四条主流水线绿。

### 2026-12-10 晚：CI 节流（v0.20.0）

用户要求"优化 CI 路线，减少对 GitHub 服务器的性能浪费"。先算账再动手：

改造前，一次**代码**推送会同时起 6 份全量测试（Windows 3.13 跑两遍、
Linux 3.12 跑两遍、Linux 3.13、macOS），按 runner 计费倍率
（Linux 1x / Windows 2x / macOS 10x）折算约 **30 计费分钟/次**，
其中 macOS 一条就占 20 分钟；一次**文档**推送照样全跑，等于白烧同样的量。

改完的口径（详见 ARCHITECTURE.md 的 CI 编排表）：

| 触发 | 改前 | 改后 |
|---|---|---|
| 直推 main（代码） | 6 份全量测试 + macOS 10x | Windows 3.13 + Linux 3.13（约 3 计费分钟） |
| 直推 main（只改文档） | 6 份全量测试 | **0**（paths-ignore） |
| PR | 6 份（含重复） | Windows 3.13 + Linux 3.12/3.13 + macOS 3.13 |

四件事：
1. **paths-ignore**：`docs/**`、`**/*.md`、`LICENSE`、`screenshots/**`、
   `.github/ISSUE_TEMPLATE/**` 的推送不触发 `CI` / `CI (Linux)` / `CI (macOS)`。
2. **删掉 `ci-pr.yml`**：它的 `-m "not e2e"` 过滤当时一条 e2e 标记都没有，
   跑的就是全量 pytest，与 `ci.yml` + `ci-linux.yml` 逐项重复。唯一独占的
   前端 `node --check` 已并入主 CI 与 Linux CI。
3. **macOS 不再逐提交跑**（10x 计费）：只在 PR、手工触发与每日夜跑时跑；
   直推 main 的 macOS 回归最晚由当日 19:00 UTC 夜跑发现——**这是有意的取舍**。
4. **取消与超时**：四条流水线都加 `concurrency + cancel-in-progress`
   （同分支新推送立刻掐掉上一次，排队与跑到一半都不再计费）与
   `timeout-minutes`（15–40 分钟，防挂死任务整点烧机器）。
   `ci-linux.yml` 的 Python 矩阵改为按事件取：PR 跑 3.12+3.13、main 只跑 3.13。

**验证（实跑）**：本批推送（`ac58d4d`）只起了 `CI` / `CI (Linux)` / CodeQL，
`CI (macOS)` 没起；Linux 的矩阵表达式按事件生效，实际只跑 `test-linux (3.13)`
一层，两条都是 success。随后提交的本段文档（只动 `docs/`）确认**一条流水线都没起**。

### 2026-12-10 晚：成品转 WebP 撞上游戏自读图片头（现场事故，已处置）

用户按「直接修改原文件 + 成品强行转 WebP + 反编译脚本」给《青芽季遇》0.0.4 成品瘦身，
901MB → 457MB，产物**启动即报错、游戏打不开**（`traceback.txt` 现成可读）。

1. **报错本体**：`[bgfit] cover_bg: cannot read image size of 'bg/s2_after_train.jpg'`。
   traceback 里紧跟的 `AttributeError: 'StoreModule' object has no attribute
   'qy_phone_msgs'` 是错误界面交互时的**连带**（init 没跑完，store 还没建），不是第二个 bug。
2. **根因链三层**：① 成品转 WebP 把 268 张图换成 `.webp`（其中 118 张由 `.jpg` 转来），
   原图删除，注入 `rtools_remap.rpy` 让引擎按旧名字拿到新文件 —— 这一层是对的，
   `file_open_callback` 确实命中，文件也确实打开了；② 游戏自己写的尺寸读取函数
   `_bg_size`（`game/script/systems/bgfit.rpy`，init -1 时对每张 bg/CG 求值）**只认
   PNG IHDR 与 JPEG SOF 两种头**，拿到 WebP 字节直接返回 `(0, 0)`；③ 该函数的守卫按
   P61 拍板在发行态硬失败（`config.developer` 为假）⇒ init 阶段抛异常，游戏打不开。
3. **修复在游戏侧**：`_bg_size` 加 WebP 三种子头解析（`VP8 `/`VP8L`/`VP8X`）。
   验证：把真函数抠出来（AST 取源）对产物里 **465 张图逐一比对 Pillow 尺寸，0 处不一致**；
   故意传缺件仍是 `(0, 0)` —— 守卫的「缺件即失败」没有被放松。产物以 `SDL_VIDEODRIVER=dummy`
   启动到 `Running init code took 312 ms` / `Interface start took 861 ms`、无 traceback；
   渲染器阶段因 dummy 驱动没有 OpenGL 报错，属环境限制，真机主菜单未在无头环境验证。
4. **工具侧口径纠正**：三处「删掉脚本即还原」是**不成立**的承诺——原图已被替换，
   删脚本只还原引用、不还原文件。已改文案：`web/static/i18n.js`（八语）+ `index.html`
   + `rtools/pipeline.py` 的运行警告，并补一句「转换后必须启动一次成品确认」。
5. **别再踩回去**：成品转 WebP 只对「读图一律走引擎」的游戏安全。游戏里若有自写代码
   直接读图片字节（读文件头算尺寸、自己解像素），换格式后**引擎能显示、它的解析器读不懂**，
   表现就是启动报错。机器判定这事不可靠（既会假阳性也会假阴性），所以不做自动检查，
   只保留一条硬要求：**转换后启动一次成品**。

### 2026-12-11 晚：本地绿但流水线红——并行度按机器算的量必须分档

用户要求写交接文档、新会话接手。开工第一件事查流水线，发现**三条 CI 全红**，
但本机 `pytest` 是绿的。根因不是新代码坏了，是**我 12-11 白天那批把视频线程数
从「核心数减 2」压到「cpu//6、最小 1」**——本机 28 核算出 4 线程所以本地没事，
而 CI 的 runner 只有 2 核，算出 1 线程，撞红了钉住下限的老测试
（`test_audit_20260817.py::test_video_threads_scale_with_cores`，
`assert 2 <= _V_THREADS <= 16`）。

**教训（比修法更重要）**：并行度、线程数、批量大小这类**按机器规格算出来的量**，
在本机跑一遍不算验证过——测试通过与否取决于跑它的那台机器。改这类值必须
① 推导公式而不是写死常量；② 给每一档都写测试，而不是只在导入时断言一次。

**修法**：改成按核心数分档的纯函数 `_video_threads()`——≤4 核给 2 路、≤8 核给 3 路、
更多给 4 路。下限 2 是硬约束（单线程 VP9 编码几百 MB 的视频会慢到超时），
上限 4 保留（单个 ffmpeg 不许抢走整条流水线的资源）。
新增 `tests/test_video_threads.py`：三档取值、下限恒 ≥2、上限恒 ≤4，
外加一条「把 cpu_count 换成 2，模块重算后仍 ≥2」——正是这次漏掉的验证口径。

**验证**：本机 `pytest tests -q` **652 passed / 23 skipped**（比修前多 9 条）；
`ruff --select F,E9` 全绿；`pip check` 无冲突；
**在 2 核模拟下**（`os.cpu_count = lambda: 2` 后重载模块）`_V_THREADS = 2`，
老测试的下限要求满足。提交 `8fc328b`，推送后由流水线复核。

**教训二（顺手记下）**：写文件时不要拿 `write` 工具试空内容——那会把目标文件
清空。踩了一次，靠 `git stash` 还原（`git checkout --` 被安全网拦下，
stash 是可逆的正解）。

### 2026-12-11：图片阶梯重构 + 降采样与换格式叠加（KSRE 38.2%）

目标：把流水线做干净（不再有两条几乎逐字重复的换格式通道），并把能压的都压到。

1. **重构**：图片分支原本是 150 行 if/elif 长链，两条换格式通道（运行时重映射、
   源码改名）几乎逐字重复——12-10 漏掉「建目标目录」正是重复的必然结果。现在拆成
   `_downscale_step` / `_convert_step` / `_compress_step` + `_with_delta` 记账，
   两条通道合并成一条（有 remap 走 remap，否则有引用走改名）。
2. **叠加（D27 完成）**：降采样不再提前 return，缩过的图继续转 WebP，两笔收益都进清单。
   KSRE 分账：images.rpa 595 → **52.5 MB**、nsfw.rpa 170 → **9.8 MB**。
3. **记账口径**：统一成「这一步省了多少」（增量）；同名压缩的基准改成「本步开始前的
   文件大小」，修掉「降采样后又按扫描时原始尺寸算一遍」的重复记账。
4. **重构引入过一个回归并被测试抓住**：`_downscale_step` 漏了封包暂存——账记了、
   rpa 里的文件没换。新增「rpa + 只降采样、不开 remap」用例当场发现，已修。
5. **工程模式补降采样**：仅对不换格式的图生效（换格式那条有引用改写与缓存两套逻辑，
   叠加会让账目打两遍，先保守取干净的那一刀）。
6. **视频线程**从 `cpu//2`（最高 16）降到 ≤4：流水线本身 14 路并发，单个 ffmpeg 吃满核只会互相抢。
7. **analyze 口径跟上**：新增 `--max-image-dim N` / `--videos`，预估按「长边缩到 N 后的
   像素比例」与「视频约省 25%」计算。KSRE 预估从 7.8% 变成 **42.7%**（实测 66.7%），
   估算仍偏保守——宁可少报。

**KSRE 终值**（极限档 + 1080 + 视频 + remap）：原成品目录 1469.5 MB → **561.8 MB（38.2%）**，
资源侧 1351.9 → 450.8 MB（33.3%）；失败 0 个；启动冒烟跑到 init / Interface start，无 traceback。
代价要说清：1080 + q70 + 视频重编码＝**手机画质**；PC 端想保画质请用 1920 上限。
### 2026-12-10 深夜3：给商业成品开三条新路（降分辨率 / 视频 mkv / 封包内换格式）

用户目标：商业成品「不求压到五成，至少到六成」（即 ≤60% 原体积）。KSRE 实测阶梯：

| 做法 | 产出 | 省 |
|---|---|---|
| 保守档（无损 + 字体子集） | 1272 MB | 5.9% |
| + 降采样 1920 / 均衡 | 1229 MB | 9.1% |
| + 降采样 1280 / 极限 | 996 MB | 26.3% |
| + 降采样 1080 + 视频 + **封包内换 WebP** | **747 MB**（资源 636 MB） | **50.8%**（资源 47.1%） |

> 口径：最后一行按「原成品目录 1469.5 MB」算（含引擎 renpy/lib 约 110 MB），交付 747.2 MB；
> 只看游戏资源是 1351.9 → 636.2 MB。分账：images.rpa 595→188、videos.rpa 468→304、
> nsfw.rpa 170→60、fonts.rpa 38→6.4、audio 78→75、scripts 不变；失败 0 个。
> 启动冒烟（SDL dummy）跑到 `Running init code` / `Interface start`，**无 traceback**。

1. **`--max-image-dim`（新）**：直接接上早就写好但一直没接线的 `safe_downscale_image`。
   只缩不放，`gui/`、宽高比 >4:1 的雪碧图、多帧动图豁免；同名写回 ⇒ **封包内的图同样生效**，
   不需要引用改写。KSRE 的图大多 2000×1200 以上，这一条是唯一能拿到两位数百分比的手段。
2. **视频支持 `.mkv`（新）**：KSRE 的 468 MB 视频全是 mkv，旧版走 else 分支直接判「不支持的容器」，
   等于最大一块原封不动。口径：mkv 是游戏本来就在用的容器，原编码能放 ⇒ 同容器重编不新增风险；
   hevc/未知编码照旧拒绝。抽样 VP9 CRF34 约 0.75。
3. **封包内换 WebP（新，关键）**：重映射分支原本写死 `not a.in_rpa`——商业成品的图几乎全在 rpa 里，
   这条限制等于放弃换格式。现在放开：引擎按逻辑名请求、回调照样命中，重建封包时用改名替换
   （旧条目剔除、新名入包），重建成功才过账。KSRE：images.rpa 595→188 MB、nsfw.rpa 170→60 MB。
4. **顺手修掉一个静默失败**：rpa 内资源的目标目录（`game/bgs/` 之类）在盘上根本不存在，
   `optimize_image` 写不进去、失败还被吞（连 failed 都不计）——实测一张没转。现在先建目录再写。
### 2026-12-10 深夜：KSRE 开源成品首测 + 两条口径修正（v0.20.0）

用户提出「去网上下开源 renpy 项目测压缩能力」。第一个样本：**KSRE v2.0.5**
（Katawa Shoujo Re-Engineered，Ren'Py 8.5.3；代码 MPL-2.0 / 素材 CC-BY-NC-ND，
只在本机跑，不进仓库、不进 CI、不分发），1.4GB Windows 成品，2198 个资源里
**2183 个封在 6 个 `.rpa`** 里（images 595MB / videos 468MB / nsfw 170MB / audio 78MB /
scripts 44MB / fonts 38MB）。

**保守档实跑：1352 MB → 1272 MB，省 79.8 MB（5.9%）**。分账：fonts.rpa 37.7→6.4
（**−83%**，12 个字体子集化）、images.rpa −30.4、nsfw.rpa −17.7、audio −0.3、
videos/scripts 不动（视频重编码是实验项，默认关）。1188 张图「处理后未能进一步压缩」
——本来就压过。启动冒烟：`Loading script 8.6s` / `init 571ms` / `Interface start 399ms`，
无 traceback；四个 RPA 重建后引擎照常读，这是本轮最值钱的验证。

1. **问题：预估 327MB（24%），实跑 79.8MB（5.9%），差 4 倍。** 根因在
   `rtools/analyzer.py`：>4MB 的图一律按 60%（转 WebP 的上限）估，而成品模式
   没有可改写的脚本引用，默认档只做同名重压。已改：成品模式按同名重压实测比例
   （PNG 15% / JPG 8%）估，建议文案写明「想再省一半以上要开实验项，有兼容风险」；
   工程模式维持 60%。改后同一份 KSRE 预估 **105MB（7.8%）**，与实际 5.9% 同量级。
2. **问题：目录输入没有交付动作。** `--output` 里只有 analysis.json / changelog.json，
   成品留在 `_rtools_work/KSRE-win-working-<时间戳>-<hash>`，用户会以为没干活。
   已改：`_deliver_dir` 把工作副本搬进输出目录（同名、同盘 rename 瞬时），结果里
   `working_dir` / `archive_output` 都指向它，GUI 的「交付/定位」按钮可用；重跑
   原地复用不漂移。⛔ 不往交付目录塞归属标记文件（目录输入时那目录就是要发布的
   成品），台账记在输出目录自己的 `.rtools-deliveries.json`，并额外要求目标里有
   `game/` 才认作自家产物。
3. **顺手改掉一句过时提示**：视频的建议原写「本版本暂不自动处理（二期功能）」，而 `--videos`
   早就是可用实验项；改成「默认档不动视频，要压得开实验项『压缩视频』，兼容风险最高」。
   `est_saving` 仍是 0——默认档确实不动，数字不该虚高。
4. 新增 `tests/test_estimate_and_delivery.py`（6 条）钉住这三条口径。
5. **实验档实跑（KSRE，`--remap --png-quant --decompile`）**：跑到 250/2009 主动停了，两个发现——
   - **转换一张没成**：KSRE 的 `scripts.rpa` 里带 308 个 `.rpy` 源码（开源项目），
     解压后 `has_rpy` 变真、转换路径通了；但保守档画质 95 转出的 WebP **比原 JPEG 还大**，
     逐张判 `skipped`（抽样 20/20 全 skipped）。结论：成品转 WebP 在保守档基本空转，
     要到均衡/极限档才拿得到体积。默认行为不改（画质是用户的选择），已记 BACKLOG D19。
   - **性能悬崖**：`RefIndex.find()` 每张图都把全部脚本逐行正则扫一遍（308 文件 / 50MB / 1.94s），
     1897 张图就是 2 小时级。已修：脚本文本先并一份做 C 级子串预筛，未引用的资产 ≈ 0 成本，
     命中才走原正则（`4eab509`）。语义不变。
7. **均衡档实跑（KSRE，`--preset balanced --decompile`）**：又停在 360/2009。查实根因不是画质档，
   而是**静态引用一条都找不到**：316 个脚本、1897 张图，`ref_index` 命中 **0**（KSRE 用字符串拼路径、
   自建资源层）⇒ 转换路径整条不可达，均衡档与保守档拿到的都一样（字体子集 + 无损重压）。
   这是产品边界，不是 bug：靠静态分析找引用，动态拼名必然找不到。已加告警说清「没找到可静态识别的引用、
   只做了同名压缩与字体瘦身，要换格式请走工程模式」（D22）。
6. **再修一条空转头**：`--remap` 开着却一张也转不了时（无源码 + 图全封在 RPA 里），
   旧版只报「已注入脚本」，用户以为转了。现在明确写「一张也没转」、多少张在封包里、
   以及怎么解（`cd08cfa`）。
### v0.19.1（2026-12-05）：发版后补丁版

v0.19.0 发出后，这批十个 PR 的 Linux/macOS 路径第一次真正跑 CI，暴露的问题全部修完，
集中在补丁版发布。**Windows exe 本身不受下面第 1 条影响**（它只在 POSIX 生效），
重打包是为了带上 2–4 条的修复与文档口径。

1. **procutil 会话登记只增不删**（真 bug，仅 POSIX）：`_OWN_SESSION_PIDS` 的注释从
   v0.18 就写着"退出后摘牌，否则 pid 复用会错杀无关进程组"，代码一直没写。现在
   正常/超时/取消三条路径都摘牌——Linux 用例当场抓住，WSL Ubuntu 另做了独立实测。
2. **macOS 发版流水线首次跑通**：lock 在 Windows 上生成，缺 macOS 独有的传递依赖
   （macholib、pyobjc-*）；而且带 hash 的 lock **无论 `-r` 还是 `-c`** 都会把 pip 顶进
   `--require-hashes`（两次实测）。改为从 lock 派生"纯版本"约束，`macholib` 补进 lock
   并加跨平台兄弟依赖守卫。产物仍只作构建产物上传，不进 Release。
3. **macOS 测试套件 5 条平台假设**：APFS 大小写不敏感（改现场探测）、桌面文案
   （`os.name` → `sys.platform`）、DISPLAY 检查只对 Linux 成立、Homebrew ffmpeg
   不带 libvorbis（新增 `has_vorbis_encoder()` 探测，并把音频失败原因透传到 warn）。
   CI 探针另修两处：macOS 系统 PATH 里没有 `python`；`cli.py env` 的 JSON 没有
   `version` 字段。
4. **文档与本地化**：8 份 README（中 + 7 译）的安全机制表补"写接口令牌"行；
   SECURITY 支持版本表抬到 0.19.x 并补令牌边界；CONTRIBUTING / ARCHITECTURE 的 lock
   口径改写为"Windows 用 `-r`、macOS 用派生约束"；AGENTS 中英同步 macOS 验证口径。

**验证**：Windows / Linux / macOS / PR Fast Gate / Release（Windows）/ Release（macOS）
六条流水线全绿；本机 `pytest tests -q` 600 passed / 23 skipped；ruff F,E9 与
`node --check` 通过。
### v0.19.0（2026-12-05）：十个 PR 落地 + 外部评审闭环 + 会话令牌 + 可安装包

本版把 2026-12-04 的十个 PR 与随后两轮外部评审的结论收口，并补掉两处
"会静默骗用户"的发版前缺陷。

1. **功能面（十个 PR 批次）**：配置规则 `renpyslim.toml`、分辨率降采样、
   Opus 音频、RPA 内容寻址去重与 by-type 分包、AST/pickletools 混合引用扫描、
   Live2D/Spine 图集保护、Remap v2 链式回调、离线 HTML 差异报告、`/api/probe`、
   极简/专家 UI 切换、SDK 浏览按钮、macOS `.app` 助手与构建脚本，以及
   `pyproject.toml` 真正能 `pip install .`（含前端静态文件与托盘图标的 data-files）。
   其中"已实现但尚未接进主流水线"的六项（分辨率降采样、Opus、toml 规则、
   RPA 分包、Remap v2、HTML 报告）在本版仍是带单测的能力函数：没有调用点、
   默认不生效，`OptimizeOptions` 对应字段已就地标注，别当成已上线。
2. **外部评审闭环**：十条 PR 的 24 条问题逐条研判，决策与理由全部写进
   `docs/AUDIT-2026-12-05-REVIEW.md`（✅ 已修 / ❌ 不采纳并写明依据）。
   会静默改坏游戏的三条（多帧动画被压成单帧、JPEG 重编码叠一次损失、
   RPA 索引长度拿 stat 当写入长度）与会静默骗用户的三条（cache 未初始化变量、
   `/api/reveal` 不看返回码、i18n 缺词）全部修掉并有回归用例。
3. **安全**：本地服务写接口增加会话令牌（只校验 POST/PUT/PATCH/DELETE，
   GET 不拦，CI 的 `curl /api/env` 探活不受影响）；`requirements-lock.txt`
   每个 pin 列出该版本全部制品的 sha256，`release.yml` / `release-macos.yml`
   改为 `-r` 整份安装（带 hash 后不能再走 `-c` 加内联 pyinstaller）。
4. **发版前补的两处缺陷（本版新修）**：
   - **令牌没覆盖到的两个入口**：托盘图标与"第二个实例"打开的都是不带
     `?t=` 的地址，页面能看不能动——点任何按钮都只报"缺少或错误的会话令牌"。
     托盘改为用带令牌的地址打开（工具提示仍用不带令牌的展示地址，令牌不再
     出现在控制台输出里）；第二个实例跨进程拿不到令牌（令牌只活在运行中的
     那个进程里），所以它打开的页面会显示八语横幅，并把 403 换成"从托盘图标
     重新打开"的指引，而不是让用户逐条撞错误。**这是已知限制**：拖文件到
     已运行的窗口后落到的那一页是只读的，要操作请从托盘重新打开。（把令牌
     写进受保护文件能让它自动可用，但那等于把令牌交给同机同用户进程，与这道
     防护的目的相悖，故不做。）
   - **版本号漂移**：`pyproject.toml` 写着 0.18.1、`__version__` 是 0.18.0，
     `pip install .` 与 `--version` 会各说各话。本版两处对齐到 0.19.0，并加
     `test_pyproject_version_matches_runtime_version` 钉死。
5. **验证（本机实测）**：`pytest tests -q` **599 passed / 23 skipped**；
   `ruff --select F,E9` 与 `node --check` 全绿；`pip check` 无破损依赖；
   干净 venv 里 `pip install -r requirements-lock.txt` 成功且依赖可导入；
   `pip wheel .` 产出的 wheel 含 `web/static/*` 与三个图标；PyInstaller 6.22.3
   按 `RenPySlim.spec` 在 Python 3.13 本机构建出两个 exe（`RenPySlim.exe`
   32.1 MB / `RenPySlim-cli.exe` 22.7 MB），`--version` 报 `renpyslim 0.19.0`，
   参数错误按契约走 JSON 加退出码 1；真起 GUI（无浏览器、无托盘）实测
   `GET /api/env` → `token_required: true`、无令牌 POST → 403 加 `need_token`。

**已知限制（诚实记录）**：lock 仍未按平台拆分（Windows 专用的 pywin32-ctypes /
pefile 也在里面，实测它们在 PyPI 都有 sdist，macOS/Linux 上 `-r` 全量装不会失败）；
macOS 二进制/公证与 Linux AppImage 分发仍未做。

#### 发版后补记（2026-12-05 晚，未发版）

v0.19.0 推上去后，这批十个 PR 的 Linux/macOS 路径**第一次**真正跑了 CI，暴露三类
问题，全部已修并落在 main：

1. **procutil 会话登记只增不删**（真 bug，仅 POSIX）：`_OWN_SESSION_PIDS` 的注释
   从 v0.18 就写着"退出后摘牌，否则 pid 复用会错杀无关进程组"，但代码一直没写。
   Linux 的 `test_procutil_clears_own_session_pid_after_exit` 当场抓住。现在正常/
   超时/取消三条路径都摘牌（WSL Ubuntu 实测：跑完集合为空）。**Windows exe 不受
   影响**——own_session 分支只在 POSIX 走。
2. **macOS 发版装不起来**：lock 在 Windows 上生成，缺 macOS 独有的传递依赖
   （`macholib`、`pyobjc-framework-Quartz`/`pyobjc-core`）；而且 pip 只要在**任一
   输入**里见到 hash 就全局进 `--require-hashes`（把带 hash 的 lock 当 `-c` 用也
   一样，两次实测）。macOS 改为从 lock 派生"纯版本"约束（唯一事实源仍是 lock），
   产物只作 upload-artifact 冒烟、不进 Release。实测该流水线**首次跑通**：
   构建 .app → ad-hoc 签名 → 起服务打 `/api/env` 冒烟 → dmg/zip → 79 MB artifact。
3. **macOS 测试套件的 5 条平台假设**：APFS 大小写不敏感（改用现场探测）、桌面文案
   拿 `os.name` 当判据（改 `sys.platform`）、DISPLAY 检查只对 Linux 成立、
   Homebrew ffmpeg 不带 libvorbis（新增 `has_vorbis_encoder()` 探测，并把音频失败
   原因透传到 warn，别只报"音频失败 N 项"）。另修 CI 探针两处：macOS 系统 PATH 里
   没有 `python`；`cli.py env` 的结果 JSON 里没有 `version` 字段。

**验证**：Windows / Linux / macOS / PR Fast Gate / Release-macOS 五条流水线全绿；
本机 `pytest tests -q` 600 passed / 23 skipped；ruff F,E9 全绿。

以上补丁已随 **v0.19.1** 发布（见下节）。

### v0.18.0（已发布 2026-11-28）：Linux 源码运行 + 交叉审计修复 + 编码卫生

本版三批内容：

1. **issue #26 第一阶段 · Linux 源码运行**（下列各条）；
2. **交叉审计修复**：PR #36 的 6 个提交 + 6 个 issue（#37–#42），
   均已合并并在各 issue 下留有决策说明；
3. **编码卫生**：`.gitattributes` 统一行尾、`build_exe.bat` 改纯 ASCII。

#### 第三批：编码卫生（2026-11-28）

- `build_exe.bat` 之前带 3 处中文注释。**cmd.exe 按 OEM 代码页（zh-CN 上是
  GBK/936）解析 .bat**，汉字字节可能吞掉换行、把注释当命令执行——症状是
  "双击没反应"且无任何报错。已重写为纯 ASCII + CRLF。
- 新增 `.gitattributes`：`* text=auto eol=lf`，二进制显式标 `binary`，
  `*.bat/*.cmd/*.ps1` 固定 CRLF。起因是 `.gitignore` 出现过"工作区 CRLF /
  blob LF"的分裂状态：`git status` 报干净、一改就整文件重写、blame 失效。
  实测 103 个已跟踪 `.py` 的 blob 全是 LF，但 47 个检出副本是 CRLF。
  **没有给 vendor 写 `-text`**：它的语义是"按原始字节存"，会把工作区 CRLF
  写进 blob 反而制造全量 diff（实测踩过，13 个 vendor 文件被改写）。
- 新增 `tests/test_script_encoding.py`（4 条）：.bat/.cmd 纯 ASCII、CRLF、
  .gitattributes 的 bat 规则存在、入库 .py 无 CRLF。反证通过（造一个带中文的
  `_probe.bat` 会精确报"第 2 行含非 ASCII 字节 0xE6"）。入库 .py 那条查的是
  索引内容而非检出副本——对着磁盘断言会在每台 Windows 上无意义地红。

#### 第二批：交叉审计修复（2026-11-27 / 28）

PR #36 合并后又处理了 6 个 issue，全部是"记账/取消语义"与"契约待定"类：

| issue | 决策 | 关键点 |
|---|---|---|
| #37 | RPA 记账改事务提交，**丢弃**而非标 reverted | `saved_bytes = 散落资产收益 + 已提交封包净变化` |
| #38 | 落清单晚于口径定型 | `saved_ref` 现取而非快照 |
| #39 | 取消改协作式 | 不变量：要么不留痕，要么留痕且记账 |
| #40 | 中断也走 JSON 出口，退出 130 | 带 `interrupted`/`kind` 供脚本判别 |
| #41 | zip **支持**执行位往返（仅 POSIX） | 只认 `create_system=3`，否则 Windows 包会凭空多执行位 |
| #42 | AV1 门控 fail-closed（选项 A） | 工程与成品共用 `packager.av1_decision` |

另修了 PR 评审发现的 3 个阻断项（备份 junction 泄漏、jobstore 锁内异常被改写、
交付目录重跑不幂等），以及一个跨进程丢记录的偶发缺陷（锁文件扩容竞态）。

#### 第一批：issue #26 第一阶段 · Linux 源码运行

口径：**Windows 仍是一等公民**（发行版 exe 只有 Windows 一份），
**Linux 源码运行已打通**。**不写成"全平台支持"**——macOS 未上真机验证，
二进制分发、签名公证都还没做。

1. **SDK 启动器统一解析**（新增 `rtools/sdk.py`）：`renpy.exe`（Windows）与
   `renpy.sh`（Linux/macOS）都认，候选顺序按平台（Windows exe 优先、POSIX sh 优先），
   Windows 行为零变化；
   lint / distribute / android_build / APK remap 全部收口到
   `find_launcher()` / `require_launcher()`。`renpy.sh` 缺执行位时给
   `chmod +x <路径>` 的明确提示，而不是含糊的"找不到 SDK"。
2. **Web 本地路径校验支持 POSIX**（`web/app.py::_local_path`）：旧版只按盘符判定，
   Linux 上**所有**绝对路径都被拒（Web 文件类接口等于全废）。新增 POSIX 分支以 `/`
   为根；相对路径 / NUL / 网络路径照旧拒绝，安全语义与 Windows 分支一致。
3. **打开产物目录跨平台**（`/api/reveal` → `_open_in_desktop`）：macOS 用
   `open -R`（定位选中）/ `open`；Linux 按 `$XDG_CURRENT_DESKTOP` 选
   nautilus / dolphin / thunar，再退回 `xdg-open` / `gio open`；没有
   `DISPLAY` / `WAYLAND_DISPLAY` 时**明确失败**（不假装成功）。提示文案按平台给：
   资源管理器 / 访达 / 文件管理器（`_DESKTOP_NAME`）。
4. **压缩包支持 tar 系**（`rtools/archives.py`）：`.tar` / `.tar.bz2` / `.tbz2` /
   `.tar.gz` / `.tgz` / `.tar.xz`（官方 Linux 发布包默认就是 `.tar.bz2`）。
   解压按"不信任包内容"的口径：拒绝绝对路径与 `..` 越界（realpath 收敛后按路径分量
   比，防同前缀兄弟目录）、不创建设备文件/FIFO、符号链接与硬链接一律落成普通文件
   （不创建任何链接）；保留 Unix 执行位（0755 启动脚本往返仍是 0755）与空目录。
   回包**跟随输入格式**：zip 进 zip 出，`.tar.bz2` 进 `.tar.bz2` 出。
5. **POSIX 进程组终止**（`rtools/procutil.py`）：外部工具以 `start_new_session=True`
   独立启动，超时/取消时对整个进程组 SIGTERM → 3 秒宽限 → SIGKILL，不再遗留
   `renpy.sh`→python、`gradle`→java 这类孙进程占管道占文件。Windows 侧仍走
   `taskkill /T`，行为不变；只对"本模块自己起的会话"按组杀（拿不准就单杀）。
6. **Android 工具链 POSIX 发现**（`rtools/apk.py`）：build-tools 里认无后缀的
   `zipalign` / `apksigner`（原来只认 `.exe` / `.bat`），`keytool` 追加在
   `/usr/lib/jvm`、`/usr/java` 等 JDK 安装位里找。
7. **新增 Ubuntu CI**（`.github/workflows/ci-linux.yml`）：Python **3.12 + 3.13** 矩阵，
   依次跑 `pip check` / ruff（F,E9）/ 全量 `pytest` / CLI 冒烟（`--version` +
   `env` 的 JSON 契约）/ 无头 Web 启动（没有 DISPLAY，正好覆盖 issue 的
   "无图形会话也能起来"验收项）。
8. **测试**：新增两个测试文件（用例数随参数化变化，以实际收集为准）——
   `tests/test_posix_support.py`：本地路径校验（绝对/相对/NUL/网络路径）、桌面文案、
   reveal 的图形会话判定、进程组终止、启动器解析与执行位提示；
   `tests/test_archives_tar.py`：后缀识别、各 tar 变体解压与回包往返、执行位与空目录、
   路径穿越/绝对路径/包外链接/特殊条目拦截。

### 交叉审计批次（2026-11-27，未发布）

多路只读审计 + 逐条复现后落地的修复批次（不改变版本号，交由维护者决定随哪个版本发布）：

1. **取消与并发**：外部子进程按任务令牌登记（`procutil.task_scope()` /
   `kill_children(scope)`），取消一个任务不再误杀并发只读分析的 ffprobe；
   超时/Ctrl+C 收尾带超时并清理孙进程；Web 在提交后、点火前被取消的任务
   直接落终态；打包阶段取消后不再报 done，SDK 进程随 scope 一起停。
   后续 issue #39 补齐了"取消之后"的账：任务令牌带持久取消标记
   （`cancel_scope` / `check_cancelled` / `TaskCancelled`），`run_quiet`
   在 `Popen` 前与登记后各查一次，取消后不再冒出新的外部进程；纯 Python
   优化器在 `replace`/`unlink` 前查取消，不再出现"产物有、changelog 无"；
   `_run_jobs` 取消后先 `shutdown(wait=True, cancel_futures=True)` 再收集
   **全部**已完成 future，`partial_results` 完整。
2. **任务历史**：`jobs.json` 读-改-写加跨进程文件锁，Web 与 CLI 并发写
   不再丢记录（实测 30/30）。
3. **不可信输入**：交付目录名来自压缩包时撞名只换唯一序号、绝不 rmtree；
   无顶层 wrapper 的包不再删掉刚产出的工作副本；解压失败清理半截目录；
   tar 剥离 setuid/setgid；工作副本与备份不跟随符号链接/junction；
   7z/RAR 回包降级 zip；拒绝把工作目录嵌进输入工程。
4. **跨平台**：`--sdk` 相对路径统一解析为绝对路径（修复 lint/打包 ENOENT）；
   POSIX 不再把大小写不同的 zip 条目改名；build-tools 要求可执行并回退旧版。
5. **APK**：只改 `assets/x-game/`；remap 增加引擎版本与回调预检（rpyc 解压后
   检索）、已有映射不叠加；钥匙备忘/keystore 权限 0600。
6. **契约**：官方打包任一平台失败（含部分成功）返回 `ok:false` / 退出码 1；
   analyze 对压缩包强制 dist、多成品包与其他入口一样拒绝；
   `--archive-rpa` 打包后恢复用户原有同名配置；validation.txt 附完整
   suspects；无引用检测纳入 `.rpy` 源码；AV1 按 `script_version.txt` 门控。

新增回归：`tests/test_cross_debug_20261127.py` 及 `test_fix_decompile.py`
的降级用例；`unrpyc` 的 `multiprocessing.Lock()` 失败不再中断反编译，
降级提示走 stderr 以保持 CLI stdout 只有 JSON。

**验证**（2026-11-27）：Ubuntu 24.04 / Python 3.12（proot）上
`python -m pytest tests -q` → **460 passed / 8 skipped**；ruff `F,E9`、
`pip check`、`node --check` 均通过。Windows 未在本轮复跑，由 CI 覆盖。
本批次未改依赖清单，无需 lock/依赖表同步。

> **数字随平台变，不要当固定基线。** skipped 的差额全部来自平台专属用例
> （POSIX 专属：进程组终止、执行位往返、真 SIGINT 投递等；Windows 专属：
> junction 穿透、NTFS 只读位）。同一提交在 Windows / Python 3.13 上是
> **452 passed / 16 skipped**，在 Ubuntu / Python 3.12 上是 460 / 8。
> 判据是"0 failed"与"skip 理由都已登记在 tests/conftest.py 白名单"，
> 不是某个具体数字。

**验证**（2026-11-26 复跑）：

- Windows（Python 3.13.14）：`python -m pytest tests -q` → **378 passed / 9 skipped**，
  无失败；ruff `--select F,E9` 与 `pip check` 均无问题。
- WSL Ubuntu（Python 3.12.3）：`pytest tests -q` → **376 passed / 11 skipped / 0 failed**。
  本机 WSL 没装 node，三条 `node --check` 前端语法闸按设计 skip，触发
  `tests/conftest.py` 的"未登记外部依赖跳过"守卫而以退出码 1 收尾——
  GitHub 的 ubuntu-latest runner 自带 node，`ci-linux.yml` 上不会触发这条守卫。
- 平台分工：Windows 主流程仍由 `ci.yml` 覆盖，Linux 由新增的 `ci-linux.yml` 覆盖。

数量以实际收集为准，不在文档里写死后续增量。

**已知边界（如实记录，别当已支持）**

- **macOS 二进制/签名公证、Linux AppImage/可执行包分发没有做**，issue 里列为后续里程碑。
- **分发打包（`full` / `package`）的 Linux 路径已实测**：官方 SDK 在 proot Ubuntu
  24.04 / aarch64（ARM64 SDK 8.6.1）与 WSL Ubuntu 24.04.5 / x86_64（x86_64 SDK 8.6.1）
  上都跑通 `package --platforms linux` 并产出 tar.bz2；WSL 侧另验了 lint 与 `--version`。
  产物已由 issue 报告者在 aarch64 上实测**能启动到游戏主循环**（用 SDK 的
  `renpy` 启动器 + `SDL_VIDEODRIVER=dummy`）；本工具自身未复跑该启动验证。
  物理机与 macOS 未测；Windows/Android 打包仍未实跑。
  Windows exe 分发仍是官方发布形态。
- **Linux 产物启动失败的一个已知自伤原因**：工程没设 `build.name` / `config.name`
  时，官方 distribute 产出的 `.sh` 没有名字，lib 里也没有同名启动器，双击报
  "not found / may not support this platform"。这**不是 Ren'Py bug**（默认配置即如此，
  只设 `config.name` 也不够，得设 `build.name`），也不是本工具拼错命令。
  已加打包前提示（`packager.unnamed_project_warning`），并补回归
  `tests/test_packager_naming.py`。
- **Web GUI 无桌面环境能启动、接口可用**，但没有图形会话时"打开目录/定位文件"
  按钮会给明确失败提示（设计如此）。

## 历史版本：v0.17.4（新增控制台版 `RenPySlim-cli.exe`：CLI 在 PowerShell / ConPTY / 计划任务里稳定输出；能力面同 v0.17.3；v0.10.0 起 AGPL-3.0）

仓库：https://github.com/AxelBeary/renpyslim （公开，AGPL-3.0；v0.10 起由 Apache-2.0 改签，
用户拍板；第三方声明见 THIRD_PARTY_NOTICES.md）
Release：https://github.com/AxelBeary/renpyslim/releases/tag/v0.17.4（当前已发布版本，
自更新检查靶子，附 exe；资产校验记录见下面 v0.17.4 一节末行；
发版收尾惯例：验 Release 页面与产物真实存在，不只看流水线状态——
v0.12.0 曾遭 GitHub 503 静默缺失，故每次发版都要二次验证）。
上一版 v0.17.3：Release workflow `45172260419` 全绿，资产 RenPySlim.exe
32,351,623 字节，SHA256 `1946bbc2c36fb437f049b67bde06f0c291d943ddb71685b5c0968f4fc3239ad3`。
回归测试：全绿（数量以 `python -m pytest tests -q` 实际收集结果为准，不在文档写死；
含 test_font_lang 多语言字体瘦身专项、test_i18n 八本字典互检、test_deps_lock 依赖自洽守卫）

## 2026-12-10 BACKLOG F5：lint 输出驱动的自动修复闭环（实验性 `--lint-fix`）

- **能力**：工程优化跑完、官方 lint 报错时，自动把 lint 点名的已换名资源回滚成原件并撤销对应引用改写，再复跑 lint，最多 3 轮；轮次与最终结果都进日志。
- **安全口径**：只作用于工作副本，原件目录只读；`in_place` 模式直接跳过；只回滚本次 `rename_map` 登记过的文件；裸文件名有歧义时只认完整路径（与 RefIndex 同一套左右守卫）。
- **入口**：CLI `optimize` / `full` 的 `--lint-fix`、Web 选项与请求字段 `lint_fix`；八语界面词条与日志 `lint_fix_start` 已同步。
- **留痕**：回滚逐条写 changelog（`lint_repair`），`validation.txt` 追加修复记录；跳过的原因（如 RPA 内资源）写进报告警告。
- **已知边界**：RPA 封包内资源没有散文件可回滚；lint 输出沿用 verifier 现有口径（末尾 6000 字符），超长时下一轮继续处理。
- **验证（2026-12-10，Linux）**：`pytest tests -q` **669 passed / 6 skipped**；ruff F/E9 零错；`pip check` 无冲突；两份前端脚本 `node --check` 通过。新增 13 条 lintfix 用例 + 1 条 CLI 契约用例。

## 2026-11-23 v0.17.4 控制台版 CLI（RenPySlim-cli.exe）

起因（用户实测打回）：v0.17.3 的修复只解决了"参数被当路径"，没解决"输出看不见"。
用户在 PowerShell 里连续敲三次 `.RenPySlim.exe --version`，**零输出**。

根因：窗口版 exe 用 `console=False` 构建，进程没有自己的控制台；`AttachConsole`
借用调用方终端在 Windows Terminal / ConPTY 下并不可靠（实测就是安静失败）。
这不是能靠再调 API 修好的问题——**控制台子系统才是唯一在 PowerShell、cmd、
计划任务、CI、管道下都稳定的做法**。

处置：
1. **拆出控制台版**：`RenPySlim.spec` 增加第二套 Analysis/EXE，产出
   `RenPySlim-cli.exe`（`console=True`，入口 `cli.py`）。不带 web 静态资源与
   pystray，体积 22.5MB（窗口版 31.9MB）。
2. **发版流水线**：`release.yml` 的资产列表改为两个 exe 一起传（新建与补传两条路径都改）。
3. **窗口版保留兜底分流**：`RenPySlim.exe --version` 仍走 CLI（管道场景可用），
   但 AGENTS.md 明确写"自动化一律用 `RenPySlim-cli.exe`，不要依赖窗口版输出"。
4. **打包契约回归**：`tests/test_entry_flags.py` 新增两条——spec 必须同时定义
   两个 exe 且 CLI 版是 `console=True`；`release.yml` 必须上传两个产物。

实测（2026-11-23，Python 3.13.14）：
- 全量回归：**347 passed / 2 skipped**；ruff F/E9 全绿。
- 本机 PyInstaller 实打包两个产物并验证：`RenPySlim-cli.exe --version` →
  `renpyslim 0.17.4` 退出码 0；`env` 的 stdout 是纯 JSON；
  `bogus` 输出 `{"ok": false, ...}` JSON 且退出码 1（契约与 cli.py 一致）。

发版（2026-11-23）：标签 `v0.17.4`，workflow `45176153589` 全绿，Release 附两个产物，
均**下载实物复算**并与 digest 一致：

| 资产 | 字节 | SHA256 |
|---|---|---|
| `RenPySlim.exe` | 32,352,359 | `7b9e05af1a470b1826108c020b0d9d7e72c0318d98885f0049f072d9754e6fe3` |
| `RenPySlim-cli.exe` | 23,027,513 | `ed933815892ec2f630009bf65b5146e478543442e2d7c728344c8495a1a50ffa` |

发布版 `RenPySlim-cli.exe --version` → `renpyslim 0.17.4`、`env` 输出纯 JSON，实测通过。

## 2026-11-23 v0.17.3 入口参数分流（exe 认命令行，cli 用户不再被吞）

起因（用户实测发现）：v0.17.2 的 exe 入口是 `main.py`（图形界面），它把 `sys.argv[1]`
直接当"要打开的工程路径"。于是 `RenPySlim.exe --version` 会被填进页面路径框、起本地服务、
还自动打开浏览器标签；加上 `console=False`（窗口版无控制台），命令行用户既看不到版本号
也退不出来，只能手动关进程。这属于为 cli / 自动化使用埋的坑，用户拍板当缺陷修。

处置：
1. **入口分流**（`main.py::_classify_argv`）：`--version` / `-V` / `--help` / `-h` 与
   `env` / `analyze` / `optimize` / `full` / `slimapk` / `slimfont` / `history` /
   `package` 一律转交无头 CLI（`cli.main`）；以 `-` 开头的未知选项直接报错退出码 2，
   **绝不再当路径**；只有真正的路径才进界面。
2. **输出接回终端**（`_attach_parent_console`）：窗口版 exe 没有自己的控制台，用
   `AttachConsole(ATTACH_PARENT_PROCESS)` 借用调用方终端，`RenPySlim.exe --version`
   在 cmd / PowerShell 里看得见结果；双击启动时安静失败，不影响界面流程。
3. **依赖自检延后**：`--version` 这类不依赖第三方包的路径不再先弹"缺少依赖"对话框。
4. **`-V` 别名**：`cli.py` 的 `--version` 补 `-V`（入口白名单与 argparse 口径对齐）。
5. **打包**：`RenPySlim.spec` 的 hiddenimports 显式加 `cli`，防静态分析漏掉；
   AGENTS.md 中英两版同步记录 exe 的命令行用法。

实测（2026-11-23，Python 3.13.14）：
- 全量回归：**345 passed / 2 skipped**；ruff F/E9 全绿；`pip check` 无冲突。
- 新增 `tests/test_entry_flags.py` 6 条：`--version` / `-V` / `--help` 退出码 0 且
  **不产生 runtime.json（没起服务）**；`env` 子命令走无头 CLI 且 stdout 为纯 JSON；
  `--definitely-not-a-flag` 退出码 2 且报"未知选项"；`_classify_argv` 断言 `-` 开头的
  参数永远不判为路径。
- 本机 PyInstaller 实打包验证：`dist\RenPySlim.exe --version` 输出
  `renpyslim 0.17.3` 并退出码 0，未起服务、未写 runtime.json（构建产物已清理）；
  `cli` 已确认进入 Analysis TOC。
- 未在本机验证到的面：窗口版 exe 在**纯 cmd 控制台**下的 AttachConsole 输出（本机沙箱
  限制，见下方风险）；该路径依赖 `AttachConsole` 失败即静默降级，不影响退出码与分流。

**发布过程实录（同日，两次才过）**：首轮 Release workflow `45171329252` 在 Sanity tests
红了——CI runner 的管道编码是 cp1252，而 `main.py` 没像 `cli.py` 那样把 stdout/stderr
重设为 UTF-8，中文"未知选项"被 backslashreplace 成反斜杠-u 转义，测试断言无法匹配。
这暴露了第二层缺陷：**exe 的管道输出编码不确定**，对脚本/agent 解析是硬伤。补
`main.py` 的 UTF-8 重设（与 cli.py 同口径）并把 `CONOUT$` 的编码交还控制台后重跑，
workflow `45172260419` 全绿。诊断用 `PYTHONIOENCODING=cp1252` 复现，od 可见修复后
输出为 UTF-8 字节。

发版（2026-11-23，用户拍板"修！"并"发新版"）：
- 标签 `v0.17.3` 曾指向未通过 CI 的提交（当时 Release 未创建、未发布任何产物），
  修复后**强制更新**到 `37c6578`（`--force-with-lease`，显式比对旧 tag 对象
  `658a804`）；workflow `45172260419` 全绿并自动建 Release。
- 资产下载实物复算：`RenPySlim.exe` **32,351,623 字节**，SHA256
  `1946bbc2c36fb437f049b67bde06f0c291d943ddb71685b5c0968f4fc3239ad3`，
  与 GitHub digest 一致；Release 非 draft、非 prerelease。
- **发布版 exe 实测**：`RenPySlim.exe --version` → `renpyslim 0.17.3`，退出码 0，
  未起服务、未写 runtime.json（这是本批的核心验收点，不是只看流水线状态）。
- 随后用户在自己的 PowerShell 里实测**零输出**，证伪了 AttachConsole 这条路，
  才有了 v0.17.4 的控制台版 CLI（见上一节）。

风险与遗留：PyInstaller 单文件 exe 在本机会话里无法在 AppData 临时目录解包
（报 "Could not create temporary directory!"），改用工作区内临时目录则正常——
判定为会话沙箱环境限制，与本次改动无关（发布版 exe 在同样规避方式下工作正常）。
建议用户在普通 cmd 窗口实跑一次 `RenPySlim.exe --version` 复核纯控制台路径。

## 2026-11-23 v0.17.2 依赖安全批（46 条 Dependabot 警报清零）

起因：仓库开放 **46 条 Dependabot 警报**，全部落在 4 个 Python 依赖上
（code-scanning 与 secret-scanning 均为 0）——pillow 43 条（6 critical / 24 high / 13 medium）、
brotli 1 critical、opentelemetry-api 1 medium、setuptools 1 low。Dependabot 已自动开出
4 份安全更新 PR（#22 pillow、#23 setuptools、#24 brotli、#25 opentelemetry-api），但只改了
lock 的两行，没走仓库既定四步（下限与注释、SECURITY_BASELINE、干净 venv 重生成、
文档同步），因此**不直接合并**，改由本地按 CONTRIBUTING「依赖更新」四步重做。

为什么这次值得治本：本工具的本职就是拿 Pillow 去 `Image.open()` **他人游戏**的图片与
APK 资源，正是这批 CVE 的攻击面（FPX JPEG 解码堆溢出可代码执行、Ghostscript 参数注入
RCE、TIFF/PNG eXIf 解码炸弹等）。而 release 的 exe 按 `requirements-lock.txt` 冻结构建，
所以已发的 v0.17.1 exe 里就是 Pillow 12.3.0。

处置：
1. **抬下限**：`requirements.txt` 的 pillow `>=12.3.0` → `>=13.0.0`（13.0.0 是 12.3.0
   及以下全部已知 CVE 的首个修复版）；注释改写成本批真实来源，并注明 13.0 放弃
   Python 3.10 支持但不抬高源码下限（fonttools 早已要求 3.11+）。
2. **守卫抬底线**：`tests/test_deps_lock.py` 的 SECURITY_BASELINE 里 pillow
   12.3.0 → 13.0.0，否则守卫对新洞失去牙。
3. **重生成 lock**：从**干净 venv**（新建后先装两份清单 + pyinstaller 并跑全量测试）
   解析 `pip freeze`，保留原头部注释池，body 按整行 casefold 排序。除 4 个安全包外，
   干净解析把 fastapi 0.143.0→0.165.0、starlette 1.8.0→1.10.0、pydantic 2.14.1→2.14.4、
   fonttools 4.66.1→4.68.0、httpx2 2.13.1→2.16.2、pytest 9.1.1→9.2.0、
   ruff 0.17.0→0.17.6 等一并带到最新——这是「干净 venv 解析」口径的必然结果
   （ci.yml 本来就装最新当预警）。
4. **文档同步**：THIRD_PARTY_NOTICES 的 Pillow 12.x→13.x、FastAPI 0.14x→0.16x；本节。

实测（2026-11-23，Python 3.13.14；数量以实际收集结果为准，不在文档写死）：
- `python -m pytest tests -q`：**339 passed / 2 skipped**（skip 为环境依赖）。
  过程记录：首轮在受限文件沙箱下跑出 337 passed / 2 skipped / 2 failed，两条 failed 是
  `test_run_jobs_cancel_within_seconds` 与 `test_run_quiet_timeout_kills_chain` 的
  「取消/超时须 10 秒内生效」计时断言（沙箱下子进程投递被拖到 60 秒级）；升级前旧 .venv
  复跑同样失败，佐证与本批依赖无关。放开沙箱后同一套测试全绿，两条断言正常通过，
  该诊断得到闭环验证。
- `ruff check --select F,E9 --exclude rtools/vendor rtools web cli.py main.py tests`：
  All checks passed。
- `python -m pip check`：No broken requirements found。
- `cli.py env`：ok=true，Ren'Py SDK / FFmpeg / JDK / rapt 均识别正常。
- 守卫自证有牙：把 lock 的 `pillow==13.0.0` 临时改回 `12.3.0`，
  `test_manifest_direct_deps_are_pinned_not_below_floor` 与
  `test_security_baseline_not_regressed` 立刻红，还原即绿。

发版（2026-11-23，用户拍板"推送 GitHub 并发新版"）：
- 代码 `576ed6b`（依赖批）+ `b88b186`（版本号 0.17.2）推送到 `main`；
  标签 `v0.17.2`（附注标签）触发 Release workflow `45164416909`，**全绿**，自动建 Release。
- 资产已**下载实物复算**（不只信流水线状态）：`RenPySlim.exe` **32,331,713 字节**，
  SHA256 `795d2fe3e549d3939e07f7d92e0c5396c4a8bcf9082f155f4da94fd870f4fdf6`，
  与 GitHub 记录的 digest 一致；Release 非 draft、非 prerelease。
- PR #22～#25 已关闭并留说明（内容已被本批超越，同 v0.16.2 对 #20/#21 的处理）。
- Dependabot 警报：**46 条全部转为 `fixed`**（open 0 / dismissed 0，未用 dismiss 掩盖）；
  code-scanning 与 secret-scanning 开放告警均为 0。

仍未做：无。依赖面回归休闲维护口径，新需求先落 BACKLOG。


## 2026-10-23 v0.17.1 安全补丁（Web 请求路径统一校验，用户要求“发个新版并及时更新文档”）

起因：GitHub CodeQL 在 v0.17.0 的 Web 层报出路径注入类告警。本批次只做安全加固与
文档收口，不加功能（用户本次要求即“发个新版 + 及时更新文档”）。

已交付（代码在 35eb4bc，本节文字与实现逐条对过）：

1. **请求路径统一校验**：`web/app.py::_local_path` 成为所有接口路径参数的唯一入口
   ——realpath 归一化（折叠 `..`）、要求绝对路径、按需校验存在性、拒绝 NUL 与
   UNC/网络共享，并核对归一化结果仍在自身盘符根之下；文件操作只用归一化后的路径，
   “校验的路径”与“使用的路径”从此是同一个。覆盖面（逐处核过 `web/app.py`）：
   `/api/analyze`、`/api/optimize`（含 `work_root` / `output`）、`/api/package` 与
   `/api/full`（含 `destination` / `sdk`）、`/api/reveal`、设置页 SDK 目录、
   `/api/slimfont`（字体与每个文本来源）、`/api/slimapk`（含 `keystore`）。
2. **打开/定位不再拼命令行**：`/api/reveal` 改用 Windows Shell API
   （`_open_in_explorer`），用户路径不进命令行，也不再 `subprocess.Popen` explorer.exe；
   仍然只打开目录或选中文件，绝不执行文件本身。
3. **异常细节不回传前端**：平台校验改走 `packager.platform_error`（返回给人看的文案，
   不靠异常传消息），打开失败只回人话提示，堆栈只进服务端日志。
4. **日志防伪造**：用户可控值写日志前经 `_log_safe` 压成单行，防换行伪造日志条目。

验收：本机 venv 全量 `python -m pytest tests -q` 全绿（数量以实际收集为准）；
`ruff check --select F,E9 --exclude rtools/vendor ...` 全绿；`python -m pip check`
无冲突；`gh api .../code-scanning/alerts` 开放告警 0；main 上 CI 全绿。

安全语义（与实现一致）：沿用下面 v0.17.0 一节的「安全语义」清单，其中
`/api/reveal` 与“所有接口路径参数先经 `_local_path` 归一化”两条已按本次实现改写。

发版验证（2026-10-23 实测，不只看流水线状态）：tag `v0.17.1`（附注标签）已推送；
Release workflow `39840040041` 全绿（Sanity tests → Build exe → Publish Release
逐步通过）；main 上 CI `39840035502` 全绿；Release 页面
https://github.com/AxelBeary/renpyslim/releases/tag/v0.17.1 非 draft/非 prerelease，
发布说明为手写版（含加固清单、兼容性口径与八语文档入口），已补资产校验段；
资产 `RenPySlim.exe` 32,037,128 字节，SHA256
`7ceffc376be5abb984d39ebee40110627fc8000bd33c8337b5a4b0d1f1eaec04`
（下载实物复算，文件头 MZ 正常）。

## 2026-10-21 v0.17.0 功能批次（用户拍板“值得加入的全部加入”）

用户愿景：RenPySlim 要同时服务两种人——**开发者在发布前会用**（优化 + 打包一条龙），
**普通用户自己也会用**（拖入成品/APK 就能瘦身）；CLI 与 GUI 两条能力面都要做完整，
新增能力必须两头都有入口、口径一致。

已交付：

1. **工程“只优化不打包”**：CLI `optimize` 的工程模式即此用途（不需要 SDK）；
   GUI 项目页 `opt_only` 走 `/api/optimize`，勾选后平台区置灰（本次不打包、不要求
   SDK），平台清单也不参与提交。
2. **APK 只读预分析**：CLI `analyze <apk>` 自动识别（或 `--mode apk`），Web
   `/api/analyze` 按后缀路由；`report.mode=apk`，顶层 `apk` 给出 apk_size /
   total_entries / optimizable / size / script_count / signed / est_saving /
   est_saving_remap / remap_gain / has_renpy_layout；只读 ZIP 条目表，不解包、
   不建工作目录、不改原包。GUI APK 页新增“扫描分析”卡。
3. **任务历史**：`rtools/jobstore.py` 落盘 `~/.renpyslim/jobs.json`
   （`RENPYSLIM_HOME` 可改目录），最多 50 条、默认列 20 条；界面任务自动写入，
   CLI 任务命令（analyze / optimize / full / package / slimapk / slimfont）也写入
   同一份记录；`history` 读取/清空，`env` / `history` 本身不记录。
   心跳（超过 180 秒判陈旧）+ 进程判活识别遗留任务；CLI 新增
   `history [--limit 1..50] [--clear]`，Web `/api/history` GET/DELETE，
   设置页任务历史卡。
4. **结果动作与导出**：结果区/报告区可打开输出目录、在资源管理器中定位文件、
   复制路径；`/api/reveal` 只接受绝对存在的本机路径，拒绝 UNC/网络共享，只用
   资源管理器打开或选中，绝不执行文件。分析报告可导出 JSON/CSV（全量，不受表格
   300 行截断影响），APK 预分析同样可导出。
5. **平台与安全校验**：`packager.validate_platforms` 是 CLI/Web 唯一口径，空/未知
   平台在查 SDK、建工作目录、跑优化之前报错；`in_place` 提交前弹危险确认框。
6. **磁盘预检**：`backup.ensure_free_space` 覆盖工作副本复制、in_place 强制备份、
   APK 解包/回写（另加 10% 余量），不足时直接给人话错误；读不到磁盘信息只告警
   不阻断。
7. **前端三件套**：`index.html` / `styles.css` / `i18n.js` / `app.js` 零构建拆分；
   报告 300 行截断提示、结果动作、APK 预分析卡、任务历史卡、危险确认弹窗；
   可访问性（原生按钮 + aria、焦点可见、减少动态效果、亮色主题对比度修正）。
8. **结构化日志**：`Progress.emit` 与 Web 任务日志带 `code` + `params`（稳定
   snake_case）；Web 日志按结构化 code 做八语翻译，未覆盖项回退原文/旧句式。
9. **文档与翻译同步**：八份 README、AGENTS 中英双节、ARCHITECTURE/STATUS/BACKLOG/
   CONTRIBUTING 已同步；非中文界面字典与 42 条日志 code 的七语译文无中文残留
   （语言切换行中的“简体中文”语言名与后端未覆盖警告除外）。

验收：`python -m pytest tests -q` 全绿（本机最近一次全量运行；数量以 pytest 实际收集为准）；`ruff check --select F,E9 ...` 全绿；
`python -m pip check` 无冲突；前端三件套在装 Node 的环境跑 `node --check` 通过
（无 Node 时测试自动跳过）。

安全语义（与实现一致）：

- APK 预分析只读条目表，不解包、不建工作目录、不改原包；CLI 对非 APK 路径传
  `--mode apk` 直接失败。
- `optimize` 工程模式只优化不打包；`full` / `package` 平台空或未知在动手前失败。
- `/api/reveal` 只接受绝对存在的本机路径，拒绝 UNC/网络共享；目录用 Windows
  Shell 打开，文件用 Shell 定位选中（不拼命令行、不执行文件）。
- 所有接口路径参数先经 `_local_path` 归一化（realpath）并校验绝对性/存在性，
  文件操作只用归一化后的路径。
- 任务历史只记摘要（任务类型/状态/时间/标题/少量结果字段与产物路径），不记完整
  日志；摘要可能含本机路径，对外分享前需自行检查。
- 工作副本/备份/APK 解包回写前有磁盘预检，空间不足不动手。

已知边界：

- 警告与未被翻译层覆盖的日志仍可能显示中文原文；八语翻译层按 code 增量覆盖。
- 运行态任务表（JOBS）仍在内存，重启后只能查历史摘要；要做断点续跑需另立工包。
- 任务历史的读改写使用进程内锁 + 原子替换；Web 与 CLI 若恰好同时写，后写者可能覆盖前一条摘要（文件本身不会损坏）。极端并发强一致需另加跨进程文件锁。
- 视频 / AV1 / PNG 量化 / 重映射 / 反编译等实验项默认关闭，行为未变。

## 2026-10-13 v0.16.2 依赖警报治本（用户拍板：该升级升级，尽可能治本）

起因：GitHub 上积压两个 Dependabot 版本 bump PR（#20 fastapi、#21 ruff）。研判结果：
开放的安全/代码扫描/密钥告警都是 0，真正的问题在旧策略留下的两个坑。

1. **抬下限（不再是“越宽容越好”）**：拉 GHSA 公告库实测——pillow 四个 high CVE
   （2026-59205/59204/59200/59199）仅 12.3.0 修，旧下限 `>=10.0` 全放行；py7zr
   CVE-2026-23879（high）仅 1.1.3 修，旧下限 `>=0.21` 放行 0.21～1.1.2。
   新口径：下限 = 首个无已知 CVE 且本机实测通过的版本。六运行依赖 + 三开发依赖
   全部抬到当时最新版（pillow 12.3.0 / fonttools 4.66.1 / fastapi 0.143.0 /
   uvicorn 0.54.0 / py7zr 1.1.4 / pystray 0.19.5；pytest 9.1.1 / ruff 0.17.0 / httpx2 2.13.1）。
   开发依赖现为四条（pytest / ruff / httpx2 / packaging）：packaging 由加固批新增，
   httpx2 由下面的“发版后补债”从 httpx 换名而来。
   评审加固批（62af70f）另新增第四条开发依赖 packaging 26.3：守卫改用 PEP 440
   版本比较后显式申报，不靠 pytest 的传递依赖偷用。
   兼容代价核实：`fonttools>=4.66` 本身就要求 **Python 3.11+**（10-01 已入库），
   所以抬下限不新增任何限制——只是把从没写进文档的事实补进 README/CONTRIBUTING/AGENTS。
2. **新增 `requirements-lock.txt`**：逐条精确 pin（含传递依赖与 PyInstaller）。
   `release.yml` 以 `-c` 消费它（exe 构建可复现，补上了“内联装 PyInstaller 不在
   任何清单里、Dependabot 看不见”的盲区）；`ci.yml` 故意不锁，装最新当上游破坏
   性发布的 canary，并新增一步 `python -m pip check`。腐烂护栏：`tests/test_deps_lock.py`。
3. **Dependabot 根因修复**：2026-10-01 那次“把 ignore 语法改对”实测**没治住**
   ——10-11 周检仍送来 #20/#21。改用官方硬开关 `open-pull-requests-limit: 0`
   （文档原文：可停用该生态版本更新；“Security update pull requests are not subject
   to this limit”），并删掉无效的 ignore 段、把失效原因写进注释防后人加回去。
   github-actions 生态照旧收 bump。#20/#21 内容已被本次抬升超越（0.142.4<0.143.0、
   0.16.10<0.17.0），不合只关并留说明。
4. **遗留清理**：删旧名死配方 `RenPyToolbox.spec`（含 .gitignore 反选行）；内嵌
   unrpyc 不同步 v2.0.4（代价是新增 corrupy 依赖，收益只覆盖我们不用的 un.rpyc 路径）；
   starlette TestClient 的 httpx 弃用告警当场记入 BACKLOG D2（发版后同天已修，见下）。两笔研判均落 BACKLOG。

实测：升级后全量测试全绿（数量以 `python -m pytest tests -q` 实际收集结果为准，
不在文档写死）；ruff 0.17.0 按 CI 口径全绿；`pip check` 无冲突；
`cli.py env` 与 `cli.py analyze <真实工程>` 行为不变（518 资源/字符集 6734/10 语言）；
守卫自证能报错（把 py7zr 下限改回 0.21 立刻红，还原即绿）。

### 发版后补债（同天，用户拍板“既有债能修全修”）

v0.16.2 发布后把核验时报的遗留债一并清偿（纯维护，不影响已发的 exe）：

1. **D2 真修掉而不是等上游**：开发依赖由 httpx 换成 httpx2——先实测“本机没 httpx 只
   有 httpx2”时全量测试依旧绿（且仓里没有任何代码直接 import httpx），确认后才换；
   StarletteDeprecationWarning 从此消失（告警从 2 条降到 1 条，剩下那条是测试自己
   故意造重复条目触发的 zipfile 警告）。
2. **lock 生成口径补严**：发现旧口径直接拿开发用 .venv 做 freeze，会把本机残留包混进
   冻结清单（实测混了 certifi / httpcore / PyYAML 三个无人使用的包）。现改为从**干净 venv**
   解析生成，额外好处是顺便验证“空环境拿两份清单装得起来、跑得过全量测试”（以前从未测过）；
   新 lock 44 条（starlette 1.8.0 / pydantic 2.14.1 / anyio 4.15.1 等），已在干净 venv 里
   跑出 238 passed / 2 skipped 才冻结，文档里的重生成命令实测幂等。
3. **八语 README 翻译债清零**：pt/tr/de/fr 的语言切换行补齐 `🌐` 并去掉“（默认）”后缀、
   “简体中文”行不再自称“本文档”（按 en/ru/es 正确口径改写主文档）；四份里残留的中文
   注释与占位符本地化（命令本体逐字未变，已用脚本比对确认）；ru/es 补上缺的 AGENTS.md
   指引行；8 份代码块行尾注释列统一到同一列（27/52/27）。
4. **其余小钉**：AUDIT 档案标题加“（现名 RenPySlim）”限定；issue 模板版本示例从 v0.10.0
   抬到 v0.16.2；测试收集基线常量按实测更新为 240。

仍未动的两笔（依旧落在 BACKLOG）：D1 不同步 unrpyc v2.0.4（代价是新增运行时依赖，
收益只覆盖我们用不到的 un.rpyc 路径）；D3 不加“按下限装最旧依赖”的 CI 第路矩阵
（属成本选型，不是缺陷）。

**项目状态：休闲期**（v0.16.1 属 debug 扫描抓出的字体标签 bug 修复，纯补丁无新功能；
完工后回归休闲期/维护口径，日常只收 bug 修复与依赖安全更新，新需求先落 BACKLOG 待评估）。

## 2026-08-28 v0.16.1 补丁（debug 扫描抓出嵌套标签丢字，用户拍板修复）

debug 扫描压测 8 种边缘写法，发现嵌套 {font=} 标签会把外层字体的字归丢：
内层 {/font} 关闭后，外层字体继续显示的后续文字无归属，精确档剃掉即方框；
另发现 {{转义双花括号}} 被误当真标签乱归属（方向安全但口径不对）。
修复：charset.py 字体归属从正则换成标签栈解析器（_parse_font_spans），
与 Ren'Py 文本标签语义对齐；顺带修好 [[ 字面左括号被误判插值、
白丢精确档资格的问题。新增 2 条回归测试；全量 232 项全绿。
同期入库（上一版未发版部分）：源码运行缺依赖的人话安装指引自检。

## 2026-09-29 构建配方收敛（RenPySlim.spec 成唯一事实源）

release.yml 与 build_exe.bat 的 PyInstaller 调用改为
`python -m PyInstaller --noconfirm RenPySlim.spec`（逐项核对与旧内联参数
等价：onefile/windowed/名称/图标/datas/hiddenimports 均一致，spec 未增删）。
旧待办“exe 打包纳入 rtools/vendor”经核实早已完成，已随本次收敛销账。
RenPyToolbox.spec 是旧名遗留配方（产物名/hiddenimports 均不同），发版不用它；
**已于 2026-10-13 v0.16.2 删除**（用户拍板清遗留，.gitignore 的反选行同步移除）。

## 2026-08-18 v0.14.0 发版（用户拍板：把能做的语言全加上）

起因：用户问"Ren'Py 社区还有什么别的语言"。调研结论：葡语（巴西）圈
性价比最高，土耳其/德/法热度在涨；用户拍板全加。

1. **界面 i18n 4→8 语言**：新增 pt（巴西葡语）/tr/de/fr 四本字典（各 180 键）
   + LOG_PATTERNS 每模式四语模板（31×4）+ LANGS 注册表 + html lang 映射
   （zh→zh-CN、pt→pt-BR，其余用语言码本身）。
2. **文档八件套**：新增 README.pt/tr/de/fr.md（中文 README 为事实源）；
   全部 8 份 README 的切换行/语言清单/多语言表格同步；CONTRIBUTING
   翻译指南同步为八本字典口径。
3. **顺带修正**：各 README 测试数 77→114；中文 README AI 免责行笔误
   （“深度拉屎”→“AI 深度参与开发”，已告知用户可否决）。
- 做法：四个并行翻译子代理产出，主代理写合并脚本程序化注入
  （正则逐条比对防盲合），node 实测加载验证
- 质量：test_i18n LANGS 元组扩到 8；114 项测试全绿；葡语字典经
  西语混入抽查无泄漏
- 待办：无；翻译未经母语者审校，若社区反馈用词问题再精修

## 2026-08-17 v0.13.0 发版（用户拍板：多开不冲突 + 关页不丢任务）

起因：用户提问"压缩到一半关掉网页怎么办？同时开几个网页同时转换会怎样？"
查实两个真实缺陷（关页后进度找不回；并发任务固定名产物互相覆盖），
用户拍板用"队列列表 + 右下角提醒"方案一并解决：

1. **后台任务队列**（web/app.py）：重任务（瘦身/打包/APK/字体）同一时刻
   只跑一个，后提交的自动排队（queued 状态），前一个结束自动接着跑；
   前一个崩溃/取消也不卡队列。只读分析不排队。排队中取消=秒退队。
2. **断线重连**：任务编号存 localStorage（rps-job），重新打开页面自动
   接回进度卡（优先接本页提交的，其次接任意在跑/排队的）；新增
   /api/jobs 队列总览接口，/api/job/{id} 返回 kind 字段。
3. **右下角队列面板**：有执行中/排队中任务自动出现，列出任务类型与
   状态，每条带停止键；每 2 秒刷新，多标签页都看得到，兼顾"提醒"。
4. AGENTS.md 同步：默认档位更正为 conservative（画质优先），补全
   五个实验性开关说明（--png-quant/--videos/--av1/--remap/--decompile）。
- 测试：tests/test_job_queue.py 5 条（立即开跑/排队接续/退队跳过/
  崩溃接续/接口行为）；真机冒烟：双任务提交→第二个正确排队→退队成功
- 四语言文案（zh/en/ru/es）：st_queued/st_resumed/q_title/q_kinds/q_states

## 2026-08-17 v0.12.0 发版（用户拍板：尽可能压缩，精益求精）

本版本三大主题（细节见下方各批次小节）：
1. **AUDIT-2026-08-17 审查报告 40 项缺陷全量修复**（严重 2/高 5/中 33，
   逐条核实属实后修复，新增 22 条回归测试）
2. **性能与默认策略**：多核放开（并发上限 16 路 + 视频多线程编码）；
   默认档位改为画质优先（q95 近无损）；小文件体积门槛降到 1KB
3. **压缩能力增强**：视频同编码安全重编 + AV1 实验选项（官方支持
   且更省）；unrpyc 反编译解锁无源码成品的格式转换，转换后按原样
   包回 RPA 封包（--decompile，实验性）
- 第三方署名：unrpyc（MIT）内嵌于 rtools/vendor/unrpyc/，
  THIRD_PARTY_NOTICES 已增节；exe 打包配方（build_exe.bat/当时的两个 spec/
  release.yml）均已把 vendor 数据纳入（RenPyToolbox.spec 已于 2026-10-13 删除）
- Cadaver/CSE 双样本实测：电脑成品省 303.8MB（中文名 zip 全链路正确）；
  CSE 开 --decompile --videos 省 635.7MB（封包内 29 张图包回 webp）
- 待办：无（审核报告"待确认 8 项"需真实样本实测，留待有样本时处理）

## 2026-08-17 全面审查报告修复批次（AUDIT-2026-08-17.md，用户拍板执行）

- 报告结论：严重 2 + 高 5 + 中 33 项，逐条对照源码核实全部属实后按报告
  优先级修复；最小必要改动，报告标注的有意设计（如 convert_png_webp
  在模式 B 跟随档位）未动。回归测试新增 tests/test_audit_20260817.py 22 条
- 严重-1：成品模式 do_images/do_audio/do_fonts 开关失效（字体照剃）→
  dist_jobs 构建循环按 kind 过滤；严重-2：zip 中文文件名 GBK 乱码 →
  未置 UTF-8 标志条目 cp437 还原原始字节再 utf-8/gb18030 回解（端到端冒烟验证）
- 高-1：verifier 全分支补齐 suspects 键 + pipeline 改 get；高-2：Web 任务
  超时清理跳过运行中任务 + wrapper 改判空；高-3：撞名预检并入现存资源集 +
  转换前目标存在性检查 + 优化器 tmp 名随机化；高-4：find_dist_roots 返回
  全部候选，多成品包明确报错要求拆包；高-5：run_project/run_dist 改动段落
  套 BaseException 兜底落部分清单 + dist 隔离循环补存在性防御
- 中级修复（按报告编号）：中-1 取消时聚合本批已完成改动（PipelineCancelled
  携带 partial_results）；中-2 吞异常留日志 + dist 音频 FFmpeg 预检；中-3
  取消时 kill 子进程树（procutil 登记句柄/taskkill /T）+ CLI SIGINT 映射取消；
  中-4 缓存复制原子化；中-5 APK 转发产物挪到输出目录；中-6 回包后删解压目录；
  中-7 _rtools_extract 改 finally 清理 + dist_jobs 排除；中-8 垃圾目录只删
  已知安全位置；中-9 备份 zip 原子写；中-10 产物自映射防 in_place 重编码
  代际累积；中-11 被拒 APK 条目移出 targets；中-12/13 RPA 脏索引转 RpaError +
  长度校验；中-14 apksigner 改 java -jar 直调（.bat 回退时拒危险密码）；
  中-15 zipalign/apksigner 超时捕获降级；中-16 APK 重打包复用已解出文件；
  中-17 run_quiet 统一 stdin=DEVNULL；中-18 中文密码 GBK 重试 + AES 明报
  不支持；中-19 封包内音频也探码率；中-20 .ogv 改 libtheora；中-21 lint
  解码回退 cp936 + 错误行改认位置前缀；中-22 引用改写补右守卫；中-23 缓存
  2GB 上限按 mtime 淘汰；中-24 字体句柄 try/finally；中-25 CLI/Web 分析补
  extract_scripts；中-26 前端轮询代际 token + 分析防连击 + 切页保留运行卡片；
  中-27 APK 任务不显示无效停止按钮；中-28 选择框模块锁串行化；中-29 api()
  捕网络异常 + 轮询失败恢复按钮；中-30 esc() 补引号转义；中-31 压缩包分析
  强制 dist；中-32 CLI 各命令顶层兜底 + full 打包段补 try + analyze 解压失败
  清理临时目录；中-33 撞名预检并入封包内资源名
- 待确认 8 项（报告第五节）未动：需真实样本/环境实测，留待下批

## 2026-08-17 多核放开（用户拍板，28 核机器实测）

- 并行度不再写死 6 路：_worker_count 改为核心数减 2、上限 16（小批量
  仍串行）；视频编码线程放开为核心数一半（上限 16）；音频保持单
  线程编码（libvorbis/libmp3lame 天生不支持多线程，提速靠多 worker）
- 显卡加速不做（用户知悉）：视频是默认关的实验功能，且 GPU 编码
  同画质体积更大，与瘦身目标冲突
- Cadaver 实测：514MB 成品全流程（解压+扫描+优化+回包）48 秒，
  结果与旧并行度完全一致（省 303.8MB）；回归测试 101 项全绿

## 2026-08-17 默认档画质优先 + 小文件也榨（用户拍板）

- 默认档位 balanced → conservative（config/cli/web/前端四处硬编码
  同步改为引用 DEFAULT_PRESET，前端两个下拉框 selected 同步迁移，
  四语文案更新：推荐标识移到保守档）
- 保守档强化：q95 近视觉无损 + 开启 WebP 转换（q95 WebP 同样近无损
  但显著更小）；三档体积门槛统一降到 1KB——几十 KB 小图转 WebP
  后只剩几 KB 且数量多，不再跳过；F8 APK 自动转发档改回 conservative
  与原注释名实相符
- Cadaver 实测对比（514MB 成品，同一入口）：画质优先档省 257.2MB/处理
  图片 450 项；均衡档省 304.0MB/429 项（旧默认 303.8MB/368 项）——
  小文件覆盖显著增加，画质优先的体积代价约 46MB（q95 vs q85 的必然结果）
- 回归测试 103 项全绿（新增默认档画质优先 + 小文件门槛 2 条）

## 2026-08-17 继续压榨批次 + CSE 视频样本实测（用户拍板）

- 补漏：APK 侧 MP3 降码率重编码（成品侧早已支持，APK 侧漏了）；
  交付 zip 压缩等级 6→9（包内大头已是压缩格式，收益微小但零风险）
- CSE-2.1.0-pc 实测（981MB 资源，视频封 movies.rpa + unpacked 双存在）：
  开 --videos 后 **省 634.8MB**；ED.webm 226.5MB→79.9MB（-65%）；
  封包内与散文件两处同名视频都被正确压缩，3 个 rpa 重建成功；
  视频功能默认关（实验性）维持不变，遇带视频的游戏手动勾选
- 观察：LXGWWenKai-Bold.ttf 字体瘦身 fontTools 报 array index out of
  range，兜底逻辑正确（保留原文件+警告），属待确认类小问题暂不动

## 2026-08-17 视频编码优化与格式决策（用户关切"有没有更省的格式"）

- **AV1 不采用（决策记录）**：AV1 同画质比 VP9 再省 30%+，但 Ren'Py
  引擎自带 ffmpeg 不保证能放 AV1，开场动画放不出是灾难——坚持
  "同名同格式、只换编码参数"，x264/VP9/theora 是引擎确定能放的上限；
  体积/画质的选择交给全局档位（CRF 三档已覆盖），不另加视频档位
- VP9 编码加 `-row-mt 1`（行级多线程）：编码快数倍，画质/体积不变，
  零风险；CSE 小视频实测验证参数有效
- **更正（同日官方文档研究后推翻上条）**：见下节
- **GitHub 根目录文件整理结论**：根目录的 LICENSE/README×4/CONTRIBUTING/
  CODE_OF_CONDUCT/SECURITY 是 GitHub 社区规范文件，靠根目录位置被
  自动识别（About 栏/Community profile），**移进文件夹反而失效**；
  项目文档早已在 docs/；待办：AGENTS.md 与 docs/AUDIT-2026-08-17.md
  尚未纳入 git，随下次提交一起入库

## 2026-08-17 Ren'Py 视频编码官方研究（推翻上节 AV1 结论）

- 研究依据：官方文档 renpy.org/doc/html/movie.html + 本地引擎二进制
  字符串扫描（游戏/SDK 的 librenpython.dll 均含 AV1/HEVC 解码器串）
- **官方支持清单**：视频 AV1 / VP9 / VP8 / Theora / MPEG-4 part 2
  (Xvid/DivX) / MPEG-2 / MPEG-1；容器 WebM / Matroska / Ogg / AVI /
  MPEG 流；音频 Opus / Vorbis / MP3 / MP2 / FLAC / PCM
- **官方明确不支持 H.264 解码（和 AAC）**：H.264+MP4 组合仅 Web
  平台靠浏览器解码幸存——之前"AV1 不保证能放"的推断错误，真正
  的风险反在 H.264 上
- 落地改造（video_optimizer 重写）：
  ① 新增 probe_video_codec（ffprobe 探原编码），"同编码重编"原则：
     mp4 仅当原本就是 H.264 才按 H.264 重编（不新增风险），HEVC/
     Xvid 等 mp4 与清单外 webm/ogv 一律不动并告警；
  ② 新增实验选项 experimental_av1（CLI --av1 / 界面高级选项，四语
     文案）：把非 AV1 的 webm 转成 AV1（SVT-AV1 编码），带"仅
     Ren'Py 8.0+ 能放"警告；默认关；
  ③ 原编码本就是 AV1 的视频自动维持 AV1 重编（零兼容风险，不需
     用户勾选）——CSE 样本实测发现其视频全是 AV1，旧逻辑把它们
     转成 VP9 属于白费劲
- CSE 实测对比（hrt_1.webm 3.6MB，保守档）：AV1 同编码重编
  -9%（3692→3361KB）耗时 2.3s；VP9 转码仅 -2% 耗时 6.5s
- 回归测试 107 项全绿（新增同编码拦截/放行决策 4 条）；ruff 通过

## 2026-08-17 反编译解锁 + 包回 rpa（用户拍板"精益求精"）

- **vendor 引入 unrpyc v2.x**（MIT）到 rtools/vendor/unrpyc/，
  THIRD_PARTY_NOTICES 新增内嵌源码节署名；CI ruff 排除 vendor
  （上游代码保持原样）；新增 rtools/decompile.py 封装：跳过已有
  源码、单文件失败容错（对应资源自动退回同名保守策略）
- rpa.rebuild_archive 支持改名替换：替换值可为 (新名, 本地路径)
  元组——旧条目剔除、新名入包（"按原样包回 rpa"，用户拍板默认行为）
- run_dist 新增实验开关 experimental_decompile（CLI --decompile /
  界面高级选项，四语文案，默认关）：反编译散落与封包内全部脚本，
  封包内脚本产物拷回 game/ 对应位置（引擎加载优先于封包内同名
  rpyc，自动重编译）；IMAGE/AUDIO 转换分支解锁 in_rpa，转换产物
  改名入包 + 引用同步改写；重建失败时散落副本保留作兜底
- CSE 实测（--decompile --videos，479 秒）：**省 635.7MB**；
  images.rpa 替换 134 个文件（含 29 张包回 webp）、audio.rpa 158 个、
  movies.rpa 14 个；反编译 59 个 rpy；引用改写验证通过
  （如 liluo_common/common/fastwork_01.webp）
- 回归测试 109 项全绿（新增 rebuild 改名替换 + 反编译往返 2 条）
- 待办提醒：~~exe 打包需把 rtools/vendor/ 纳入 PyInstaller 数据
  （RenPySlim.spec / build_exe.bat，下次发版前处理）~~ 已销账（2026-09-29
  核实：当时的两个 spec/build_exe.bat/release.yml 均已纳入 vendor（RenPyToolbox.spec
  已于 2026-10-13 删除）；发版配方
  已收敛为以 RenPySlim.spec 为唯一事实源，见页首 2026-09-29 节）

## 2026-08-17 多语言四语上线（用户四步计划）

- README 全量重排版（中文默认），新增 README.en/ru/es 三份翻译，
  各 README 顶部语言行互链
- 界面四语：语言选择器改 select + LANGS 注册表（选项由注册表生成），
  浏览器语言自动识别（localStorage 手动选择 > navigator.language > 默认 zh）；
  ru/es 字典完整手写，LOG_PATTERNS 日志模板同步四语化
- 前端 TS 咨询拍板：**不引 TS**（维护单文件零依赖架构），替代方案为
  tests/test_i18n.py 键完整性守卫（字典键集一致 + data-i18n 键全覆盖）；
  抓出过 en 缺 nav_apk/title_apk、ru/es 缺 pwd_ph/browse_font 的真漏键
- 贡献翻译指南进 CONTRIBUTING.md（新增语言四步：字典/注册/日志模板/文档）
- 坑：解析 JS 字典顶层键必须字符串感知（值里 {n} 占位符会干扰花括号配对）；
  一行多键写法不能靠行首正则提键
- **v0.11.0 已发版**（tag 触发自动流水线，exe 已挂 Release）；首次触发挂在
  sanity 测试缺 pytest/httpx，修复后重打标签成功。发版命令不变：
  git tag v0.x.0 && git push origin v0.x.0
- 会话环境坑：上下文压缩后沙箱可能把高风险标记的 git 推送路由进断网沙箱
  （remote-https Permission denied）；重发标签时用户手动推了一条
  （git push --force origin v0.11.0）。新会话接手时沙箱应已恢复

## 2026-08-16 v0.11.0（用户拍板“把值得做的搞定”）

- APK 瘦身进图形界面：新增“APK 瘦身”导航页，小白三步流（选 APK →
  选方案：档位/最大瘦身开关/签名三选一默认自动造钥匙 → 开始）；
  后端 /api/slimapk 与 CLI 同引擎；选 .apk 文件时全部入口自动路由到该页
- F8 完成：压缩包里装的是 APK 时，成品瘦身流程自动转入 APK 安全档
  （同名压缩、不换格式、不签名，并提醒想用全力请用 APK 专页）
- 实测：/api/slimapk 真跑 Cadaver 554MB APK，省 160.4MB/323 处/自动签名成功；
  产物 Cadaver\无密码的单独apk-瘦身.Apk 即真机验收用包，钥匙在
  Cadaver\renpyslim.keystore（密码在旁边备忘文件）
- 待办：用户真机验收（装包听背景乐/音效，验证音频重映射——建议用
  --remap 版本另打一包再验，当前交付包是安全档）；v0.11.0 发 Release（待用户点头）

## GitHub 自动化配置（2026-08-17 就位，用户拍板全套）

- **CI**（.github/workflows/ci.yml）：每次提交/PR 自动跑 `python -m pip check`（依赖图自洽）
  + ruff 真错误检查（--select F,E9，风格类不拦）+ 全量 pytest；windows-latest + Python 3.13。
  CI 故意不锁版本（装最新解析版当上游破坏性发布的预警），exe 构建才按
  `requirements-lock.txt` 冻结（口径见页首 v0.16.2 节）。
  已踩坑记录：①CI 机无 FFmpeg/SDK，依赖它们的测试必须带 skip 保护；
  ②本地 ruff --fix 的改动要确认全部加进提交（曾漏两个测试文件导致 CI 红）
- **后端本地防护**（用户拍板加）：web/app.py 中间件 guard_local_only
  核对 Host/Origin，非本机来源一律 403（防 DNS 重绑定/恶意网页
  指挥本地服务）；测试用 fastapi TestClient + base_url 指定本机
  Host（默认 testserver 会被自己的防护拦下），需 httpx2 依赖（2026-10-13 前为 httpx）
- **Release**（release.yml）：打 v* 标签自动构建 exe + 发 Release
  （发版命令：git tag v0.x.0 && git push origin v0.x.0，全自动）
- **CodeQL**：用用户在网页开的仓库级默认扫描（default setup）；自定义
  workflow 与其互斥已删除，别再建 codeql.yml
- **Dependabot**：pip 只收安全更新——用 `open-pull-requests-limit: 0` 停用版本 bump PR
  （2026-10-13 改：此前靠 ignore + update-types，实测压不住，详见页首 v0.16.2 节）；
  抬下限改为人工在发版周期做，传递依赖与 PyInstaller 的安全监控靠
  `requirements-lock.txt` 的精确 pin 兜底；github-actions 正常收升级 PR
- 用户曾在网页模板市场误开 Fortify/Conda 模板，已删除；再遇类似“其他
  CI workflows”模板先核实再留
- CodeQL 首批 16 警报处理完毕（开放清零）：1 个真问题（ci.yml 缺最小权限
  声明，已修）；11 个 py/path-injection 为本地工具典型误报（API 只听
  127.0.0.1，路径来自本机用户就是工具本分），带理由关闭；1 个密码明文
  备忘为拍板过的产品设计，带理由关闭。再遇 path-injection 警报先按此
  模型核实；dismiss API 参数是 dismissed_reason/dismissed_comment，
  且 comment 限 280 字符
- **2026-11-26 第二批 path-injection（7 条 high）**：`35fa573` 为支持 Linux 把
  `_local_path()` 的守卫按平台拆成两套 return，语义等价但 CodeQL 认不出这是守卫，
  整条链路重新计入；又因行号移动与旧基线失配，旧 dismiss 不再覆盖。
  **修法（改代码而非关警报）**：两平台只决定 `root`，共用同一条
  `startswith(root)` 收口。本地 CodeQL 复现（2.27.6，与 GitHub 逐条一致）：
  修前 default suite 10 条 path-injection → 修后 0 条。约束写进 docs/SECURITY.md
  「路径注入守卫的写法约束」，防止再退化

## Cadaver 样本实测战绩（用户提供的真实游戏，全部实测通过）

### 2026-08-16 v0.10.0 复测（修复后重跑，产物在 _cad_v10\）

| 样本 | v0.10 结果 | 对照 v0.9 |
|---|---|---|
| 无密码 APK 同名瘦身 | 省 160.4MB，323 处改动，字符集提取 2536 字（修复实锤，旧版链路断裂） | 新增验证 |
| 无密码 APK --remap | 554.1→151.8MB，381 资源换格式 | 旧版 148.7MB；差 3.1MB = 旧版把字体剃成保底集的“假收益”，新版字体完整 |
| 电脑成品.zip 直进直出 | 省 318.6MB，charset 2517，自动回包 | 旧版 303.9MB，多省来自字体修复 |
| 工程全流程（优化+PC打包） | 省 306.8MB，打包成功 297.7MB，真实 lint 通过 | 旧版 lint 实为空转假象 |
| 【安卓】密码 zip（2510） | 解压链路正常，内装 APK 同名瘦身省 160.4MB | 同口径 |

复测新发现（已修）：lint_project 拿相对路径在 SDK 目录下找不到工程，
空转还报“通过”假象 → 入口转绝对路径，新增回归测试，共 69 项全绿。
新 backlog：压缩包内直接装的是 APK 时 optimize dist 应自动转入 APK 流程
（当前报“找不到成品目录”，需先手动解包再 slimapk）。

### 2026-08-15 v0.9.0 首测（修复前基线）

| 样本 | 结果 |
|---|---|
| 解包成品（带 rpy 源码，含 TTC/可变字体） | 省 303.9MB，88 处引用改写，启动正常 |
| 【苹果Mac】zip 直进直出 | 省 303.9MB，交付瘦身 zip（顺手修复 Mac .app 深层 game 定位 bug） |
| 【安卓】密码 zip（密码 2510）内 APK | 同名版 554→427MB；--remap 版见下行 |
| 【安卓】无密码单独 APK（581MB） | **--remap 全转换：581→148.7MB（-74.4%）**，381 个资源换格式（图→WebP、音→OGG），重映射脚本注入，签名验证通过 |
| 【电脑】zip | 与桌面版已测包字节相同，结果沿用（省 216MB） |

产物留存（gitignore 中）：
- `_cadaver_work\apk2\JigsawPuzzles-v14.1-slim-remap-signed.apk`（148.7MB，最新战果）
- `_cadaver_work\apk_out\JigsawPuzzles-v14.1-slim-signed.apk`（279MB，仅同名压缩版）
- `_cadaver_work\apk_out\renpyslim.keystore` + `renpyslim-钥匙备忘.txt`（签名钥匙+密码，务必保管）

## APK 瘦身能力（F1，CLI `slimapk`）

- 同名压缩：只压 assets/x-game/ 下的图/音/字体，引擎目录（x-renpy）绝不碰
- `--remap`（实验性，收益最大）：图转 WebP、音转 OGG，用 SDK 现场编译重映射
  脚本（rpyc）注入 APK，运行时透明换文件，不改任何引用；编译失败自动放弃转换保原样
- 签名三姿势：① `--keystore + --ks-pass` 用原钥匙（可覆盖更新）
  ② 同上传自有钥匙 ③ `--gen-key` 现场造新钥匙+密码备忘（新身份，玩家需卸载重装）
- 签名走纯英文临时路径（防 apksigner 对乱码路径报 Bad pathname）
- **待真机验收**：音频走重映射是新路径，装手机听背景乐/音效是否正常

## 其余已完成（详见 BACKLOG.md）

- B1~B9 借鉴清单全部完成并实测；F2 自更新、F3 崩溃转储、F4 取消按钮、F6 字节级进度
- 成品线优化已并行化，技术债登记表清零

## 下次开工可选方向（需用户点头）

1. APK 瘦身上图形界面（目前仅 CLI）
2. 音频重映射真机验收结果跟进（用户装机测试中）
3. F5 lint 自修、F7 语法资产（远期）
4. 用户真实游戏成品瘦身（等用户提供样本）

## 2026-08-15 前端整体重构（已完成，用户验收通过，版本升 v0.10.0）

用户拍板：完全重构界面，要实用美观、中英双语、亮暗双主题。
方向：**侧边栏导航 + 暖色圆润风格**（浅色暖白底，暗色为中性暖灰
——第一版暖棕暗色被用户否掉后换的，别再改回棕色）。

已交付（用户终验通过）：
- 正式版 `web/static/index.html` 全量重写：零依赖单文件，侧边栏+顶栏，
  中英字典即时切换（localStorage 记忆），亮暗双主题（跟随系统+手动，
  首屏防闪），进度条可视化，选项分组折叠，结果统计卡片化
- 品牌位用用户提供的真图标（web/static/logo.png，来自 assets/icon_256.png）
- 左下角：运行状态 + 版本号 + GitHub 链接 + 退出按钮；窄窗口时退出
  自动变电源图标按钮（用户拍板的位置，别移去顶栏）
- 后端 API 契约零改动；pytest 68 项全绿；exe 已重建
- 真实后端 E2E 实测通过：分析 515 资源/250.6MB，执行省 152.5MB，
  lint 通过，刷新记忆语言/主题正常
- 版本号 0.9.0 → 0.10.0（rtools/__init__.py 事实源）

已知边界：后端返回的日志/警告保持中文原文（计划内，英文模式下
日志区为中文）。v0.10.0 GitHub Release 已发布（附 exe，用户拍板推送）。

## 2026-08-15 全面代码审核结果（17 项：15 属实已修，1 半属实已修，1 不属实）

审核当日逐条对照代码核验，属实项当日全部修复，
新增 12 条回归测试锁住（tests/test_bugfix_audit.py，共 68 项全绿）。

严重级（4/4 属实，已修）：
1. ✅ run_dist in_place 删玩家存档且备份漏存档 → in_place 跳过垃圾清理
   （对齐工程模式），make_backup_zip 改用 _BACKUP_SKIP 不再排除 saves
2. ✅ APK 字符集提取链路断裂（rpyc 属 OTHER 从不解出）→ 提取阶段一并
   解出 x-game 内脚本/文本，按类型分别解码；真实 APK 冒烟提到 2193 汉字
3. ✅ 脚本封 rpa 时成品字符集扫空 → scan_rpa_assets 新增 extract_scripts，
   run_dist 已开启
4. ✅ BASE_CJK_PUNCT 弯引号被 ASCII 引号截断 → 改用 \u 转义写入并加注释防复发

中等级（7/7 属实，已修）：remap 二次运行先读回旧映射再合并（remap.py
新增 parse_remap_mapping）；隔离区改按 game/ 基准拼路径；run_dist_smart
目录分支补传 cancel；新增 find_suffix_clashes 预检同名撞车（工程/成品/APK
三处撞车项降级同名压缩）；utils.safe_join 路径净化挡住 zip-slip（scanner
与 apk 解包均已接入，盘符/.. 一律拒绝）；RpaWriter 新增 abort，重建异常
句柄必关；取消时 _flush_partial_changelog 落 cancelled=true 的部分清单。

轻微级（3 属实已修，1 半属实已修，1 不属实）：
- ✅ PC/Mac 打包补 1 小时超时（对齐安卓分支）
- ✅ slim_apk ZipFile 句柄移入 finally（异常不再锁死原 APK）
- ✅ cache 并发写 tmp 名加随机后缀
- ✅（半属实）ffmpeg 探测补容器级 bit_rate 回退（WAV 等流级无码率）
- ❌（不属实）read_rpyc_text 槽位循环实际受文件长度限界，无需修

## 本机环境备忘

- Ren'Py SDK 8.5.3：E:\renpy（打包、rpyc 编译都委托它）
- 安卓工具链：JDK 21 ✅（keytool）、rapt\Sdk\build-tools\35.0.0（apksigner/zipalign）✅
- 测试钥匙两把：E:\renpy\JIGSAW_PUZZLES\（用户旧的）+ _cadaver_work\apk_out\renpyslim.keystore（工具生成的，密码在备忘文件里）
- FFmpeg：winget 全局版
- 测试工程：E:\renpy\JIGSAW_PUZZLES（用户授权随便折腾）
- Cadaver 样本：仓库内 Cadaver\ 目录（用户提供的测试素材，gitignore 不入仓）

## 开工前例行检查

```
git status                                  # 应干净
.venv\Scripts\python -m pytest tests -q     # 全绿为准（数量以 pytest 收集结果为准，不写死）
dist\RenPySlim.exe                          # 如代码有变，先 build_exe.bat 重建
```

## 已知怪癖（别误判）

- exe 首次启动慢（30s+）是杀软扫描，不是卡死
- PowerShell 管道会转码中文 JSON：验证 CLI 输出要用子进程直读，别用 `|` 管道接 python 解析
- 沙箱偶发对长组合命令报"拒绝访问"：拆成短命令单独跑即可
- 中文文件名传命令行会乱码：用 Python glob 拿路径，别在 shell 里拼中文路径
- git add -A 前先看 .gitignore 是否挡住测试样本（曾误将 3GB 样本入提交，已回退教训）
- apksigner（Java）对乱码输出路径报 Bad pathname：代码里已用英文临时路径规避

## 2026-08-23 隐蔽缺陷审查与全量修复（四路审查 + 两轮核实 + 两波修复 + 收口）
发布版本号：**v0.15.0**

起因：对 v0.14.0 之后全部未提交变更做四路并行深度审查，两轮逐条对照
源码核实，定案 **49 条发现：41 属实 / 8 部分属实 / 0 不实**。两波修复覆盖
**17 项修复清单**，按模块摘要：
- cli.py：参数错误也守 JSON 契约；--mode 默认改 None（去掉 object() 哨兵）；
  移除死参数 --work-root；压缩包强制 dist，显式传 project 只警告纠正不报错
- rtools/apk.py：撞名防护（归一化名收敛时降级同名压缩）+ APK 链路加固
- rtools/archives.py：扫描改 os.scandir 自行递归不穿 Windows junction；
  软链判断改 junction 感知
- rtools/audio_optimizer.py + image_optimizer.py：体积守卫下沉缓存层（超限条目
  按未命中、超限产物跳过入库，不抛错）
- rtools/cache.py：编译脚本文本缓存加项目数上限并按最旧淘汰（常驻进程防内存单调增长）
- rtools/charset.py：rpyc/rpymc 编译脚本文本也参与字符集统计；修 errors="ignore" 误吞字节
- rtools/cleanup.py：残留临时文件识别改相对路径比对（修绝对路径错位失效）
- rtools/packager.py：注入的归档配置打包后立即删除（finally 语义）；模板标记 +
  用户同名文件先备份 .user.bak；产物清单只报本次新增/更新（mtime 快照）
- rtools/pipeline.py：报告 JSON 原子写 + 临时名可识别可回收；磁盘变更密集段插入取消检查；
  job 级异常兜底按类型归因计 failed；取消短超时轮询秒级生效；rpyc 缓存淘汰上限（收口）
- rtools/procutil.py：超时/取消杀进程改连树拔除（.bat→cmd→java 链式孤儿不再占文件）
- rtools/refs.py：本工具注入的重映射脚本排除出引用索引与改写目标（双保险）
- rtools/remap.py：新增注入预检（引擎 ≥8.0.0 + 游戏自带文件回调则拒注入）；
  解析失败显式返回失败标志不再静默空表
- rtools/rpa.py：短读校验——封包截断明确报错，不再静默返回残缺内容
- rtools/scanner.py + video_optimizer.py：ffprobe 惰性查找 + 程序旁 bin 兜底；视频改
  ok/skipped/failed 三态记账，编码探测未知一律保守拒绝不盲编（收口）
- rtools/updater.py：标签解析先剥离预发布后缀（v1.0.0-beta 不再被当 0）
- rtools/vendor/unrpyc：后缀比对大小写不敏感（最小补丁）
- web/app.py：浏览选择框锁加“最大持有时长 + 代际令牌”兜底（见收口小节）
- tests/：新增 test_cli_contract / test_fix_decompile / test_fix_integrity /
  test_packager_cleanup / test_task14_fixes / test_wave13_fixes / test_wave2_fixes 等回归文件，
  既有测试同步加固（两波各带一批回归）
- AGENTS.md：命令行口径与实验开关说明同步（随修复批更新）

收口（三维评审：契约一致性 / 边界条件 / 回归覆盖）：两波修复落地后复查，本路（C 路）
再补两处：①浏览框锁死兜底——旧方案锁由对话框线程自己释放、超时不放锁，对话框卡死/
被遮挡/远程桌面挂起时锁在进程余生内不释放；改为元锁管理占用状态 + 获锁时间戳 +
代际令牌，持有超 600 秒强制重置并告警，旧线程迟到释放按代际幂等忽略（超时文案补“若找不
到对话框请重启工具”；join 等待时长提为可注入常量）；②评审点名的三条回归缺口补齐：
浏览超时不放锁/超限强制重置/旧代际释放不误伤（挂住的假对话框线程 + 时间戳注入）、
SlimApkReq 的 key_pass/new_key_password 同名透传、压缩包输入无论传什么 mode 都走 dist 且
传 project 有纠正日志——新增 tests/test_web_api_regressions.py 5 条。

测试基线：172 → **202 项全绿**（`pytest tests -q`，2 项环境依赖 skip：本机无 keytool/
build-tools 时跳过）；ruff --select F,E9 全绿。

## 2026-08-25 多语言感知字体瘦身 + 全线并行（补第一天起的缺口）
发布版本号：**v0.16.0**

起因：用户问“能不能按语言识别字体并定向清理”。查实：字符集提取从第一天起就把所有语言混成一锅，
单语言专用字体也背着全部语言的字形。用户拍板：这是核心缺口不是新功能，必须做。同日六轮迭代：
功能落地 → 定位修正 → 两轮深挖审查修红线 → 优化批 → 字体并行化 → 终审收口。

1. **多语言感知字体瘦身**：
   - charset.py：按翻译语言分桶，`scan_charset_tables` 一遍扫描产出语言桶 / {font=} 标签
     归属桶 / 插值污染集 / 动态输入清单；成品模式跳过 renpy/、lib/ 引擎目录，但 renpy/common
     内置界面用字（菜单/按键帮助，未翻译直接上屏）定向收集强制保留
   - pipeline.py：三档字体瘦身计划 `_font_slim_plan`——precise（全引用在闭合标签内且无插值）/
     lang_scoped（引用只出现在部分语言的 tl 目录，强制并入主剧本桶）/ global 兜底；
     缺字对账与瘦身共用同一计划（压假警报且口径一致）
   - 报告新增 languages / font_usage（含语言归属）/ font_slim_modes 字段
2. **用户拍板修正**：曾加过单语言发行过滤（--language / 界面下拉框 / 仅主剧本），同日移除——
   用本工具的前提就是发多语言大包，字符集永远全语言合集；定向优化靠逐字体而非全局过滤。
   教训：产品定位纠偏优先于既有设计，沉没成本不是保留理由。
3. **三轮深挖审查（双路子代理交叉验证）修红线**：主字体（只在 tl 外引用）禁止收窄；
   插值 / 注释 / 未闭合 / 同行混合引用不得作精确证据；rpy/rpyc 不一致对精确档与定向档
   都降级全量；编译兜底计数改边界正则防超计——每条都配红线回归测试。
   教训：引用的静态坐标只是服务范围的必要证据非充分证据；审查报告须逐条对照源码核实。
4. **优化批与并行**：工程线字体瘦身并行化（复用 _run_jobs 同款框架，计划预先定好任务只执行），
   工程/成品全线并行残余债清零；文本扫描三遍合一；无引用检测补大小写盲区（防误隔离）；
   编译文本缓存加锁 + 按修改时间/文件数失效。
5. **发版**：预创建手写中文说明 Release + 标签触发流水线（容忍逻辑保留说明只补传 exe），
   2m04s 全绿，31.2MB exe 已验证真实存在。同日另按既定策略关闭两个 Dependabot 纯版本抬升 PR
   （经仓库告警 + GHSA 公告 + 实际安装版本三重核查确认无安全动机）。

测试基线：202 → **226 项全绿**（新增 test_font_lang 24 条专项）；ruff --select F,E9 全绿；
4 个 2.9MB 真实大字体并行瘦身端到端实测（共省 11.5MB，零失败）。
