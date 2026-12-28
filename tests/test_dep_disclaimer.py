"""依赖下载的免责声明门禁与文案回归测试（纯静态，不依赖浏览器）。"""
from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
INDEX = ROOT / "web" / "static" / "index.html"
APP = ROOT / "web" / "static" / "app.js"
I18N = ROOT / "web" / "static" / "i18n.js"

DISC_KEYS = ("dep_disc_title", "dep_disc_body", "dep_disc_check", "dep_disc_confirm")
LANG_COUNT = 8


def test_disclaimer_modal_requires_unchecked_by_default():
    html = INDEX.read_text(encoding="utf-8")
    assert 'id="depdisclaimermodal"' in html
    assert 'id="depdisclaimercheck"' in html
    assert 'id="depdisclaimerok"' in html
    assert 'role="dialog"' in html and 'aria-modal="true"' in html
    assert 'aria-labelledby="depdisclaimertitle"' in html
    assert 'aria-describedby="depdisclaimerbody"' in html
    body = re.search(r'<div[^>]*id="depdisclaimerbody"[^>]*>', html)
    assert body and 'tabindex="-1"' in body.group(0)
    # 复选框默认不勾选，确认按钮默认禁用
    chk = re.search(r'<input[^>]*id="depdisclaimercheck"[^>]*>', html)
    ok = re.search(r'<button[^>]*id="depdisclaimerok"[^>]*>', html)
    assert chk and ok
    assert "checked" not in chk.group(0)
    assert "disabled" in ok.group(0)


def test_install_dep_requires_disclaimer_confirmation_before_request():
    js = APP.read_text(encoding="utf-8")
    m = re.search(r"async function installDep\(id\) \{(.*?)\n\}", js, re.S)
    assert m, "找不到 installDep"
    body = m.group(1)
    assert "await depDisclaimerPromise()" in body
    assert body.index("await depDisclaimerPromise()") < body.index('api("/api/env/install"')
    assert "if (!agreed) return;" in body
    assert "disclaimer_ack: true" in body
    # 关闭弹窗必须检查勾选状态，且每次打开都会重置
    close = re.search(r"function closeDepDisclaimer\(okay\) \{(.*?)\n\}", js, re.S)
    assert close and "chk && chk.checked" in close.group(1)
    opened = re.search(r"function depDisclaimerPromise\(\) \{(.*?)\n\}", js, re.S)
    assert opened and "chk.checked = false" in opened.group(1)
    assert "ok.disabled = true" in opened.group(1)
    assert "body.focus" in opened.group(1) and "scrollTop = 0" in opened.group(1)
    bindings = re.search(r"function initDepDisclaimerBindings\(\) \{(.*?)\n\}", js, re.S)
    assert bindings
    assert 'addEventListener("change"' in bindings.group(1)
    assert "discOk.disabled = !discChk.checked" in bindings.group(1)
    assert 'discOk.addEventListener("click"' in bindings.group(1)
    assert 'discCancel.addEventListener("click"' in bindings.group(1)
    assert 'data-dep-disc-cancel' in bindings.group(1)
    assert "depdisclaimercheck" in js and "depdisclaimerok" in js


def test_disclaimer_modal_is_keyboard_accessible_and_focus_trapped():
    js = APP.read_text(encoding="utf-8")
    assert 'data-dep-disc-cancel' in INDEX.read_text(encoding="utf-8")
    handler = re.search(r'document\.addEventListener\("keydown", e => \{(.*?)\n  \}\);', js, re.S)
    assert handler, "找不到全局 keydown 处理"
    block = handler.group(1)
    assert "depdisclaimermodal" in block
    assert "closeDepDisclaimer(false)" in block
    assert "depdisclaimercheck" in block and "depdisclaimercancel" in block


def test_disclaimer_copy_exists_in_all_languages():
    src = I18N.read_text(encoding="utf-8")
    for key in DISC_KEYS:
        occurrences = len(re.findall(r'\b' + re.escape(key) + r'\s*:', src))
        assert occurrences == LANG_COUNT, f"{key} 应覆盖 {LANG_COUNT} 种语言，实际 {occurrences}"
    # 免责声明正文必须包含多段要点，且八语均有换行分段
    bodies = re.findall(r'dep_disc_body:\s*"((?:[^"\\]|\\.)*)"', src)
    assert len(bodies) == LANG_COUNT
    for body in bodies:
        assert "\\n" in body
        assert "SHA-256" in body
        assert "Gyan.dev" in body
        assert "OpenPGP" in body
        assert "WinGet" in body
        assert "checksums.txt" in body
        assert "BtbN" not in body
        assert "renpy.exe --version" in body and "ffmpeg.exe -version" in body
    limits = re.findall(r'env_install_limits:\s*"((?:[^"\\]|\\.)*)"', src)
    assert len(limits) == LANG_COUNT
    assert all("{dir}" in text for text in limits)
