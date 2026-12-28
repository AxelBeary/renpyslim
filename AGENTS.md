# AGENTS.md — AI 助手 / 自动化脚本使用指引

> 本文件写给 AI 编码助手与自动化脚本：如何用无头模式正确调用 RenPySlim。
> 人类用户请看 [README.md](README.md)（图形界面为主）。
> English version is at the bottom of this file.
>
> **维护约定 / Maintenance note:** 中英文两版契约内容须同步修改，以中文版为事实源。
> Both language sections must be kept in sync; the Chinese version is the source of truth.

## 关键事实（先读这个）

- RenPySlim 以 **Windows 为一等公民**（发行版 exe 只有 Windows 一份），
  **Linux 源码运行已支持**（issue #26 第一阶段，详见下节「Linux / macOS 源码运行」）；
  macOS 尚未验证，二进制分发只认 Windows。
- 有两个入口：图形界面（本地网页 127.0.0.1）和无头 CLI。**Agent 一律用无头 CLI，不要操作图形界面。**
- 无头入口：仓库根目录的 `cli.py`（Python 源码方式运行）。
- 发行版 exe 也认命令行：`RenPySlim.exe --version` / `--help` / `<子命令>`
  （如 `RenPySlim.exe analyze <路径>`）会分流到同一套无头 CLI，输出接回调用方终端；
  带未知选项（`-` 开头且不认识）直接报错、退出码 **2**，
  **不会被当成要打开的工程路径**。
- **两个 exe 的"参数错误"退出码故意不同，不要混用**：
  - `RenPySlim.exe`（窗口版）：未知选项由 `main.py` 的路由层拦下，
    stderr 打"未知选项"，退出码 **2**（连 GUI 都不会起）。
  - `RenPySlim-cli.exe`（控制台版，**自动化首选**）：未知选项是 argparse 的
    参数错误，按 CLI 契约向 stdout 输出 `{"ok": false, "error": ...}`，
    退出码 **1**。
  脚本判断"这条命令是不是用错了"请优先看 `ok` 字段；只有需要区分
  "路由层拒绝"与"CLI 层参数错误"时才看退出码。
- **自动化请一律用 `RenPySlim-cli.exe`**（控制台子系统）：`RenPySlim-cli.exe --version`、
  `RenPySlim-cli.exe analyze <路径>` 在 PowerShell / cmd / 计划任务 / CI / 管道里都能正常输出。
  窗口版 `RenPySlim.exe` 虽然也认同一套参数，但它没有自己的控制台（`console=False`），
  在 Windows Terminal 等 ConPTY 终端里可能完全看不到输出——那只作兜底，不要依赖。
- **维护者账号**：GitHub `@Mistwhisker` 是维护者 `@AxelBeary` 的小号，二者是同一个人；
  写提交说明、变更记录或发版说明时按同一维护者处理，不必单独点名 `@Mistwhisker`。
- 输出约定：**结果 JSON 走 stdout，过程日志走 stderr**——解析时只读 stdout，stderr 不要当 JSON 解析。
  参数错误也不例外：同样向 stdout 输出 `{"ok": false, ...}` JSON，退出码 1。
- **用户中断（Ctrl+C）也是同一种 JSON 出口**：stdout 输出
  `{"ok": false, "error": "用户已中断", "interrupted": true, "kind": ..., "command": ...}`，
  退出码 **130**（128 + SIGINT）。自动化据此把"用户中断"与"失败（1）/ 被杀"分开；
  stderr 仍是人话中文日志，已启动的外部子进程与临时目录照常清理。
- 所有命令的结果 JSON 顶层有 `"ok": true/false`；失败时带 `"error"` 字段。

## 运行方式

```
pip install -r requirements.txt          # 先装依赖
pip install -r requirements-dev.txt      # 改代码时再装开发依赖（pytest/ruff/httpx2/packaging）
python cli.py <命令> <参数>
```

源码运行需 **Python 3.11+**（由依赖下限决定；exe 版自带解释器，终端用户无此要求）。

外部依赖（可选，缺了相关功能自动跳过）：Ren'Py SDK（打包/签名）、
FFmpeg（音频/视频）、Java JDK（安卓）。先跑一次体检确认环境：

```
python cli.py env [--sdk SDK路径]
```

## Linux / macOS 源码运行

> 口径：**Windows 是一等公民，Linux 源码运行已支持**（issue #26 第一阶段）。
> 发行版 exe 仍然只有 Windows 一份；macOS 的代码层通用化已在 GitHub macOS runner 上
> 跑通全量测试与 .app 构建（2026-12-05），**真机与公证仍未验证**。
> 别把本节读成"全平台支持"。

在 Linux / WSL Ubuntu 上按上面的「运行方式」装依赖、跑 `python cli.py ...` 即可。
为了让它真的跑得起来，这一批改的是下面 7 处：

1. **SDK 启动器统一解析**（`rtools/sdk.py`）：`renpy.exe`（Windows）与 `renpy.sh`
   （Linux/macOS）都认，候选顺序按平台（Windows exe 优先、POSIX sh 优先），
   Windows 行为零变化。lint、distribute、android_build、APK remap 全部走
   同一个入口，不再各写一套路径拼接；`renpy.sh` 缺执行位时给出
   `chmod +x <路径>` 的明确提示，而不是含糊的"找不到 SDK"。
2. **Web 本地路径校验支持 POSIX**（`web/app.py::_local_path`）：旧版只靠盘符判定，
   Linux 上所有绝对路径都被拒（Web 的文件类接口等于全废）。现在 POSIX 分支以 `/`
   为根，相对路径 / NUL / 网络路径照旧拒绝，安全语义与 Windows 分支一致。
3. **打开产物目录跨平台**（`/api/reveal`）：macOS 用 `open -R`（定位选中）/ `open`；
   Linux 按桌面环境挑 nautilus / dolphin / thunar，再退回 `xdg-open` / `gio open`；
   没有 `DISPLAY` / `WAYLAND_DISPLAY` 时**明确失败**，不假装成功。
   提示文案按平台给：资源管理器 / 访达 / 文件管理器。
4. **压缩包支持 tar 系**（`rtools/archives.py`）：`.tar` / `.tar.bz2` / `.tbz2` /
   `.tar.gz` / `.tgz` / `.tar.xz`（官方 Linux 发布包默认就是 `.tar.bz2`）。
   解压按"不信任包内容"的口径：拒绝绝对路径与 `..` 越界、不创建设备文件/FIFO、
   符号链接与硬链接一律落成普通文件（不创建链接）；保留 Unix 执行位
   （0755 启动脚本往返仍是 0755）与空目录。**回包格式跟随输入格式**。
   **zip 也保留执行位（issue #41）**：解压时按 `external_attr` 高 16 位还原
   （只认 `create_system=3` 的 Unix 条目，剥掉 setuid/setgid/sticky、只留
   `0o755` 集合内的位），回包时写回同样的位；归一化与 tar 系共用同一份 helper。
   **Windows 上既不还原也不写执行位**（回包固定 0644），行为与改动前一致。
5. **POSIX 进程组终止**（`rtools/procutil.py`）：外部工具以独立会话启动，超时/取消时
   对整个进程组 SIGTERM → 宽限期 → SIGKILL，不再遗留 `renpy.sh`→python、
   `gradle`→java 这类孙进程继续占管道占文件。Windows 侧仍走 `taskkill /T`，行为不变。
6. **Android 工具链 POSIX 发现**（`rtools/apk.py`）：build-tools 里认无后缀的
   `zipalign` / `apksigner`（原来只认 `.exe` / `.bat`），`keytool` 会在
   `/usr/lib/jvm` 等 JDK 安装位里找。
7. **新增 Ubuntu CI**（`.github/workflows/ci-linux.yml`）：Python 3.12 与 3.13 矩阵，
   跑 `pip check` / ruff / 全量 pytest / CLI 冒烟 / 无头 Web 启动（无 DISPLAY，
   正好覆盖"没有图形会话也能起来"这条验收）。

验证口径：新增 `tests/test_posix_support.py` 与 `tests/test_archives_tar.py`；
Windows 与 WSL Ubuntu 双平台跑通（数量以 `pytest tests -q` 实际收集为准）。
注意本机 WSL 若没装 node，三条 `node --check` 前端语法闸会 skip，并触发
`tests/conftest.py` 的"未登记外部依赖跳过"守卫以退出码 1 收尾——
那不是测试失败；stdout 里 `passed / failed` 计数才是判据。

**已知边界（不要夸大）**

- **macOS 二进制/签名公证、Linux AppImage/可执行包分发没有做**，issue 里也列为后续里程碑。
  2026-12-05 起 macOS 的**全量测试与 .app 构建**已在 GitHub 的 macOS runner 上跑通（CI（macOS）与 Release（macOS）双绿，产物只作构建产物上传、不进 Release）；**真机双击与签名公证仍未验证**，别把 CI 绿当成直接给玩家可用。
  真实可用的分发形态仍只有 Windows exe（官方 Ren'Py 的 exe 形态）。
- **分发打包（`full` / `package`）的 Linux 路径已实测**：官方 SDK 在两种环境跑通
  `package --platforms linux` 并产出 tar.bz2——Ubuntu 24.04 / aarch64 的 proot（官方
  ARM64 SDK 8.6.1），以及 WSL Ubuntu 24.04.5 / x86_64（官方 x86_64 SDK 8.6.1，同时验了
  lint 与 `--version`）。产物由 issue 报告者在 aarch64 上实测**能启动到主循环**
  （SDK 的 `renpy` 启动器 + `SDL_VIDEODRIVER=dummy`），本工具未复跑该启动验证。
  物理机与 macOS 未测；Windows/Android 打包仍未实跑，macOS 签名公证与 Linux AppImage
  分发不在范围内。
- **Linux 产物启动失败的一个已知自伤原因**：工程没设 `build.name` 时，官方产物里的
  `.sh` 没有名字、lib 里也没有同名启动器，报 "not found / may not support this
  platform"。这不是 Ren'Py bug（默认配置如此；只设 `config.name` 不够，要 `build.name`），
  打包前已加提示。
- **Web GUI 无桌面环境可启动、接口可用**，但没有图形会话时"打开目录/定位文件"按钮
  会返回明确失败提示（这是设计如此，不是坏掉）。

## 命令速查

| 命令 | 用途 | 示例 |
|---|---|---|
| `env` | 环境体检 | `python cli.py env` |
| `analyze` | 只读分析，出报告（.apk 自动预分析；压缩包按成品处理） | `python cli.py analyze <路径或.apk>` |
| `optimize` | 瘦身优化 | `python cli.py optimize <路径或 .tar.bz2/.tgz/...> --preset balanced` |
| `full` | 优化 + SDK 打包一条龙 | `python cli.py full <工程路径> --platforms pc,mac` |
| `package` | 只打包（需 SDK） | `python cli.py package <工程路径> --platforms pc` |
| `slimapk` | APK 瘦身 + 重签名 | `python cli.py slimapk <apk> --remap --gen-key` |
| `slimfont` | 独立字体瘦身 | `python cli.py slimfont <字体> <文本来源...>` |
| `rpa` | RPA 封包箱（检查/解包/打包/去重） | `python cli.py rpa inspect <archive.rpa>` |
| `history` | 查看 / 清空本机任务历史 | `python cli.py history --limit 20` |

要点：

- `--mode` 可省略：有 `game/*.rpy` 源码自动判 `project`，否则 `dist`（成品）。
  `--mode` 仅 `analyze` / `optimize` 有；`analyze` 额外接受 `apk`；`full` 无此参数
  （工程专用，不吃压缩包）。`optimize --mode project` 的含义是**只优化、不打包**
  （不需要 SDK）；要打包请用 `full` 或 `package`。
- `analyze` 自动识别 `.apk`（也可显式 `--mode apk`）：只读预分析，只读 ZIP 条目表，
  不解包、不建工作目录、不改原包。结果的 `report.mode` 为 `apk`，顶层另有 `apk`
  汇总：`apk_size` / `total_entries` / `optimizable` / `size` / `script_count` /
  `signed` / `est_saving` / `est_saving_remap` / `remap_gain` / `has_renpy_layout`。
  对非 APK 路径传 `--mode apk` 会直接失败。
- 直接输入 zip/7z/RAR 压缩包也可以（成品瘦身直进直出），tar 系同样认：
  `.tar` / `.tar.bz2` / `.tbz2` / `.tar.gz` / `.tgz` / `.tar.xz`（官方 Linux 发布包
  默认就是 `.tar.bz2`）。压缩包一律按成品（`dist`）处理，显式传 `--mode project`
  会打警告但仍走 `dist`。有密码就加 `--password`（tar 不存在加密，该参数对它无意义）。
  瘦身后的回包**跟随输入格式**：进来是 zip 回 zip，进来是 `.tar.bz2` 回 `.tar.bz2`。
- `--platforms` 非空校验：`full` / `package` 的平台列表为空或含未知平台时，在查找 SDK、
  建工作目录、跑优化之前就报错（合法值：`pc` / `win` / `linux` / `mac` / `android`）。
- `--preset` 三档：`conservative`（默认，画质优先）/ `balanced`（均衡）/ `aggressive`（体积优先）。
- 字体瘦身按“多语言大包”口径自动优化（无需参数）：文本按翻译语言分桶，
  行内标签字体精确到实际显示过的字；只被部分语言引用的字体收窄到它服务的语言；
  拿不准的一律回退全量字符集。缺字提醒按字体实际生效的字符集对账（压假警报）。
  扫描 `.rpy` 字符串时按 Python 语义还原 `\uXXXX` / `\UXXXXXXXX` 等转义，
  图标码位会进入字符集。图标/符号字体（大量私用区/兼容表意符，或经 displayable
  `font` 属性引用且几乎不覆盖正文）默认整字保留、不做子集化；可用 `--no-font-subset`
  全局跳过，或在 `renpyslim.toml` 的 `exclude` 里逐字体排除。结果里的
  `font_glyph_audit` 给出瘦身前后的总字形/图标/私用区码位，删到 PUA 码位或保留字形
  骤减时会写入 `warnings`。分析结果里的 `languages` / `font_usage` 字段可查看语言清单
  与字体使用处数。
- 实验性开关（默认全关，开启前必须征得用户同意）：`--png-quant`（PNG 有损量化）、
  `--videos`（视频重编码）、`--av1`（视频 AV1，仅 8.0+ 引擎）、`--remap`（成品注入重映射）、
  `--decompile`（反编译 rpyc 解锁无源码成品的格式转换）、`--lint-fix`（工程模式：lint 报错时
  自动回滚被牵连的资源改动并复跑，最多 3 轮；直接修改原件模式下不做）。
- `--remap` 的两条硬边界（2026-12-10 实测踩过，别再当 bug 报）：
  ① 转格式后**原图被删**——删掉注入的 `rtools_remap.rpy` 只还原引用、不还原文件，
  回滚请用备份包或原始成品重跑；② 游戏里若有**自写代码直接读图片字节**
  （读文件头算尺寸、自己解像素之类），换格式后引擎能显示、它的解析器读不懂 ⇒
  启动即报错（实例：《青芽季遇》`bgfit.rpy::_bg_size`）。
  ③ **收益取决于画质档**：保守档（q95）转出的 WebP 常比原图还大，工具会判「压不出更小」
  并跳过，只在均衡/极限档真正省体积；结果里会写明「N 张转了反而更大」。
  **转换后必须启动一次成品确认**，工具无法替你判定这一条。
- `--max-image-dim N`（实验项，默认 0=不缩放）：把图片长边限制到 N 像素，
  只缩不放，`gui/`、长宽比 >4:1 的雪碧图、多帧动图一律豁免；同名写回、不改引用，
  **封包内（rpa）的图同样生效**——这是商业成品唯一还能拿到两位数百分比的手段
  （2026-12-10 KSRE：`1920` 只省 9.1%，`1280 + aggressive` 省 26.3%）。
- `--av1` 的引擎门控是 **fail-closed**（issue #42，工程模式与成品模式同一口径）：
  先看 `game/script_version.txt`；没有该文件就用 SDK 版本兜底（显式指定的
  `--sdk` 优先，其次是配置/自动探测到的那个；工程模式实际打包用的就是它）；
  两者都拿不到 → **停用 AV1**，按普通编码处理并给出中文提示（说明为何停用、
  怎么解除：写 `game/script_version.txt` 或指定 `--sdk`）。`--av1` 不等于一定
  用 AV1，真实生效值以结果里的 warning 为准。
- 产物默认写到输入路径旁边的 `_rtools_work/`（中间产物）和 `_rtools_output/`
  （报告 analysis.json、改动清单 changelog.json、校验 validation.txt、成品包）。
  **交付形态跟随输入**：压缩包进来回同格式压缩包；**目录进来回目录**
  （`_rtools_output/<原目录名>`，同盘是 rename，不多占空间）。
  `analyze` 的预计节省按**默认档真能拿到的数**算（成品模式不做格式转换，
  只有开启实验项「成品强行转 WebP」才按转网后的上限给）。
  可用 `--work-root` / `--output` 改位置（仅适用于 `optimize` / `full`；
  `analyze` 不支持这两个参数）。
- 磁盘空间预检：复制工作副本、写 in_place 强制备份、APK 解包/回写之前都会先算所需
  空间（另加 10% 余量），不足时直接给出“需要多少 / 可用多少 / 怎么办”的错误，
  不会跑到一半写满磁盘；读不到磁盘信息时不阻断，只记警告。`optimize` / `full`
  可用 `--work-root` / `--output` 把工作目录指到空间充足的磁盘；`analyze` /
  `slimapk` 没有这两个参数，请清理空间或换目标盘。
- 任务历史：图形界面（Web）与 CLI 任务命令（analyze / optimize / full / package /
  slimapk / slimfont）都会记到 `~/.renpyslim/jobs.json`（可用环境变量
  `RENPYSLIM_HOME` 改目录），最多保留 50 条，`history` 默认列最近 20 条。
  `python cli.py history [--limit 1..50] [--clear]` 读取/清空同一份记录；
  `env` / `history` 等查询类命令本身不写入历史。只记摘要（任务类型、状态、时间、标题、
  少量结果字段与产物路径），**不记完整日志**；但摘要里可能含本机路径，把文件/截图
  发给他人前请自行检查。运行态靠心跳（超过 180 秒未刷新判陈旧）+ 进程判活，
  工具异常退出后遗留的任务会显示为“中断”。
- 结构化日志：Web 任务日志条目除 `stage` / `message` 外，还带可选的 `code`（稳定
  snake_case 键）与 `params`（数值/名称等上下文）；前端按 code 做八语翻译，未覆盖的
  code 或警告回退原文/旧句式。CLI 的 stdout 结果 JSON 契约不变，stderr 仍是人话中文日志。

## Agent 必须遵守的安全规则

1. **默认不动原件**：优化在自动复制的工作副本上进行。除非用户明确要求，
   不要加 `--in-place`（该选项会自动备份，但仍是高危操作，用前必须征得用户同意）。
2. **先 analyze 后 optimize**：先给用户看分析报告，再执行修改类命令。
3. 引擎目录 `renpy/`、`lib/`、`assets/x-renpy/` 工具会自动保护，**agent 自己也不要碰**。
4. `--delete-unreferenced` / `--quarantine-unused` 是移动疑似无用文件，默认不开；
   开启前必须征得用户同意（Ren'Py 按文件名自动加载图片，查不到引用不等于没用）。
5. `slimapk --gen-key` 会换新签名身份（玩家需卸载重装），提示用户后果后再用。
6. 不要把本地网页服务（127.0.0.1）以任何方式暴露到网络。
7. **本地服务的写接口需要会话令牌**（2026-12-05 起）：`main.py` 拉起 GUI 时
   会生成令牌并经 URL 的 `?t=...` 交给浏览器，前端落到 sessionStorage 后
   从地址栏抹掉，每次写请求带 `X-RenPySlim-Token` 头。
   口径是**只校验写操作**（POST/PUT/PATCH/DELETE）——GET 一律不要令牌，
   所以 `curl 127.0.0.1:PORT/api/env` 这类只读探活、CI 与发版 smoke 都不受影响。
   会话是否需要令牌可读 `GET /api/env` 的 `token_required` 字段（不需要时前端不会
   提示缺权限）；裸跑 `uvicorn web.app:app` 或没设 `RENPYSLIM_TOKEN` 时**不校验**（旧行为），
   自动化脚本若要调写接口，二选一：设环境变量 `RENPYSLIM_TOKEN=<tok>` 并在请求里
   带同名值，或干脆走无头 CLI（推荐——Agent 本来就不该操作图形界面）。

## 修改本仓库代码

以下是改 RenPySlim 自身源码（非处理游戏资源）时的路由指引，与 `.github/workflows/ci.yml` 口径逐字一致：

- 依赖图自检：`python -m pip check`
- 回归测试：`python -m pytest tests -q`
- 静态检查（只查真错误，vendor 不查）：`ruff check --select F,E9 --exclude rtools/vendor rtools web cli.py main.py tests`
- 动依赖（`requirements*.txt`）＝按 docs/CONTRIBUTING.md「依赖更新」四步走完：抬下限
  → 按 `requirements-lock.txt` 头部口径重生成冻结清单 → 跑 `python -m pytest tests -q`
  （含 test_deps_lock 守卫）→ 同步 THIRD_PARTY_NOTICES 与 STATUS。下限＝首个无已知 CVE
  且实测通过的版本（理由写在 requirements.txt 头注释）；exe 构建按 lock 冻结
  （release.yml 用 `-r` 整份安装，lock 带 sha256，pip 自动进 `--require-hashes`），
  CI 装最新当预警。
- 安全红线与架构约束：见 [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md)
- PR 提交清单：见 [docs/CONTRIBUTING.md](docs/CONTRIBUTING.md)

## 常见报错排查

| 现象 | 处理 |
|---|---|
| 从源码启动提示缺依赖 | 工具会自检并点名缺哪个包；先 `pip install -r requirements.txt`（改代码再加 `-r requirements-dev.txt`）再重试（exe 版无此问题） |
| `找不到 Ren'Py SDK` | 用 `--sdk` 指定 SDK 目录，或先 `env` 体检 |
| 压缩包解不开 | 确认是否需要 `--password`；RAR 需要系统装有 unrar 类工具时看报错提示；tar 系不需要密码 |
| `renpy.sh 没有执行权限` | 按提示跑 `chmod +x <SDK目录>/renpy.sh`（从 Windows 盘 / 备份里解出来的 SDK 常丢执行位） |
| 音频没变小 / 报没有 libvorbis 编码器 | 检查 FFmpeg 是否在 PATH（`env` 可见）；macOS 的 Homebrew ffmpeg 默认不带 libvorbis，OGG 相关会明确报错，需换带 libvorbis 的构建 |
| `磁盘空间不足` 报错 | 预检已给出所需/可用空间；清理目标磁盘，或用 `--work-root` / `--output` 指到空间充足的磁盘后重试（仅 `optimize` / `full` 支持这两个参数；`analyze` / `slimapk` 请清理空间或换盘） |
| JSON 里中文乱码 | 是终端编码问题，不是工具问题；stdout 本身是 UTF-8 |
| `test_deps_lock` 报红 | 冻结清单 requirements-lock.txt 与两份清单脱节、或版本跌回已知有洞的版本；先把依赖升到实测通过版再按该文件头部口径重生成 lock |
| `意外错误` 开头的失败 JSON | 完整堆栈已自动落盘转储（家目录 `.renpyslim/crashes/`，stderr 的 `[crash]` 行与 error 文案会给出转储文件路径），读那个文件定位 |

---

# AGENTS.md — Guide for AI assistants / automation (English)

> This file is for AI coding agents and scripts: how to drive RenPySlim
> headlessly and correctly. Human users should read README.md (GUI-focused).

## Key facts (read first)

- RenPySlim treats **Windows as first-class** (the released exe is Windows-only),
  and **running from source on Linux is supported** (issue #26, first milestone —
  see "Running from source on Linux / macOS" below); macOS is unverified, and
  binary distribution remains Windows-only.
- Two entry points exist: a local web GUI and a headless CLI.
  **Agents must use the headless CLI only; never drive the GUI.**
- Headless entry: `cli.py` at the repository root (run from source).
- The released exe also accepts command-line use: `RenPySlim.exe --version` / `--help` /
  `<subcommand>` (e.g. `RenPySlim.exe analyze <path>`) is routed to the same headless CLI
  with output attached to the caller's terminal; unknown options (leading `-` that is not
  recognised) fail with exit code **2** and are **never** treated as a project path.
- **The two exes intentionally use different exit codes for "bad arguments"** — do not mix them up:
  - `RenPySlim.exe` (windowed): unknown options are caught by the `main.py` router,
    which prints "未知选项" to stderr and exits **2** (the GUI never starts).
  - `RenPySlim-cli.exe` (console, **preferred for automation**): an unknown option is an
    argparse error, so it follows the CLI contract — `{"ok": false, "error": ...}` on
    stdout and exit code **1**.
  Scripts should key off the `ok` field to detect a usage error; consult the exit code
  only when you must tell "rejected by the router" from "rejected by the CLI parser".
- **Automation should always use `RenPySlim-cli.exe`** (console subsystem):
  `RenPySlim-cli.exe --version`, `RenPySlim-cli.exe analyze <path>` print reliably in
  PowerShell / cmd / Task Scheduler / CI / pipes. The windowed `RenPySlim.exe` accepts the
  same arguments as a fallback, but it has no console of its own (`console=False`) and may
  print nothing at all in Windows Terminal and other ConPTY hosts — do not rely on it.
- **Maintainer accounts**: GitHub `@Mistwhisker` is an alt account of the maintainer
  `@AxelBeary` (same person). Treat both as the same maintainer in commit messages,
  changelogs and release notes; no need to call out `@Mistwhisker` separately.
- Output contract: **result JSON on stdout, progress logs on stderr**.
  Parse stdout only; stderr is never JSON. Argument errors are no exception:
  they also emit `{"ok": false, ...}` JSON on stdout and exit with code 1.
- **A user interrupt (Ctrl+C) uses the same JSON exit path**: stdout carries
  `{"ok": false, "error": "用户已中断", "interrupted": true, "kind": ..., "command": ...}`
  and the exit code is **130** (128 + SIGINT), so automation can tell
  "interrupted by the user" apart from "failed (1) / killed". stderr stays
  human-readable Chinese, and spawned child processes / temp directories are
  still cleaned up as before.
- Every result JSON has top-level `"ok": true/false`; failures carry `"error"`.

## Running

```
pip install -r requirements.txt
pip install -r requirements-dev.txt   # dev deps for code work (pytest/ruff/httpx2/packaging)
python cli.py <command> <args>
```

Running from source needs **Python 3.11+** (set by the dependency floors; the
exe bundles its own interpreter, so end users need nothing).

Optional external tools (features degrade gracefully without them):
Ren'Py SDK (packaging/signing), FFmpeg (audio/video), Java JDK (Android).
Check the environment first:

```
python cli.py env [--sdk PATH_TO_SDK]
```

## Running from source on Linux / macOS

> Scope: **Windows stays first-class; running from source on Linux is supported**
> (issue #26, first milestone). The released exe is still Windows-only; the macOS port runs
> the full test suite and the .app build on GitHub macOS runners (2026-12-05), but real-hardware
> launch and notarisation are **still unverified**. Do not read this
> section as "supports every platform".

On Linux / WSL Ubuntu, install dependencies and run `python cli.py ...` exactly as in
"Running" above. What this batch changed so that it actually works:

1. **Unified SDK launcher resolution** (`rtools/sdk.py`): both `renpy.exe` (Windows)
   and `renpy.sh` (Linux/macOS) are recognised, with a platform-dependent candidate
   order (exe first on Windows, sh first on POSIX) so Windows behaviour is unchanged.
   lint, distribute, android_build and APK remap all go through this one entry
   point instead of each building its own path; a non-executable `renpy.sh`
   produces an explicit `chmod +x <path>` hint instead of a vague "SDK not found".
2. **POSIX-aware local path validation in the Web layer** (`web/app.py::_local_path`):
   the old code only checked for a drive letter, so on Linux **every** absolute path
   was rejected (all file endpoints effectively dead). The POSIX branch now treats
   `/` as the root; relative paths / NUL / network paths are still rejected, with the
   same safety semantics as the Windows branch.
3. **Cross-platform "open artifact folder"** (`/api/reveal`): macOS uses
   `open -R` (reveal and select) / `open`; Linux picks nautilus / dolphin / thunar by
   desktop environment, then falls back to `xdg-open` / `gio open`. Without
   `DISPLAY` / `WAYLAND_DISPLAY` it **fails explicitly** instead of pretending to
   succeed. The wording follows the platform: Explorer / Finder / file manager.
4. **tar-family archives** (`rtools/archives.py`): `.tar` / `.tar.bz2` / `.tbz2` /
   `.tar.gz` / `.tgz` / `.tar.xz` (the official Linux release package defaults to
   `.tar.bz2`). Extraction treats archive contents as untrusted: absolute paths and
   `..` escapes are rejected, device files / FIFOs are never created, and symlinks /
   hardlinks are materialised as regular files (no links are created). Unix exec bits
   survive (a 0755 launcher round-trips as 0755), as do empty directories.
   **The repacked output keeps the input format.**
   **zip keeps exec bits too (issue #41)**: extraction restores the mode from the
   high 16 bits of `external_attr` (only for `create_system=3` Unix entries, with
   setuid/setgid/sticky stripped and only bits inside the `0o755` set applied), and
   repacking writes the same bits back; normalisation is **shared** with the tar path
   rather than duplicated. **On Windows nothing is restored or written** (repacking
   stays at 0644), so Windows behaviour is unchanged.
5. **POSIX process-group termination** (`rtools/procutil.py`): external tools are
   started in their own session; on timeout/cancel the whole process group gets
   SIGTERM, then SIGKILL after a grace period, so grandchild processes such as
   `renpy.sh`→python and `gradle`→java no longer survive and keep holding pipes and
   files. Windows still uses `taskkill /T`, unchanged.
6. **POSIX Android toolchain discovery** (`rtools/apk.py`): `zipalign` / `apksigner`
   without a suffix are recognised inside build-tools (previously only `.exe` /
   `.bat`), and `keytool` is also looked up under `/usr/lib/jvm` and similar JDK
   install locations.
7. **New Ubuntu CI** (`.github/workflows/ci-linux.yml`): a Python 3.12 + 3.13 matrix
   running `pip check` / ruff / the full pytest suite / a CLI smoke test / a headless
   Web start (no DISPLAY, which is exactly the "starts without a graphical session"
   acceptance item).

Verification: `tests/test_posix_support.py` and `tests/test_archives_tar.py` were
added; both Windows and WSL Ubuntu pass (the count is whatever `pytest tests -q`
actually collects). Note: if the local WSL has no node, the three `node --check`
frontend syntax gates skip and the "unregistered external skip" guard in
`tests/conftest.py` ends the session with exit code 1 — that is not a test
failure; the `passed / failed` counts are the real signal.

**Known limits (do not overstate)**

- **macOS binaries / signing and notarisation, and Linux AppImage / executable-package
  distribution are not done**; the issue lists them as later milestones. The only real
  distribution form is still the Windows exe. Since 2026-12-05 the full test suite and
  the .app build run on GitHub macOS runners (CI (macOS) and Release (macOS) both green;
  artefacts are uploaded as build artefacts only, never published). Real-hardware
  launch and notarisation remain unverified.
- **Packaging (`full` / `package`) on Linux has been smoke-tested**: the official
  SDK produced a tar.bz2 from `package --platforms linux` in two environments —
  Ubuntu 24.04 / aarch64 under proot (official ARM64 SDK 8.6.1) and WSL Ubuntu
  24.04.5 / x86_64 (official x86_64 SDK 8.6.1, where lint and `--version` were
  checked too). The issue reporter then confirmed the built package **starts and
  reaches the main loop** on aarch64 (SDK's own `renpy` launcher with
  `SDL_VIDEODRIVER=dummy`); this tool has not re-run that launch check. No physical
  machine or macOS host was tested; Windows/Android packaging remains untested, as
  do macOS signing/notarisation and Linux AppImage distribution.
- **One known self-inflicted cause of a Linux package that will not start**: if the
  project never sets `build.name`, the official output's `.sh` has no name and the
  lib directory has no matching launcher, so it reports "not found / may not support
  this platform". That is not a Ren'Py bug (it is the default behaviour; setting only
  `config.name` is not enough — `build.name` is what matters). A pre-package hint
  was added.
- **The Web GUI starts and its API works without a desktop**, but with no graphical
  session the open-folder / reveal button returns an explicit failure message. That is
  by design, not a defect.

## Command reference

| Command | Purpose | Example |
|---|---|---|
| `env` | Environment check | `python cli.py env` |
| `analyze` | Read-only analysis report (.apk auto pre-analysis; archives treated as built games) | `python cli.py analyze <path or .apk>` |
| `optimize` | Slim/optimize assets | `python cli.py optimize <path or .tar.bz2/.tgz/...> --preset balanced` |
| `full` | Optimize + SDK packaging | `python cli.py full <project> --platforms pc,mac` |
| `package` | Package only (needs SDK) | `python cli.py package <project> --platforms pc` |
| `slimapk` | APK slim + re-sign | `python cli.py slimapk <apk> --remap --gen-key` |
| `slimfont` | Standalone font subsetting | `python cli.py slimfont <font> <text sources...>` |
| `rpa` | RPA Explorer (inspect/extract/pack/dedup) | `python cli.py rpa inspect <archive.rpa>` |
| `history` | View / clear local task history | `python cli.py history --limit 20` |

Notes:

- `--mode` is optional: auto-detected as `project` when `game/*.rpy` sources
  exist, otherwise `dist` (built game). `--mode` exists only on `analyze` /
  `optimize`; `analyze` additionally accepts `apk`; `full` has no such flag
  (project-only, no archive input). `optimize --mode project` means
  **optimize only, no packaging** (no SDK needed); use `full` or `package`
  when you want build output.
- `analyze` auto-detects `.apk` (or pass `--mode apk` explicitly): read-only
  pre-analysis that only reads the ZIP entry table — no unpacking, no work
  directory, no changes to the original package. `report.mode` is `apk` and a
  top-level `apk` summary carries `apk_size` / `total_entries` /
  `optimizable` / `size` / `script_count` / `signed` / `est_saving` /
  `est_saving_remap` / `remap_gain` / `has_renpy_layout`. Passing
  `--mode apk` for a non-APK path fails immediately.
- zip/7z/RAR archives are accepted directly and are always treated as a built
  game (`dist`); the tar family is accepted too: `.tar` / `.tar.bz2` / `.tbz2` /
  `.tar.gz` / `.tgz` / `.tar.xz` (the official Linux release package defaults to
  `.tar.bz2`). Passing `--mode project` explicitly only triggers a warning while
  the run still uses `dist`. Add `--password` if protected (tar has no encryption,
  so the flag is meaningless for it). The repacked output **keeps the input
  format**: zip in, zip out; `.tar.bz2` in, `.tar.bz2` out.
- `--platforms` is validated as non-empty: `full` / `package` fail before SDK
  lookup, work-directory creation or optimization when the platform list is
  empty or contains unknown names (valid: `pc` / `win` / `linux` / `mac` /
  `android`).
- Presets: `conservative` (default, quality-first) / `balanced` / `aggressive`.
- Font slimming runs automatically in "multilingual bundle" mode (no flag needed):
  text is bucketed by translation language; inline-tag fonts keep exactly the characters
  they display; fonts referenced by only some languages are narrowed to the languages
  they serve; anything uncertain falls back to the full charset. Missing-glyph warnings
  are checked against each font's effective charset (fewer false alarms). `.rpy` string
  escapes such as `\uXXXX` / `\UXXXXXXXX` are decoded with Python semantics so icon code
  points enter the charset. Icon/symbol fonts (many private-use/compatibility-ideograph
  glyphs, or referenced mainly through a displayable `font` attribute while covering almost
  none of the game text) are preserved in full and not subsetted by default; use
  `--no-font-subset` globally or exclude them per font in `renpyslim.toml`. The result's
  `font_glyph_audit` records before/after total, icon and private-use glyph counts, and
  warnings are emitted when PUA code points are dropped or retained glyphs collapse.
  See the `languages` / `font_usage` fields of analyze results for the language list and
  per-font reference counts.
- Experimental flags (all off by default; get user consent first): `--png-quant`
  (lossy PNG quantization), `--videos` (video re-encode), `--av1` (AV1 video,
  Ren'Py 8.0+ only), `--remap` (runtime remap injection for dists),
  `--decompile` (decompile rpyc to unlock format conversion on source-less games),
  `--lint-fix` (project mode: when lint fails, roll back the implicated asset
  changes and re-run, up to 3 rounds; skipped when modifying originals in place).
- `--remap` has two hard edges (hit for real on 2026-12-10 — not a bug report):
  ① the originals are **deleted** after conversion, so deleting the injected
  `rtools_remap.rpy` only reverts the references, not the files; roll back with the
  backup archive or a fresh run on the original build. ② if the game has **its own code
  reading image bytes** (parsing a header for the size, decoding pixels itself), the
  engine will display the new format but that code will not understand it ⇒ the game
  fails on boot (real case: 《青芽季遇》`bgfit.rpy::_bg_size`).
  ③ **savings depend on the quality preset**: at the conservative preset (q95) the WebP
  often ends up larger than the original, so it is skipped; real savings need balanced or
  aggressive. The run result states how many images came out bigger.
  **Boot the result once after any format conversion** — the tool cannot judge this for you.
- `--max-image-dim N` (experimental, default 0 = off): caps the image long edge at N px.
  It only shrinks, never upscales; `gui/`, sprite sheets with aspect >4:1 and multi-frame
  animations are exempt. Same-name rewrite, no reference edits, so **images inside .rpa
  are covered too** — the only lever that still gives double-digit percentages on
  commercial dists (KSRE, 2026-12-10: `1920` = 9.1%, `1280 + aggressive` = 26.3%).
- `--av1` is gated **fail-closed** (issue #42; one shared rule for project and
  dist mode): `game/script_version.txt` first; without that file the SDK version
  is used as the fallback (an explicit `--sdk` wins, then the configured or
  auto-detected SDK — project mode is packaged with exactly that one); when
  neither is available **AV1 is disabled**, the run falls back to the normal
  codec and a Chinese warning states why and how to lift it (write
  `game/script_version.txt`, or point `--sdk` at a 8.0+ SDK). `--av1` does not
  guarantee AV1 output — the resulting warning reports what actually took effect.
- Outputs go to `_rtools_work/` (intermediate) and `_rtools_output/`
  (analysis.json, changelog.json, validation.txt, final packages) next to the
  input; override with `--work-root` / `--output` (only `optimize` / `full`
  accept them; `analyze` does not).
  **Delivery shape follows the input**: an archive in gives the same archive
  format out; **a directory in gives a directory out**
  (`_rtools_output/<original-name>`; same-volume rename, no extra copy).
  The estimated saving in `analyze` is what the **default preset actually
  reaches** — dist mode does no format conversion, so the WebP-conversion
  upside only counts when the experimental remap switch is on.
- Disk-space pre-check: before copying the working copy, writing the in_place
  forced backup, and unpacking/rewriting an APK, the tool reserves the needed
  space plus a 10% margin. If space is insufficient it fails with a human
  message stating required vs available and what to do; if disk info cannot be
  read it only logs a warning and continues. `optimize` / `full` accept
  `--work-root` / `--output` to move work dirs to a roomier disk; `analyze` /
  `slimapk` do not, so clean up space or switch the target drive instead.
- Task history: tasks run in the web GUI and CLI task commands (analyze /
  optimize / full / package / slimapk / slimfont) are recorded in
  `~/.renpyslim/jobs.json` (override the directory with the `RENPYSLIM_HOME`
  environment variable), capped at 50 entries; `history` lists the latest 20
  by default. `python cli.py history [--limit 1..50] [--clear]` reads/clears
  the same store; query-only commands such as `env` / `history` are not
  recorded. Only summaries are kept (kind, status, timestamps, title, a
  few result fields and artifact paths), **never full logs** — but summaries
  can contain local paths, so review them before sharing files or screenshots.
  Liveness uses heartbeats (stale after 180 seconds) plus process checks; tasks
  left behind by a crashed tool are reported as "interrupted".
- Structured logs: Web job log entries carry optional `code` (stable
  snake_case key) and `params` (numbers/names) in addition to `stage` /
  `message`. The frontend translates by code into the eight UI languages;
  uncovered codes or warnings fall back to the original/legacy wording. The
  CLI stdout JSON contract is unchanged; stderr remains human-readable Chinese.

## Safety rules for agents

1. **Never mutate originals by default**: optimization runs on an automatic
   working copy. Do not pass `--in-place` without explicit user consent
   (it auto-backs-up, but remains high-risk).
2. **Analyze before optimizing**: show the user the report first.
3. Engine dirs (`renpy/`, `lib/`, `assets/x-renpy/`) are auto-protected —
   do not touch them yourself either.
4. `--delete-unreferenced` / `--quarantine-unused` move possibly-unused files
   and are off by default; get user consent first (Ren'Py auto-loads images
   by filename, so "no reference found" does not mean unused).
5. `slimapk --gen-key` creates a new signing identity (players must reinstall);
   warn the user before using it.
6. Never expose the local web service (127.0.0.1) to any network.
7. **Write endpoints of the local service require a session token** (since 2026-12-05):
   `main.py` mints one when it starts the GUI and hands it to the browser via
   `?t=...`; the frontend stores it in sessionStorage, strips it from the address bar,
   and sends `X-RenPySlim-Token` on every write. Only **writes** (POST/PUT/PATCH/DELETE)
   are checked — GET never needs a token, so read-only probes such as
   `curl 127.0.0.1:PORT/api/env` and the CI / release smoke tests are unaffected.
   Whether a token is required is reported by `GET /api/env` (`token_required`),
   so a page without one can say so. Running bare `uvicorn web.app:app` (or without
   `RENPYSLIM_TOKEN`) still skips the check
   (the old behaviour). Automation that must call a write endpoint should either set
   `RENPYSLIM_TOKEN` and send the same value, or just use the headless CLI
   (preferred — agents should not drive the GUI anyway).

## Modifying this repository's code

Routing guide for changing RenPySlim's own source (not game assets);
commands mirror `.github/workflows/ci.yml` verbatim:

- Dependency graph check: `python -m pip check`
- Regression tests: `python -m pytest tests -q`
- Static check (real errors only, vendor excluded):
  `ruff check --select F,E9 --exclude rtools/vendor rtools web cli.py main.py tests`
- Touching dependencies (`requirements*.txt`) means completing the four steps in
  docs/CONTRIBUTING.md: raise the floor → regenerate `requirements-lock.txt` per the
  recipe in its header → rerun `python -m pytest tests -q` (incl. the test_deps_lock
  guards) → sync THIRD_PARTY_NOTICES and STATUS. A floor is "the lowest version free
  of known CVEs and verified locally" (rationale in the requirements.txt header);
  exe builds are frozen against the lock (`-r` in release.yml; the lock carries
  sha256 so pip enters `--require-hashes`), while CI installs latest as an early
  warning.
- Security red lines & architecture constraints: see [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md)
- PR checklist: see [docs/CONTRIBUTING.md](docs/CONTRIBUTING.md)

## Troubleshooting

| Symptom | Fix |
|---|---|
| Startup reports missing dependencies | The tool self-checks and names the missing packages; run `pip install -r requirements.txt` first (add `-r requirements-dev.txt` for code work; exe builds never hit this) |
| `找不到 Ren'Py SDK` | Pass `--sdk <dir>` or run `env` first |
| Archive won't extract | Check whether `--password` is needed; for RAR, ensure an unrar-compatible tool is installed and follow the error prompt; tar has no encryption |
| `renpy.sh is not executable` | Run `chmod +x <sdk>/renpy.sh` as the message says (SDKs copied from a Windows disk or a backup often lose the exec bit) |
| Audio unchanged / reports no libvorbis encoder | Ensure FFmpeg is on PATH (visible in `env`); the Homebrew ffmpeg build on macOS ships without libvorbis, so OGG work fails with an explicit message — use a build that has it |
| `磁盘空间不足` / "not enough disk space" | The pre-check reports required vs available; clean that disk, or pass `--work-root` / `--output` pointing at a roomier disk and retry (only `optimize` / `full` accept them; for `analyze` / `slimapk`, clean up or switch drives) |
| Garbled Chinese in JSON | Terminal encoding issue only; stdout is UTF-8 |
| `test_deps_lock` failures | requirements-lock.txt drifted from the two manifests, or a version fell back to one with known CVEs; upgrade to verified versions, then regenerate the lock per its header recipe |
| Failure JSON whose error starts with `意外错误` ("unexpected error") | The full stack trace is auto-dumped to `.renpyslim/crashes/` in the home directory; the `[crash]` stderr line and the error text name the dump file — open it to diagnose |
