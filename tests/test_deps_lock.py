"""依赖清单与冻结清单（lockfile）自洽性守卫。

背景（2026-10-13 v0.16.2）：requirements 用的是 `>=` 下限，仓库过去没有
lockfile，于是出现两个只有跑起来才会发现的洞——
1. 下限写得太旧：pillow>=10.0 / py7zr>=0.21 在旧 Python 上会解析到带 CVE 的
   版本，而 Dependabot 只看“实际解析出的版本”，这类洞它永远不报；
2. requirements-lock.txt 是手写的，写错、漏包、和清单脱节都没有护栏。

本文件把这两件事变成机械核对：lock 必须是精确 pin、必须覆盖两份清单的每个
直接依赖且不低于其下限、安全底线版本不许回落。顺序不影响判定（排序只是美观）。

2026-12-05 起 lock 带 sha256（每行 name==version 后跟该版本在 PyPI 上
**全部制品**的 hash，见文件头部）。因此解析器要认得“续行”：

    name==1.2.3 \\
        --hash=sha256:... \\
        --hash=sha256:...

这套 hash 不是装饰——`pip install -r requirements-lock.txt` 会自动进入
`--require-hashes` 模式（pip 的规则：出现任何一个 hash 即全量校验），
装到被替换过的包会直接失败。本文件同时守住“hash 不许形同虚设”。

版本比较一律用 packaging.version.Version，不用自写的元组切分：后者会把
预发布/dev/post 标记归零（12.3.0rc1 被当成等于 12.3.0），而 CVE 修复版
往往先以 rc 形式流出——那正是守卫唯一该拦住的情形。packaging 是 pytest
的依赖，已显式写进 requirements-dev.txt，不靠传递依赖偷用。
"""
from __future__ import annotations

import re
import tomllib
from pathlib import Path

from packaging.requirements import Requirement
from packaging.version import InvalidVersion, Version

ROOT = Path(__file__).resolve().parent.parent

MANIFESTS = ("requirements.txt", "requirements-dev.txt")

# 安全底线：锁到“首个修复该包已知高危 CVE 的版本”，低于它就等于放行有洞的包。
# 来源：GHSA/CVE —— pillow CVE-2026-59205/59204/59200/59199（high，12.3.0 修）、
# py7zr CVE-2026-23879（high，1.1.3 修；0.20.0 及以下另有 CVE-2022-44900 critical）。
# 2026-11-23：pillow 底线 12.3.0 -> 13.0.0。Dependabot 在 12.3.0 上报出 43 条
# 未修 CVE（6 critical / 24 high，含 FPX 堆溢出、Ghostscript 参数注入 RCE、
# TIFF 编码器越界等），首个修复版即 13.0.0；本工具直接 Image.open() 他人游戏
# 素材，正是这些洞的攻击面。上游若再出修复版，抬下限的同时记得改这里。
# 2027-01-02：GHSA-rr9w-vmjp-9cg9 / CVE-2026-137940（ImageMath SIGFPE）修复版
# 13.1.0 已发布；底线抬到 13.1.0，过渡防护 rtools/pillow_guard.py 已删除。
SECURITY_BASELINE = {
    "pillow": "13.1.0",
    "py7zr": "1.1.3",
}

# exe 构建工具必须被冻结：否则发版机每次装的 PyInstaller 都不一样，
# 而内联 `pip install pyinstaller` 不在任何清单里、Dependabot 看不见它。
BUILD_TOOLS = ("pyinstaller",)

# 清单行只接受“name>=X.Y.Z”与“name==X.Y.Z”两种写法：extras（name[extra]）、
# 环境标记（; python_version>=...）、裸包名、<= / != / 区间限定一律当场拒收，
# 不静默当成“没有下限”放过（那会让守卫失去牙）。
_REQ_RE = re.compile(
    r"^(?P<name>[A-Za-z0-9._-]+)\s*(?P<op>>=|==)\s*(?P<ver>\d[^\s;#\[]*)$"
)

# lock 的一个条目：name==version [\]，随后若干 `    --hash=sha256:<64 hex>` 续行。
_LOCK_ENTRY = re.compile(r"^(?P<name>[A-Za-z0-9._-]+)==(?P<ver>[^\s\\]+)\s*\\?$")
_LOCK_HASH = re.compile(r"^\s*--hash=(?P<algo>[a-z0-9]+):(?P<digest>[0-9a-f]+)\s*\\?$")


def _canon(name: str) -> str:
    """PEP 503 归一化包名（大小写与 -_. 差异不作区别）。"""
    return re.sub(r"[-_.]+", "-", name).lower()


def _ver(text: str) -> Version:
    """PEP 440 版本比较入口：非标准版本串直接报错，不当 0 处理。"""
    try:
        return Version(text.strip())
    except InvalidVersion as exc:
        raise AssertionError(f"无法解析的版本号：{text!r}") from exc


def _read_lines(filename: str) -> list:
    """读清单有效行。只剔行首或空白前的 # 注释（pip 规则），
    因此本守卫假定清单不用 URL/片段依赖（name @ https://...#egg=...）。"""
    path = ROOT / filename
    assert path.is_file(), f"缺少 {filename}"
    lines = []
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = re.sub(r"(^|\s)#.*$", "", raw).strip()
        if line:
            lines.append(line)
    return lines


def _parse_lock() -> tuple[dict, dict]:
    """把 lock 解析成 (name->version, name->[sha256...])。

    续行（--hash=...）归到上一条 name==version 名下；没有归属的 hash 续行、
    或条目后的续行既不是 hash 也不是新条目，一律当场报错——静默忽略等于
    让 hash 悄悄失效。
    """
    vers: dict = {}
    hashes: dict = {}
    current = None
    for raw in (ROOT / "requirements-lock.txt").read_text(encoding="utf-8").splitlines():
        line = re.sub(r"(^|\s)#.*$", "", raw).strip()
        if not line:
            continue
        m = _LOCK_ENTRY.match(line)
        if m:
            key = _canon(m.group("name"))
            assert key not in vers, (
                f"requirements-lock.txt 里 {m.group('name')} 出现多次"
                f"（{vers.get(key)} 与 {m.group('ver')}），请重生成而不是手改"
            )
            vers[key] = m.group("ver")
            hashes[key] = []
            current = key
            continue
        h = _LOCK_HASH.match(line)
        if h:
            assert current is not None, f"lock 里出现了没有归属的 hash 行：{line!r}"
            assert h.group("algo") == "sha256", (
                f"lock 只收 sha256（sha1/md5 不足以防篡改）：{line!r}"
            )
            digest = h.group("digest")
            assert len(digest) == 64, f"sha256 长度不对：{line!r}"
            hashes[current].append(digest)
            continue
        raise AssertionError(
            f"requirements-lock.txt 有无法解析的行：{line!r}"
            "（只允许 name==version 与其后的 --hash=sha256: 续行）"
        )
    return vers, hashes


def _lock_map() -> dict:
    """lock 的 name->version 表（其余守卫沿用这个入口）。"""
    return _parse_lock()[0]


def test_lock_entries_are_exact_pins():
    """lock 的每个条目都必须是 name==version：不接受 >=，也不接受 -e / URL 依赖。

    逐行检查时要跳过 hash 续行——那是以 `--hash=` 开头的合法续行，
    按旧口径（每行都必须含 ==）会被判成“非精确 pin”。
    """
    for line in _read_lines("requirements-lock.txt"):
        if _LOCK_HASH.match(line):
            continue                      # 合法的 --hash 续行
        assert "==" in line, f"lock 中出现非精确 pin 的行：{line!r}"
        assert not line.startswith(("-", "http://", "https://", "file:")), (
            f"lock 混入非常规条目：{line!r}"
        )
    for name, ver in _parse_lock()[0].items():
        assert name and ver, f"lock 条目残缺：{name!r} {ver!r}"
        _ver(ver)  # 版本号本身必须合 PEP 440


def test_every_locked_package_has_hashes():
    """每个 pin 都必须带 sha256，且同一个 hash 不重复。

    没有 hash 的条目在 --require-hashes 模式下会让整次安装直接报错；
    重复 hash 则说明生成脚本出错（同一制品被列两遍）。
    """
    vers, hashes = _parse_lock()
    missing = [n for n in vers if not hashes.get(n)]
    assert not missing, f"这些包没有 sha256：{missing}"
    for name, hs in hashes.items():
        assert len(hs) == len(set(hs)), f"{name} 的 hash 有重复条目"


# PyPI 上确实只有一个制品的包：它们无法“多列”，也不算缺陷。
# 目前是 pystray（纯 Python，只发了一个 wheel）。清单要与真实制品数对上，
# 不能为了让守卫好写就硬要求 >=2；但新增例外必须在这里写明理由。
_SINGLE_ARTIFACT_ALLOWED = {"pystray"}


def test_lock_declares_all_artifacts_not_just_one():
    """每个包要列出它在 PyPI 上的**全部**制品 hash（sdist + 各平台 wheel）。

    这条不是洁癖：只列一部分制品时，pip 会退回到“没被列出的那个制品”继续装。
    实测把 fastapi 的**单个** hash 改错，安装照样成功（它去装了 sdist）；
    把该包所有 hash 都改错才会被拒。所以“列全”是 hash 真正生效的前提。

    守卫能做到的是：不允许出现“只有一个 hash 但该包其实有多个制品”的情况。
    真正与 PyPI 对账请用文件头部给的重生成脚本（它会取 urls[] 的全量 digest）。
    """
    vers, hashes = _parse_lock()
    single = [n for n, hs in hashes.items()
              if len(hs) < 2 and n not in _SINGLE_ARTIFACT_ALLOWED]
    assert not single, (
        f"这些包只列了一个制品 hash，防篡改会形同虚设：{single}"
    )
    for n in _SINGLE_ARTIFACT_ALLOWED:
        assert n in vers, f"例外表里的 {n} 已不在 lock 中，请同步清理例外"


def test_manifest_direct_deps_are_pinned_not_below_floor():
    """两份清单的每个直接依赖都要在 lock 里出现，且冻结版本不低于清单下限。"""
    locked = _lock_map()
    for filename in MANIFESTS:
        for line in _read_lines(filename):
            m = _REQ_RE.match(line)
            assert m, (
                f"{filename} 的依赖行必须写成 name>=X.Y.Z 或 name==X.Y.Z；"
                f"extras / 环境标记 / 裸包名 / <= 本守卫不支持：{line!r}"
            )
            name, op, floor = m.group("name"), m.group("op"), m.group("ver")
            assert op == ">=", (
                f"{filename} 里的 {name} 用了 {op}；两份清单只写 >= 下限，"
                "精确 pin 一律交给 requirements-lock.txt"
            )
            name = _canon(name)
            assert name in locked, (
                f"{name} 在 {filename} 里有下限但 lock 里没有对应 pin，"
                "说明 lock 过期，请按 requirements-lock.txt 头部口径重生成"
            )
            assert _ver(locked[name]) >= _ver(floor), (
                f"lock 中 {name}=={locked[name]} 低于 {filename} 的下限 >={floor}"
            )


def test_security_baseline_not_regressed():
    """清单下限与 lock 都不得跌回已知有洞的版本（防手抖改小、防 lock 用旧环境重生成）。"""
    locked = _lock_map()
    # 同一包可能在两份清单里各写一个下限：逐条参与对账（后写不得掩盖前写），
    # 取到的是“哪份清单写了多低”的全量清单，而不是 last-wins。
    floors: dict = {}
    for filename in MANIFESTS:
        for line in _read_lines(filename):
            m = _REQ_RE.match(line)
            if m:
                floors.setdefault(_canon(m.group("name")), []).append(m.group("ver"))
    for name, baseline in SECURITY_BASELINE.items():
        assert name in floors, f"{name} 已从清单里消失，安全底线无人看守"
        for got in floors[name]:
            assert _ver(got) >= _ver(baseline), (
                f"{name} 清单下限 {got} 低于安全底线 {baseline}"
            )
        assert name in locked, f"{name} 不在 lock 里，构建可能装到未审计版本"
        assert _ver(locked[name]) >= _ver(baseline), (
            f"{name} 冻结版本 {locked[name]} 低于安全底线 {baseline}"
        )


def test_build_tool_is_frozen():
    """PyInstaller 必须被 lock 冻结，exe 构建才可复现、才被 Dependabot 盯上。

    注意 release.yml 现在按 **-r** 装这份 lock（带 hash 后不能再走 -c：
    约束文件里的 hash 与内联 `pip install pyinstaller` 会互相打架，
    实测报 “all requirements must have their versions pinned”）。
    """
    locked = _lock_map()
    for tool in BUILD_TOOLS:
        assert _canon(tool) in locked, f"{tool} 未被 lock 冻结，exe 构建不可复现"


def test_lock_body_is_sorted():
    """条目必须按 name==version 整行 casefold 升序（与文件头部重生成口径一致）。

    固定顺序不是为了好看：乱序的 lock 会让下次重生成产生整片 diff，
    把“到底哪个包变了”埋进噪声里，而依赖审查只需要看那一两行。
    hash 续行跟随其所属条目，不参与排序。
    """
    entries = []
    for raw in (ROOT / "requirements-lock.txt").read_text(encoding="utf-8").splitlines():
        line = re.sub(r"(^|\s)#.*$", "", raw).strip()
        m = _LOCK_ENTRY.match(line)
        if m:
            entries.append(f"{m.group('name')}=={m.group('ver')}")
    assert entries == sorted(entries, key=str.casefold), (
        "requirements-lock.txt 的条目乱序，请按该文件头部口径重生成（而不是手改）"
    )

def test_release_workflows_install_lock_as_requirements_not_constraints():
    """Windows 发版按 -r 装整份 lock；macOS 冒烟构建按 -c 约束，两边故意不同。

    两次实测把口径钉在这里：
    - Windows（release.yml）：lock 带 sha256 后 pip 自动进 --require-hashes，
      内联的 pip install pyinstaller 没 pin 会当场报 all requirements must
      have their versions pinned，所以必须 -r 整份装。
    - macOS（release-macos.yml）：同一份 lock 在 Windows 上生成，天生缺
      macOS 独有的传递依赖（pyinstaller->macholib、pystray->
      pyobjc-framework-Quartz->pyobjc-core），而 pyobjc 只发 macOS wheel，
      塞进跨平台 hash 清单会让 Windows 侧无制品可装。因此 macOS 退回
      版本冻结 + 约束模式；前提是那边产物只作 upload-artifact 冒烟、不进
      Release——下面三条一起守。
    """
    root = Path(__file__).resolve().parent.parent
    wf = root / ".github" / "workflows"

    def runs_of(name: str) -> str:
        text = (wf / name).read_text(encoding="utf-8")
        # 只看真正执行的 run 行：注释里提到 -c / -r 是说明性文字，不算违规
        return chr(10).join(ln for ln in text.splitlines()
                            if ln.strip().startswith(("run:", "pip install")))

    win = runs_of("release.yml")
    assert "requirements-lock.txt" in win, "release.yml 没有装 lock"
    assert re.search(r"-r requirements-lock\.txt", win), (
        "release.yml 必须以 -r 安装整份 lock（hash 校验是 Windows exe 的完整性依据）"
    )
    assert "-c requirements-lock.txt" not in win

    mac_text = (wf / "release-macos.yml").read_text(encoding="utf-8")
    mac = runs_of("release-macos.yml")
    assert "requirements-lock.txt" in mac_text, "macOS 的版本约束要从 lock 派生"
    assert "-c _constraints.txt" in mac, (
        "release-macos.yml 应当用从 lock 派生的纯版本清单作约束"
    )
    assert "-c requirements-lock.txt" not in mac, (
        "带 hash 的 lock 即便当 -c 用也会触发 --require-hashes，macOS 上必然失败"
    )
    assert "upload-artifact" in mac_text, "macOS 产物应只作构建产物上传"
    assert "gh release" not in mac_text, (
        "macOS 产物若也发进 Release，就必须与 exe 同级做 hash 校验；否则只该作冒烟产物"
    )




# 有些依赖只在**别的平台**上被要求，却必须出现在这份 Windows 生成的 lock 里：
# release.yml（Windows，hash 校验）与 macOS 的约束安装都从这份 lock 取版本，
# 在 Windows 上重生成会把这类条目漏掉（v0.19.0 实测：macholib 缺失导致
# macOS 发版报 “In --require-hashes mode, all requirements must have their
# versions pinned”）。
_CROSS_PLATFORM_SIBLINGS = {
    # PyInstaller 在 macOS 上要 macholib，Windows 上不装 → 只会被漏掉
    "macholib": "PyInstaller 的 macOS 传递依赖",
}

def test_cross_platform_siblings_are_frozen():
    """别的平台才需要的传递依赖也得 pin 住，否则那条平台的发版装不起来。"""
    vers, hashes = _parse_lock()
    for name, why in _CROSS_PLATFORM_SIBLINGS.items():
        key = _canon(name)
        assert key in vers, (
            f"{name}（{why}）不在 lock 里：在 Windows 上重生成 lock 会把这条漏掉，"
            "macOS 发版的 --require-hashes 安装会当场失败"
        )
        assert hashes.get(key), f"{name} 没有 sha256，--require-hashes 下等于没锁"


def test_pyproject_dependencies_meet_security_baseline():
    """pyproject.toml 的 [project].dependencies 须满足安全底线且不低于 requirements.txt 下限。"""
    data = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    pyproj_floors: dict[str, list[Version]] = {}
    for raw in data.get("project", {}).get("dependencies", []):
        req = Requirement(raw)
        key = _canon(req.name)
        ge_specs = [s for s in req.specifier if s.operator == ">="]
        assert ge_specs, f"pyproject.toml 依赖 {raw!r} 必须使用 >= 下限"
        for spec in ge_specs:
            pyproj_floors.setdefault(key, []).append(_ver(spec.version))

    for name, baseline in SECURITY_BASELINE.items():
        assert name in pyproj_floors, (
            f"pyproject.toml 缺少安全底线包 {name}"
        )
        for got in pyproj_floors[name]:
            assert got >= _ver(baseline), (
                f"pyproject.toml 中 {name}>={got} 低于安全底线 {baseline}"
            )

    req_floors: dict[str, list[Version]] = {}
    for line in _read_lines("requirements.txt"):
        m = _REQ_RE.match(line)
        if m:
            req_floors.setdefault(_canon(m.group("name")), []).append(
                _ver(m.group("ver"))
            )
    for name in sorted(set(pyproj_floors) & set(req_floors)):
        min_req = max(req_floors[name])
        for got in pyproj_floors[name]:
            assert got >= min_req, (
                f"pyproject.toml 中 {name}>={got} 低于 requirements.txt 下限 >={min_req}"
            )
