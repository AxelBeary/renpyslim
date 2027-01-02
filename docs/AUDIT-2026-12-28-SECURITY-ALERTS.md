# 2026-12-28 安全告警排查与处置

对象：推送 `e29f4f5` 后 GitHub 默认分支上的 3 条未关闭告警：Dependabot #48、
CodeQL #44、CodeQL #45。排查范围包括仓库源码、已安装依赖、上游修复状态和锁文件审计。

## 一、总览

| 告警 | 类型 | 严重度 | 处置 |
|---|---|---|---|
| Dependabot #48 | Pillow `GHSA-rr9w-vmjp-9cg9` / `CVE-2026-137940` | medium | 不可达路径已核实；Pillow 13.1.0 尚未发布，增加运行时过渡屏蔽并登记升级清理项；上游发布前告警保持打开 |
| CodeQL #44 | `py/stack-trace-exposure`，`web/app.py` | medium | 已修：卸载失败不再回传异常原文，只写服务端日志；响应改为固定文案 + 错误码；已加回归测试 |
| CodeQL #45 | `py/incomplete-url-substring-sanitization`，`tests/test_depinstall.py` | warning（测试代码） | 已修：改用 `urlsplit().hostname` 判断 |

## 二、Dependabot #48：Pillow ImageMath 硬件异常

- **告警内容**：`pillow<=13.0.0` 存在 `GHSA-rr9w-vmjp-9cg9`（CVE-2026-137940）。
  ImageMath 的整数除法/取模只防了除数为 0，没有防 `INT32_MIN / -1` 或
  `INT32_MIN % -1` 的 32 位溢出；x86 的 `idiv` 会触发 SIGFPE，直接终止进程。
  mode-I（有符号 32 位）图像可以来自精心构造的 TIFF。锁文件当前固定 `pillow==13.0.0`。
- **上游状态**：修复 PR python-pillow/Pillow#10641 于 2026-11-27 合并；公开安全公告
  标注修复版本 `13.1.0`。截至 2026-12-28，PyPI 最新仍是 13.0.0，暂无已发布修复版，
  Dependabot 的 `first_patched_version` 仍为空。
- **可达性排查**：
  - 仓库源码（`rtools/`、`web/` 等运行时）没有 `ImageMath` 导入或调用；
  - Pillow 自身内部也不调用 ImageMath（除它自己的模块定义外无引用）；
  - 已安装的所有其他第三方包没有 `ImageMath` 引用；
  - 本工具调用 Pillow 的位置只有 `Image.open` / `ImageChops`（`image_optimizer.py`、
    `rpa.py` 预览、`scanner.py` 尺寸探测）。
  结论：当前产品中没有可以把恶意 TIFF 变成该崩溃的代码路径，但不能据此声称 Pillow 包已修复。
- **落地处置**：新增 `rtools/pillow_guard.py`。Pillow < 13.1.0 时，在导入 PIL 的
  `image_optimizer.py`、`rpa.py` 预览和 `scanner.py` 图像尺寸探测处启用防护，屏蔽
  `ImageMath.lambda_eval` 与 `unsafe_eval`；Pillow >= 13.1.0 时自动失效。版本解析对
  预发布/未知格式按未修复处理（fail closed）。
- **测试**：新增 `tests/test_pillow_guard.py`（12 条）：版本门槛参数化（13.0.0、13.1.0、
  13.1.0.post1、rc/dev 等）、运行时源码不得出现 ImageMath 的守卫、子进程直接执行
  PoC 验证防护触发或修复版返回安全结果。另在 `tests/test_depinstall.py` 增加卸载错误
  不回传异常文本的回归测试。全量与逐文件结果见第四节。
- **仍存在的边界**：Pillow 13.1.0 发布前，Dependabot #48 仍会保持打开；本工具安装的是
  13.0.0 的包，只是把危险入口在本进程内封住。这不影响当前功能（不使用 ImageMath），
  但属于临时缓解，不是依赖层修复。
- **升级清单（13.1.0 发布后）**：
  1. `requirements.txt` 的 `pillow>=13.0.0` 抬到 `>=13.1.0`；
  2. 重新生成 `requirements-lock.txt`（全制品 sha256），复跑 `tests/test_deps_lock.py`；
  3. `tests/test_deps_lock.py` 的 `SECURITY_BASELINE["pillow"]` 抬到 13.1.0；
  4. 删除 `rtools/pillow_guard.py` 及三处调用、`tests/test_pillow_guard.py` 中针对过渡防护
     的断言，或至少确认 `install_pillow_guard()` 已恒为未启用；
  5. 更新 `THIRD_PARTY_NOTICES.md` 的 Pillow 版本段（如版本段需变）、本文件与 STATUS，
     推送后确认 Dependabot #48 变为 fixed。

## 三、两条 CodeQL 告警

### #44 `py/stack-trace-exposure`（`web/app.py:809`）

端点 `POST /api/env/uninstall` 的 `except DepInstallError` 分支原来把 `str(exc)` 直接作为
响应 `error` 返回；CodeQL 的数据流从第 894 行的 `exc` 指向 `_dep_error` 的 JSONResponse。
异常文本可能含本机路径和底层 OS 错误，不符合“异常只写日志、响应给受控文案”的基线。
修复：异常详情用 `_LOG.warning(..., exc_info=True)` 记录；响应固定为按受管产品名拼出的
中文失败文案，`error_code` 固定 `dep_uninstall_failed`，前端其他语言仍按已有模板翻译。
回归测试 `test_api_uninstall_error_hides_exception_detail` 断言响应不出现注入的路径/
Traceback，同时保留 `FFmpeg` 产品名和错误码。

### #45 `py/incomplete-url-substring-sanitization`（`tests/test_depinstall.py:580`）

下载回退测试里原用 `if "renpy.org" in req.full_url` 模拟 renpy.org 失败。虽然只在测试桩中，
CodeQL 仍按不安全 URL 子串判断报告。修复为
`urllib.parse.urlsplit(req.full_url).hostname == "www.renpy.org"`，语义更精确。

## 四、验证

- 全量 `python -m pytest tests -q`：**902 passed, 23 skipped, 1 warning, 0 failed**
  （收集 925 条，最终代码完整执行）。新增 13 条回归测试（Pillow 防护 12 条 + 卸载错误响应 1 条）。
- 定向 `tests/test_pillow_guard.py` + `tests/test_depinstall.py`：67 条通过。
- `ruff check --select F,E9 --exclude rtools/vendor rtools web cli.py main.py tests`：通过；
  `node --check`（app.js / i18n.js）、`node tests/ui_workflows.cjs`、`python -m pip check`：通过。
- 独立 `uvx pip-audit -r requirements-lock.txt --disable-pip --format columns`：
  只发现 1 条已知漏洞——pillow 13.0.0 / CVE-2026-137940；无其他已知漏洞，也无可用修复版本。
- 源码核对：运行时代码（`rtools` + `web`）无 `ImageMath` 调用；`import rtools.image_optimizer` 后
  `ImageMath.lambda_eval.__name__` 与 `unsafe_eval.__name__` 均为 `_blocked`。
- 验证日期：2026-12-28；PyPI 最新 Pillow = 13.0.0，GitHub 安全公告修复版本 = 13.1.0（尚未发布）。

## 五、告警状态

- CodeQL #44/#45：已修复并随 `5d08d35` 推送；2026-12-28 核对时 open 代码扫描告警为 0（已完成重扫关闭）。
- Dependabot #48：在 Pillow 13.1.0 发布并升级前保持 open；不要以“代码不可达”为由关闭，
  以免未来新增 ImageMath 调用时失去提醒。

## 六、2027-01-02 闭环：Pillow 13.1.0 升级与移除过渡防护

PyPI 于 2027-01-02 正式发布 `pillow==13.1.0`（含全部 84 个制品），修复
`GHSA-rr9w-vmjp-9cg9` / `CVE-2026-137940`。升级清单 5 项已全部完成：

1. `requirements.txt`：`pillow>=13.0.0` 抬到 `pillow>=13.1.0`，同步清理过渡防护备注；
2. `requirements-lock.txt`：仅替换 `pillow==13.0.0` 条目为 `pillow==13.1.0` 及全部
   84 个唯一制品 SHA-256（保留其余 44 个跨平台锁定包），`pip install --dry-run
   --ignore-installed --no-deps --require-hashes` 校验通过；
3. `tests/test_deps_lock.py`：`SECURITY_BASELINE["pillow"]` 抬到 `13.1.0`，并新增
   `test_pyproject_dependencies_meet_security_baseline()` 同步约束 `pyproject.toml`；
   `pyproject.toml` 的运行时与开发依赖下限已同步对齐；
4. 已删除 `rtools/pillow_guard.py` 及 `image_optimizer.py`、`scanner.py`、`rpa.py`
   中的三处调用；以 `tests/test_pillow_security.py` 替代 `tests/test_pillow_guard.py`，
   校验已安装版本 `>=13.1.0`、子进程执行 mode-I `INT32_MIN % -1` 与 `INT32_MIN / -1`
   不触发 SIGFPE、以及过渡模块已移除；
5. 已同步 `BACKLOG.md`、`SECURITY.md`、`ARCHITECTURE.md`、`THIRD_PARTY_NOTICES.md`
   与 `STATUS.md`；合入 `main` 后 Dependabot #48 将随锁定版本更新自动关闭。

**验证（Linux 独立 venv，Python 3.12.16，Pillow 13.1.0）**：

- `pytest tests -q`：**892 passed, 8 skipped, 1 warning, 0 failed**（72.74s，警告来自既有用例故意构造的重复 ZIP 条目）；
- `pip check`：`No broken requirements found.`；
- OSV 批量漏洞扫描（`requirements-lock.txt` 全部 45 个锁定包）：**0 个漏洞**；
- `ruff check --select F,E9`、`node --check`（`app.js` / `i18n.js`）、`node tests/ui_workflows.cjs` 全部通过；
- CLI 冒烟：`cli.py --version`（`renpyslim 0.23.1`）、`cli.py env`（`ok: true`）通过。
