import os
import sys

import pytest
from conftest import requires_graphica

pytestmark = requires_graphica
testing = pytest.importorskip("graphica.plugin.testing")

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def check_loaded(folder, tmp_path):
    """本体と同じ経路で読み、画面まで作る(画面の import は遅延なので、作らないと誤りが分からない)。"""
    api, record = testing.load_plugin_like_graphica(folder, work_dir=str(tmp_path))
    assert record["error"] is None and not api.registration_errors
    ctx = testing.FakePluginContext(data_dir=str(tmp_path))
    api.menu_actions[0].callback(ctx)
    from PySide6.QtWidgets import QApplication
    window = next(w for w in QApplication.topLevelWidgets() if getattr(w, "ctx", None) is ctx)
    assert window.isVisible()
    window.close()
    window.deleteLater()


def test_loads_like_graphica(tmp_path):
    check_loaded(os.path.join(ROOT, "digitizer"), tmp_path)


def test_built_zip_installs_and_loads(tmp_path):
    sys.path.insert(0, os.path.join(ROOT, "scripts"))
    from build_zip import build_plugin_zip
    zip_path = build_plugin_zip("digitizer", out_dir=str(tmp_path / "dist"))
    (tmp_path / "plugins").mkdir()
    folder = testing.install_zip_like_graphica(zip_path, str(tmp_path / "plugins"))
    assert folder == "digitizer"
    check_loaded(str(tmp_path / "plugins" / folder), tmp_path)


def test_one_window_per_tab(tmp_path):
    from digitizer.window import window_for
    first, second = (testing.FakePluginContext(data_dir=str(tmp_path)) for _ in range(2))
    a, b = window_for(first), window_for(second)
    assert a is not b and window_for(first) is a
    import shiboken6
    shiboken6.delete(a)                 # タブを閉じると、ウィンドウも消える
    c = window_for(first)
    assert c is not a
    for w in (b, c):
        w.deleteLater()


def test_icons_exist():
    import re
    from digitizer import buttons, canvas, sidebar, window
    names = {i for _t, i in window.MODE_BUTTONS}
    for module in (canvas, sidebar, window):
        with open(module.__file__, encoding="utf-8") as f:
            text = f.read()
        names |= set(re.findall(r'IconButton\((?:"[^"]*"|[^,]*), "([a-z0-9-]+)"', text))
        names |= set(re.findall(r'load_icon\("([a-z0-9-]+)"', text)) | {"wave-sine", "chart-dots"}
    assert len(names) > 12
    folder = buttons._ICONS_DIR
    for name in names:
        assert os.path.exists(os.path.join(folder, f"{name}.svg")), name
    unused = {f[:-4] for f in os.listdir(folder) if f.endswith(".svg")} - names
    assert not unused
