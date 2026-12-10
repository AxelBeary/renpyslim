"""默认配置：压缩档位、保底字符集、体积阈值。

所有默认值遵循需求基线：均衡档为开箱默认，默认安全可反悔。
"""
from __future__ import annotations

import fnmatch
from typing import Optional
import tomllib
from pathlib import Path
from dataclasses import dataclass, field, asdict

# ---------------------------------------------------------------------------
# 压缩档位
# ---------------------------------------------------------------------------

@dataclass
class Preset:
    name: str
    label: str                 # 给人看的名称
    image_quality: int         # JPG/WebP 质量
    png_to_webp: bool          # 是否把 PNG 转成 WebP（仅工程模式，会改引用）
    audio_bitrate_k: int       # OGG 音频码率
    font_subset: bool          # 是否做字体瘦身
    min_size_kb: int           # 小于该体积的文件直接跳过（已降到极低，小文件也要榨）


PRESETS: dict[str, Preset] = {
    "conservative": Preset(
        name="conservative", label="保守档（画质优先）",
        # 用户拍板（2026-08-17）：默认首选画质优先——q95 接近视觉无损；
        # WebP q95 同样接近视觉无损但体积显著更小，故开启转换；
        # 体积门槛降到 1KB：几十 KB 的小图转 WebP 后只剩几 KB，
        # 数量又多，能榨的每一丝都榨干（多核放开后处理成本不再是理由）
        image_quality=95, png_to_webp=True, audio_bitrate_k=192,
        font_subset=True, min_size_kb=1,
    ),
    "balanced": Preset(
        name="balanced", label="均衡档",
        image_quality=85, png_to_webp=True, audio_bitrate_k=128,
        font_subset=True, min_size_kb=1,
    ),
    "aggressive": Preset(
        name="aggressive", label="激进档（体积优先）",
        image_quality=70, png_to_webp=True, audio_bitrate_k=96,
        font_subset=True, min_size_kb=1,
    ),
}
# 用户拍板（2026-08-17）：默认档位改为画质优先的保守档
DEFAULT_PRESET = "conservative"

# ---------------------------------------------------------------------------
# 体积阈值（分析报告用）
# ---------------------------------------------------------------------------

LARGE_IMAGE_KB = 1024          # 图片超过 1MB 标记为"偏大"
HUGE_IMAGE_KB = 4096           # 超过 4MB 标记为"巨大"
LARGE_AUDIO_KB = 2048          # 音频超过 2MB 提示关注
LARGE_FONT_KB = 4096           # 字体超过 4MB 提示瘦身收益大
LARGE_VIDEO_KB = 10240         # 视频超过 10MB 提示关注
HIGH_AUDIO_BITRATE = 192       # kbps 以上视为可压缩

# ---------------------------------------------------------------------------
# 保底字符集（字体瘦身的第二层防线）
# ---------------------------------------------------------------------------

# 基础拉丁 + 数字 + 常用 ASCII 标点（默认开启）
BASE_LATIN = (
    "ABCDEFGHIJKLMNOPQRSTUVWXYZ"
    "abcdefghijklmnopqrstuvwxyz"
    "0123456789"
    " !\"#$%&'()*+,-./:;<=>?@[\\]^_`{|}~"
)

# 常用中文标点（默认开启）
# 注意：弯引号必须用 \u 转义写——直接写进源码时编辑器/引号配对
# 容易把它截断成 ASCII 引号（曾因此把 “”‘’ 四个字符弄丢）。
BASE_CJK_PUNCT = (
    "，。！？、；："
    "\u201c\u201d\u2018\u2019"   # “”‘’
    "（）《》〈〉【】—…·～￥"
)

# 全角符号（默认关闭，可勾选）
FULLWIDTH_SYMBOLS = (
    "ＡＢＣＤＥＦＧＨＩＪＫＬＭＮＯＰＱＲＳＴＵＶＷＸＹＺ"
    "ａｂｃｄｅｆｇｈｉｊｋｌｍｎｏｐｑｒｓｔｕｖｗｘｙｚ"
    "０１２３４５６７８９"
    "　！＂＃＄％＆＇（）＊＋，－．／：；＜＝＞？＠［＼］＾＿｀｛｜｝￣"
)

# 日文假名（默认关闭，可勾选）
HIRAGANA = "".join(chr(c) for c in range(0x3041, 0x3097))
KATAKANA = "".join(chr(c) for c in range(0x30A1, 0x30F7)) + "ー・"


@dataclass
class CharsetOptions:
    """字体瘦身的保底字符集开关 + 手动追加。

    字符集永远取全语言合集（多语言大包口径）；语言级的精确由
    逐字体的语言定向瘦身实现，不提供单语言发行过滤。
    """
    base_latin: bool = True
    cjk_punct: bool = True
    fullwidth: bool = False
    kana: bool = False
    extra_chars: str = ""      # 用户手动追加的字符

    def base_text(self) -> str:
        parts = []
        if self.base_latin:
            parts.append(BASE_LATIN)
        if self.cjk_punct:
            parts.append(BASE_CJK_PUNCT)
        if self.fullwidth:
            parts.append(FULLWIDTH_SYMBOLS)
        if self.kana:
            parts.append(HIRAGANA + KATAKANA)
        if self.extra_chars:
            parts.append(self.extra_chars)
        return "".join(parts)

    def to_dict(self) -> dict:
        return asdict(self)


# ---------------------------------------------------------------------------
# 优化选项总开关（对应界面上的勾选项）
# ---------------------------------------------------------------------------

@dataclass
class OptimizeOptions:
    preset: str = DEFAULT_PRESET
    do_images: bool = True
    do_audio: bool = True
    do_fonts: bool = True
    do_videos: bool = False        # 视频默认关闭（二期功能，兼容性风险最高）
    convert_png_webp: bool = True  # 跟随档位；模式 B 下强制忽略
    charset: CharsetOptions = field(default_factory=CharsetOptions)
    delete_unreferenced: bool = False   # 模式 B：默认只标记不删除
    quarantine_unused: bool = False  # 工程模式：确认无引用的资源移入隔离区（默认只报告）
    lint_fix: bool = False          # 优化后 lint 报错时自动回滚被牵连的改动（BACKLOG F5）
    png_quant: bool = False          # 实验性：PNG 有损量化深度压缩（BACKLOG B5）
    experimental_remap: bool = False  # 实验性：成品注入运行时重映射脚本（BACKLOG B9）
    experimental_av1: bool = False   # 实验性：视频用 AV1 编码（官方支持且更省，仅 8.0+ 引擎能放）
    experimental_decompile: bool = False  # 实验性：反编译 rpyc 解锁无源码成品的格式转换（unrpyc）
    use_cache: bool = True            # 增量缓存（BACKLOG B6）
    in_place: bool = False   # 直接修改原件（危险）：默认关，开启后流水线会强制先备份

    # ------------------------------------------------------------------
    # ⚠ 以下是**尚未接进流水线**的扩展字段（2026-12-05 复核确认）
    #
    # 实测：这 9 个字段在 rtools/ web/ cli.py main.py 里**零个读取点**
    # （grep "options.<field>" 全仓为空），CLI 与 Web 也没有任何入口能把
    # 它们设成非默认值。也就是说改它们不会改变任何行为——它们目前只是
    # 给后续接线预留的位置。
    #
    # 留着的理由：对应的能力函数（safe_downscale_image / optimize_audio_opus /
    # build_rpa_archive_script / load_project_config）都已实现且有单测，
    # 接线时直接读这些字段即可，不必再动数据结构。
    #
    # 别做的事：不要因为"字段在这儿"就以为功能已生效；也不要在没接线的情况下
    # 把它们的默认值改成"开启"——那会让配置看起来能调、实际调不动。
    # 接线时请连同 CLI/Web 入口一起加，并在同一次改动里补上端到端用例。
    # ------------------------------------------------------------------
    max_image_dim: int = 0          # 0 = 不缩放；>0 时按长边等比降采样（默认豁免 gui/ 与雪碧图）
    audio_codec: str = "vorbis"     # "vorbis" | "opus"
    audio_channels: int = 0         # 0 = 保持原声道；1 = 单声道降混
    archive_strategy: str = "single"  # "none" | "single" | "by-type"
    profile: Optional[str] = None   # None | "steam" | "itch" | "mobile"
    exclude_globs: list[str] = field(default_factory=list)
    image_quality_override: Optional[int] = None
    audio_bitrate_override: Optional[int] = None
    workers: Optional[int] = None

    def preset_obj(self) -> Preset:
        return PRESETS.get(self.preset, PRESETS[DEFAULT_PRESET])

    def to_dict(self) -> dict:
        d = asdict(self)
        return d


def default_options() -> OptimizeOptions:
    return OptimizeOptions()


TARGET_PROFILES: dict[str, dict] = {
    "steam": {
        "preset": "conservative",
        "archive_strategy": "by-type",
        "budget_mb": None,
        "desc": "Steam 发布：画质优先 + 按资产类型拆分 RPA（热修增量更新友好）",
    },
    "itch": {
        "preset": "balanced",
        "archive_strategy": "by-type",
        "budget_mb": 1024,
        "desc": "itch.io 发布：均衡瘦身 + 1GB 免费直传体积预警 + 按类型分包",
    },
    "mobile": {
        "preset": "balanced",
        "archive_strategy": "none",
        "audio_codec": "opus",
        "max_image_dim": 1280,
        "budget_mb": 500,
        "desc": "Android / 移动端：Opus 音频 + 720p 安全降采样 + 显存友好",
    },
}


@dataclass
class ProjectRule:
    pattern: str
    exclude: bool = False
    image_quality: Optional[int] = None
    max_image_dim: Optional[int] = None
    audio_codec: Optional[str] = None
    audio_bitrate_k: Optional[int] = None
    audio_channels: Optional[int] = None


@dataclass
class ProjectConfig:
    defaults: dict = field(default_factory=dict)
    exclude: list[str] = field(default_factory=list)
    rules: list[ProjectRule] = field(default_factory=list)

    def is_excluded(self, rel: str) -> bool:
        """是否排除该资产。判定只此一处，resolve_for_asset 直接委托过来。

        之前这里和 resolve_for_asset 各算一遍，结论会相反：
        规则 `images/*.png exclude` + `images/keep/*.png 不排除` 时，
        is_excluded 说 False（后者覆盖前者），resolve_for_asset 却说 True
        （它把 exclude 当单向锁，只能置 True 不能置回 False）。
        同一份配置两种答案，接线后必然出现“用户以为排除了、其实没排”。
        """
        return bool(self.resolve_for_asset(rel)["exclude"])

    def resolve_for_asset(self, rel: str) -> dict:
        """按声明顺序解析单个资产（相对 game/ 的 POSIX 路径）的覆写参数。

        规则语义：**后匹配者覆盖先匹配者**，一条规则能把上游的 exclude
        重新改回 False。exclude 列表（顶层 `exclude` / `[defaults]`）先
        作为种子生效，规则可以再覆盖它。
        """
        norm = rel.replace("\\", "/").lstrip("/")
        out: dict = {
            "exclude": any(fnmatch.fnmatch(norm, pat) for pat in self.exclude)
        }
        for r in self.rules:
            if fnmatch.fnmatch(norm, r.pattern):
                out["exclude"] = bool(r.exclude)
                if r.image_quality is not None:
                    out["image_quality"] = r.image_quality
                if r.max_image_dim is not None:
                    out["max_image_dim"] = r.max_image_dim
                if r.audio_codec is not None:
                    out["audio_codec"] = r.audio_codec
                if r.audio_bitrate_k is not None:
                    out["audio_bitrate_k"] = r.audio_bitrate_k
                if r.audio_channels is not None:
                    out["audio_channels"] = r.audio_channels
        return out


def load_project_config(path: str | Path) -> ProjectConfig:
    """加载工程根目录下的 renpyslim.toml（或显式指定配置文件）。"""
    p = Path(path)
    explicit = not p.is_dir()
    cfg_file = p / "renpyslim.toml" if not explicit else p
    if not cfg_file.is_file():
        if explicit:
            # 用户点名的配置文件不存在 = 他的规则一条都没生效，这不能静默：
            # 照常跑下去会得到“看起来按配置跑了、其实全是默认值”的结果。
            raise ValueError(f"配置文件不存在：{cfg_file}")
        # 工程目录里没有 renpyslim.toml 是正常情况（可选配置文件）
        return ProjectConfig()
    try:
        # utf-8-sig：Windows 记事本存 UTF-8 默认带 BOM，普通 utf-8 解码会
        # 在第一个键上报 TOMLDecodeError，用户只会以为自己写错了语法。
        text = cfg_file.read_text(encoding="utf-8-sig")
        raw = tomllib.loads(text)
    except tomllib.TOMLDecodeError as exc:
        raise ValueError(f"{cfg_file.name} 语法错误：{exc}") from exc
    allowed_top = {"defaults", "exclude", "rules"}
    unknown = set(raw.keys()) - allowed_top
    if unknown:
        raise ValueError(f"renpyslim.toml 包含未知顶级配置节：{sorted(unknown)}")

    # [[rules]] 内部同样收白名单：拼错的键（image_qualty=50）若被静默忽略，
    # 用户会看到“规则明明写了却不生效”，而这比直接报错难查得多。
    allowed_rule = {"pattern", "exclude", "image_quality", "max_image_dim",
                    "audio_codec", "audio_bitrate_k", "audio_channels"}
    rules = []
    for item in raw.get("rules", []):
        if not isinstance(item, dict) or not item.get("pattern"):
            raise ValueError("renpyslim.toml 中每条 [[rules]] 必须包含非空 pattern 字段")
        bad = set(item.keys()) - allowed_rule
        if bad:
            raise ValueError(
                f"renpyslim.toml 的 [[rules]] 含未知字段：{sorted(bad)}，"
                f"可用字段：{sorted(allowed_rule)}")
        rules.append(ProjectRule(
            pattern=str(item["pattern"]).replace("\\", "/"),
            exclude=bool(item.get("exclude", False)),
            image_quality=item.get("image_quality"),
            max_image_dim=item.get("max_image_dim"),
            audio_codec=item.get("audio_codec"),
            audio_bitrate_k=item.get("audio_bitrate_k"),
            audio_channels=item.get("audio_channels"),
        ))
    return ProjectConfig(
        defaults=dict(raw.get("defaults", {})),
        exclude=[str(x).replace("\\", "/") for x in [*raw.get("exclude", []), *raw.get("defaults", {}).get("exclude", [])]],
        rules=rules,
    )
