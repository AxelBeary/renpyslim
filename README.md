# RenPySlim

> 一站式 Ren'Py 资源瘦身与打包工具 · Ren'Py asset slimming & packaging toolkit

**🌐 语言 / Language：** **简体中文** | [English](docs/README.en.md) | [Русский](docs/README.ru.md) | [Español](docs/README.es.md) | [Português (BR)](docs/README.pt.md) | [Türkçe](docs/README.tr.md) | [Deutsch](docs/README.de.md) | [Français](docs/README.fr.md)

**协议：[AGPL-3.0](LICENSE)** · 第三方声明见 [THIRD_PARTY_NOTICES.md](docs/THIRD_PARTY_NOTICES.md)

> 本项目使用 AI 深度参与开发，建议您在使用前检查代码，开发者对错误使用造成的任何后果概不负责。**数据无价！**

---

> **维护者声明 / Maintainer's statement**
>
> 我不欢迎 Anthropic 的模型（包括 Claude），也不欢迎 Anthropic 公司的产品与软件生态使用我的软件和作品。I do not welcome the use of my software or other work by Anthropic's models (including Claude) or by Anthropic's products and software ecosystem.
>
> 本声明仅表达维护者立场，不改变本项目的许可证。This statement reflects the maintainer's position only and does not modify the project's license.

## 这是什么

RenPySlim 帮 Ren'Py 游戏开发者把作品**变小、变整齐、打包发布**，一条龙：

- **分析**——扫描过大资源，给出体积/问题/建议报告
- **压缩**——图片、音频、视频、字体全面瘦身，自动改写脚本引用；
  默认档位画质优先（q95 近无损），并行优化自动吃满多核
- **打包**——调用官方 SDK 出 PC / Mac / Android 发布包
- **只优化不打包**——暂时只想瘦身、不出安装包时跳过 SDK 打包，之后随时可以再打
- **成品瘦身**——对已打包的游戏（目录或 zip/7z/rar/tar 系压缩包）安全瘦身，直进直出
- **APK 瘦身**——安卓包也能瘦：图转 WebP、音转 OGG（运行时重映射，不改引用），自动重签名
- **APK 预分析**——选包即出只读体检：可优化资源数、默认档与最大瘦身两套预计节省、
  签名状态与 Ren'Py 结构识别，先看报告再决定怎么跑，原包一个字节不动
- **反编译解锁**（实验性）——无源码成品用内嵌的 unrpyc 找回源码，
  封包内的图片/音频也能转格式，转换后按原样包回 RPA 封包

附带工程体检四件套：废资源检测、打包前垃圾清理、重复文件检测、
字体缺字报告，并在每次优化后自动跑官方 lint 验证。

**默认安全**：所有操作先复制到工作副本，原件不动；"没变小就不替换"；
找不到引用的资源绝不改名；每次执行都产出分析报告和修改清单。

## 快速开始

**普通用户**：到 [Releases](https://github.com/AxelBeary/renpyslim/releases)
下载 `RenPySlim.exe`，双击运行，浏览器自动打开操作页面。

> **首次运行可能被 Windows 拦一下，这是正常的**：本项目的 exe 目前没有代码签名
> 证书（开源项目暂时拿不到免费可信的代码签名证书），所以下载后可能出现
> "未知发布者"或 SmartScreen 的"Windows 已保护你的电脑"。点"更多信息 → 仍要运行"即可。
>
> 想确认下到的是原版，而不是被人换过：同一个 Release 里附带 `SHA256SUMS.txt`，
> 用 `certutil -hashfile RenPySlim.exe SHA256` 算出的哈希与它逐字比对即可。
> 注意校验和只能证明"文件没被改动过"，不能证明"是谁发布的"——后者只有数字签名能给。
>
> 本工具默认不联网，唯一例外是检查新版本（比对 GitHub Releases）。

**开发者**：

```
python -m venv .venv
.venv\Scripts\pip install -r requirements.txt
python main.py            # 启动图形界面
```

**Linux 源码运行（issue #26 第一阶段）**：Linux 上不发布安装包，但可以直接跑源码。
命令与 Windows 一致，只是 venv 的路径不同：

```
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
.venv/bin/python cli.py env            # 先体检
.venv/bin/python cli.py analyze <路径>  # 之后逐条用 CLI 子命令
```

图形界面同样可用：`.venv/bin/python main.py` 起本地服务（优先 127.0.0.1:52786，
被占用则改用系统分配的空闲端口，可用环境变量 `RENPYTOOLS_PORT` 指定）并尝试打开浏览器。
没有桌面环境（服务器 / 容器）时推荐跳过 `main.py` 的托盘与浏览器部分，
直接 `.venv/bin/python -m uvicorn web.app:app --host 127.0.0.1 --port 52786` 起服务
（`ci-linux.yml` 就是用这条命令验证"无 DISPLAY 也能起来"），
再从能访问到这台机器的浏览器打开（服务只监听本机，别对外暴露）。
Linux 上已经能识别官方 SDK 的 `renpy.sh`，可以直接瘦身工程与成品（含 `.tar.bz2` 等
tar 系压缩包）；但**打包路径尚未在装有官方 Linux SDK 的真机上实跑验证**，
macOS 与 Linux 的二进制分发也还没做——详见 [AGENTS.md](AGENTS.md) 的
「Linux / macOS 源码运行」一节（含完整能力清单与已知边界）。

## 图形界面（推荐）

界面为侧边栏布局，支持**中文 / English / Русский / Español / Português (BR) / Türkçe / Deutsch / Français** 与
**亮色/暗色双主题**（右上角切换；不手动选时跟随浏览器语言与系统外观，
选择会被记住）。四个入口：**超级打包器 / 成品瘦身 / APK 瘦身 / 字体瘦身**。

### 主流程四步引导

1. 填路径（或点"浏览压缩包/浏览文件夹"弹出选择框），点"扫描分析" → 看分析报告
2. 勾选要做的优化项、选压缩档位
3. 点"开始执行" → 实时看进度条与日志
4. 完成后拿到优化结果 / 官方发布包

APK 页同样可以先点"扫描分析"：只读条目表给出可优化资源与两套预计节省，
确认后再开跑；分析本身不解包、不改原包。

### 省事操作

- 把 zip / 7z / rar / APK / 文件夹**直接拖到工具图标上**，自动填入并进入对应功能
- 工具已在运行时再拖入新文件，会自动开新标签页处理，不会重复启动
- 用过的路径记在"最近用过"里，一点即用

### 四个功能入口

- **超级打包器**：输入工程目录，优化后自动调官方 SDK 打包（PC/Mac/Android），
  可勾选"打包时把资源封进 RPA 封包"（官方通道）；也可以勾选"只优化，不打包"
  只瘦身、不生成安装包（不需要 SDK），之后想打包再取消勾选执行一次
- **成品瘦身**：输入成品目录或直接丢 zip / 7z / rar（含 tar 系：tar / tar.bz2 /
  tar.gz / tgz / tar.xz）压缩包（自动解压、瘦身后按原格式重新打包交付，
  支持带密码的压缩包）；遇到 RPA 封包自动拆开优化再重建；
  压缩包里装的是 APK 时自动转入 APK 安全瘦身；高级选项里的实验开关
  "反编译脚本解锁格式转换"可让无源码成品也吃到格式转换红利
- **APK 瘦身**：选 .apk 文件三步搞定（档位/最大瘦身开关/签名三选一，
  默认自动生成新钥匙），产出能直接安装的瘦身后包；开跑前可先"扫描分析"看报告
- **字体瘦身**（独立工具）：不需要游戏工程，选字体 + 文本来源即可瘦身；
  ttc/otc 集合自动拆开按字重分别输出；永不覆盖原件，附赠使用字符清单

### 成品瘦身怎么选

第一次建议先用默认保守档，保留原包，试跑输出的游戏。想进一步减小体积，可以在高级选项里单独开启以下功能。

- **图片长边上限**（`--max-image-dim 1920`）把大图缩到长边最多 1920 像素，填 0 关闭。RPA 封包内也生效。界面目录 `gui/`、长短边比超过 4 的图片和多帧动图会跳过。设了上限后，个别图片即使文件变大也会保留缩小结果。
- **视频重编码**（`--videos`）需要 FFmpeg，支持 `.mkv`，处理耗时可能较长。APK 瘦身暂不支持视频重编码和图片长边上限。
- **成品强行转 WebP**（`--remap`）可与缩图一起用。转换会替换输出副本中的原图，直接读取图片字节的游戏可能无法启动。请用原包恢复，单删映射脚本无法找回原图。

[KSRE 实测](docs/STATUS.md#ksre-1920)中，默认保守档节省 5.9%。极限档叠加以上三项后，成品从 1469.5 MiB 降到 590.2 MiB，节省 59.84%。该样本验证到启动界面，未通关。其他游戏的效果会随素材变化。

### 多语言感知的字体瘦身

字体瘦身会自动把游戏文本按翻译语言分桶（tl/ 目录），永远按“多语言大包”
口径运行：字体不再无差别背负全部语言的字形，而是按三档瘦身——行内标签字体
精确到它实际显示过的字；只被部分语言引用的字体（比如只给泰文用的字体）收窄到
它实际服务的语言；拿不准的一律自动回退全量字符集保留——绝不出方框。
缺字提醒也按每个字体实际生效的字符集对账，按语言交叉用字体的游戏不会再被假警报淹没。

图标字体不会再被误瘦身：扫描 `.rpy` 字符串时会还原 `\uf93f` 这类转义，图标专用码位也会计入字符集；
图标/符号字体（字形表里大量图标专用码位，或主要通过界面 `font` 属性引用）默认整字保留、不做子集化。
需要跳过时可加 `--no-font-subset`，或在工程根目录的 `renpyslim.toml` 里写
`exclude = ["fonts/tabler-icons.ttf"]` 逐字体排除。结果里的 `font_glyph_audit` 会列出每个字体
瘦身前后的总字形、图标码位与私用区码位；删掉图标码位或保留字形骤减时会写入警告，
图标字体也不会再收到“缺普通字母/标点”的误导提醒。

### 运行保障

- 执行中可随时点"停止任务"（已完成的部分保留）；任务失败自动落盘崩溃转储
- **任务历史**：界面与 CLI 任务都会落盘保存（最多 50 条，设置页默认列 20 条），
  重启工具后仍能查到做过什么、成功与否、产物在哪；`env` / `history` 等查询命令
  本身不写入。只记摘要不记完整日志，摘要可能含本机路径，对外分享截图或文件前请自行检查
- **结果动作与导出**：结果区可打开输出目录、在资源管理器中定位文件、复制路径；
  分析报告可导出 JSON / CSV（导出走全量数据，不受表格 300 行显示上限影响，
  超过时表格会明确提示"已截断"）
- **危险操作确认**：勾选"直接修改原文件"后，提交前会弹二次确认框（默认焦点在取消）
- **可访问性**：原生按钮导航与 aria 标签/状态播报、键盘焦点可见，
  尊重系统"减少动态效果"设置；亮色主题文字对比度按可读性标准调深
- 有新版时界面会提示（对比 GitHub Releases）
- 缺 FFmpeg / 7-Zip 时，界面会给出具体安装方法（winget 命令或下载地址）
- 退出方式：右下角托盘图标右键 → 退出工具，或侧边栏左下角"退出工具"按钮
  （关浏览器页面不会停掉工具）

## 无头模式（供脚本/自动化，全程 JSON 输出）

```
python cli.py env                                  # 环境体检
python cli.py analyze <路径或.apk>                  # 分析（.apk 自动走只读预分析）
python cli.py optimize <路径> --preset balanced    # 优化（工程模式=只优化不打包）
python cli.py full <工程路径> --platforms pc,mac   # 优化+打包一条龙
python cli.py slimfont <字体> <文本来源...>        # 独立字体瘦身
python cli.py slimapk <apk> --remap --gen-key      # APK 瘦身（图转WebP/音转OGG+重签名）
python cli.py history --limit 20                   # 查看任务历史（--clear 清空）
```

> AI 助手 / 自动化脚本调用前请先阅读 [AGENTS.md](AGENTS.md)（含安全规则与报错排查）。

## 环境要求

| 依赖 | 用途 | 说明 |
|---|---|---|
| Python 3.11+ | 源码运行本工具所需的解释器版本 | 仅从源码运行时需要；发布的 exe 自带解释器，普通用户无此要求（由依赖下限决定，见 requirements.txt） |
| Ren'Py SDK | 打包、APK 重映射脚本编译 | 一般自动找到；找不到在界面"设置"里指定 |
| FFmpeg | 音频/视频优化 | 装到 PATH 或放入程序旁 bin 目录均可 |
| Java/JDK | 安卓打包、APK 重签名 | 安卓打包首次需先在 Ren'Py 启动器完成安卓配置 |

界面服务默认监听 127.0.0.1:52786（冷门端口），被占用时自动改用系统分配
的空闲端口；可用环境变量 `RENPYTOOLS_PORT` 指定其他端口。

## 安全机制一览

| 机制 | 说明 |
|---|---|
| 工作副本 | 默认复制到副本再动刀，原件一个字节不动 |
| 磁盘预检 | 复制副本、写强制备份、APK 解包/回写前先算空间（含 10% 余量），不足立即给人话错误 |
| 平台校验 | 打包前校验平台清单非空且合法，失败不查 SDK、不建工作目录、不跑优化 |
| 只读预分析 | APK 预分析只读 ZIP 条目表：不解包、不建工作目录、不改原包 |
| 强制备份 | 勾选"直接修改原文件"时先生成完整备份压缩包（含存档） |
| 没变小不替换 | 每个优化器先写临时文件，确认体积变小才替换 |
| 引用门控 | 脚本里找不到字面引用的资源只原地压缩，绝不改名 |
| 引擎目录保护 | 成品/APK 模式下 renpy/、lib/、assets/x-renpy/ 一律不碰 |
| 只标记不删除 | 疑似无引用文件默认只进报告，开启选项后也是移入隔离区 |
| 垃圾清理只删可再生项 | 缓存/日志/字节码；直接改原件模式下自动跳过以保护存档 |
| 图片不判废 | Ren'Py 按文件名自动加载图片，查不到引用不等于没用 |
| 恶意输入防护 | 封包索引白名单反序列化；压缩包条目路径净化（防 zip-slip） |
| 打开/定位安全 | 所有路径参数先归一化再使用（折叠 `..`、只收本机绝对路径、拒绝 UNC/网络共享），打开目录或选中文件交系统文件管理器（Windows Shell API / macOS `open` / Linux 文件管理器与 `xdg-open`，均不拼命令行、不经 shell），绝不执行文件 |
| 历史隐私 | 任务历史只记摘要与产物路径、不记完整日志，可一键清空 |
| 本地专用 | 服务只听 127.0.0.1，并校验请求来源，外网无法访问 |
| 写接口令牌 | 启动界面时生成一次性会话令牌（URL 下发 → sessionStorage → `X-RenPySlim-Token`），只校验写操作；同机其它进程无法冒充页面改文件 |
| 优化后自动 lint | 官方静态检查内置到流程，输出存档 validation.txt |
| 修改清单 | 每次执行输出 changelog.json，记录每一处改动 |

## 安全边界

- 服务**只监听 127.0.0.1**（"仅限本机"地址）：局域网与外网的其他设备
  根本无法建立连接，无需配置防火墙，也不建议以任何方式对外暴露；
- 工具不提供、也不计划提供"开放网络访问"选项；若自行修改源码，
  **强烈不建议**把监听地址改为 0.0.0.0 或外网地址——界面无登录鉴权，
  暴露等于把本机文件读写能力交给任何能访问的人；
- 工具自己不主动访问外网，唯一例外是"检查新版本"（对比 GitHub Releases，
  失败静默跳过，不影响任何功能）。

## 测试

```
.venv\Scripts\python -m pytest tests -q
```

覆盖 RPA 封包读写（含新旧两代格式与恶意封包拦截）、引用改写安全、
字体/图片优化不损坏原文件、rpyc 解析、APK 瘦身（引擎保护/签名移除/
x- 前缀路径换算/钥匙生成）、APK 只读预分析、任务历史（心跳/进程判活/
修剪/损坏容错）、打包平台前置校验、磁盘空间预检、结构化日志 code/params、
取消与崩溃转储、安全默认值、审核修复回归、后端本地防护与安全动作、
前端三件套语法（装了 Node 时跑 `node --check`，没装自动跳过）、
界面八语字典完整性、依赖清单与冻结清单自洽（下限不脱节、
lock 精确 pin、已知 CVE 版本不得回落）。测试数量不写死在文档里，
以 `python -m pytest tests -q` 实际收集结果为准。

## 开发

```
python -m venv .venv
.venv\Scripts\pip install -r requirements.txt -r requirements-dev.txt pyinstaller
python main.py            # 启动图形界面
build_exe.bat             # 重新打包 exe
```

**维护者/Agent 请先读：**

- [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md)：架构蓝图、安全红线、扩展指南
- [docs/BACKLOG.md](docs/BACKLOG.md)：需求存档与待办（新需求先落这里）
- [docs/STATUS.md](docs/STATUS.md)：交接状态与实测战绩
- [docs/HANDOFF-2026-12-11.md](docs/HANDOFF-2026-12-11.md)：最新交接单（现状 / 下一步 / 踩坑清单）

## 多语言支持 / Localization

| 语言 | 界面 | 文档 | 状态 |
|---|---|---|---|
| 简体中文 | ✅ 默认 | ✅ 本文档 | 已上线 |
| English | ✅ | [README.en.md](docs/README.en.md) | 已上线 |
| Русский | ✅ | [README.ru.md](docs/README.ru.md) | 已上线 |
| Español | ✅ | [README.es.md](docs/README.es.md) | 已上线 |
| Português (BR) | ✅ | [README.pt.md](docs/README.pt.md) | 已上线 |
| Türkçe | ✅ | [README.tr.md](docs/README.tr.md) | 已上线 |
| Deutsch | ✅ | [README.de.md](docs/README.de.md) | 已上线 |
| Français | ✅ | [README.fr.md](docs/README.fr.md) | 已上线 |

想添加新语言？见 [CONTRIBUTING.md](docs/CONTRIBUTING.md) 的"翻译指南"——
界面加一份字典、文档加一个 docs/README.<语言码>.md 即可。

## 协议与合规

- 本项目按 **AGPL-3.0** 发布：你可以自由使用、修改、分发本软件，
  但修改后的版本（包括通过网络提供服务时）必须以同样的协议开源。
  个人给自己的游戏瘦身不受任何限制；分发或提供修改版本软件时才触发开源义务。
- 第三方依赖与格式参考实现的完整声明：
  [THIRD_PARTY_NOTICES.md](docs/THIRD_PARTY_NOTICES.md)
  （含 pystray 的 LGPL 合规说明、Ren'Py 格式致谢、外部程序边界）
- 参与贡献请先读 [CONTRIBUTING.md](docs/CONTRIBUTING.md)；
  漏洞请走 [SECURITY.md](docs/SECURITY.md) 的私密报告渠道。
- Ren'Py 是 Tom Rothamel 等人的注册商标/项目；本项目与其无隶属关系，
  仅为 Ren'Py 社区提供的独立第三方工具。
