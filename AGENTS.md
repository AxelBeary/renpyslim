# AGENTS.md — AI 助手 / 自动化脚本使用指引

> 本文件只写 AI 编码助手与自动化脚本动手前必须知道的契约。用法、选项、字体策略与历史记录见 [README.md](README.md)、[docs/STATUS.md](docs/STATUS.md)、[docs/ARCHITECTURE.md](docs/ARCHITECTURE.md)。
>
> **维护约定：** 中文版是唯一完整契约；下方 English 是简版入口摘要，只同步关键契约与链接，细节以中文版和上述文档为准。

## 关键事实（先读这个）

- **平台**：Windows 是一等公民，发布形态只有 Windows exe；Linux 可源码运行；macOS 暂停自动测试与试构建，仅保留手动入口。真机与签名公证尚未验证。
- **入口**：图形界面（本地网页 127.0.0.1）与无头 CLI。**Agent 一律用无头 CLI**（`python cli.py ...` 或发行版 exe），不操作图形界面。
- **自动化优先用 `RenPySlim-cli.exe`**（控制台子系统）；窗口版 `RenPySlim.exe` 没有自己的控制台，在 ConPTY/管道里可能完全看不到输出，只作兜底。
- **参数错误退出码不同**：`RenPySlim.exe` 由 `main.py` 路由层拦未知选项（stderr 提示，退出码 **2**）；`RenPySlim-cli.exe` 按 argparse 向 stdout 输出 `{"ok": false, "error": ...}`，退出码 **1**。判断参数用错优先看 `ok` 字段。
- **输出契约**：结果 JSON 走 stdout，过程日志走 stderr（stderr 永远不是 JSON）。所有结果顶层有 `"ok": true/false`，失败带 `"error"`。
- **中断契约**：Ctrl+C 也走 JSON：`{"ok": false, "error": "用户已中断", "interrupted": true, "kind": ..., "command": ...}`，退出码 **130**；子进程与临时目录照常清理。
- **维护者账号**：GitHub `@Mistwhisker` 是维护者 `@AxelBeary` 的小号，二者是同一个人；提交说明、变更记录与发版说明按同一维护者处理，不必单独点名 `@Mistwhisker`。

## 运行

```
pip install -r requirements.txt
pip install -r requirements-dev.txt   # 改代码时再装（pytest/ruff/httpx2/packaging）
python cli.py env [--sdk SDK路径]      # 先体检；SDK/FFmpeg/Java 可选，缺了对应功能自动跳过
python cli.py <命令> <参数>            # 源码运行需 Python 3.11+
```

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

- `--mode` 可省略：有 `game/*.rpy` 判 `project`，否则 `dist`；压缩包一律按 `dist` 并跟随输入格式回包，目录输入回目录。
- `analyze` 支持 CI 闸门与摘要：`--max-total-mb <MB>`、`--fail-on-missing-glyphs`、`--fail-on-case-mismatch`（后两项仅 `project` 执行，`dist`/`apk` 标 `skipped`）、`--markdown-summary <PATH>`；闸门未通过时退出码 **1**，stdout JSON 带 `ok: false`、`gate_failed: true`、`gate` 与完整报告。
- 选项详情、三档预设、字体瘦身策略、输出目录、任务历史与结构化日志见 [README.md](README.md) 与 `python cli.py <命令> --help`。

## Agent 必须遵守的安全规则

1. **默认不动原件**：除用户明确要求外不要加 `--in-place`（会强制备份，但仍是高危操作）；`--delete-unreferenced` / `--quarantine-unused` 默认不开，开启前必须征得用户同意。
2. **先 analyze 后 optimize**：先给用户看分析报告，再执行修改类命令。
3. 引擎目录 `renpy/`、`lib/`、`assets/x-renpy/` 不碰（工具自动保护，agent 自己也不要动）。
4. `slimapk --gen-key` 会换新签名身份（玩家需卸载重装），先说明后果。
5. 实验性开关（`--png-quant` / `--videos` / `--av1` / `--remap` / `--decompile` / `--lint-fix`）默认全关，开启前必须征得用户同意；`--remap` 转换会替换原图，删注入脚本无法还原，须保留原始成品或备份并提醒试启动。
6. 本地网页服务只在 127.0.0.1，不得暴露到网络；写接口（POST/PUT/PATCH/DELETE）需要会话令牌（`RENPYSLIM_TOKEN` / `X-RenPySlim-Token` 头），GET 不需要；自动化优先走无头 CLI。

## 改本仓库代码

- 门禁：`python -m pip check`；`python -m pytest tests -q`；`ruff check --select F,E9 --exclude rtools/vendor rtools web cli.py main.py tests`。
- 动依赖（`requirements*.txt`）：按 [docs/CONTRIBUTING.md](docs/CONTRIBUTING.md)「依赖更新」四步走（抬下限 → 按头部口径重生成 `requirements-lock.txt` → 全量 pytest → 同步 THIRD_PARTY_NOTICES 与 STATUS）；下限口径见 `requirements.txt` 头注释。
- 权威文档：[docs/ARCHITECTURE.md](docs/ARCHITECTURE.md)（架构与安全红线）、[docs/CONTRIBUTING.md](docs/CONTRIBUTING.md)（PR 清单）、[docs/STATUS.md](docs/STATUS.md)（当前版本与发版记录）、[docs/BACKLOG.md](docs/BACKLOG.md)（需求与待办）。

## 常见报错

| 现象 | 处理 |
|---|---|
| 从源码启动提示缺依赖 | 先 `pip install -r requirements.txt`；改代码再装 `requirements-dev.txt`；exe 版不会遇到 |
| `找不到 Ren'Py SDK` | 用 `--sdk <目录>` 指定，或先跑 `python cli.py env` |
| `磁盘空间不足` | 清理目标盘，或改 `--work-root` / `--output`（仅 `optimize` / `full` 支持；`analyze` / `slimapk` 不支持） |
| `test_deps_lock` 报红 | `requirements-lock.txt` 与两份清单脱节或版本回退；按 CONTRIBUTING 的依赖更新四步重生成并复跑全量测试 |
| `意外错误` 开头的失败 JSON | 完整堆栈已自动转储到家目录 `.renpyslim/crashes/`，按 stderr 的 `[crash]` 行给出的路径定位 |

---

# AGENTS.md — Agent quick contract (English)

> Concise English summary; the Chinese section above is the single full contract. User usage and options live in [README.md](README.md), release history in [docs/STATUS.md](docs/STATUS.md), architecture/red lines in [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md), and contribution rules in [docs/CONTRIBUTING.md](docs/CONTRIBUTING.md).

## Key facts

- **Platforms**: the only binary distribution is the Windows exe. Linux runs from source. Automatic macOS checks and trial builds are paused. Both workflows are manual only. Hardware launch and notarisation remain unverified.
- **Use the headless CLI only** (`python cli.py ...` or the released exe); never drive the GUI. Automation should prefer `RenPySlim-cli.exe`; `RenPySlim.exe` has no console and may print nothing in ConPTY/pipes.
- **Argument-error exit codes differ**: `RenPySlim.exe` rejects unknown options in the `main.py` router (stderr, exit **2**); `RenPySlim-cli.exe` reports argparse errors as `{"ok": false, "error": ...}` on stdout, exit **1**. Key off `ok`.
- **Output contract**: result JSON on stdout, progress logs on stderr (stderr is never JSON). Every result has top-level `ok`; failures include `error`.
- **Ctrl+C contract**: also JSON — `{"ok": false, "error": "用户已中断", "interrupted": true, ...}`, exit **130**; child processes and temp directories are cleaned up.
- **Maintainer accounts**: `@Mistwhisker` is an alt account of `@AxelBeary` (same person); treat them as one maintainer in commit messages, changelogs and release notes.

## Run

```
pip install -r requirements.txt
pip install -r requirements-dev.txt   # for code changes
python cli.py env [--sdk PATH]        # optional SDK/FFmpeg/Java; missing ones skip their features
python cli.py <command> <args>        # Python 3.11+ for source runs
```

Commands: `env`, `analyze`, `optimize`, `full`, `package`, `slimapk`, `slimfont`, `rpa`, `history` — see README or `python cli.py <command> --help` for options. `--mode` is auto-detected (`project` when `game/*.rpy` exists, otherwise `dist`); archives are always treated as `dist` and repacked in the input format; directory input returns a directory. `analyze` also supports CI gates (`--max-total-mb`, `--fail-on-missing-glyphs`, `--fail-on-case-mismatch`, `--markdown-summary`); failing gates exit **1** with `ok: false`, `gate_failed: true`, `gate`, and the full report.

## Safety rules

1. Never touch originals by default: do not pass `--in-place` without explicit user consent; `--delete-unreferenced` / `--quarantine-unused` also need consent.
2. Analyze before optimizing: show the user the report first.
3. Never touch engine dirs `renpy/`, `lib/`, `assets/x-renpy/`.
4. `slimapk --gen-key` creates a new signing identity (players must reinstall); warn first.
5. Experimental flags (`--png-quant`, `--videos`, `--av1`, `--remap`, `--decompile`, `--lint-fix`) are off by default and need user consent; `--remap` replaces images and deleting the injected script does not restore them — keep originals/backup and test boot.
6. Keep the local web service on 127.0.0.1 only; write endpoints (POST/PUT/PATCH/DELETE) need the session token (`RENPYSLIM_TOKEN` / `X-RenPySlim-Token` header), GET does not. Prefer the headless CLI.

## Repo gates (changing RenPySlim itself)

- `python -m pip check`
- `python -m pytest tests -q`
- `ruff check --select F,E9 --exclude rtools/vendor rtools web cli.py main.py tests`
- Dependency changes follow the four-step workflow in [docs/CONTRIBUTING.md](docs/CONTRIBUTING.md); architecture red lines: [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md); versions/releases: [docs/STATUS.md](docs/STATUS.md); backlog: [docs/BACKLOG.md](docs/BACKLOG.md).
