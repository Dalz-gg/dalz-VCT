"""ピン止めパネルの作り方の登録先（各Cogがここに登録し、cogs/sticky.py が送り直しに使う）"""

# 種類 → (表示名, async def build(bot, channel) -> channel.send に渡す引数)
PANELS = {}


def sticky_panel(kind: str, label: str):
    def wrap(build):
        PANELS[kind] = (label, build)
        return build
    return wrap
