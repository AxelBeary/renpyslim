"""Web 服务：FastAPI 应用，图形界面入口的后端。

任务在后台线程执行，前端通过轮询 /api/job/{id} 获取进度与日志。
"""
from __future__ import annotations

import logging
import os
import secrets
import shutil
import sys
import threading
import time
import traceback
import uuid
from collections import deque
from pathlib import Path
from typing import Optional

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from rtools import (analysis, apk, archives, depinstall, font_tool,
                    image_optimizer, jobstore, packager, pipeline, procutil,
                    rpa as rpa_mod, scanner, sdk as sdk_mod, toolpath)
from rtools.config import (CharsetOptions, OptimizeOptions, PRESETS,
                           DEFAULT_PRESET, default_options)
from rtools.models import Progress

STATIC_DIR = Path(__file__).parent / "static"
_LOG = logging.getLogger("renpyslim.web")


def _log_safe(value: object) -> str:
    """把用户可控值压成单行再写日志，防止换行伪造日志条目。"""
    return (str(value).replace("\r\n", " ")
            .replace("\n", " ").replace("\r", " "))

app = FastAPI(title="Ren'Py 工具箱")

# ---------------------------------------------------------------------------
# 本地专用防护：只认本机来源的请求
# ---------------------------------------------------------------------------
# 服务已绑定 127.0.0.1，但还要防“域名重绑定”类手法：恶意网页
# 让自己的域名解析到本机，借浏览器之手指挥本地服务。对策是
# 核对请求的“门牌号”：Host 不是本机地址、或 Origin 来自别的
# 网站，一律拒收。正常自用完全无感。
_ALLOWED_HOSTS = {"127.0.0.1", "localhost"}

# ---------------------------------------------------------------------------
# 会话令牌（2026-12-05）：堵住"同机其它进程随便调本地接口"
# ---------------------------------------------------------------------------
# Host / Origin / Sec-Fetch-Site 三道只挡得住**浏览器**发起的跨站请求；
# 同一台机器上的另一个进程（另一个用户的可执行文件、跑歪的脚本）直接
# `curl 127.0.0.1:52786/api/shutdown` 是拦不住的——Host 头它自己就能编。
# 令牌补的就是这个缺口。
#
# 设计取舍（每一条都是为了不弄坏现有用法）：
#  1. **只校验写操作**（POST/PUT/PATCH/DELETE）。GET 全是只读查询，
#     拦它们既无安全收益（拿不到改动能力），又会打断 CI/发版流水线里
#     的 `curl /api/env` 探活与浏览器地址栏直连。
#  2. 令牌由宿主进程生成，**经 URL 参数**交给浏览器（`/?t=...`），
#     前端读取后存进 sessionStorage，之后每次 api() 调用带上自定义头
#     `X-RenPySlim-Token`。不用 Cookie：Cookie 会被同机的其它进程
#     借浏览器之外的通道拿到，且要处理 SameSite/过期等一堆边界。
#  3. **未设令牌时不校验**（`RENPYSLIM_TOKEN` 为空 = 旧行为）。
#     这样 `uvicorn web.app:app` 裸跑、以及现有全部 TestClient 用例
#     都不用改；只有 main.py 真正拉起 GUI 时才启用。
#  4. 比较用 `secrets.compare_digest`，避免按字节短路泄漏时序。
_TOKEN_ENV = "RENPYSLIM_TOKEN"
_TOKEN_HEADER = "x-renpyslim-token"
_READ_ONLY_METHODS = {"GET", "HEAD", "OPTIONS"}


def _expected_token() -> str:
    """当前进程要求的令牌；空串表示不校验（测试/裸 uvicorn 的旧行为）。"""
    return os.environ.get(_TOKEN_ENV, "").strip()


def issue_token() -> str:
    """生成并登记本次会话的令牌（由 main.py 在启动 uvicorn 前调用）。"""
    import secrets
    tok = secrets.token_urlsafe(32)
    os.environ[_TOKEN_ENV] = tok
    return tok


@app.middleware("http")
async def guard_local_only(request: Request, call_next):
    host = request.headers.get("host", "").split(":")[0].lower()
    if host not in _ALLOWED_HOSTS:
        return JSONResponse({"ok": False, "error": "非本机请求，已拒绝"},
                            status_code=403)
    if request.method not in _READ_ONLY_METHODS:
        sfs = (request.headers.get("sec-fetch-site") or "").lower()
        if sfs == "cross-site":
            return JSONResponse({"ok": False, "error": "跨站写请求，已拒绝"},
                                status_code=403)
        # 会话令牌：只对写操作生效（见上方设计取舍第 1 条）
        expected = _expected_token()
        if expected:
            got = request.headers.get(_TOKEN_HEADER, "")
            if not secrets.compare_digest(got, expected):
                return JSONResponse(
                    {"ok": False, "error": "缺少或错误的会话令牌，已拒绝",
                     "need_token": True},
                    status_code=403)
    # Origin 头只要存在就必须能解析出本机主机名：空串、"null"、
    # 非法值一律拒绝（旧版解析不出主机就放行，可被绕过）。
    # 不全局强制 Origin：普通本机 GET（地址栏导航、资源请求）可以没有它；
    # /api/browse 这类特权动作另行核对 Fetch Metadata。
    if "origin" in request.headers:
        from urllib.parse import urlparse
        origin = request.headers.get("origin", "")
        origin_host = (urlparse(origin).hostname or "").lower()
        if origin_host not in _ALLOWED_HOSTS:
            return JSONResponse({"ok": False, "error": "非本机来源，已拒绝"},
                                status_code=403)
    return await call_next(request)

# 桌面环境的说法按平台给：Windows 叫资源管理器，macOS 叫访达，Linux 叫文件管理器。
# 前端只显示 error 文本，这里直接给对，避免 Linux 用户看到“资源管理器”。
_DESKTOP_NAME = ("资源管理器" if sys.platform == "win32"
                 else "访达" if sys.platform == "darwin" else "文件管理器")


# ---------------------------------------------------------------------------
# 请求路径校验
# ---------------------------------------------------------------------------
# 所有从 HTTP 请求进来的路径都先过 _local_path 再交给文件操作：
# realpath 折叠 ".." 后，再核对结果仍位于自身盘符根之下——保证“校验的路径”
# 与“真正使用的路径”是同一个，也满足 CodeQL 路径注入规则要求的净化形态。
def _local_path(raw: Optional[str], *, must_exist: bool,
                allow_network: bool = True
                ) -> tuple[Optional[Path], Optional[str]]:
    """校验并规范化请求里的路径；不合法时返回 (None, 给人看的提示)。

    v0.18.0（issue #26）：补 POSIX 分支。旧版靠 `os.path.splitdrive()` 取盘符
    再要求非空，这在 Linux/macOS 上必然为空，于是**所有** POSIX 绝对路径都被
    拒（"只接受本机绝对路径"），Web 的文件类接口在非 Windows 上等于全废。

    两条分支的安全语义保持一致，只是“根”的定义不同：
    - Windows：根 = 盘符 + 分隔符（"C:\\"），UNC/共享是盘符开头的 "\\\\"，照旧拒绝。
    - POSIX：根 = "/"；realpath 已折叠 ".."，校验收敛到同一个根之下即可。
    """
    text = (raw or "").strip()
    if len(text) >= 2 and ((text[0] == '"' and text[-1] == '"') or (text[0] == "'" and text[-1] == "'")):
        text = text[1:-1].strip()
    if not text:
        return None, "路径为空"
    if "\x00" in text:
        return None, "路径包含非法字符"
    if not allow_network and text.startswith(("\\\\", "//")):
        return None, "不支持网络/共享路径，只允许本机路径"
    if not os.path.isabs(text):
        return None, f"只接受绝对路径：{text}"
    resolved = os.path.realpath(text)
    # 两个平台各自定义"根"，但**必须共用下面同一条校验语句**收口：
    # CodeQL 的 py/path-injection 只认"realpath 之后跟一个 startswith(root)
    # 守卫"这一种形态。按平台各写一套 return（v0.18.0 初版就是那样）会让
    # 它认不出守卫，把整条链路重新报成注入——2026-11-26 的 7 条 high 警报
    # 就是行号移动导致旧基线失配、重新计入的结果。改守卫形态前先跑本地
    # CodeQL（口径见 docs/SECURITY.md「路径注入守卫」）。
    if os.name == "nt":
        drive, _ = os.path.splitdrive(resolved)
        if not drive:
            return None, f"只接受本机绝对路径：{text}"
        if not allow_network and drive.startswith(("\\\\", "//")):
            return None, "不支持网络/共享路径，只允许本机路径"
        root = drive + os.sep
    else:
        # POSIX：唯一合法根是 "/"。realpath 已折叠 ".."，校验收敛到同一个根
        # 之下即可；相对路径与畸形输入（含 NUL 已在上方拦截）在此被拒。
        if not resolved.startswith("/"):
            return None, f"只接受本机绝对路径：{text}"
        root = "/"
    if not resolved.startswith(root):
        return None, f"路径无法定位到所在磁盘：{text}"
    path = Path(resolved)
    if must_exist and not path.exists():
        return None, f"路径不存在：{text}"
    return path, None


# ---------------------------------------------------------------------------
# 任务管理
# ---------------------------------------------------------------------------

JOBS: dict[str, dict] = {}
JOBS_LOCK = threading.Lock()

# 任务队列（用户要求 2026-08-17）：重任务（瘦身/打包/APK/字体）同一时刻
# 只跑一个——并发会共用 _rtools_work/_rtools_output，固定名称的产物互相
# 覆盖，还抢 CPU/磁盘。后提交的任务自动排队，前一个结束自动接着跑；
# 只读分析不产出文件，不参与排队，随时可并发跑。
_JOB_TASKS: dict[str, callable] = {}   # 排队中任务的可执行体，开跑时弹出
_QUEUE: deque[str] = deque()           # 排队任务编号，先进先出
# 队列状态与 JOBS 状态必须按 _QUEUE_LOCK → JOBS_LOCK 的顺序获取。
# 可重入是为了调度临界区内的确定性取消探针同步调用取消接口时不自锁。
_QUEUE_LOCK = threading.RLock()
_RUNNING = {"id": None}                # 当前正在跑的重任务编号
_ENV_OP_LOCK = threading.RLock()       # 安装/新任务登记与卸载删除互斥，关闭 check-then-act 竞态

# 任务历史心跳：jobstore 靠“心跳时间 + 进程判活”识别遗留任务，
# 运行态默认 180 秒无心跳即判中断。服务端每 30 秒给所有 running/queued
# 任务刷一次心跳；测试可改间隔，也可直接调 _heartbeat_once 不启线程。
_HEARTBEAT_INTERVAL = 30.0
_HEARTBEAT_LOCK = threading.Lock()
_HEARTBEAT_STATE = {"thread": None}


def _heartbeat_once() -> list[str]:
    """给 JOBS 中所有运行/排队任务刷一次心跳；返回被刷新的任务编号。

    失败只记警告：历史心跳是旁路，绝不能影响任务本身。
    """
    with JOBS_LOCK:
        ids = [job["id"] for job in JOBS.values()
               if job["status"] in ("running", "queued")]
    for job_id in ids:
        try:
            jobstore.heartbeat(job_id)
        except Exception:
            _LOG.warning("任务心跳写入失败（%s），不影响任务执行",
                         job_id, exc_info=True)
    return ids


def _heartbeat_loop() -> None:
    while True:
        # 每轮重新读间隔，测试注入短间隔后无需重启线程
        time.sleep(max(0.01, float(_HEARTBEAT_INTERVAL)))
        try:
            _heartbeat_once()
        except Exception:
            _LOG.warning("任务心跳循环异常，已跳过本轮", exc_info=True)


def _ensure_heartbeat_thread() -> threading.Thread:
    """单例后台心跳线程：首次建任务时启动，之后复用。"""
    with _HEARTBEAT_LOCK:
        thread = _HEARTBEAT_STATE["thread"]
        if thread is None or not thread.is_alive():
            thread = threading.Thread(target=_heartbeat_loop,
                                      name="renpyslim-heartbeat", daemon=True)
            _HEARTBEAT_STATE["thread"] = thread
            thread.start()
        return thread


def _new_job(kind: str, title: str = "", meta: Optional[dict] = None) -> str:
    """创建内存任务并登记到磁盘历史；title 供“任务历史”列表展示。"""
    job_id = uuid.uuid4().hex[:8]
    with _ENV_OP_LOCK:
        with JOBS_LOCK:
            # 清理旧任务，防止长期运行时内存无限增长：
            # 超过 2 小时的直接丢，剩下的只保留最近 30 个
            # 审核修复（高-2）：超时清理必须跳过运行中的任务——
            # 旧版无状态检查，长任务跑超 2 小时后一建新任务就被删，
            # 线程收尾 KeyError、状态永久卡死、还写假崩溃转储；
            # 排队中的任务同样豁免，否则队首还没开跑就被清掉、永远无人唤醒
            now = time.time()
            for k in [k for k, v in JOBS.items()
                      if now - v["created"] > 7200
                      and v["status"] not in ("running", "queued")]:
                del JOBS[k]
            if len(JOBS) > 30:
                for k, _ in sorted(JOBS.items(), key=lambda kv: kv[1]["created"])[:-30]:
                    if JOBS[k]["status"] not in ("running", "queued"):
                        del JOBS[k]
            JOBS[job_id] = {
                "id": job_id, "kind": kind, "status": "running",
                "logs": [], "result": None, "error": None,
                "error_code": None, "error_params": {},
                "cancel": False,
                "created": time.time(),
                "meta": dict(meta) if isinstance(meta, dict) else {},
            }
    # 磁盘写入放在锁外：历史登记失败不影响任务本身
    try:
        jobstore.record_start(job_id, kind, title=title, pid=os.getpid())
    except Exception:
        _LOG.warning("登记任务历史失败（%s %s），任务继续执行",
                     kind, job_id, exc_info=True)
    _ensure_heartbeat_thread()
    return job_id


def _job_cancelled(job_id: str) -> bool:
    with JOBS_LOCK:
        job = JOBS.get(job_id)
        return bool(job and job["cancel"])


def _active_install_job(dep_id: str) -> Optional[str]:
    """同一个依赖已有运行/排队中的安装任务时返回其 job id。"""
    with JOBS_LOCK:
        for job_id, job in JOBS.items():
            if (job.get("kind") == "install"
                    and job.get("status") in ("running", "queued")
                    and (job.get("meta") or {}).get("dep") == dep_id):
                return job_id
    return None


def _active_dep_installs() -> dict[str, dict]:
    """给前端恢复连接用：正在跑/排队的安装任务，按依赖 id 索引。"""
    result: dict[str, dict] = {}
    with JOBS_LOCK:
        jobs = sorted(JOBS.items(), key=lambda kv: kv[1].get("created", 0))
        for job_id, job in jobs:
            status = job.get("status")
            if job.get("kind") != "install" or status not in ("running", "queued"):
                continue
            dep_id = (job.get("meta") or {}).get("dep")
            if dep_id in depinstall.INSTALLABLE_IDS and dep_id not in result:
                result[dep_id] = {"job": job_id, "status": status}
    return result


def _jobs_busy() -> bool:
    """是否有任务在跑/排队（含不排队的只读分析任务）。"""
    with _QUEUE_LOCK:
        if _RUNNING["id"] is not None or _QUEUE:
            return True
        with JOBS_LOCK:
            return any(job.get("status") in ("running", "queued")
                       for job in JOBS.values())


def _job_log(job_id: str, stage: str, message: str,
             code: Optional[str] = None,
             params: Optional[dict] = None) -> None:
    """记录一条任务日志；code/params 是给前端结构化翻译用的上下文。"""
    entry = {"t": time.time(), "stage": stage, "message": message}
    if code is not None:
        entry["code"] = code
    if params is not None:
        entry["params"] = params
    with JOBS_LOCK:
        job = JOBS.get(job_id)
        if job:
            job["logs"].append(entry)


def _job_progress(job_id: str) -> Progress:
    """任务进度回调：宽签名，把 code/params 一并下发给前端。"""
    return Progress(lambda s, m, code=None, params=None:
                    _job_log(job_id, s, m, code, params))


def _dispatch_job(job_id: str, fn) -> None:
    """提交任务：没有重任务在跑就立即开跑，否则排队等位。

    排队时把可执行体存进 _JOB_TASKS（不放 JOBS：任务字典要原样
    过 JSON 接口，callable 塞不进去）。
    busy 判断与 _RUNNING 占位在同一把 _QUEUE_LOCK 内原子完成，
    杜绝“两个提交都看到空闲、双双开跑”的竞态窗口。
    提交与真正开跑之间被取消的（库里还来不及排队/点火），直接落终态，
    既不入队也不执行。
    """
    canceled = False
    cancel_code = None
    with _QUEUE_LOCK:
        with JOBS_LOCK:
            job = JOBS.get(job_id)
            if job and (job["cancel"] or job["status"] == "canceled"):
                canceled = True
                job["status"] = "canceled"
                job["error"] = "用户已取消（任务尚未开始）。"
                if job.get("kind") == "install":
                    job["error_code"] = "dep_cancelled"
                    cancel_code = "dep_cancelled"
        if canceled:
            _JOB_TASKS.pop(job_id, None)
            try:
                _QUEUE.remove(job_id)
            except ValueError:
                pass
        else:
            busy = _RUNNING["id"] is not None
            if not busy:
                _RUNNING["id"] = job_id
                with JOBS_LOCK:
                    job = JOBS.get(job_id)
                    if job:
                        job["status"] = "running"
                _run_in_thread(job_id, fn)
                return
            with JOBS_LOCK:
                job = JOBS.get(job_id)
                if job:
                    job["status"] = "queued"
            _JOB_TASKS[job_id] = fn
            _QUEUE.append(job_id)
            return
    # 取消落终态：历史收尾在锁外，写盘失败不影响队列推进
    try:
        jobstore.record_finish(job_id, "canceled",
                              error="用户已取消（任务尚未开始）。",
                              error_code=cancel_code)
    except Exception:
        _LOG.warning("写入排队取消记录失败（%s）", _log_safe(job_id),
                     exc_info=True)
    _notify_job_done(job_id)


def _scheduler_loop():
    """后台调度：每轮只启动队首一个排队任务后立即结束本轮。

    下一个任务由当前任务收尾时 _notify_job_done 链式唤醒启动，
    保证任意时刻最多一个重任务在跑（旧版一轮循环弹出全部任务并
    全部点火，串行保证失效）。
    """
    with _QUEUE_LOCK:
        if _RUNNING["id"] is not None:
            return   # 已有任务在跑（可能是唤醒间隙新提交的），让位
        job_id = None
        fn = None
        while _QUEUE:
            cand = _QUEUE.popleft()
            with JOBS_LOCK:
                job = JOBS.get(cand)
                queued = bool(job and job["status"] == "queued")
            if not queued:
                _JOB_TASKS.pop(cand, None)   # 排队时被取消的，丢弃
                continue
            fn = _JOB_TASKS.pop(cand)
            # 出队后再次核对：取消可能已在同一临界区内把状态改成
            # canceled。只有 queued → running 这一步成功才点火，避免
            # 已取消任务仍执行并被 wrapper 的 done 覆盖。
            with JOBS_LOCK:
                job = JOBS.get(cand)
                if not job or job["status"] != "queued":
                    continue
                job["status"] = "running"
                _RUNNING["id"] = cand
                job_id = cand
                break
    if job_id is None:
        return
    _run_in_thread(job_id, fn)


def _notify_job_done(_job_id: str) -> None:
    """任务结束（含排队中途被取消）：有排队的就接着跑，否则收工。"""
    threading.Thread(target=_scheduler_loop, daemon=True).start()


def _run_in_thread(job_id: str, fn) -> None:
    def wrapper():
        # 审核修复（高-2）：kind 在任务还在时先捕获，后面不依赖
        # JOBS[job_id] 下标（任务字典可能被清理删掉）
        with JOBS_LOCK:
            job_entry = JOBS.get(job_id, {})
            kind = job_entry.get("kind", "job")
            job_meta = dict(job_entry.get("meta") or {})
        final = {"status": "done", "result": None, "error": None,
                 "error_code": None, "error_params": {}, "traceback": None}
        try:
            # 每个任务一个令牌：取消时只杀本任务的外部子进程，
            # 不会误伤并发只读分析里的 ffprobe（2026-11-27 交叉审计）。
            with procutil.task_scope() as scope:
                with JOBS_LOCK:
                    job_ref = JOBS.get(job_id)
                    if job_ref is not None:
                        job_ref["scope"] = scope
                try:
                    # 提交后、真正开跑前被取消的：不要再执行任务本体
                    if _job_cancelled(job_id):
                        raise pipeline.PipelineCancelled()
                    final["result"] = fn()
                finally:
                    with JOBS_LOCK:
                        job_ref = JOBS.get(job_id)
                        if job_ref is not None:
                            job_ref.pop("scope", None)
                # 取消发生在任务内部（例如打包阶段）：即使函数正常返回，
                # 也不把结果当成功交付。
                if _job_cancelled(job_id):
                    if kind == "install" and final["result"] is not None:
                        # 安装已经完成换入（取消是毫秒级窗口里的事）：按成功收尾，
                        # 不能把已装好的依赖报成“已取消”。
                        pass
                    else:
                        final["status"] = "canceled"
                        final["result"] = None
                        if kind == "install":
                            final["error"] = "用户已取消下载安装。"
                            final["error_code"] = "dep_cancelled"
                        else:
                            final["error"] = "用户已取消，已完成的部分成果保留在结果目录。"
        except pipeline.PipelineCancelled:
            final["status"] = "canceled"
            if kind == "install":
                final["error"] = "用户已取消下载安装。"
                final["error_code"] = "dep_cancelled"
            else:
                final["error"] = "用户已取消，已完成的部分成果保留在结果目录。"
        except scanner.ScanCancelled:
            final["status"] = "canceled"
            final["error"] = "用户已取消扫描。"
        except depinstall.DepInstallError as e:
            # 依赖下载的预期失败（网络/校验/磁盘/官方来源变化）只给人话说明，
            # 不写崩溃转储，避免把“网断了”记成工具崩溃。
            final["status"] = "error"
            final["error"] = str(e)
            final["error_code"] = e.code or "dep_generic"
            final["error_params"] = dict(e.params)
        except Exception as e:
            from rtools import crashdump
            dump = crashdump.write_crash(kind)
            final["status"] = "error"
            final["error"] = str(e) + (
                f"\n崩溃详情已存：{dump}" if dump else "")
            final["traceback"] = traceback.format_exc(limit=5)
        finally:
            # 审核修复：状态落终与 _RUNNING 清位在同一把 _QUEUE_LOCK 内
            # 原子完成，再链式唤醒调度——关闭旧版“状态已 done 但占位未清”
            # 窗口，杜绝两个重任务同时在跑
            with _QUEUE_LOCK:
                with JOBS_LOCK:
                    job = JOBS.get(job_id)
                    if job:
                        job["status"] = final["status"]
                        if final["result"] is not None:
                            job["result"] = final["result"]
                        if final["error"] is not None:
                            job["error"] = final["error"]
                        job["error_code"] = final["error_code"]
                        job["error_params"] = final["error_params"]
                        if final["traceback"]:
                            job["logs"].append(
                                {"t": time.time(), "stage": "error",
                                 "message": final["traceback"]})
                if _RUNNING["id"] == job_id:
                    _RUNNING["id"] = None
            # 历史收尾放在 JOBS/_QUEUE 锁外：写盘失败只记警告，
            # 不影响任务终态与队列推进
            try:
                jobstore.record_finish(
                    job_id, final["status"],
                    summary=_history_summary(kind, final["result"], meta=job_meta),
                    error=final["error"],
                    error_code=final["error_code"],
                    error_params=final["error_params"])
            except Exception:
                _LOG.warning("写入任务历史失败（%s），不影响任务结果",
                             job_id, exc_info=True)
            _notify_job_done(job_id)

    threading.Thread(target=wrapper, daemon=True).start()


def _options_from_dict(d: dict) -> OptimizeOptions:
    opts = default_options()
    opts.preset = d.get("preset") or DEFAULT_PRESET
    opts.do_images = d.get("do_images", True)
    opts.do_audio = d.get("do_audio", True)
    opts.do_fonts = d.get("do_fonts", True)
    opts.no_font_subset = bool(d.get("no_font_subset", False))
    opts.convert_png_webp = d.get("convert_png_webp", True)
    opts.in_place = d.get("in_place", False)
    opts.delete_unreferenced = d.get("delete_unreferenced", False)
    opts.quarantine_unused = d.get("quarantine_unused", False)
    opts.lint_fix = d.get("lint_fix") is True and not opts.in_place
    opts.png_quant = d.get("png_quant", False)
    opts.experimental_remap = d.get("experimental_remap", False)
    opts.experimental_av1 = d.get("experimental_av1", False)
    opts.experimental_decompile = d.get("experimental_decompile", False)
    opts.do_videos = d.get("do_videos", False)
    opts.max_image_dim = int(d.get("max_image_dim") or 0)
    opts.audio_codec = d.get("audio_codec") or "vorbis"
    opts.audio_channels = int(d.get("audio_channels") or 0)
    opts.archive_strategy = d.get("archive_strategy") or "single"
    opts.use_cache = d.get("use_cache", True)
    q_override = d.get("image_quality_override")
    if q_override is not None and str(q_override).strip() != "":
        try:
            opts.image_quality_override = max(1, min(100, int(q_override)))
        except (TypeError, ValueError, OverflowError):
            pass
    cs = CharsetOptions()
    csd = d.get("charset", {})
    cs.base_latin = csd.get("base_latin", True)
    cs.cjk_punct = csd.get("cjk_punct", True)
    cs.fullwidth = csd.get("fullwidth", False)
    cs.kana = csd.get("kana", False)
    cs.extra_chars = csd.get("extra_chars", "")
    opts.charset = cs
    return opts


def _clean_result(result: dict) -> dict:
    result = dict(result)
    result.pop("report_dict", None)
    for k in ("report", "changelog", "html_report"):
        if k in result and result[k] is not None:
            result[k] = str(result[k])
    return result


# 任务历史只留小字段：完整 report/changelog 可能几十 MB，绝不进历史。
_HISTORY_FIELDS = ("mode", "input_path", "preset", "max_image_dim",
                   "charset_size", "lint_ok",
                   "total_before_bytes", "saved_bytes", "working_dir",
                   "archive_output", "output", "destination", "changelog",
                   "charlist", "signed")
_HISTORY_APK_FIELDS = ("apk_size", "optimizable", "est_saving",
                       "est_saving_remap", "signed")


def _absorb_history(summary: dict, data: dict) -> None:
    """把一层结果里的摘要字段并进 summary（只收标量与小列表）。"""
    for key in _HISTORY_FIELDS:
        value = data.get(key)
        if isinstance(value, Path):
            value = str(value)
        if isinstance(value, str):
            # 只留路径/短文案；分析结果的 charlist 可能是超长字符集，不塞历史
            if not value or len(value) > 512:
                continue
            summary[key] = value
        elif isinstance(value, (bool, int, float)):
            summary[key] = value
    validation = data.get("validation")
    if isinstance(validation, dict) and validation.get("ran"):
        summary["lint_ok"] = bool(validation.get("ok"))
    changes = data.get("changes")
    if isinstance(changes, (list, tuple, set, frozenset)):
        summary["changes"] = len(changes)
    elif isinstance(changes, int) and not isinstance(changes, bool):
        summary["changes"] = changes
    built = data.get("built")
    if isinstance(built, (list, tuple)):
        summary["built"] = [str(item) for item in built]
    errors = data.get("errors")
    if isinstance(errors, (list, tuple)):
        summary["errors"] = len(errors)


def _history_summary(kind: str, result, meta: Optional[dict] = None) -> dict:
    """从任务结果提取可 JSON 序列化的历史摘要（失败/取消只留元路径摘要）。"""
    del kind   # 目前所有任务共用同一套字段，保留参数便于将来分类型裁剪
    summary: dict = {}
    if isinstance(meta, dict):
        _absorb_history(summary, meta)
    if not isinstance(result, dict):
        return summary
    _absorb_history(summary, result)
    report = result.get("report")
    if isinstance(report, dict) and type(report.get("charset_size")) is int:
        summary["charset_size"] = report["charset_size"]
    # full 的结果是 {"optimize": ..., "package": ...}，摊平后取摘要
    for nested in ("optimize", "package"):
        child = result.get(nested)
        if isinstance(child, dict):
            _absorb_history(summary, child)
    apk_stats = result.get("apk")
    if isinstance(apk_stats, dict):
        for key in _HISTORY_APK_FIELDS:
            value = apk_stats.get(key)
            if isinstance(value, (bool, int, float)):
                summary[key] = value
    return summary


# ---------------------------------------------------------------------------
# 请求模型
# ---------------------------------------------------------------------------

class AnalyzeReq(BaseModel):
    path: str
    mode: str = "project"
    password: Optional[str] = None


class OptimizeReq(BaseModel):
    path: str
    mode: Optional[str] = None
    work_root: Optional[str] = None
    output: Optional[str] = None
    options: dict = {}
    password: Optional[str] = None


class PackageReq(BaseModel):
    path: str
    platforms: list[str] = ["pc"]
    destination: Optional[str] = None
    sdk: Optional[str] = None
    archive_rpa: bool = False
    archive_strategy: str = "single"


class FullReq(BaseModel):
    path: str
    platforms: list[str] = ["pc"]
    destination: Optional[str] = None
    sdk: Optional[str] = None
    options: dict = {}
    archive_rpa: bool = False
    archive_strategy: str = "single"


class FontSlimReq(BaseModel):
    font: str
    sources: list[str]
    charset: dict = {}


class RevealReq(BaseModel):
    path: str
    reveal: bool = False    # True：在资源管理器里选中该文件；False：打开所在目录


class SlimApkReq(BaseModel):
    path: str
    preset: str = DEFAULT_PRESET
    remap: bool = False          # 实验性：图转 WebP/音转 OGG + 注入重映射脚本
    gen_key: bool = False        # 自动生成新钥匙（小白推荐）
    keystore: Optional[str] = None
    ks_pass: Optional[str] = None
    key_alias: Optional[str] = None
    key_pass: Optional[str] = None
    new_key_password: Optional[str] = None
    max_image_dim: int = 0
    do_videos: bool = False
    png_quant: bool = False
    use_av1: bool = False
    no_font_subset: bool = False


class RpaInspectReq(BaseModel):
    path: str


class RpaPreviewReq(BaseModel):
    path: str
    entry: str


class RpaExtractReq(BaseModel):
    path: str
    dest: Optional[str] = None
    entries: Optional[list[str]] = None
    filter_glob: Optional[str] = None


class RpaPackReq(BaseModel):
    src: str
    dest: Optional[str] = None
    dedup: bool = True


class RpaDedupReq(BaseModel):
    path: str
    dest: Optional[str] = None


class ImagePreviewReq(BaseModel):
    path: str
    rpa_entry: Optional[str] = None
    quality: int = 85
    convert_webp: bool = False
    max_image_dim: int = 0
    png_quant: bool = False


class DepReq(BaseModel):
    id: str


class DepInstallReq(BaseModel):
    id: str
    disclaimer_ack: bool = False


# ---------------------------------------------------------------------------
# 接口
# ---------------------------------------------------------------------------

@app.get("/api/env")
def api_env():
    import rtools
    env_info = dict(packager.check_environment())
    env_info["sevenzip"] = bool(archives.find_7zip())
    env_info["managed"] = depinstall.managed_flags(env_info.get("sdk_path"))
    return {"ok": True, "version": rtools.__version__,
            "environment": env_info,
            # 一键下载项目只报 id（前端不负责拼下载地址）：Windows 才非空
            "installable": depinstall.installable_ids(),
            # 页面刷新/多标签时据此接回正在运行的安装任务，避免丢失进度
            "active_installs": _active_dep_installs(),
            "tools_dir": str(toolpath.managed_tools_dir()),
            # 是否需要会话令牌：前端据此判断"这个标签页有没有写权限"，
            # 只读环境（裸 uvicorn / 测试）为 False，行为与从前一致。
            "token_required": bool(_expected_token()),
            "presets": {k: v.label for k, v in PRESETS.items()}}


def _dep_error(message: str, status: int = 400, *, code: Optional[str] = None,
               params: Optional[dict] = None) -> JSONResponse:
    body: dict = {"ok": False, "error": message}
    if code:
        body["error_code"] = code
    if params:
        body["error_params"] = params
    return JSONResponse(body, status_code=status)


def _reset_dep_caches(dep_id: str) -> None:
    """依赖装/删完成后清进程内工具探测缓存（仅 FFmpeg 相关有缓存）。"""
    if dep_id != "ffmpeg":
        return
    try:
        from rtools import audio_optimizer
        # video_optimizer.encoder_available 与 audio_optimizer 共用同一编码器缓存
        audio_optimizer.clear_encoder_cache()
        scanner.clear_tool_cache()
    except Exception:  # noqa: BLE001 - 清缓存失败不该影响安装结果
        _LOG.warning("清理 FFmpeg 探测缓存失败", exc_info=True)


@app.post("/api/env/install")
def api_env_install(req: DepInstallReq):
    """一键下载安装白名单依赖（sdk / ffmpeg）。只收 id，不收 URL；
    调用方应先在界面向用户展示免责声明并确认（disclaimer_ack 是调用方
    自报的确认位，不是能证明有人阅读的密码学凭据）。"""
    dep_id = (req.id or "").strip()
    if dep_id not in depinstall.INSTALLABLE_IDS:
        return _dep_error("不支持的依赖项：只能一键安装 Ren'Py SDK 或 FFmpeg。",
                          code="dep_bad_id")
    if not req.disclaimer_ack:
        return _dep_error(
            "请先向用户展示免责声明并获得明确确认，再调用一键安装。",
            code="dep_ack_required")
    if not depinstall.platform_supported():
        return _dep_error(
            "一键下载目前仅支持 Windows；请按页面上的下载链接手动安装。",
            code="dep_platform")
    with _ENV_OP_LOCK:
        existing = _active_install_job(dep_id)
        if existing:
            # 页面刷新或重复点击：接回同一任务，不重复排队/下载
            return {"ok": True, "job": existing, "already_running": True}
        if depinstall.tool_installed(dep_id):
            return _dep_error(
                f"已经检测到可用的 {depinstall.tool_label(dep_id)}，无需重复下载。",
                409, code="dep_already_installed",
                params={"name": depinstall.tool_label(dep_id)})
        # 历史标题只存产品名（不存中文动词），界面由任务种类与产品名组合展示
        job_id = _new_job("install", title=depinstall.tool_label(dep_id),
                          meta={"dep": dep_id})

        def task():
            progress = _job_progress(job_id)
            try:
                # 排队期间另一个标签页可能已经装好了：不再重复下载
                if depinstall.tool_installed(dep_id):
                    return {"tool": dep_id,
                            "name": depinstall.tool_label(dep_id),
                            "already": True}
                result = depinstall.install_tool(
                    dep_id, progress=progress,
                    cancel=lambda: _job_cancelled(job_id))
            except procutil.TaskCancelled as exc:
                raise pipeline.PipelineCancelled() from exc
            except Exception:
                # 取消可能让外部验证进程被杀而抛普通异常；按任务取消收尾
                if _job_cancelled(job_id):
                    raise pipeline.PipelineCancelled()
                raise
            _reset_dep_caches(dep_id)
            return result

        _dispatch_job(job_id, task)
    return {"ok": True, "job": job_id}


@app.post("/api/env/uninstall")
def api_env_uninstall(req: DepReq):
    """删除本工具下载的那一份依赖（不碰用户自己安装的版本）。"""
    dep_id = (req.id or "").strip()
    if dep_id not in depinstall.INSTALLABLE_IDS:
        return _dep_error("不支持的依赖项：只能删除本工具下载的 Ren'Py SDK 或 FFmpeg。",
                          code="dep_bad_id")
    with _ENV_OP_LOCK:
        if _jobs_busy():
            return _dep_error(
                "有任务正在执行或排队，请等它结束后再删除下载的依赖。",
                409, code="dep_busy")
        try:
            result = depinstall.uninstall_tool(dep_id)
        except depinstall.DepInstallError as exc:
            # CodeQL py/stack-trace-exposure：异常文本可能带出本机路径或底层细节，
            # 只写服务端日志；响应固定用白名单错误码对应的受控文案。
            _LOG.warning("卸载受管依赖失败：%s", exc, exc_info=True)
            label = depinstall.tool_label(dep_id)
            if exc.code == "dep_not_managed":
                return _dep_error(
                    f"没有找到本工具下载的 {label}。",
                    code="dep_not_managed", params={"name": label})
            if exc.code == "dep_bad_id":
                return _dep_error(
                    "不支持的依赖项：只能删除本工具下载的 Ren'Py SDK 或 FFmpeg。",
                    code="dep_bad_id")
            return _dep_error(
                f"删除本工具下载的 {label} 失败，它可能正被其他程序占用；"
                "请关闭后重试。",
                code="dep_uninstall_failed", params={"name": label})
        _reset_dep_caches(dep_id)
    return {"ok": True, **result}


class ProbeReq(BaseModel):
    path: str


@app.post("/api/probe")
def api_probe(req: ProbeReq):
    """轻量只读探测路径类型（工程/成品/压缩包/APK），供前端智能引导。"""
    p, err = _local_path(req.path, must_exist=True)
    if err:
        return JSONResponse({"ok": False, "error": err})
    if p.suffix.lower() == ".apk":
        return {"ok": True, "kind": "apk", "name": p.name}
    if p.suffix.lower() == ".rpa":
        return {"ok": True, "kind": "rpa", "name": p.name}
    if archives.is_archive(str(p)):
        return {"ok": True, "kind": "archive", "name": p.name}
    # detect_mode 只按 game/*.rpy 是否存在判 project/dist，对**普通文件**
    # 会一律返回 dist——前端拿它做"智能引导"会误导（把 a.txt 说成成品）。
    if not p.is_dir():
        return {"ok": True, "kind": "file", "name": p.name}
    mode = _detect_mode(p)
    return {"ok": True, "kind": mode, "name": p.name}


# 工程/成品判定与 CLI、analysis 共用同一份实现：这是第三个曾经各写一份的
# 口径（gui 判 project、cli 判 dist 的经典分叉来源），现在只留 analysis 的。
_detect_mode = analysis.detect_mode


@app.post("/api/analyze")
def api_analyze(req: AnalyzeReq):
    path, error = _local_path(req.path, must_exist=True)
    if error:
        return JSONResponse({"ok": False, "error": error})

    # APK 走只读预分析：只读 ZIP 条目表，不解包、不建工作目录、不改原包
    if path.suffix.lower() == ".apk":
        job_id = _new_job("analyze", title=path.name,
                          meta={"input_path": str(path), "mode": "apk"})

        def apk_task():
            _job_log(job_id, "analyze",
                     f"正在分析 APK（只读，不会修改原包）：{path.name}")
            result = apk.analyze_apk(str(path),
                                     progress=_job_progress(job_id))
            return {"mode": "apk",
                    "report": result["report"].to_dict(),
                    "apk": result["apk"]}

        _run_in_thread(job_id, apk_task)
        return {"ok": True, "job": job_id}

    # 分析改后台任务跑：扫描大项目耗时不短，前端轮询实时进度。
    # 真正的分析在 rtools.analysis（与 CLI 共用一份实现）——旧版这里
    # 另写了一份，且已经与 CLI 漂了（压缩包多成品在 GUI 里被静默取
    # 第一个、带源码的压缩包被判成 project）。
    job_id = _new_job("analyze", title=path.name,
                      meta={"input_path": str(path), "mode": req.mode})

    def task():
        progress = _job_progress(job_id)
        # 取消探针挂在回调上：analysis 里每个扫描步骤都会查它，
        # Web 的取消按钮因此在分析阶段也生效。
        progress.cancel = lambda: _job_cancelled(job_id)
        return analysis.analyze_input(
            str(path), mode=req.mode, password=req.password,
            progress=progress)

    _run_in_thread(job_id, task)
    return {"ok": True, "job": job_id}


@app.post("/api/optimize")
def api_optimize(req: OptimizeReq):
    # mode 口径：只认 project/dist/不传（自动检测），其余非法值 400；
    # 压缩包输入一律走 dist——压缩包是成品形态，不存在工程模式，
    # 用户显式传 project 只记日志警告并纠正，不报错打断。
    if req.mode not in ("project", "dist", None):
        return JSONResponse({"ok": False,
                             "error": f"非法的 mode 值：{req.mode}，"
                                      "只支持 project / dist / 不传（自动判断）"},
                            status_code=400)
    path, error = _local_path(req.path, must_exist=True)
    if error:
        return JSONResponse({"ok": False, "error": error})
    if archives.is_archive(str(path)):
        if req.mode == "project":
            _LOG.warning("optimize：压缩包输入不支持 project 模式，"
                         "已自动改走 dist")
        mode = "dist"
    else:
        mode = req.mode or _detect_mode(path)
    opts = _options_from_dict(req.options)
    work_path = path.parent / "_rtools_work"
    if req.work_root:
        work_path, error = _local_path(req.work_root, must_exist=False)
        if error:
            return JSONResponse({"ok": False, "error": error})
    out_path = path.parent / "_rtools_output"
    if req.output:
        out_path, error = _local_path(req.output, must_exist=False)
        if error:
            return JSONResponse({"ok": False, "error": error})
    work_root, output_dir = str(work_path), str(out_path)
    work_path.mkdir(parents=True, exist_ok=True)

    job_id = _new_job("optimize", title=path.name,
                      meta={"input_path": str(path), "mode": mode,
                            "preset": opts.preset,
                            "max_image_dim": opts.max_image_dim})
    progress = _job_progress(job_id)

    def task():
        if mode == "project":
            r = pipeline.run_project(str(path), opts, work_root, output_dir,
                                     progress,
                                     cancel=lambda: _job_cancelled(job_id))
        else:
            # run_dist_smart 兼容目录与压缩包输入，压缩包会自动回包
            r = pipeline.run_dist_smart(str(path), opts, work_root,
                                        output_dir, progress,
                                        password=req.password,
                                        cancel=lambda: _job_cancelled(job_id))
        return _clean_result(r)

    _dispatch_job(job_id, task)
    return {"ok": True, "job": job_id}


def _platform_error(platforms: list[str]) -> Optional[JSONResponse]:
    """打包平台统一校验（与 CLI 同一口径）；合法返回 None。"""
    error = packager.platform_error(platforms)
    if error is None:
        return None
    return JSONResponse({"ok": False, "error": error}, status_code=400)


def _sdk_override(raw: Optional[str]) -> tuple[Optional[str], Optional[str]]:
    """校验请求里显式指定的 SDK 目录；未指定返回 (None, None)。"""
    if not raw:
        return None, None
    path, error = _local_path(raw, must_exist=True)
    if error:
        return None, error
    if not sdk_mod.is_sdk_dir(str(path)):
        return None, sdk_mod.launcher_error(str(path))
    return str(path), None


@app.post("/api/package")
def api_package(req: PackageReq):
    # 平台校验先于 SDK 查找与建任务：空/未知平台直接 400，不留任何作业
    error = _platform_error(req.platforms)
    if error is not None:
        return error
    path, message = _local_path(req.path, must_exist=True)
    if message:
        return JSONResponse({"ok": False, "error": message})
    destination = None
    if req.destination:
        dest_path, message = _local_path(req.destination, must_exist=False)
        if message:
            return JSONResponse({"ok": False, "error": message})
        destination = str(dest_path)
    sdk_override, message = _sdk_override(req.sdk)
    if message:
        return JSONResponse({"ok": False, "error": message})
    sdk = packager.find_sdk(sdk_override)
    if not sdk:
        return JSONResponse({"ok": False,
                             "error": "找不到 Ren'Py SDK，请在设置里指定 SDK 目录"})
    job_id = _new_job("package", title=path.name,
                      meta={"input_path": str(path), "mode": "project"})

    def task():
        return packager.package_project(sdk, str(path), req.platforms,
                                        destination,
                                        log=lambda m: _job_log(job_id, "package", m),
                                        archive_rpa=req.archive_rpa,
                                        archive_strategy=req.archive_strategy)

    _dispatch_job(job_id, task)
    return {"ok": True, "job": job_id, "sdk": sdk}


@app.post("/api/full")
def api_full(req: FullReq):
    # 平台校验最先做：空/未知平台 400，不建工作目录、不查 SDK、不建任务
    error = _platform_error(req.platforms)
    if error is not None:
        return error
    path, message = _local_path(req.path, must_exist=True)
    if message:
        return JSONResponse({"ok": False, "error": message})
    if not (path / "game").is_dir():
        return JSONResponse({"ok": False,
                             "error": f"{req.path} 不是有效工程（缺少 game 目录）"})
    destination = None
    if req.destination:
        dest_path, message = _local_path(req.destination, must_exist=False)
        if message:
            return JSONResponse({"ok": False, "error": message})
        destination = str(dest_path)
    sdk_override, message = _sdk_override(req.sdk)
    if message:
        return JSONResponse({"ok": False, "error": message})
    sdk = packager.find_sdk(sdk_override)
    if not sdk:
        return JSONResponse({"ok": False,
                             "error": "找不到 Ren'Py SDK，请在设置里指定 SDK 目录"})
    opts = _options_from_dict(req.options)
    work_path = path.parent / "_rtools_work"
    work_root = str(work_path)
    output_dir = str(path.parent / "_rtools_output")
    work_path.mkdir(parents=True, exist_ok=True)

    job_id = _new_job("full", title=path.name,
                      meta={"input_path": str(path), "mode": "project",
                            "preset": opts.preset,
                            "max_image_dim": opts.max_image_dim})
    progress = _job_progress(job_id)

    def task():
        # 显式 SDK 也传进优化段：AV1 引擎门控用它兜底（issue #42）
        opt = pipeline.run_project(str(path), opts, work_root, output_dir,
                                   progress,
                                   cancel=lambda: _job_cancelled(job_id),
                                   sdk=sdk)
        # 打包阶段没有取消回调：进包前再确认一次，已取消就别再产出
        # 一个用户不想要的交付包。
        if _job_cancelled(job_id):
            raise pipeline.PipelineCancelled()
        pkg = packager.package_project(sdk, opt["working_dir"], req.platforms,
                                       destination,
                                       log=lambda m: _job_log(job_id, "package", m),
                                       archive_rpa=req.archive_rpa,
                                       archive_strategy=req.archive_strategy)
        return {"optimize": _clean_result(opt), "package": pkg}

    _dispatch_job(job_id, task)
    return {"ok": True, "job": job_id}


@app.get("/api/jobs")
def api_jobs():
    """任务队列总览：排队中/执行中/已结束，供前端队列面板与断线重连用。"""
    with JOBS_LOCK:
        items = [{"id": j["id"], "kind": j["kind"], "status": j["status"],
                  "created": j["created"]}
                 for j in JOBS.values()]
    items.sort(key=lambda x: x["created"])
    return {"ok": True, "jobs": items}


@app.get("/api/job/{job_id}")
def api_job(job_id: str, since: int = 0):
    with JOBS_LOCK:
        job = JOBS.get(job_id)
        if not job:
            return JSONResponse({"ok": False, "error": "任务不存在"})
        logs = job["logs"][since:]
        return {"ok": True, "status": job["status"],
                "kind": job["kind"],
                "logs": logs, "next": since + len(logs),
                "result": job["result"], "error": job["error"],
                "error_code": job.get("error_code"),
                "error_params": job.get("error_params") or {},
                "cancel_requested": job["cancel"]}


@app.post("/api/job/{job_id}/cancel")
def api_job_cancel(job_id: str):
    queued_error: Optional[str] = None
    queued_code: Optional[str] = None
    scope = None
    # 与调度器共用队列锁，固定 _QUEUE_LOCK → JOBS_LOCK 锁序：排队取消
    # 与 queued → running 的状态转换必须二选一，不能 canceled 后再点火。
    with _QUEUE_LOCK:
        with JOBS_LOCK:
            job = JOBS.get(job_id)
            if not job:
                return JSONResponse({"ok": False, "error": "任务不存在"})
            if job["status"] == "queued":
                # 还在排队：直接退队，调度器见到非 queued 状态会自动跳过
                job["status"] = "canceled"
                job["error"] = "用户已取消（任务尚未开始）。"
                queued_error = job["error"]
                if job.get("kind") == "install":
                    job["error_code"] = "dep_cancelled"
                    queued_code = "dep_cancelled"
            else:
                job["cancel"] = True
                # 运行中的任务：拿到它自己的令牌，立刻停掉外部工具
                # （打包/ffmpeg 等），不再等它们自然跑完。
                scope = job.get("scope")
        if queued_error is not None:
            # 调度器可能刚弹出队首但尚未转换状态；同一把队列锁保证
            # 此处要么移除仍在队列里的条目，要么让调度器重新核对后跳过。
            _JOB_TASKS.pop(job_id, None)
            try:
                _QUEUE.remove(job_id)
            except ValueError:
                pass
    if scope is not None:
        try:
            procutil.kill_children(scope=scope)
        except Exception:
            _LOG.warning("取消任务时终止外部工具失败（%s）",
                         _log_safe(job_id), exc_info=True)
    # 排队任务不会进 _run_in_thread，历史收尾要在这里补；
    # 写盘放在 JOBS_LOCK 外，失败只记警告
    if queued_error is not None:
        try:
            jobstore.record_finish(job_id, "canceled", error=queued_error,
                                   error_code=queued_code)
        except Exception:
            _LOG.warning("写入排队取消记录失败（%s）",
                         _log_safe(job_id), exc_info=True)
    return {"ok": True}


@app.get("/api/history")
def api_history(request: Request, limit: int = jobstore.DEFAULT_LIMIT):
    """跨重启的任务历史（磁盘）。运行态靠心跳与进程判活识别中断。

    防御（2026-11-28 评审阻断 2）：历史是可选功能，读盘/加锁出问题
    （磁盘满、EIO、权限）不能让接口整个 500——那会让前端每轮轮询都报错，
    还把用户挡在其它功能外面。失败时按空历史返回并给出提示语。
    """
    try:
        jobs = jobstore.list_jobs(limit=limit)
    except Exception as exc:            # noqa: BLE001 - 兜底：历史不该拖垮接口
        _LOG.warning("读取任务历史失败：%s", exc, exc_info=True)
        return {"ok": True, "jobs": [],
                "warning": "任务历史读取失败，本次按空历史显示。"}
    # 普通 GET 仍可列历史，本机路径类字段仅随当前会话返回，避免泄露磁盘结构。
    _HISTORY_PATH_FIELDS = frozenset({
        "input_path", "output", "archive_output", "working_dir",
        "destination", "changelog", "charlist",
    })
    expected = _expected_token()
    if expected and not secrets.compare_digest(
            request.headers.get(_TOKEN_HEADER, "").encode(), expected.encode()):
        for job in jobs:
            summary = job.get("summary")
            if isinstance(summary, dict) and any(k in summary for k in _HISTORY_PATH_FIELDS):
                job["summary"] = {
                    k: v for k, v in summary.items()
                    if k not in _HISTORY_PATH_FIELDS
                }
    return {"ok": True, "jobs": jobs}


@app.delete("/api/history")
def api_history_clear():
    """清空本机任务历史，返回清掉的条数。"""
    try:
        cleared = jobstore.clear()
    except Exception as exc:            # noqa: BLE001 - 同上：不让清理失败变成 500
        _LOG.warning("清空任务历史失败：%s", exc, exc_info=True)
        return {"ok": False, "cleared": 0,
                "error": "清空任务历史失败：磁盘或文件锁异常，请稍后重试。"}
    return {"ok": True, "cleared": cleared}


@app.get("/api/update")
def api_update():
    from rtools import updater
    info = updater.check_update()
    return {"ok": True, "info": info}


@app.get("/api/sdk")
def api_get_sdk():
    return {"ok": True, "sdk_path": packager.load_config().get("sdk_path")}


# 审核修复（中-28）：tkinter 非线程安全，选择框必须串行化，
# 连点两下浏览按钮曾有两个并发 Tk 实例带崩服务进程的风险。
# 收口修复（2026-08-23 审查 C 路）：旧方案锁由对话框线程自己释放、
# 超时不放锁——对话框卡死/被遮挡/远程桌面挂起时线程永不结束，
# 锁在进程余生内不再释放，浏览功能彻底死掉。兜底：锁状态显式记录
# 获锁时间戳与代际令牌，下一次请求发现持有超过上限即视为卡死，
# 打警告后强制重置、允许新对话框；旧线程迟到苏醒时 finally 释放
# 按代际核对，不是自己那一代就不动新锁（幂等保护）。
_BROWSE_META_LOCK = threading.Lock()
_BROWSE_STATE = {"held": False, "since": None, "token": 0}
_BROWSE_LOCK_MAX_HOLD = 600.0    # 秒：锁持有超过此时长即强制重置（测试可改）
_BROWSE_JOIN_TIMEOUT = 180.0     # 秒：等对话框线程返回的时长（测试可注入）
# 选择框子进程自己的超时：必须**小于** _BROWSE_JOIN_TIMEOUT。
# 早先这里写成 300s，比 join 的 180s 还长——180s 一到 HTTP 就回
# "选择框超时"，而 zenity/kdialog 还在前台开着，用户被前后矛盾的信息搞懵。
_BROWSE_CHILD_TIMEOUT = 170.0

# 打开文件管理器时，等"启动确认"的宽限期（见 _open_in_desktop）。
_REVEAL_GRACE = 0.6
# 仍在运行的文件管理器进程：留引用防止被 GC（Popen 对象析构会发警告），
# 下次调用时顺手回收已经退出的，避免长期积累僵尸。
_REAP: list = []
_REAP_LOCK = threading.Lock()


def _browse_try_acquire() -> Optional[int]:
    """尝试占用浏览锁：成功返回本次的代际令牌，被占用返回 None。

    锁持有超过 _BROWSE_LOCK_MAX_HOLD 视为对话框卡死：打警告后
    强制重置状态，让新请求得以开新对话框。
    """
    with _BROWSE_META_LOCK:
        now = time.time()
        if _BROWSE_STATE["held"]:
            held = now - (_BROWSE_STATE["since"] or now)
            if held <= _BROWSE_LOCK_MAX_HOLD:
                return None
            _LOG.warning("browse：选择框锁已持有 %.0f 秒超过 %.0f 秒上限，"
                         "疑似对话框卡死，强制重置锁状态。",
                         held, _BROWSE_LOCK_MAX_HOLD)
        _BROWSE_STATE["held"] = True
        _BROWSE_STATE["since"] = now
        _BROWSE_STATE["token"] += 1
        return _BROWSE_STATE["token"]


def _browse_release(token: int) -> None:
    """幂等放锁：只对得上代际令牌的持有者生效。

    被强制重置过的旧线程迟到苏醒时，其令牌已过期，释放直接忽略，
    避免误放新一代对话框的锁。
    """
    with _BROWSE_META_LOCK:
        if token != _BROWSE_STATE["token"]:
            return
        _BROWSE_STATE["held"] = False
        _BROWSE_STATE["since"] = None


def _browse_open_dialog(kind: str) -> str:
    """弹原生选择框并返回选中路径（取消为空串）。独立成函数便于回归测试替换。"""
    import subprocess
    if sys.platform == "darwin":
        script = (
            'POSIX path of (choose folder with prompt "选择文件夹")'
            if kind == "dir"
            else 'POSIX path of (choose file with prompt "选择文件")'
        )
        res = subprocess.run(["osascript", "-e", script], shell=False,
                             capture_output=True, text=True, timeout=_BROWSE_CHILD_TIMEOUT)
        return res.stdout.strip() if res.returncode == 0 else ""
    if sys.platform.startswith("linux"):
        if not (os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY")):
            raise OSError("当前为无图形界面环境，请直接粘贴路径")
        if shutil.which("zenity"):
            # 安全（命令注入修复）：每个参数都是写死的字面量（kind 只用来
            # 选过滤串，绝不参与命令行拼接），显式 shell=False。
            args = ["zenity", "--file-selection"]
            if kind == "dir":
                args.append("--directory")
            elif kind == "font":
                args.append("--file-filter=字体 | *.ttf *.otf *.ttc *.otc")
            elif kind == "apk":
                args.append("--file-filter=APK | *.apk")
            elif kind == "rpa":
                args.append("--file-filter=RPA | *.rpa")
            else:
                args.append("--file-filter=压缩包 | *.zip *.7z *.rar *.tar *.tar.bz2 *.tbz2 *.tar.gz *.tgz *.tar.xz")
            res = subprocess.run(args, shell=False, capture_output=True,
                                 text=True, timeout=_BROWSE_CHILD_TIMEOUT)
            return res.stdout.strip() if res.returncode == 0 else ""
        if shutil.which("kdialog"):
            mode = ("--getexistingdirectory" if kind == "dir"
                    else "--getopenfilename")
            args = ["kdialog", mode, str(Path.home())]
            res = subprocess.run(args, shell=False, capture_output=True,
                                 text=True, timeout=_BROWSE_CHILD_TIMEOUT)
            return res.stdout.strip() if res.returncode == 0 else ""

    import tkinter as tk
    from tkinter import filedialog
    root = tk.Tk()
    root.withdraw()
    root.attributes("-topmost", True)
    try:
        if kind == "dir":
            p = filedialog.askdirectory(title="选择文件夹")
        elif kind == "font":
            p = filedialog.askopenfilename(
                title="选择字体文件",
                filetypes=[("字体", "*.ttf *.otf *.ttc *.otc"),
                           ("所有文件", "*.*")])
        elif kind == "apk":
            p = filedialog.askopenfilename(
                title="选择 APK 文件",
                filetypes=[("安卓安装包", "*.apk"),
                           ("所有文件", "*.*")])
        elif kind == "rpa":
            p = filedialog.askopenfilename(
                title="选择 RPA 封包文件",
                filetypes=[("Ren'Py 封包", "*.rpa"),
                           ("所有文件", "*.*")])
        else:
            p = filedialog.askopenfilename(
                title="选择压缩包或成品文件",
                filetypes=[("压缩包", "*.zip *.7z *.rar *.tar *.tar.bz2 *.tbz2 *.tar.gz *.tgz *.tar.xz"),
                           ("所有文件", "*.*")])
    finally:
        root.destroy()
    return p or ""


def _open_in_desktop(target: Path, *, select: bool) -> None:
    """按平台打开文件管理器（Linux/macOS 分支）；失败抛 OSError。

    - macOS：`open -R` 定位选中，`open` 打开普通目录；`.app` 包在 macOS 上虽是
      目录，但 `open Foo.app` 会直接启动应用，故统一用 `open -R` 在 Finder 中选中。
    - Linux：文件管理器没有统一的“定位选中”接口，退化为打开所在目录
      （select=True 时打开 target 的父目录）。优先按 $XDG_CURRENT_DESKTOP
      挑一个可用的文件管理器，其次 xdg-open，最后 gio open。
    无图形会话（没有 DISPLAY/WAYLAND_DISPLAY）时直接失败，由调用方转成
    人话提示——不要在没有桌面时假装成功。
    """
    import subprocess

    if sys.platform == "darwin":
        # open -R <file> 在 Finder 里选中；.app 捆绑包用 open 会直接启动应用，必须 -R
        if select or target.suffix.lower() == ".app":
            subprocess.run(["open", "-R", str(target)], check=True,
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                           timeout=20)
        else:
            subprocess.run(["open", str(target)], check=True,
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                           timeout=20)
        return

    if not (os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY")):
        raise OSError("当前没有图形会话，无法打开文件管理器")

    folder = target if target.is_dir() else target.parent
    desktop = (os.environ.get("XDG_CURRENT_DESKTOP") or "").lower()
    # 各桌面环境的文件管理器；命中第一个存在的就用它打开目录。
    candidates = []
    if "gnome" in desktop or "unity" in desktop:
        candidates.append(("nautilus", "--select", str(target)) if select
                          else ("nautilus", str(folder)))
    if "kde" in desktop:
        candidates.append(("dolphin", "--select", str(target)) if select
                          else ("dolphin", str(folder)))
    if "xfce" in desktop:
        candidates.append(("thunar", str(folder)))
    candidates += [("xdg-open", str(folder)), ("gio", "open", str(folder))]

    last_error: Optional[Exception] = None
    for cmd in candidates:
        if not shutil.which(cmd[0]):
            continue
        try:
            # 安全（命令注入修复）：固定可执行文件 + 参数列表，显式
            # shell=False；target 只作为单个参数传入，不参与命令行拼接。
            proc = subprocess.Popen(
                list(cmd),
                shell=False,
                start_new_session=True,
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
        except OSError as exc:
            last_error = exc
            continue
        # Popen 只说明"进程起来了"，不说明"事情办成了"：xdg-open 没有
        # MIME 关联、gio 找不到后端、文件管理器自身崩掉，都是**启动成功
        # 但立刻以非 0 退出**。旧写法（Popen 后直接 return）会把这种情况
        # 当成功，接口回 ok=True、界面提示"已打开"，用户却看不到任何窗口
        # ——正是本函数 docstring 里"不要假装成功"的反例。
        #
        # 这里不阻塞 HTTP 主链路（GUI 文件管理器会一直活着，等它退出等于
        # 卡死），只做一次很短的就绪确认：宽限期内自己退出了且非 0 → 换
        # 下一个候选；仍在跑或者干净退出（0）→ 认为已交接成功。
        # 先顺手回收上一批还在跑的（已退出的 reap，没退出的留着）
        with _REAP_LOCK:
            _REAP[:] = [old for old in _REAP if old.poll() is None]
        try:
            rc = proc.wait(timeout=_REVEAL_GRACE)
        except subprocess.TimeoutExpired:
            with _REAP_LOCK:
                _REAP.append(proc)  # 仍在跑：登记待回收，别留僵尸
            return
        if rc == 0:
            return
        last_error = OSError(f"{cmd[0]} 退出码 {rc}")
        continue
    raise OSError(f"没有可用的文件管理器：{last_error}")


def _open_in_explorer(target: Path, *, select: bool) -> None:
    """用 Windows Shell 打开目录；select=True 时在资源管理器中选中 target。

    不拼 explorer.exe 命令行：用户路径不进入命令行解析，避免参数注入。
    文件只用于“定位选中”，不会被 Shell 执行。

    v0.18.0：非 Windows 转 _open_in_desktop——Web GUI 在 Linux/macOS 上
    也要能把产物目录打开，不再直接调 ctypes.windll 崩掉。
    """
    if os.name != "nt":
        _open_in_desktop(target, select=select)
        return
    import ctypes
    from ctypes import wintypes

    shell32 = ctypes.windll.shell32
    if not select:
        shell32.ShellExecuteW.argtypes = [
            wintypes.HWND, wintypes.LPCWSTR, wintypes.LPCWSTR,
            wintypes.LPCWSTR, wintypes.LPCWSTR, ctypes.c_int,
        ]
        shell32.ShellExecuteW.restype = wintypes.HINSTANCE
        handle = shell32.ShellExecuteW(None, "open", str(target),
                                       None, None, 1)
        if not handle or int(handle) <= 32:
            raise OSError("ShellExecuteW 打开目录失败")
        return

    ole32 = ctypes.windll.ole32
    ole32.CoInitializeEx.argtypes = [ctypes.c_void_p, ctypes.c_ulong]
    ole32.CoInitializeEx.restype = ctypes.c_long
    hr = ole32.CoInitializeEx(None, 2)      # COINIT_APARTMENTTHREADED
    try:
        pidl = ctypes.c_void_p()
        shell32.SHParseDisplayName.argtypes = [
            wintypes.LPCWSTR, ctypes.c_void_p,
            ctypes.POINTER(ctypes.c_void_p),
            wintypes.DWORD, ctypes.POINTER(wintypes.DWORD),
        ]
        shell32.SHParseDisplayName.restype = ctypes.c_long
        if shell32.SHParseDisplayName(str(target), None, ctypes.byref(pidl),
                                      0, None) != 0:
            raise OSError("SHParseDisplayName 解析文件失败")
        try:
            shell32.SHOpenFolderAndSelectItems.argtypes = [
                ctypes.c_void_p, ctypes.c_uint, ctypes.c_void_p,
                wintypes.DWORD,
            ]
            shell32.SHOpenFolderAndSelectItems.restype = ctypes.c_long
            if shell32.SHOpenFolderAndSelectItems(pidl, 0, None, 0) != 0:
                raise OSError("SHOpenFolderAndSelectItems 定位文件失败")
        finally:
            ole32.CoTaskMemFree.argtypes = [ctypes.c_void_p]
            ole32.CoTaskMemFree(pidl)
    finally:
        if hr in (0, 1):                    # S_OK / S_FALSE
            ole32.CoUninitialize()


@app.post("/api/reveal")
def api_reveal(req: RevealReq):
    """在资源管理器里打开目录 / 定位文件。

    安全语义：只接受“绝对 + 存在”的本机路径；网络/UNC 路径拒绝；
    只用 Windows Shell 打开或选中，绝不执行文件本身。
    """
    p, error = _local_path(req.path, must_exist=True, allow_network=False)
    if error:
        return JSONResponse({"ok": False, "error": error})
    try:
        if p.is_dir():
            _open_in_explorer(p, select=False)
        elif p.is_file():
            # 未要求定位时打开所在目录；定位只选中文件，绝不执行文件
            _open_in_explorer(p if req.reveal else p.parent,
                              select=req.reveal)
        else:
            return JSONResponse({"ok": False,
                                 "error": "该路径不是文件夹或普通文件"})
    except Exception:
        _LOG.warning("打开%s失败：%s", _DESKTOP_NAME, _log_safe(p),
                     exc_info=True)
        return JSONResponse({"ok": False,
                             "error": f"无法打开{_DESKTOP_NAME}，请稍后重试"})
    return {"ok": True}


@app.get("/api/browse")
def api_browse(request: Request, kind: str = "file"):
    """在服务端弹出原生文件/文件夹选择框（本机工具的特权，网页做不到）。"""
    # 跨站 GET 可以不带 Origin，但仍会携带 Fetch Metadata。只在这个
    # 特权接口拒绝 cross-site，不破坏普通本机 GET 的无 Origin 用法。
    if request.headers.get("sec-fetch-site", "").strip().lower() == "cross-site":
        return JSONResponse({"ok": False, "error": "非本机来源，已拒绝"},
                            status_code=403)
    token = _browse_try_acquire()
    if token is None:
        return JSONResponse({"ok": False,
                             "error": "已有一个选择框打开，请先在那边完成选择。"})
    result: dict = {}

    def run():
        try:
            result["path"] = _browse_open_dialog(kind)
        except Exception:
            _LOG.warning("弹出选择框失败", exc_info=True)
            result["failed"] = True
        finally:
            # 锁必须由线程自己在真正结束时释放（旧版 join 超时后照样放锁，
            # 旧线程手里的 Tk 还活着，会开出第二个并发 Tk 实例带崩进程）；
            # 超时后锁保持占用是期望行为——但持有超过上限会被强制重置，
            # 此处按代际令牌幂等释放，不会误伤重置后的新锁。
            _browse_release(token)

    t = threading.Thread(target=run)
    t.start()
    t.join(_BROWSE_JOIN_TIMEOUT)
    if t.is_alive():
        return JSONResponse({"ok": False,
                             "error": "选择框超时，请重试。"
                                      "若选择框仍开着，请先在那边完成选择；"
                                      "若找不到对话框，请重启工具。"})
    if result.get("failed"):
        return JSONResponse({"ok": False,
                             "error": "无法弹出选择框，请重试；"
                                      "若反复失败请重启工具。"})
    return {"ok": True, "path": result.get("path", "")}


@app.get("/api/recent")
def api_recent():
    cfg = packager.load_config()
    return {"ok": True, "recent": cfg.get("recent_paths", [])}


@app.post("/api/recent")
def api_add_recent(body: dict):
    p = (body.get("path") or "").strip()
    if not p:
        return JSONResponse({"ok": False, "error": "路径为空"})
    cfg = packager.load_config()
    rec = [x for x in cfg.get("recent_paths", []) if x != p]
    rec.insert(0, p)
    cfg["recent_paths"] = rec[:6]
    packager.save_config(cfg)
    return {"ok": True, "recent": cfg["recent_paths"]}


@app.post("/api/sdk")
def api_set_sdk(body: dict):
    sdk_dir, error = _local_path(body.get("sdk_path", ""), must_exist=True)
    if error:
        return JSONResponse({"ok": False, "error": error})
    if not sdk_mod.is_sdk_dir(str(sdk_dir)):
        return JSONResponse({"ok": False,
                             "error": sdk_mod.launcher_error(str(sdk_dir))})
    cfg = packager.load_config()
    cfg["sdk_path"] = str(sdk_dir)
    packager.save_config(cfg)
    return {"ok": True}


@app.post("/api/slimfont")
def api_slimfont(req: FontSlimReq):
    """独立字体瘦身：选字体 + 文本来源，输出瘦身字体与字符清单。"""
    font, error = _local_path(req.font, must_exist=True)
    if error:
        return JSONResponse({"ok": False, "error": error})
    if not req.sources:
        return JSONResponse({"ok": False, "error": "请至少提供一个文本来源"})
    sources = []
    for item in req.sources:
        source, error = _local_path(item, must_exist=True)
        if error:
            return JSONResponse({"ok": False,
                                 "error": f"文本来源不可用：{error}"})
        sources.append(str(source))

    csd = req.charset or {}
    cs = CharsetOptions()
    cs.base_latin = csd.get("base_latin", True)
    cs.cjk_punct = csd.get("cjk_punct", True)
    cs.fullwidth = csd.get("fullwidth", False)
    cs.kana = csd.get("kana", False)
    cs.extra_chars = csd.get("extra_chars", "")

    job_id = _new_job("slimfont", title=font.name,
                      meta={"input_path": str(font)})
    progress = _job_progress(job_id)

    def task():
        return font_tool.run_font_slim(str(font), sources, cs,
                                       progress=progress)

    _dispatch_job(job_id, task)
    return {"ok": True, "job": job_id}


@app.post("/api/slimapk")
def api_slimapk(req: SlimApkReq):
    """APK 瘦身（图形界面入口，与 CLI slimapk 同一引擎）。"""
    path, error = _local_path(req.path, must_exist=True)
    if error:
        return JSONResponse({"ok": False, "error": error})
    keystore = None
    if req.keystore:
        ks_path, error = _local_path(req.keystore, must_exist=True)
        if error:
            return JSONResponse({"ok": False, "error": error})
        keystore = str(ks_path)
    job_id = _new_job("slimapk", title=path.name,
                      meta={"input_path": str(path), "mode": "apk",
                            "preset": req.preset,
                            "max_image_dim": req.max_image_dim})
    progress = _job_progress(job_id)

    def task():
        r = apk.slim_apk(str(path), req.preset,
                          sdk=packager.find_sdk(),
                          keystore=keystore, ks_pass=req.ks_pass,
                          key_alias=req.key_alias,
                          key_pass=req.key_pass,
                          generate_key=req.gen_key,
                          new_key_password=req.new_key_password,
                          remap_convert=req.remap,
                          max_image_dim=req.max_image_dim,
                          do_videos=req.do_videos,
                          png_quant=req.png_quant,
                          use_av1=req.use_av1,
                          no_font_subset=req.no_font_subset,
                          progress=progress)
        r = dict(r)
        if r.get("keystore"):
            ks_safe = dict(r["keystore"])
            ks_safe.pop("password", None)  # 密码已写入 0600 备忘文件，不经由无鉴权 API 暴露
            r["keystore"] = ks_safe
        return r

    _dispatch_job(job_id, task)
    return {"ok": True, "job": job_id}


_RPA_UI_MAX_ENTRIES = 5000
_PREVIEW_MAX_BYTES = 32 * 1024 * 1024


@app.post("/api/rpa/inspect")
def api_rpa_inspect(req: RpaInspectReq):
    """只读检查 RPA 封包目录、分类分布与 SHA-256 去重空间。"""
    p, error = _local_path(req.path, must_exist=True)
    if error:
        return JSONResponse({"ok": False, "error": error})
    if not p.is_file() or p.suffix.lower() != ".rpa":
        return JSONResponse({"ok": False, "error": "请选择有效的文件（.rpa 封包）"})
    try:
        info = rpa_mod.inspect_archive(str(p))
    except (rpa_mod.RpaError, OSError):
        return JSONResponse({"ok": False, "error": "无法读取封包，请检查文件是否完整、可读且版本受支持。"})
    entries = info.get("entries") or []
    truncated = len(entries) > _RPA_UI_MAX_ENTRIES
    if truncated:
        info["entries"] = entries[:_RPA_UI_MAX_ENTRIES]
    info["truncated"] = truncated
    return {"ok": True, "archive": info}


@app.post("/api/rpa/preview")
def api_rpa_preview(req: RpaPreviewReq):
    """纯内存预览 RPA 封包内单个条目（图片或脚本/文本，不落盘）。"""
    p, error = _local_path(req.path, must_exist=True)
    if error:
        return JSONResponse({"ok": False, "error": error})
    if not p.is_file():
        return JSONResponse({"ok": False, "error": "封包路径不是普通文件"})
    try:
        preview = rpa_mod.preview_archive_entry(str(p), req.entry)
    except (rpa_mod.RpaError, OSError):
        return JSONResponse({"ok": False, "error": "无法预览该条目，请重新检查封包并选择可预览的文件。"})
    return {"ok": True, "preview": preview}


@app.post("/api/rpa/extract")
def api_rpa_extract(req: RpaExtractReq):
    """安全解压 RPA 封包（全量或选中条目，safe_join 防护 zip-slip）。"""
    src_p, error = _local_path(req.path, must_exist=True)
    if error:
        return JSONResponse({"ok": False, "error": error})
    if not src_p.is_file():
        return JSONResponse({"ok": False, "error": "封包路径不是普通文件"})
    dest_raw = (req.dest or "").strip() or str(src_p.with_name(f"{src_p.stem}-解包"))
    dest_p, error = _local_path(dest_raw, must_exist=False)
    if error:
        return JSONResponse({"ok": False, "error": error})
    try:
        res = rpa_mod.extract_archive_entries(
            str(src_p), str(dest_p),
            names=req.entries,
            filter_glob=req.filter_glob,
        )
    except (rpa_mod.RpaError, OSError):
        return JSONResponse({"ok": False, "error": "解包失败，请检查封包完整性和目标目录写入权限。"})
    return {"ok": True, "result": res}


@app.post("/api/rpa/pack")
def api_rpa_pack(req: RpaPackReq):
    """将本地文件夹打包为官方兼容 RPA-3.0 封包（支持 SHA-256 去重）。"""
    src_p, error = _local_path(req.src, must_exist=True)
    if error:
        return JSONResponse({"ok": False, "error": error})
    if not src_p.is_dir():
        return JSONResponse({"ok": False, "error": "请选择有效的源文件夹"})
    dest_raw = (req.dest or "").strip() or str(src_p.parent / f"{src_p.name}.rpa")
    dest_p, error = _local_path(dest_raw, must_exist=False)
    if error:
        return JSONResponse({"ok": False, "error": error})
    try:
        res = rpa_mod.pack_directory(str(src_p), str(dest_p), dedup=bool(req.dedup))
    except (rpa_mod.RpaError, OSError):
        return JSONResponse({"ok": False, "error": "打包失败，请检查源目录读取权限和目标位置。"})
    return {"ok": True, "result": res}


@app.post("/api/rpa/dedup")
def api_rpa_dedup(req: RpaDedupReq):
    """对已有 RPA 封包做 SHA-256 去重并输出新包（禁止覆盖原包）。"""
    src_p, error = _local_path(req.path, must_exist=True)
    if error:
        return JSONResponse({"ok": False, "error": error})
    if not src_p.is_file():
        return JSONResponse({"ok": False, "error": "封包路径不是普通文件"})
    dest_raw = (req.dest or "").strip() or str(src_p.with_name(f"{src_p.stem}-去重.rpa"))
    dest_p, error = _local_path(dest_raw, must_exist=False)
    if error:
        return JSONResponse({"ok": False, "error": error})
    if dest_p == src_p:
        return JSONResponse({"ok": False, "error": "目标路径不能与原封包相同，禁止直接覆盖原件"})
    try:
        res = rpa_mod.dedup_repack(str(src_p), str(dest_p))
    except (rpa_mod.RpaError, OSError):
        return JSONResponse({"ok": False, "error": "封包去重失败，请检查封包完整性和输出位置。"})
    return {"ok": True, "result": res}


@app.post("/api/preview-image")
def api_preview_image(req: ImagePreviewReq):
    """只读实时压缩试压：支持松散图片或 .rpa 封包内图片，返回前后对比图与 PSNR。"""
    p, error = _local_path(req.path, must_exist=True)
    if error:
        return JSONResponse({"ok": False, "error": error})
    if not p.is_file():
        return JSONResponse({"ok": False, "error": "目标不是可读文件"})
    try:
        if req.rpa_entry:
            with rpa_mod.RpaArchive(str(p)) as arc:
                if req.rpa_entry not in arc._entries:
                    return JSONResponse({"ok": False, "error": f"封包内不存在：{req.rpa_entry}"})
                if arc.size(req.rpa_entry) > _PREVIEW_MAX_BYTES:
                    return JSONResponse({"ok": False, "error": "图片超过 32 MB 预览上限"})
                raw = arc.read(req.rpa_entry)
            ext = Path(req.rpa_entry).suffix.lower()
        else:
            if p.stat().st_size > _PREVIEW_MAX_BYTES:
                return JSONResponse({"ok": False, "error": "图片超过 32 MB 预览上限"})
            raw = p.read_bytes()
            ext = p.suffix.lower()
        preview = image_optimizer.preview_image_compression(
            raw, ext,
            quality=req.quality,
            convert_webp=req.convert_webp,
            max_dim=req.max_image_dim,
            png_quant=req.png_quant,
        )
    except (rpa_mod.RpaError, ValueError, OSError):
        return JSONResponse({"ok": False, "error": "图片读取失败，请检查文件格式和完整性。"})
    except Exception:
        return JSONResponse({"ok": False, "error": "试压预览失败，请更换图片或调整试压参数。"})
    return {"ok": True, "preview": preview}


@app.post("/api/shutdown")
def api_shutdown():
    """退出后台服务（界面"退出工具"按钮与托盘菜单共用）。

    先回应请求，稍后干净退出，保证前端能收到结果。
    """
    from rtools import runtime

    def _die():
        time.sleep(0.6)
        runtime.terminate()

    threading.Thread(target=_die, daemon=True).start()
    return {"ok": True}


app.mount("/", StaticFiles(directory=str(STATIC_DIR), html=True), name="static")
