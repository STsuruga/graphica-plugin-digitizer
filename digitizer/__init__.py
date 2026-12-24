"""グラフのデジタイズ(Graphica プラグイン、P-115)。"""

MENU_TEXT = "グラフをデジタイズ..."


def _open_window(ctx):
    from .window import window_for
    window_for(ctx).open()


def register(api):
    api.register_menu_action(MENU_TEXT, _open_window)
