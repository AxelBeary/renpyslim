# 贡献指南 / Contributing

欢迎提交 issue 和 PR！本项目按 **AGPL-3.0** 发布，提交贡献即表示
同意你的贡献以同一协议并入。

## 开发环境 / Setup

```
python -m venv .venv
.venv\Scripts\pip install -r requirements.txt -r requirements-dev.txt pyinstaller
python main.py            # 启动图形界面（开发模式）
```

源码运行需 **Python 3.11+**（由依赖下限决定；发布的 exe 自带解释器）。

外部依赖（可选，按功能需要）：Ren'Py SDK、FFmpeg、Java/JDK，
详见 README「环境要求」。

## 动手之前 / Before you code

1. 先读 [docs/ARCHITECTURE.md](ARCHITECTURE.md)——里面有**安全红线**
   （工作副本、没变小不替换、引用门控、引擎目录保护、磁盘预检等），
   任何改动不得违反。
2. 新需求先落进 [docs/BACKLOG.md](BACKLOG.md) 再动代码。
3. 界面改动遵守 [web/static](../web/static) 的零构建三件套：
   `index.html`（结构）/ `styles.css`（样式）/ `i18n.js`（八语字典与日志句式）/
   `app.js`（业务逻辑）。不引外部 CSS/JS、不加载网络资源、不引入打包器；
   新增文案必须八语齐全（I18N 的 zh/en/ru/es/pt/tr/de/fr 字典，缺一会被测试拦下）。

## 工作区卫生 / Workspace hygiene

- 本地中间产物一律不入库（`.gitignore` 已覆盖）：`build/`、`dist/`、`_tmp/`、
  `__pycache__/`、`*.egg-info/`、`.pytest_cache/`、`.ruff_cache/`。它们都是可再生的
  构建/测试残留，不需要留在工作区。
- 验证用的临时 worktree 放系统临时目录（如 `%TEMP%/rps-verify`），验证完即清理：
  目录还在用 `git worktree remove <path>`，目录已不在时用 `git worktree prune`。
  仓库根 `git worktree list` 应只剩主工作树，旧 worktree 的元数据要随清。
- 清理走系统回收站（可恢复），不用 `rm -rf`；递归清理前先枚举符号链接 / junction，
  避免镜像式删除顺着链接波及别处的数据。

## 依赖更新 / Dependency updates

口径（2026-10-13 起）：**下限 = 首个无已知 CVE 且实测通过的版本**。不再追求“越宽容越好”：
`>=` 下限写得太旧，等于允许旧 Python 环境装上有洞的版本，而这类洞
Dependabot 看不见（它只评估实际解析出的版本）。分工：

- `requirements.txt` / `requirements-dev.txt`：人工抬下限（安全告警与发版周期驱动）
- `requirements-lock.txt`：逐条精确 pin（含传递依赖与 PyInstaller）**并带每个
  制品的 sha256**；`release.yml`（Windows，发版产物）以 `-r` 整份安装它
  （pip 见到 hash 会自动进 `--require-hashes`，装到被替换的包即失败）。
  **不能再用 `-c` 直接指向它**：约束文件里的 hash 同样会触发 hash 模式，与内联
  `pip install pyinstaller` 冲突，实测报 `all requirements must have their
  versions pinned with ==`。`release-macos.yml` 因此改为"从 lock 派生纯版本约束"
  （`-c _constraints.txt`）：这份 lock 在 Windows 上生成，缺 macOS 独有的
  pyobjc-*，而 pyobjc 只发 macOS wheel、进不了跨平台 hash 清单（2026-12-05 两次
  实测）。macOS 产物只作 upload-artifact 冒烟、**不进 Release**，这条前提由
  `tests/test_deps_lock.py` 守着。`ci.yml` 故意不锁，装最新版当预警
- `.github/dependabot.yml`：pip 生态 `open-pull-requests-limit: 0`，版本 bump PR 归零，
  安全更新 PR 不受此限照推（实测 `ignore` + `update-types` 压不住，别再加回去）

改依赖后四步（缺一不算改完）：

1. 升到目标版本并跑门禁（三条逐字同 ci.yml）：`python -m pytest tests -q` +
   `ruff check --select F,E9 --exclude rtools/vendor rtools web cli.py main.py tests`
   + `python -m pip check`
2. 重生成 lock：按 `requirements-lock.txt` 头部脚本办——`pip freeze` 出 name==version，
   再查 PyPI JSON 取该版本**全部制品**的 sha256，每个 pin 后跟 `--hash` 续行；
   **保留文件头部的 `#` 注释行**（别用 `-Encoding ascii`，中文注释会被压成问号）。
   顺手补回**只在别的平台才装**的传递依赖（目前是 macholib，见 lock 内注释），
   否则别的平台按清单安装时会因缺 pin 失败
3. 复跑 `python -m pytest tests -q`，确认 `tests/test_deps_lock.py` 五道守卫绿
4. 同步 `docs/THIRD_PARTY_NOTICES.md` 的对应表（运行时依赖表填“使用版本”列；
   构建/测试工具表只有协议与用途两栏，不填版本）与 `docs/STATUS.md`

## 提交要求 / PR checklist

- [ ] `python -m pytest tests -q` 全绿（测试数量以收集结果为准，不在文档写死），新功能须补回归测试
- [ ] 新增 API：用 fastapi `TestClient` 并以 127.0.0.1 作为 base_url 过本地防护；
      涉及任务历史的测试用 `RENPYSLIM_HOME` 夹具隔离，绝不写用户真实 `~/.renpyslim`
- [ ] 新增 CLI 命令/参数：补 stdout JSON 契约测试（成功 `ok: true`；
      参数错误同样是 `ok: false` JSON + 退出码 1）
- [ ] 新增进度日志：给 `p.emit` 补稳定 snake_case `code` 与 `params`，
      同步 `tests/test_log_codes.py` 的核心清单；前端翻译层未覆盖时允许回退原文
- [ ] 动过依赖（requirements*.txt）：按上面「依赖更新」四步走完，lock 与清单同步提交
- [ ] 涉及文件读写的新代码：路径来自压缩包/封包条目时必须过 `utils.safe_join`
- [ ] 破坏性操作：先备份/副本、可反悔、产出修改清单；空间预检不许绕过
- [ ] 界面改动：中/英 × 亮/暗四组合自查；装了 Node 时跑
      `node --check web/static/i18n.js` 与 `node --check web/static/app.js`（未装可跳过）
- [ ] 提交信息风格参照现有历史（`feat(模块): 摘要; N tests green`）

<a id="extended"></a>

## 扩展检查

Linux 3.13 在单独的步骤安装仅用于 CI 的工具，不打入 Windows 可执行文件。
在已安装开发依赖的独立虚拟环境中可以复跑以下命令。

```
python -m pip install hypothesis==6.179.0 playwright==1.66.1 pyright==1.1.414
python -m playwright install --only-shell chromium
python -m pyright rtools/remap.py rtools/config.py rtools/models.py rtools/report_html.py rtools/ci_gate.py
python -m pytest -q tests/extended_checks.py
```

可用 `RENPYSLIM_TEST_CHROMIUM` 指向本地已有的 Chromium 可执行文件。
浏览器只打开无头 CLI 生成的离线报告。扩展检查显式收集，缺少工具时会失败。

## 翻译指南 / Translation guide

想添加新语言（比如 ja/ko），四步：

1. **界面字典**：在 [web/static/i18n.js](../web/static/i18n.js) 的 `I18N`
   里新增一本字典（照 zh 的键集逐键翻译；`tests/test_i18n.py` 会强制
   八本字典键集一致，缺键立刻红）。
2. **登记语言**：同文件的 `LANGS` 注册表加一行（语言选择器选项由它生成），
   并把新语言码加进 `tests/test_i18n.py` 的 `LANGS` 常量。
3. **日志模板**：`i18n.js` 的 `LOG_PATTERNS` 里每条模式补该语言的模板
   （缺省会回退英文/原文，不影响运行）；新增结构化日志 code 时同步前端翻译层。
4. **文档**：新增 `docs/README.<语言码>.md`（参照 docs/README.en.md 结构），并把
   各 README 顶部的语言行与 README.md 的「多语言支持」表格补上新条目。

## 版本与发布 / Versioning

版本号事实源在 `rtools/__init__.py` 的 `__version__`，经 `/api/env`
与 `cli --version` 暴露；发 Release 时同步更新 docs/STATUS.md。
