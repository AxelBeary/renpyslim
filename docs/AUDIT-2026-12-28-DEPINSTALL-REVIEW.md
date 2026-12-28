# 2026-12-28 一键下载依赖功能：三席交叉审查台账

对象：设置 → 环境状态一键下载 Ren'Py SDK / FFmpeg（未发布）。三席独立只读审计：
sec-audit（安全与供应链）、logic-audit（正确性与鲁棒性）、ux-audit（界面/文案/契约）。
原始报告在审计期间落到 _tmp/reviews/（临时目录，不入库）；本文件记录入库的结论与处置。
首轮审查发现的问题已修复；第二轮把下方原来标为残余的条目逐项清零，见第三节；第三轮把依赖校验改为免逐版本维护的信任模型，见第五节。仍存在的边界另列。

## 一、P1（必须修）—— 全部已修

| # | 问题 | 处置 |
|---|---|---|
| 1 | 弹窗打开即聚焦最底部复选框，长译文/小窗口/放大时正文可能滚出视野，读屏初始落点也不在正文 | 正文加 tabindex=-1；打开时先滚回顶部、焦点给正文，再让 Tab 进入勾选框/按钮；焦点陷阱关闭后回到触发按钮 |
| 2 | 弹窗说本工具“只下载/校验/解压/放置”，但安装时会实际运行下载来的 renpy.exe --version / ffmpeg.exe -version / ffprobe.exe -version 自检 | 八语 dep_disc_body 补上“先在临时目录运行下载来的版本命令，通过后才落位；不运行安装器”，README/架构同步 |
| 3 | 把第三方 BtbN/FFmpeg-Builds 构建说成“官方项目/官方渠道/官方 SHA-256”，并把同一 Release 的两个校验值写成“双源” | 弹窗、README、ARCHITECTURE、STATUS、代码报错统一改口径：FFmpeg 是 ffmpeg.org 下载页列出的第三方 BtbN 构建；同一 Release 的资产 digest 与 checksums.sha256 同属该发布方，不是独立来源；SDK 两源也不能防 Ren'Py 发布账号失陷 |

## 二、P2（应该修）—— 已修

- **FFmpeg 安装磁盘预检少算 payload 副本**：下载前按压缩包 4 倍估算初始空间；解压前按 zip 实际总量复核；_build_ffmpeg_payload 改为移动 exe 进 payload，不再复制第二份（峰值明显下降）。
- **换入失败且自动回滚也失败时，旧安装被藏进 .old 且不提示**：_swap_install 的错误文本现在给出保留备份路径和恢复方法；_cleanup_stale_staging 不再按时间删除 .old-*，只清 staging。
- **卸载忙判断 check-then-act，且不覆盖不入队的只读分析**：安装登记/卸载删除由 _ENV_OP_LOCK 串行；卸载检查所有 JOBS 中 running/queued 任务与队列；删除期间不会被新安装穿过。
- **刷新/多标签丢失安装任务、可重复排队**：/api/env 返回 active_installs；前端 loadEnv 重新接上轮询；install 接口对同一依赖的运行/排队任务返回既有 job id；refreshQueue 在别的标签页安装任务出现/结束时刷新环境；卸载按钮按全局忙闲禁用。
- **轮询每 700ms 全量重建环境卡，焦点/取消按钮被销毁**：depProgressNode 固定 id，poll 只更新进度文本/进度条宽度/按钮 disabled；只有结构变化（缺项↔已装、队列忙闲切换）才重建；错误行改为 role=alert 且放在下载链接上方。
- **安装历史标题硬编码中文**：历史标题只存产品名（Ren'Py SDK / FFmpeg），由任务历史的种类标签本地化；后端错误文本仍是中文（见残余）。
- **测试假绿/关键分支缺口**：
  - tests/ui_workflows.cjs 增加可执行的免责声明 DOM 行为测试（打开复位、未勾选点确认无效、勾选启用、取消/确认关闭与 resolve），并验证初始焦点在正文；tests/test_dep_disclaimer.py 补静态断言（change 监听、复位、ARIA、tabindex）。
  - tests/test_i18n.py 递归比较嵌套键（stages / q_kinds 等）。
  - 补：最终跳转主机白名单、FFmpeg 清单字节 hash、tools-evil 真目录前缀、卸载链接拒绝、swap 回滚失败、payload 移动、安装/卸载忙、分析任务占用、卸载令牌、活动安装 job 幂等、缓存清理、新下载重试等用例。
- **disclaimer_ack 被文档写成安全门禁**：代码字段保留作为防误调用，但文档与注释明确它只是调用方自报确认位，服务端无法证明有人读过弹窗；真正的用户门禁是界面弹窗与勾选。

## 三、残余项清零（2026-12-28 第二轮）

| 原残余项 | 处置 | 证据 |
|---|---|---|
| 后端错误文本仍是中文，八语失败提示会中英混排 | `DepInstallError` 增加稳定 `code`/`params`；环境安装、卸载接口返回 `error_code`/`error_params`；任务对象与 `jobs.json` 保存这两个字段；前端 `trError()` 按 20 个 `ERROR_CODES` 翻译，中文界面保留后端中文原文。 | `tests/test_depinstall.py` 的错误码/取消用例、`tests/test_jobstore.py` 落盘、`tests/test_i18n.py` 八语与占位符校验、`tests/ui_workflows.cjs` 的 `trError()` 行为断言；无头浏览器里英文界面显示 SHA-256 错误而非中文原文。 |
| 元数据阶段没有取消探针；换入瞬间取消可能误报 | 解析来源与建立下载连接都放到后台线程轮询取消（不必等 30–60 秒超时），重试退避可中断；取消落在换入完成后按成功收尾（`done`），不再报已取消；安装取消用专用文案与 `dep_cancelled`。 | `tests/test_depinstall.py` 的元数据/下载连接取消、换入后取消成功、排队取消码、来源等待取消等用例；`test_cancel_during_download_leaves_nothing` 仍通过。 |
| 只在跳转完成后校验最终 URL | 改用自定义 `_HostCheckingRedirectHandler` 逐跳校验：每一跳在发出下一步前检查 HTTPS 与主机白名单，越界抛 `dep_host_blocked`；最终 URL 仍复核。 | `tests/test_depinstall.py::test_redirect_handler_blocks_disallowed_hops`、原有最终主机拒绝与重试用例。 |
| 不验证 PGP，也没有固定哈希 pin | 增加 `_PINNED_SHA256`：SDK 8.6.2、FFmpeg 9.1；同版本哈希不一致抛 `dep_pin_mismatch` 并中止；未收录新版本照常按来源/发布方校验值核对并发 `dep_unpinned` 日志，不冒充已固定。本轮真实联网下载两个版本均命中 pin。**PGP 仍未实现**，这是明确的剩余边界（固定哈希只覆盖已登记版本）。 | `test_pinned_hash_verification`、`test_install_rejects_pin_mismatch_before_download`；真实下载日志无 `dep_unpinned`；README/SECURITY/ARCHITECTURE 已写清 PGP 边界。 |
| 不写 Mark-of-the-Web，不自动调用杀毒扫描 | 新增 `_mark_motw()`：自检通过后、换入前给最终 payload 的 exe/dll/pyd/com/bat/cmd/ps1/sys 写 `Zone.Identifier`（ZoneId=3，HostUrl 为来源 URL）；写失败只记日志。新增 `_defender_scan()`：可用时以 `-ScanType 3 -DisableRemediation` 扫描 payload；0 干净、2 且无 HRESULT 错误视为报毒（抛 `dep_scan_threat`）、扫描器缺失/报错视为不可用并记 `dep_scan_skip`。 | `test_defender_scan_verdicts`、`test_install_aborts_when_defender_reports_threat`、`test_mark_motw_writes_zone_identifier`；真实联网落位后读到 `ZoneId=3`，本机 Defender 不可用时记录跳过。 |
| SDK 删除整个受管根；POSIX 受管 SDK 优先级未按平台过滤 | 安装时写 `.renpyslim-sdk.json` 记录版本目录，卸载只删该目录与标记，保留其他文件/目录，根为空才 `rmdir`；无标记旧布局仅在只有一个 SDK 目录时删它；拒绝链接/越界。`packager._managed_sdk_candidates()` 在 POSIX 上要求启动器可执行，跳过共享 home 里的 Windows SDK。 | `test_uninstall_sdk_only_removes_manifested_folder`、`test_install_sdk_places_version_folder_and_uninstalls`、`test_managed_sdk_candidates_filter_unusable_on_posix`；真实 SDK 卸载后路径与根均清空。 |
| 已安装受管版本没有更新入口说明 | 八语 `env_install_limits` 都补上“要更新已安装的受管版本，请先在环境卡片删除再重新下载”。 | `tests/test_i18n.py` 语言键完整；无头浏览器中文/英文环境卡均读到该提示。 |
| 测试缺口：`_run_in_thread` 的依赖错误分支、swap 后取消、排队去重测试名 | 错误码经任务接口回到前端有 API 用例；补换入后取消成功、排队取消码、真正排队时复用同一 job 的用例，并把原先名不副实的“queue”用例改名为“任务开始前已装好”。 | `test_api_install_job_exposes_error_code`、`test_install_success_wins_over_late_cancel`、`test_queued_install_cancel_is_localizable`、`test_api_install_reuses_truly_queued_install_job`。 |
| 只有 Node DOM 测试，没有真实浏览器/读屏器验证 | 用无头 Chromium 在真实页面（本地 uvicorn 提供 `web/static`）上跑 22 项检查，全部通过；API 状态用 Playwright 路由桩控制（SDK 进度/完成、FFmpeg 校验失败），避免测试改真实环境。覆盖初始焦点、未勾选禁用、无障碍树/可访问名称、焦点陷阱、Esc 恢复焦点、小屏滚回正文顶部、勾选后可确认、下载进度、完成后的受管/删除按钮、英文错误码翻译、无未捕获 JS 错误。**真实 Narrator 走查仍未做**，这是明确的剩余边界。 | `docs/evidence/2026-12-28-depinstall-ui/`（6 张截图、`disclaimer-aria-zh.yml`、`result.json`、README）。 |

仍存在的边界（不是隐瞒）：

- 原边界（第三轮已替换，见第五节）：不验证 PGP；当时以已验收版本固定哈希作信任锚。
- Windows Defender 扫描是 best-effort：不可用、被策略禁用或出错会跳过；校验与 MotW 也只能提高门槛，不能保证第三方软件绝对安全。
- 原边界（第三轮已补）：真实 Narrator 语音仍未实机走查；第三轮通过 Windows UIA（读屏器消费的同一系统接口）与 Chromium 完整无障碍树验证了关键路径。
- 无头浏览器验收中的下载/错误状态由路由桩驱动，真实下载、校验、落位与卸载另由上面的联网验收覆盖。

## 四、本轮验证

- 全量：**875 passed, 23 skipped, 1 warning, 0 failed**（共收集 898 条，本轮完整执行）。前两轮在更受限沙箱下出现的两项 `taskkill /T` 环境失败（`test_run_quiet_timeout_kills_chain`、`test_run_jobs_cancel_within_seconds`）在本轮权限下通过。
- 本功能定向：`tests/test_depinstall.py` 54 条、`tests/test_dep_disclaimer.py` 4 条、`tests/test_i18n.py` 5 条、`tests/test_log_i18n.py` 5 条、`tests/test_jobstore.py` 17 条、`tests/ui_workflows.cjs`（含 `trError()`）全部通过，共 86 条 Python 用例。
- 真实联网（临时目录、第二轮固定哈希/扫描/MotW）：FFmpeg 9.1 **10.97s**（205,918,044 B，pin 命中、MotW 两个 exe 均为 `ZoneId=3`、Defender 不可用跳过、卸载成功）；Ren'Py SDK 8.6.2 **13.39s**（164,555,105 B，pin 命中、MotW 抽查通过、卸载后只删版本目录并清空根）。
- 无头 Chromium 验收：**22/22 通过**，6 张截图与结果在 [浏览器验收证据](evidence/2026-12-28-depinstall-ui/README.md)。
- ruff --select F,E9、node --check、node tests/ui_workflows.cjs、python -m pip check 通过。

## 五、第三轮：免维护信任模型整改（2026-12-28）

上一轮“SDK/FFmpeg 用固定哈希 pin、仍不验证 PGP”的方案已被本节替换（历史记录保留在第三节与第四节）。

### 5.1 改为哪些信任根

- **Ren'Py SDK**：官方 `checksums.txt` 是 clearsigned PGP。新增 `rtools/openpgp.py` 做窄范围、fail-closed 的 RSA/SHA-2 clearsign 验签，`rtools/renpy_release.py` 内嵌 Ren'Py 发布公钥与固定指纹 `FAFD149844CD47EA464BA5C810B3CD3B7EB31D66`（公钥来自 keys.openpgp.org，维护者在 renpy/renpy#7079 确认上传）。信任锚从“每个版本手工登记哈希”改为“一把轮换才需更新的签名公钥”。GitHub Release 资产摘要若存在须与签名保护的 SHA-256 一致；缺失不阻断。
- **FFmpeg**：Gyan 与 BtbN 发布页都没有发布方签名或构建证明，因此不再假装有单一发布方签名可用。改取 ffmpeg.org 列出的 Gyan.dev 完整构建（GyanD/codexffmpeg Release）；SHA-256 来自 Microsoft WinGet 仓库的 `Gyan.FFmpeg` installer 清单，并要求与 GitHub Release 资产摘要一致。清单用 `rtools/winget_manifest.py` 窄解析（不引入运行时 YAML 依赖），未收录的新版明确拒绝（`dep_manifest_missing`）。这是“发布方 + WinGet 清单维护方”两源，不是发布方密码学签名。
- **移除逐版本 pin**：删除 `_PINNED_SHA256`、`_verify_pinned_hash`、`dep_pin_mismatch`、`dep_unpinned` 与旧 BtbN/checksums.sha256 解析。只有 Ren'Py 换公钥、WinGet 清单格式或发布路径变化时才需改代码；新版本本身不再需要改本仓库。
- **披露与错误码**：八语免责声明、README、ARCHITECTURE、SECURITY、STATUS 同步；新增 `dep_signature_failed`/`dep_manifest_missing`/`dep_manifest_invalid`，错误码 20→22，依赖日志 code 8→7。

### 5.2 验证

- 离线：`tests/test_openpgp.py` 6 条（真实 8.6.2 签名样本、篡改、缺签名、错指纹、Hash 头不符、坏 armor）、`tests/test_winget_manifest.py` 8 条（真实 WinGet Gyan.FFmpeg 9.1 清单、多安装项选择、错版本/错哈希/缺项/冲突）；`tests/test_depinstall.py` 54 条更新为 PGP/WinGet 路径。依赖相关定向共 **82** 条通过。
- 真实联网（临时 HOME）：FFmpeg 9.1 完整构建 264,268,459 B，**12.65s**，GitHub 摘要与 WinGet 清单一致、MotW 两个 exe、卸载成功；SDK 8.6.2 164,555,105 B，**12.99s**，OpenPGP 验签通过、MotW、卸载后清空受管根。Defender 本机受限不可用，按设计跳过。
- 浏览器：**25/25**（新增新免责声明文案检查、完整 `Accessibility.getFullAXTree`、小屏卡片可滚动等）；页面无未捕获 JS 错误。证据在 [浏览器与 UIA 证据](evidence/2026-12-28-depinstall-ui/README.md)。
- 系统无障碍：离屏有头 Chromium + PowerShell `UIAutomationClient` 读取 Windows 系统树，**3/3**：环境卡片安装按钮；弹窗 `Window` 名称、`CheckBox`、`Button`（取消可用、确认初始禁用）。这是 Narrator 消费的同一层系统接口；**未启动 Narrator 语音**。
- 全量：**889 passed, 23 skipped, 1 warning, 0 failed**（收集 912 条，在最终代码上完整执行）。`ruff --select F,E9`、`node --check`（app.js/i18n.js）、`node tests/ui_workflows.cjs`、`python -m pip check` 通过。

### 5.3 仍存在的边界

- Windows Narrator 语音朗读未实机启动；以 Windows UIA + Chromium 完整无障碍树替代（同一系统语义，但不是语音实录）。
- FFmpeg 没有发布方密码学签名，信任 Gyan 发布渠道与 WinGet 清单维护方；两处同时被篡改、或系统受信根 CA 下的 TLS 代理同时改写 GitHub 与 raw.githubusercontent.com 仍可绕过。
- WinGet 清单可能晚于 Gyan 发布：新版未收录时明确失败并提示稍后重试，不会回退安装旧版。
- Ren'Py 签名公钥轮换需要人工更新内置公钥与指纹；本工具不自动拉取 keyserver。
- Defender 扫描仍是 best-effort；下载/错误状态由浏览器路由桩驱动，真实下载与安装另由联网验收覆盖。
