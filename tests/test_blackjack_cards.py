"""ブラックジャックの Discord 表示: トランプの絵文字（economy/card_art.py）、カードの並べ方、
1コマずつ同じメッセージを書き直す動き（cogs/blackjack.py）。"""
import asyncio
import io
import os
import sys
import types

from PIL import Image

sys.path.append(os.path.dirname(os.path.dirname(__file__)))

from cogs import blackjack as bj
from economy import blackjack as rules
from economy import card_art, emojis


def game_from(deck_tail: list[str], actions=()):
    """山札の最後（引く順の逆）を決めて、公開用のゲームを作る"""
    deck = [c for c in (f"{s}{n}" for s in "shdc" for n in range(1, 14)) if c not in deck_tail] + list(reversed(deck_tail))
    state = rules.new_state(100, deck)
    for a in actions:
        rules.apply(state, a)
    return rules.public({"id": "g1", "state": state, "bet": 100, "created_at": "2026-01-01T00:00:00+00:00"}, balance=1000)


class FakeEmoji:
    def __init__(self, key):
        self.key = key

    def __str__(self):
        return f"<:dz_{self.key}:1>"


def with_card_emojis(monkeypatch):
    monkeypatch.setattr(emojis, "_emojis", {k: FakeEmoji(k) for k in card_art.KEYS})


def test_card_art_all_keys():
    assert len(card_art.KEYS) == 53 and len(set(card_art.KEYS)) == 53
    for key in card_art.KEYS:
        png = card_art.render_card(key)
        assert len(png) < 256 * 1024  # Discord の絵文字の上限
        img = Image.open(io.BytesIO(png))
        assert img.size == (128, 128) and img.mode == "RGBA"
        assert img.getpixel((2, 64))[3] == 0  # カードの外は透明
        assert len(f"{emojis.PREFIX}{key}") <= 32 and key.replace("_", "").isalnum()  # 絵文字の名前に使える文字だけ


def test_cards_lines(monkeypatch):
    with_card_emojis(monkeypatch)
    lines = bj.cards_lines(["s1", None])
    assert lines == ["## <:dz_card_s1:1> <:dz_card_back:1>", "`A♠` `??`"]  # 絵文字が上、文字が下
    monkeypatch.setattr(emojis, "_emojis", {})
    assert bj.cards_lines(["s1"]) == ["`A♠`"]  # 絵文字を登録できていなくても文字は出る
    assert bj.cards_lines([]) == ["-# 配っています…"]


def test_shown_score():
    assert bj.shown_score([]) == "…"
    assert bj.shown_score(["s10", None]) == "10 + ?"
    assert bj.shown_score(["s1", "h13"]) == "21"


def test_frames():
    # 引く順: あなた s9・ディーラー h10・あなた d7・ディーラー c6 → スタンドするとディーラーは 16 なので引く（s5 → 21）
    game = game_from(["s9", "h10", "d7", "c6", "s5"], actions=["stand"])
    assert game["status"] == "finished" and game["dealer"]["cards"] == ["h10", "c6", "s5"]
    assert [f["dealer"] for f in bj.dealer_frames(game)] == [["h10", "c6"], ["h10", "c6", "s5"]]
    start = game_from(["s9", "h10", "d7", "c6"])
    frames = bj.deal_frames(start)
    assert [f["hands"][0] for f in frames] == [["s9"], ["s9"], ["s9", "d7"], ["s9", "d7"]]
    assert [f["dealer"] for f in frames] == [[], ["h10"], ["h10"], ["h10", None]]  # 2枚目は伏せたまま


def test_embed_phases(monkeypatch):
    with_card_emojis(monkeypatch)
    game = game_from(["s9", "h10", "d7", "c6", "s5"], actions=["stand"])
    dealing = bj.game_embed(game, 900, phase="dealer", dealer=["h10", "c6"]).description
    assert "### ディーラー　16" in dealing and "負け" not in dealing and "<:dz_card_h10:1>" in dealing
    final = bj.game_embed(game, 900).description
    assert "### ディーラー　21" in final and "# 負け" in final and "<:dz_card_s5:1>" in final


class FakeResponse:
    def __init__(self, log):
        self.log = log

    async def edit_message(self, embed=None, view=None):
        self.log.append(("response", embed.description, view))

    async def send_message(self, embed=None, view=None, **kw):
        self.log.append(("send", embed.description, view))

    def is_done(self):
        return bool(self.log)


def test_animate_edits_same_message(monkeypatch):
    """配る・ディーラーが引くところは、新しいメッセージを送らずに同じメッセージを書き直す"""
    monkeypatch.setattr(bj, "DEAL_DELAY", 0)
    monkeypatch.setattr(bj, "DEALER_DELAY", 0)
    log = []

    async def edit_original_response(embed=None, view=None):
        log.append(("edit", embed.description, view))

    interaction = types.SimpleNamespace(response=FakeResponse(log), edit_original_response=edit_original_response)
    game = game_from(["s9", "h10", "d7", "c6", "s5"], actions=["stand"])

    async def main():
        await bj.animate(interaction, game, 900, bj.dealer_frames(game), "dealer", 0, first=True)

    asyncio.run(main())
    assert [kind for kind, _, _ in log] == ["response", "edit"]
    assert "16" in log[0][1] and "21" in log[1][1]
    assert not any(kind == "send" for kind, _, _ in log)


def test_locked_view_disables_buttons():
    game = game_from(["s9", "h10", "d7", "c6"])

    async def main():
        view = bj.locked(bj.BlackjackView(1, game, 1000))
        assert view.children and all(item.disabled for item in view.children)

    asyncio.run(main())

