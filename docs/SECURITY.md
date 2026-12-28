# 安全政策 / Security Policy

## 支持版本 / Supported Versions

| Version / 版本 | Supported / 支持状态 |
|---|---|
| 0.19.x | ✅ 接收安全报告 receiving security reports |
| 0.18.x | ⚠️ 仅按需回移修复，请升级到 0.19.x fixes backported case-by-case; please upgrade |
| < 0.18 | ❌ 请升级 please upgrade |

## 报告漏洞 / Reporting a Vulnerability

**请不要直接开公开 issue。** 请通过以下任一私密渠道报告：

- GitHub 的 **Private vulnerability reporting**（仓库 Security 标签页 →
  "Report a vulnerability"）
- 或在 issue 里只写"存在安全问题"并留联系方式，细节走私渠道

我们承诺：

- **48 小时内**确认收到，**7 天内**给出初步评估
- 确认属实后尽快修复并发版；修复前如需，会发布临时缓解建议
- 报告者可在发布说明中获得致谢（除非要求匿名）

## 安全边界 / Known security boundaries

本项目处理的数据常来自不可信输入（他人打包的成品/APK/压缩包），
已内置的防护包括：

- 服务只监听 127.0.0.1，外网/局域网无法连接；无“开放网络访问”选项，
  不建议修改源码对外暴露（界面无鉴权）
- RPA 索引反序列化白名单（防恶意 pickle 执行代码）
- 压缩包/封包条目路径净化（防 zip-slip 路径穿越）
- Web 接口的路径参数统一归一化后才使用（realpath 折叠 `..`、只收本机绝对路径、
  拒绝 UNC/网络共享与 NUL），"校验的路径"与"使用的路径"始终是同一个（v0.17.1）
- 打开目录/定位文件走系统 Shell API：不拼命令行、不执行文件本身（v0.17.1）
- 引擎目录保护（renpy/、lib/、assets/x-renpy/ 绝不写）
- 隔离区只移不删
- 一键下载 Ren'Py SDK / FFmpeg（仅 Windows）只接受内置 id 与白名单 HTTPS 主机；元数据、下载
  和每一次跳转都按白名单校验。SDK 的信任根是内置的 Ren'Py 发布 OpenPGP 公钥：`renpy.org` 的
  `checksums.txt` 必须验签通过，再按签名保护的 SHA-256 下载核对；GitHub Release 资产摘要若存在
  也必须一致。PGP 验签能防 renpy.org / GitHub 传输或账号被单独篡改，防不了签名私钥本身失陷；
  公钥轮换时需要更新工具（公钥与固定指纹在 `rtools/renpy_release.py`）。FFmpeg 没有发布方签名，
  取 ffmpeg.org 下载页列出的第三方 Gyan.dev 构建（GyanD/codexffmpeg Release）；SHA-256 来自
  Microsoft WinGet 仓库（microsoft/winget-pkgs）的 `Gyan.FFmpeg` 安装清单，并要求等于 GitHub 资产
  摘要。WinGet 清单尚未收录的新版直接拒绝，不静默装旧版；本工具不再逐版本固定哈希。FFmpeg 的
  信任根是 Gyan 发布渠道与 WinGet 清单维护方；两处同时被篡改，或系统受信根 CA 下的 TLS 代理
  同时改写 GitHub 与 WinGet 清单源时仍可能被绕过。
  下载内容会在临时目录被实际执行版本命令自检后才落位（不运行安装器）。可用时先调用 Windows
  Defender 扫描（报毒即中止；扫描器不可用/出错则跳过），自检通过后给最终 exe/dll/pyd 写
  Mark-of-the-Web 来源标记，再换入。这些措施都是提高门槛，不保证第三方软件绝对安全。
- 依赖漏洞处置（2026-12-28）：Pillow <=13.0.0 的 GHSA-rr9w-vmjp-9cg9
  （CVE-2026-137940，ImageMath 对 mode-I 图像除/模 -1 触发硬件异常）修复版 13.1.0
  尚未发布。本工具运行时代码不使用 ImageMath（源码与已安装依赖均已核对），并在
  Pillow <13.1.0 时由 `rtools/pillow_guard.py` 屏蔽 ImageMath 的两个公开入口；
  Pillow >=13.1.0 时自动失效。13.1.0 发布后必须抬 `requirements.txt` 下限、重生成
  `requirements-lock.txt`、更新 `tests/test_deps_lock.py` 的 SECURITY_BASELINE、删除该防护；
  在此之前 Dependabot #48 保持打开。独立 `pip-audit` 扫描锁文件仅命中这一条。
- 一键下载前的免责声明弹窗与勾选是界面门禁；写接口的 `disclaimer_ack` 字段只是调用方自报的确认位，
  有会话令牌的脚本可以直接设为 `true`，服务端无法证明有人看过弹窗
- 写接口需要会话令牌（v0.19.0 起）：`main.py` 启动界面时生成一次性令牌，经 URL
  交给浏览器、落到 sessionStorage，写请求带 `X-RenPySlim-Token`；**只校验写操作**
  （GET 放行），令牌不打印到控制台/托盘提示。它防的是"同机其它进程冒充本页调接口"，
  **不是外网暴露的许可证**——把服务开给网络仍等于交出本机文件读写能力

若你发现可绕过以上任一项的构造，请务必按上述渠道报告。

## 路径注入守卫的写法约束 / Guard shape for path validation

`_local_path()`（[web/app.py](../web/app.py)）是 Web 层所有请求路径的唯一入口。
它的代码形态受一条硬约束限制，改之前请先读完本节：

**两个平台各自决定"根"，但必须共用同一条 `startswith(root)` 校验语句收口。**

CodeQL 的 `py/path-injection` 只认「`os.path.realpath()` 之后紧跟一个
`startswith(root)` 判定」这一种净化形态。v0.18.0 初版为了支持 Linux 把守卫拆成
按平台各写一套 `return`，语义完全等价（当时逐例比对过），但 CodeQL 认不出这是
守卫，把整条调用链重新报成注入——2026-11-26 那次 `35fa573` 一次性新增 7 条 high
警报就是这么来的。

因此：

- 新增平台分支时，只让分支决定 `root` 的值，**不要**在分支里提前 return。
- 改完跑一次本地 CodeQL 核对（见下），别只看单元测试——语义对了 CodeQL 仍可能报。
- 历史上这批警报按"本地单用户工具"的威胁模型 close 过（见
  [STATUS.md](STATUS.md) 工具链一节），但那不等于可以放任形态退化。

本地核对（需要 CodeQL CLI）：

```
codeql database create /tmp/db --language=python --source-root=.
codeql database analyze /tmp/db \
  codeql/python-queries:codeql-suites/python-code-scanning.qls \
  --format=sarif-latest --output=/tmp/res.sarif
```

`python-code-scanning.qls` 就是 GitHub default setup 用的那套查询；
比对 `/tmp/res.sarif` 里 `py/path-injection` 的条数应为 0。

## 错误响应与 URL 判断的 CodeQL 约束

- **异常文本不得直接回传 API**：异常详情只写服务端日志；响应使用固定中文文本 +
  `error_code`/`error_params`，前端按代码本地化。2026-12-28 修复
  `/api/env/uninstall` 的 `py/stack-trace-exposure`（CodeQL #44）。
- **URL 主机判断必须解析**：使用 `urllib.parse.urlsplit(url).hostname`，不要用
  `"host" in url` 之类子串判断。2026-12-28 修复 `tests/test_depinstall.py` 的
  `py/incomplete-url-substring-sanitization`（CodeQL #45）。

此次告警的完整排查、修复与剩余边界见
[安全告警排查记录](AUDIT-2026-12-28-SECURITY-ALERTS.md)。
