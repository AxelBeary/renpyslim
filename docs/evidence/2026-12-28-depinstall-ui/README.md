# 2026-12-28 一键下载依赖：无头浏览器与 Windows 无障碍验收证据

- 环境：Windows；Playwright 驱动本机 Chromium（headless）与真实 `web/static` 静态页面（本地临时 HTTP 服务，验收后已关闭）。
- 测试方式：真实页面 + 真实点击/键盘事件。为稳定复现且不动真实环境，`/api/env`、`/api/env/install`、`/api/job/...` 由 Playwright 路由桩提供（SDK 返回 35% 进度后完成；FFmpeg 返回一次 `dep_checksum_failed` 任务错误）。真实联网下载、Ren'Py OpenPGP 验签、FFmpeg WinGet 清单哈希互核、扫描、Mark-of-the-Web 与卸载另在系统临时目录验收，数据见 [STATUS](../../STATUS.md) 与 [审查台账](../../AUDIT-2026-12-28-DEPINSTALL-REVIEW.md)。
- 结果：**25 项浏览器检查全部通过，0 项失败**；Windows UIA 另 **3 项全部通过**。页面无未捕获 JS 错误。逐项浏览器结果见 [result.json](result.json)，UIA 结果见 [uia-result.json](uia-result.json)。

## 覆盖内容

- 会话令牌从 URL 移除、转入 sessionStorage；
- 中文环境卡显示更新需先删除再下载的提示；
- 免责声明文案已换成 Gyan.dev (GyanD/codexffmpeg) / OpenPGP / WinGet 信任链（不再出现 BtbN）；
- 弹窗初始焦点在正文（`tabindex=-1`）、初始未勾选、确认按钮禁用；
- ariaSnapshot 与 Chromium `Accessibility.getFullAXTree` 均含 dialog / checkbox / button 的可访问名称，确认按钮带 disabled 状态；
- Tab 焦点陷阱不跳出弹窗；Esc 关闭并把焦点还给安装按钮；
- 390×640 小屏重新打开时弹窗滚回正文顶部、卡片可滚动、焦点仍在正文；
- 勾选后确认按钮启用；下载进度 35% 原地显示；
- 安装完成后显示“由本工具下载”+删除按钮，SDK 下载按钮消失；
- 切到英文后显示英文更新提示；FFmpeg 失败通过 `error_code` 显示 SHA-256 错误英文，不露出中文原文；失败行是 `role=alert`。

## Windows UI Automation（系统无障碍接口）

- 用命令行 Chromium 打开真实页面（离屏有头窗口，`--force-renderer-accessibility`），在同一页面状态下用 PowerShell `UIAutomationClient` 读取系统无障碍树。
- 结果：UIA 能看到环境卡片的一键下载按钮（`Button`，名称“一键下载并安装 · Ren'Py SDK”，可用）；弹窗在 UIA 中是 `Window` 控件（名称“下载第三方软件前请阅读”），复选框为 `CheckBox`（名称“我已阅读并理解以上说明，仍要继续下载”），按钮为 `Button`（“同意并继续下载”初始禁用、“取消”可用）。这是 Windows 读屏器（含 Narrator）所消费的同一层无障碍接口。
- 原始读取：[uia-env.json](uia-env.json)、[uia-disclaimer.json](uia-disclaimer.json)。**未启动 Narrator 语音/朗读**；这是与读屏器同源的 Windows UIA 验收，不是 Narrator 语音实录。

## 截图

环境卡（中文，桌面；此时 SDK/FFmpeg 为待安装状态，已包含新信任链说明）：

![环境卡（中文，桌面）](01-env-card-zh-desktop.png)

小屏弹窗打开时的顶部（初始焦点在正文，焦点轮廓可见；正文长于卡片，需要滚动才能到勾选框）：

![小屏免责声明顶部](02a-disclaimer-mobile-top-zh.png)

小屏弹窗勾选后（浏览器自动滚到下方；确认按钮启用）：

![小屏免责声明勾选后](02-disclaimer-mobile-zh.png)

下载中（进度条 35%）：

![下载进度 35%](03-progress-mobile-zh.png)

安装完成后的受管状态（中文，桌面）：

![安装完成](04-sdk-installed-zh-desktop.png)

英文界面里依赖校验失败的错误（由 `error_code` 翻译）：

![英文错误态](05-error-en-desktop.png)

## 其他证据

- [result.json](result.json)：25 项浏览器检查、控制台错误、截图清单。
- [disclaimer-aria-zh.yml](disclaimer-aria-zh.yml)：Chromium 导出的免责声明弹窗 ariaSnapshot。
- [disclaimer-ax-tree.json](disclaimer-ax-tree.json)：`Accessibility.getFullAXTree` 里 dialog / checkbox / button 节点及 disabled 属性。
- [uia-result.json](uia-result.json)：Windows UIA 3 项结果；原始树见 [uia-env.json](uia-env.json)、[uia-disclaimer.json](uia-disclaimer.json)。

## 仍未覆盖

- 真实 Windows Narrator 语音走查未做；已用 Windows UIA（读屏器消费的系统无障碍接口）验证角色、名称、禁用状态和焦点/键盘行为。
- 本目录的 API 状态是路由桩；真实下载/校验/落位/扫描/MotW 由联网验收覆盖，不在页面测试中重复。
