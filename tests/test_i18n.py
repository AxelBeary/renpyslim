"""i18n 完整性回归测试：八本语言字典键必须齐全一致，页面键必须都有翻译。

这是"不引 TypeScript 也要字典类型安全"的平价方案：
任何一本字典漏键/页面新增 data-i18n 忘了翻译，这里立刻红。
字典与语言注册表在 i18n.js，页面键仍从 index.html 读取。
"""
import json
import re
from pathlib import Path

STATIC = Path(__file__).resolve().parent.parent / "web" / "static"
HTML_PATH = STATIC / "index.html"
I18N_PATH = STATIC / "i18n.js"
LANGS = ("zh", "en", "ru", "es", "pt", "tr", "de", "fr")

_STR_CHARS = "\"'`"
_KEY_FORM = re.compile(r"[a-z_$][a-z_0-9$]*")


def _src() -> str:
    return HTML_PATH.read_text(encoding="utf-8")


def _i18n_src() -> str:
    return I18N_PATH.read_text(encoding="utf-8")


def _skip_string(text: str, i: int) -> int:
    """text[i] 是引号；跳过整个字符串字面量（处理转义），返回结束引号下标。"""
    quote = text[i]
    i += 1
    n = len(text)
    while i < n:
        if text[i] == "\\":
            i += 2
            continue
        if text[i] == quote:
            return i
        i += 1
    return i


def _lang_block(src: str, lang: str) -> str:
    """截取 I18N 里某语言字典的完整内容。

    字符串感知的花括号配对扫描：值里的 {n} 占位符不算嵌套层级。
    """
    marker = f"\n{lang}: {{"
    start = src.index(marker) + len(marker) - 1   # 指向 "{"
    depth = 0
    i = start
    n = len(src)
    while i < n:
        c = src[i]
        if c in _STR_CHARS:
            i = _skip_string(src, i)
        elif c == "{":
            depth += 1
        elif c == "}":
            depth -= 1
            if depth == 0:
                return src[start:i + 1]
        i += 1
    raise AssertionError(f"语言字典 {lang} 花括号不配对")


def _js_object(src: str, marker: str):
    """截取 marker 后的 JSON 兼容对象字面量（字符串感知括号配对）。"""
    start = src.index(marker) + len(marker)
    while start < len(src) and src[start].isspace():
        start += 1
    assert src[start] == "{", f"{marker} 后不是对象字面量"
    depth = 0
    i = start
    while i < len(src):
        c = src[i]
        if c in _STR_CHARS:
            i = _skip_string(src, i)
        elif c == "{":
            depth += 1
        elif c == "}":
            depth -= 1
            if depth == 0:
                return json.loads(src[start:i + 1])
        i += 1
    raise AssertionError(f"{marker} 对象花括号不配对")


def _top_keys(block: str) -> set:
    """顶层键集合：逐字符扫描，仅取嵌套深度 1 处的 key:。

    正确处理一行多键（a: "1", b: "2"）与嵌套对象（kinds: { ... }）；
    字符串内的冒号与花括号不会误伤。
    """
    keys = set()
    depth = 0
    i = 0
    n = len(block)
    while i < n:
        c = block[i]
        if c in _STR_CHARS:
            i = _skip_string(block, i)
        elif c == "{":
            depth += 1
        elif c == "}":
            depth -= 1
        elif c == ":" and depth == 1:
            j = i - 1
            while j >= 0 and block[j] in " \t":
                j -= 1
            end = j + 1                          # 键的右边界（exclusive）
            while j >= 0 and (block[j].isalnum() or block[j] in "_$"):
                j -= 1
            key = block[j + 1:end]
            if key and _KEY_FORM.fullmatch(key):
                keys.add(key)
        i += 1
    return keys


def _skip_space(text: str, i: int) -> int:
    """跳过空白与 JS 注释（不跳过逗号）。"""
    n = len(text)
    while i < n:
        if text[i].isspace():
            i += 1
        elif text.startswith("//", i):
            j = text.find("\n", i)
            i = n if j < 0 else j + 1
        elif text.startswith("/*", i):
            j = text.find("*/", i + 2)
            i = n if j < 0 else j + 2
        else:
            break
    return i


def _read_key(text: str, i: int) -> tuple[str, int]:
    if text[i] in _STR_CHARS:
        end = _skip_string(text, i)
        return text[i + 1:end], end + 1
    j = i
    while j < len(text) and (text[j].isalnum() or text[j] in "_$"):
        j += 1
    return text[i:j], j


def _skip_value(text: str, i: int) -> int:
    """跳过值，停在当前对象层的逗号或右花括号前。"""
    n = len(text)
    if i < n and text[i] in _STR_CHARS:
        return _skip_string(text, i) + 1
    depth = 0
    while i < n:
        c = text[i]
        if c in _STR_CHARS:
            i = _skip_string(text, i) + 1
            continue
        if text.startswith("//", i):
            j = text.find("\n", i)
            i = n if j < 0 else j + 1
            continue
        if text.startswith("/*", i):
            j = text.find("*/", i + 2)
            i = n if j < 0 else j + 2
            continue
        if c in "{[(":
            depth += 1
        elif c in "}])":
            if depth == 0:
                return i
            depth -= 1
        elif c == "," and depth == 0:
            return i
        i += 1
    return i


def _key_paths(block: str, i: int, prefix: tuple[str, ...], out: set) -> int:
    """递归扫描 JS 对象字面量，收集 'a.b' 形式的完整键路径。"""
    assert block[i] == "{"
    i += 1
    n = len(block)
    while True:
        i = _skip_space(block, i)
        if i >= n:
            return i
        if block[i] == ",":
            i += 1
            continue
        if block[i] == "}":
            return i + 1
        key, i = _read_key(block, i)
        assert key, f"无法解析键：{block[max(0, i - 20):i + 20]!r}"
        i = _skip_space(block, i)
        assert i < n and block[i] == ":", f"键 {key} 后缺少冒号"
        i = _skip_space(block, i + 1)
        path = prefix + (key,)
        if i < n and block[i] == "{":
            i = _key_paths(block, i, path, out)
        else:
            out.add(".".join(path))
            i = _skip_value(block, i)


def _all_key_paths(block: str) -> set:
    out: set = set()
    _key_paths(block, 0, (), out)
    return out


def test_all_language_dicts_have_identical_keys():
    src = _i18n_src()
    keysets = {lang: _top_keys(_lang_block(src, lang)) for lang in LANGS}
    base = keysets["zh"]
    for lang in LANGS[1:]:
        missing = base - keysets[lang]
        extra = keysets[lang] - base
        assert not missing, f"{lang} 字典缺键：{sorted(missing)}"
        assert not extra, f"{lang} 字典多出键：{sorted(extra)}"


def test_nested_language_keys_match_including_stages_and_q_kinds():
    """顶层键相同还不够：嵌套对象（stages/q_kinds 等）缺键、改名也必须红。"""
    src = _i18n_src()
    keysets = {lang: _all_key_paths(_lang_block(src, lang)) for lang in LANGS}
    base = keysets["zh"]
    assert "stages.install" in base and "q_kinds.install" in base
    for lang in LANGS[1:]:
        missing = base - keysets[lang]
        extra = keysets[lang] - base
        assert not missing, f"{lang} 嵌套字典缺键：{sorted(missing)}"
        assert not extra, f"{lang} 嵌套字典多出键：{sorted(extra)}"


def test_every_page_i18n_key_is_translated():
    zh_keys = _top_keys(_lang_block(_i18n_src(), "zh"))
    used = set(re.findall(r'data-i18n(?:-ph)?="([^"]+)"', _src()))
    missing = used - zh_keys
    assert not missing, f"页面用到但 zh 字典没有的键：{sorted(missing)}"


def test_langs_registry_matches_dicts():
    """LANGS 注册表必须与字典一致（语言选择器选项的事实源）。"""
    src = _i18n_src()
    m = re.search(r"const LANGS = \{([^}]+)\}", src)
    assert m, "找不到 LANGS 注册表"
    registered = set(re.findall(r'(\w+):', m.group(1)))
    assert registered == set(LANGS), \
        f"LANGS 注册表 {registered} 与测试预期 {set(LANGS)} 不一致；" \
        "新增语言请同步更新本测试的 LANGS 常量"


def test_dependency_error_codes_cover_all_languages_and_placeholders():
    data = _js_object(_i18n_src(), "const ERROR_CODES = ")
    assert data
    placeholder = re.compile(r"\{([A-Za-z_]\w*)\}")
    for code, templates in data.items():
        assert list(templates) == list(LANGS), f"{code} 语言键顺序/数量不对"
        for lang in LANGS:
            assert isinstance(templates[lang], str) and templates[lang].strip(), \
                f"{code}.{lang} 为空"
        first = set(placeholder.findall(templates["zh"]))
        for lang in LANGS[1:]:
            assert set(placeholder.findall(templates[lang])) == first, \
                f"{code}.{lang} 占位符与 zh 不一致"
