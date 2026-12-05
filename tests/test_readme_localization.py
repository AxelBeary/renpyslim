"""文档本地化完整性守卫：界面八语必须有对应 README，结构与中文版一致。

背景：七份译文放在 `docs/README.<语言码>.md`，界面语言表在
`web/static/i18n.js` 的 `LANGS`。两者一旦脱钩（加了界面语言却没文档，或译文
漏了一整节），用户看到的就是"切了语言却没有对应文档"。本文件把这两件事
变成机械对账——和界面字典完整性（tests/test_i18n.py）是同一个口径的两半。
"""
from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DOCS = ROOT / "docs"


def _ui_languages() -> list:
    src = (ROOT / "web" / "static" / "i18n.js").read_text(encoding="utf-8")
    block = re.search(r"const LANGS = \{(.*?)\};", src, re.S)
    assert block, "i18n.js 里找不到 LANGS 语言表"
    return re.findall(r"([a-z]{2}):", block.group(1))


def test_every_ui_language_has_a_readme():
    """界面上的每种语言都要有对应 README（中文是仓库根那份）。"""
    langs = _ui_languages()
    assert len(langs) == 8, f"界面语言表变了：{langs}"
    assert (ROOT / "README.md").is_file(), "中文 README 应当在仓库根"
    missing = [c for c in langs
               if c != "zh" and not (DOCS / f"README.{c}.md").is_file()]
    assert not missing, f"这些界面语言缺对应文档：{missing}"


def test_translated_readmes_keep_structure_and_language_switcher():
    """译文必须保留语言切换器与章节结构（漏整节是典型漂移）。"""
    zh = (ROOT / "README.md").read_text(encoding="utf-8")
    want = len(re.findall(r"(?m)^## ", zh))
    assert want >= 10, f"中文 README 的章节数看起来不对：{want}"
    for code in _ui_languages():
        if code == "zh":
            continue
        text = (DOCS / f"README.{code}.md").read_text(encoding="utf-8")
        assert text.startswith("# RenPySlim"), f"{code} 译文标题格式不对"
        assert "../README.md" in text, f"{code} 的语言切换器缺少回中文的链接"
        got = len(re.findall(r"(?m)^## ", text))
        assert got == want, (
            f"{code} 译文有 {got} 个二级标题，中文版有 {want} 个——"
            "译文可能漏了整节"
        )
