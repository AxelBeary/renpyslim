"""WebP option labels must point to the corresponding control in each locale."""
import json
import re
from pathlib import Path

import pytest
from PIL import Image

from rtools import pipeline
from rtools.config import OptimizeOptions
from tests.factories import make_renpy_dist, make_renpy_project
from tests.test_i18n import HTML_PATH, LANGS, _i18n_src, _lang_block


def _label(lang, key):
    block = _lang_block(_i18n_src(), lang)
    match = re.search(rf'^\s*{key}:\s*', block, re.M)
    assert match, (lang, key)
    return json.JSONDecoder().raw_decode(block[match.end():])[0]


@pytest.mark.parametrize("lang", LANGS)
def test_webp_hint_names_dist_control(lang):
    title = _label(lang, "opt_remap").split("<br>", 1)[0]
    # The control title ends with the localized experimental qualifier.
    assert title.rsplit(" (", 1)[0].split("（", 1)[0] in _label(lang, "opt_webp")


def test_webp_default_matches_chinese():
    html = HTML_PATH.read_text(encoding="utf-8")
    label = _label("zh", "opt_webp").replace("class='hint'", 'class="hint"')
    assert f'data-i18n="opt_webp">{label}</span>' in html


@pytest.mark.parametrize("convert,remap,source,expected", [
    (False, False, False, False),
    (True, False, False, False),
    (False, True, False, True),
    (False, False, True, True),
])
def test_webp_in_built_game(tmp_path, convert, remap, source, expected):
    dist = make_renpy_dist(tmp_path, with_rpa=False)
    game = dist / "game"
    (game / "script_version.txt").write_text("(8, 3, 2)", encoding="utf-8")
    if source:
        (game / "script.rpy").write_text('image bg = "images/bg_room.png"\n', encoding="utf-8")
    Image.linear_gradient("L").resize((1200, 800)).convert("RGB").save(game / "images/bg_room.png")
    opts = OptimizeOptions(preset="aggressive", convert_png_webp=convert, experimental_remap=remap)
    result = pipeline.run_dist(str(dist), opts, str(tmp_path / "w"), str(tmp_path / "o"))
    base = Path(result["working_dir"]) / "game/images/bg_room"
    assert base.with_suffix(".webp").exists() == expected
    assert base.with_suffix(".png").exists() != expected


@pytest.mark.parametrize("convert", [True, False])
def test_project_conversion_switch(tmp_path, convert):
    project = make_renpy_project(tmp_path)
    image = project / "game/images/bg_room.png"
    Image.linear_gradient("L").resize((1200, 800)).convert("RGB").save(image)
    opts = OptimizeOptions(preset="balanced", convert_png_webp=convert)
    result = pipeline.run_project(str(project), opts, str(tmp_path / "w"), str(tmp_path / "o"))
    assert (Path(result["working_dir"]) / "game/images/bg_room.webp").exists() == convert
