"""トランプのカードの絵（ブラックジャック用のアプリ絵文字）。

52枚（キーは card_s1 〜 card_c13。s♠ h♥ d♦ c♣、1=A 11=J 12=Q 13=K）と、伏せたカードの裏（card_back）。
マークは図形で描くのでフォントが無くても描ける。数字・文字は data/font.ttf（無ければ Pillow の標準フォント）。
絵を変えたら CARD_VERSION を上げる（起動時に描き直して登録し直す）。
"""
from io import BytesIO

from PIL import Image, ImageDraw, ImageFont

from economy import config

CARD_VERSION = 1
SUITS = ("s", "h", "d", "c")
KEYS = [f"card_{s}{n}" for s in SUITS for n in range(1, 14)] + ["card_back"]

SIZE = 128
SS = 4  # きれいに縮めるため、4倍の大きさで描いてから縮める
RED, BLACK = (226, 50, 68), (22, 26, 33)
FACE, EDGE = (250, 249, 246), (205, 208, 214)
BACK, BACK_EDGE, BACK_LINE = (12, 20, 32), (53, 211, 242), (76, 157, 255)
NAMES = {1: "A", 11: "J", 12: "Q", 13: "K"}


def _font(px: int):
    try:
        return ImageFont.truetype(config.DEFAULT_FONT_PATH, px)
    except OSError:
        return ImageFont.load_default(size=px)


def _suit(d: ImageDraw.ImageDraw, suit: str, cx: float, cy: float, r: float, fill):
    """マークを (cx, cy) を中心に、半径 r くらいの大きさで描く"""
    if suit == "d":
        d.polygon([(cx, cy - r), (cx + r * 0.78, cy), (cx, cy + r), (cx - r * 0.78, cy)], fill=fill)
        return
    if suit == "h":
        rr = r * 0.52
        d.ellipse([cx - r, cy - r * 0.75, cx - r + 2 * rr, cy - r * 0.75 + 2 * rr], fill=fill)
        d.ellipse([cx + r - 2 * rr, cy - r * 0.75, cx + r, cy - r * 0.75 + 2 * rr], fill=fill)
        d.polygon([(cx - r * 0.98, cy - r * 0.12), (cx + r * 0.98, cy - r * 0.12), (cx, cy + r)], fill=fill)
        return
    if suit == "s":
        rr = r * 0.5
        d.polygon([(cx, cy - r), (cx + r * 0.98, cy + r * 0.12), (cx - r * 0.98, cy + r * 0.12)], fill=fill)
        d.ellipse([cx - r, cy - r * 0.2, cx - r + 2 * rr, cy - r * 0.2 + 2 * rr], fill=fill)
        d.ellipse([cx + r - 2 * rr, cy - r * 0.2, cx + r, cy - r * 0.2 + 2 * rr], fill=fill)
    else:  # c
        rr = r * 0.44
        d.ellipse([cx - rr, cy - r, cx + rr, cy - r + 2 * rr], fill=fill)
        d.ellipse([cx - r, cy - r * 0.25, cx - r + 2 * rr, cy - r * 0.25 + 2 * rr], fill=fill)
        d.ellipse([cx + r - 2 * rr, cy - r * 0.25, cx + r, cy - r * 0.25 + 2 * rr], fill=fill)
        d.ellipse([cx - rr * 0.6, cy - r * 0.35, cx + rr * 0.6, cy + r * 0.25], fill=fill)
    # 軸（♠ ♣）
    d.polygon([(cx, cy + r * 0.1), (cx + r * 0.36, cy + r * 1.05), (cx - r * 0.36, cy + r * 1.05)], fill=fill)


def _card_box():
    s = SIZE * SS
    return [s * 0.13, s * 0.015, s * 0.87, s * 0.985]


def _png(img: Image.Image) -> bytes:
    img = img.resize((SIZE, SIZE), Image.LANCZOS)
    buf = BytesIO()
    img.save(buf, "PNG", optimize=True)
    return buf.getvalue()


def render_card(key: str) -> bytes:
    """カード1枚の絵（128x128 の PNG・背景は透明）"""
    s = SIZE * SS
    img = Image.new("RGBA", (s, s), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    x0, y0, x1, y1 = _card_box()
    radius = s * 0.09
    if key == "card_back":
        d.rounded_rectangle([x0, y0, x1, y1], radius=radius, fill=BACK, outline=BACK_EDGE, width=int(s * 0.035))
        m = s * 0.09
        ix0, iy0, ix1, iy1 = x0 + m, y0 + m, x1 - m, y1 - m
        d.rounded_rectangle([ix0, iy0, ix1, iy1], radius=radius * 0.5, outline=BACK_LINE, width=int(s * 0.014))
        step = s * 0.085
        y = iy0 - (ix1 - ix0)
        while y < iy1:  # 斜めの格子
            d.line([(ix0, y), (ix1, y + (ix1 - ix0))], fill=BACK_LINE + (110,), width=int(s * 0.008))
            d.line([(ix0, y + (ix1 - ix0)), (ix1, y)], fill=BACK_LINE + (110,), width=int(s * 0.008))
            y += step
        cx, cy = s / 2, s / 2
        r = s * 0.13
        d.polygon([(cx, cy - r), (cx + r, cy), (cx, cy + r), (cx - r, cy)], fill=BACK, outline=BACK_EDGE, width=int(s * 0.02))
        d.polygon([(cx, cy - r * 0.45), (cx + r * 0.45, cy), (cx, cy + r * 0.45), (cx - r * 0.45, cy)], fill=BACK_EDGE)
        # 外側の格子のはみ出しを切る
        mask = Image.new("L", (s, s), 0)
        ImageDraw.Draw(mask).rounded_rectangle([x0, y0, x1, y1], radius=radius, fill=255)
        img.putalpha(mask)
        return _png(img)

    suit, num = key[5], int(key[6:])
    color = RED if suit in ("h", "d") else BLACK
    d.rounded_rectangle([x0, y0, x1, y1], radius=radius, fill=FACE, outline=EDGE, width=int(s * 0.02))
    label = NAMES.get(num, str(num))
    font = _font(int(s * (0.36 if len(label) > 1 else 0.44)))
    d.text((x0 + s * 0.06, y0 + s * 0.02), label, font=font, fill=color, anchor="lt", stroke_width=int(s * 0.012), stroke_fill=color)
    _suit(d, suit, s * 0.62, s * 0.7, s * 0.17, color)  # 右下に大きなマーク
    return _png(img)
