"""FP・レベル・実績の案内パネル（Embed の description 1つ・fields なし）と、ダッシュボードから置けること。"""
import os
import sys

sys.path.append(os.path.dirname(os.path.dirname(__file__)))

from cogs import achievements, card  # noqa: F401（読み込むとパネルが登録される）
from economy.sticky import PANELS
from web.server import PANEL_KINDS


def test_panels_registered():
    for kind in ("wallet_panel", "level_panel", "achievement_panel"):
        assert kind in PANELS and kind in PANEL_KINDS


def test_level_panel_text():
    embed = card.level_panel_embed()
    text = embed.description
    assert not embed.fields and len(text) < 4096
    assert "+3 XP" in text and "Lv.10 = **8,100**" in text and "Lv.2 で 70" in text


def test_achievement_panel_text():
    embed = achievements.achievement_panel_embed()
    text = embed.description
    assert not embed.fields and len(text) < 4096
    assert f"**{len(achievements.ACHIEVEMENTS)}個**" in text and "シークレット" in text and "称号" in text


def test_level_gauge():
    assert card.level_gauge(0) == "░" * 12 and card.level_gauge(0.5) == "█" * 6 + "░" * 6
