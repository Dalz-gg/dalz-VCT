"""試合結果のカード画像（1200x630）。サイトと同じ赤・黒・白で、角は斜めに切る。ネットワークを使わない。

ロゴは呼ぶ側が取ってきた bytes を渡す（無い・壊れているときはロゴ無しで描く）。
"""
from __future__ import annotations

import io
import os

from PIL import Image, ImageDraw, ImageOps

from economy import config
from economy.apex_charts import _font as _dejavu
from economy.render import SCALE as S, _cut_corner_mask, load_font

W, H = 1200, 630
RED = (255, 70, 85)
BG = (15, 25, 35)
PANEL = (26, 36, 48)
HEAD = (8, 12, 18)
TEXT = (245, 246, 248)
MUTED = (120, 130, 145)


def _font(size: int):
    # data/font.ttf（日本語あり）が無い環境では DejaVu で描く
    if os.path.exists(config.DEFAULT_FONT_PATH):
        return load_font(None, size * S)
    return _dejavu(size * S, True)


def _fit(text: str, size: int, max_w: int, min_size: int = 16):
    """幅に収まるまで小さくし、それでも入らなければ … で切る"""
    while size > min_size and _font(size).getlength(text) > max_w * S:
        size -= 2
    f = _font(size)
    if f.getlength(text) > max_w * S:
        while text and f.getlength(text + "…") > max_w * S:
            text = text[:-1]
        text += "…"
    return text, f


def _text(d, x, y, text, font, fill, align="left"):
    w = font.getlength(text)
    x = x * S - (w / 2 if align == "center" else w if align == "right" else 0)
    d.text((x, y * S), text, font=font, fill=fill)


def _slant(x0, y0, x1, y1, k=14):
    """左下と右上を斜めに切った四角（平行四辺形）"""
    return [((x0 + k) * S, y0 * S), (x1 * S, y0 * S), ((x1 - k) * S, y1 * S), (x0 * S, y1 * S)]


def _logo(card: Image.Image, data: bytes | None, cx: int, y: int, size: int = 190):
    frame = size + 12
    fx, fy = (cx - frame // 2) * S, (y - 6) * S
    card.paste(Image.new("RGB", (frame * S,) * 2, PANEL), (fx, fy), _cut_corner_mask(frame * S))
    if not data:
        return
    try:
        logo = Image.open(io.BytesIO(data)).convert("RGBA")
    except Exception:
        return
    logo = ImageOps.contain(logo, (size * S - 24 * S,) * 2, Image.LANCZOS)
    card.paste(logo, (cx * S - logo.width // 2, (y + size // 2) * S - logo.height // 2), logo)


def render_result_card(m: dict, logos: dict | None = None) -> bytes:
    """m は VCT FAN の試合データ（results の1件）。logos は ロゴURL → bytes"""
    logos = logos or {}
    t1, t2 = m.get("team1") or {}, m.get("team2") or {}
    w = m.get("winner")
    card = Image.new("RGB", (W * S, H * S), BG)
    d = ImageDraw.Draw(card)

    # --- ヘッダー: 赤い斜めタグ＋大会名・ラウンド ---
    d.rectangle((0, 0, W * S, 76 * S), fill=HEAD)
    d.polygon([(0, 0), (290 * S, 0), (262 * S, 76 * S), (0, 76 * S)], fill=RED)
    _text(d, 36, 22, "MATCH RESULT", _font(28), TEXT)
    tour = (m.get("tournament") or {}).get("name") or ""
    sub = " / ".join(x for x in (m.get("stage"), m.get("round"), f"Bo{m['best_of']}" if m.get("best_of") else None) if x)
    s, f = _fit(tour, 26, 640)
    _text(d, 300, 10, s, f, TEXT)
    s, f = _fit(sub, 18, 640)
    _text(d, 300, 44, s, f, MUTED)
    _text(d, W - 36, 28, "VCT FAN", _font(20), MUTED, "right")

    # --- チーム（ロゴ・名前・勝者の帯） ---
    for i, (t, cx) in enumerate(((t1, 230), (t2, W - 230)), start=1):
        _logo(card, logos.get(t.get("logo")), cx, 112)
        s, f = _fit(t.get("name") or "TBD", 38, 380)
        _text(d, cx, 326, s, f, TEXT if w in (None, i) else MUTED, "center")
        if w == i:
            d.polygon(_slant(cx - 80, 384, cx + 80, 418), fill=RED)
            _text(d, cx, 388, "WINNER", _font(22), TEXT, "center")

    # --- シリーズスコア ---
    big = _font(150)
    s1, s2 = t1.get("score") or 0, t2.get("score") or 0
    _text(d, 515, 130, str(s1), big, TEXT if w != 2 else MUTED, "center")
    _text(d, 685, 130, str(s2), big, TEXT if w != 1 else MUTED, "center")
    d.polygon(_slant(578, 228, 622, 240, 6), fill=RED)
    _text(d, 600, 330, "FINAL", _font(22), MUTED, "center")

    # --- マップ別スコア ---
    maps = [x for x in m.get("maps") or [] if x.get("score1") is not None or x.get("score2") is not None][:5]
    if maps:
        gap, x0, x1 = 16, 40, W - 40
        bw = (x1 - x0 - gap * (len(maps) - 1)) / len(maps)
        for i, x in enumerate(maps):
            bx = x0 + i * (bw + gap)
            a, b = x.get("score1") or 0, x.get("score2") or 0
            d.polygon(_slant(bx, 462, bx + bw, 586, 18), fill=PANEL)
            d.polygon(_slant(bx, 580, bx + bw - 17, 586, 1), fill=RED if a != b else MUTED)
            _text(d, bx + 26, 474, f"MAP {x.get('order') or i + 1}", _font(16), MUTED)
            s, f = _fit(x.get("name") or "", 28, int(bw) - 48)
            _text(d, bx + 26, 496, s, f, TEXT)
            sf = _font(34)
            right = bx + bw - 30
            _text(d, right, 532, str(b), sf, TEXT if b > a else MUTED, "right")
            dash_x = right - sf.getlength(str(b)) / S - 10
            _text(d, dash_x, 532, "-", sf, MUTED, "right")
            _text(d, dash_x - sf.getlength("-") / S - 10, 532, str(a), sf, TEXT if a > b else MUTED, "right")

    out = io.BytesIO()
    card.resize((W, H), Image.LANCZOS).save(out, "PNG", optimize=True)
    return out.getvalue()
