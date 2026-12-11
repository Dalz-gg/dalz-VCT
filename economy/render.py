import asyncio
import os
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from functools import lru_cache
from io import BytesIO

from PIL import Image, ImageDraw, ImageFilter, ImageFont, ImageOps

from economy import config

CARD_W, CARD_H = 1200, 640
SCALE = 2  # 2倍で描いて縮小し、図形の縁を滑らかにする

TEXT = (245, 246, 248)
SUB = (205, 210, 220)
MUTED = (150, 158, 172)

_executor = ThreadPoolExecutor(max_workers=3)


@dataclass
class CardData:
    display_name: str
    username: str
    avatar_bytes: bytes
    level: int
    xp_in_level: int
    xp_needed: int
    progress: float
    total_xp: int
    rank: int
    dp: int
    wallet: bool
    messages: int
    vc_seconds: int
    achievements: int
    achievements_total: int
    bio: str = None
    title: str = None
    accent: str = config.DEFAULT_ACCENT
    background_path: str = None
    font_path: str = None


# ==========================================
# フォント
# ==========================================
@lru_cache(maxsize=64)
def load_font(path: str, size: int) -> ImageFont.FreeTypeFont:
    try:
        return ImageFont.truetype(path or config.DEFAULT_FONT_PATH, size)
    except OSError:
        return ImageFont.truetype(config.DEFAULT_FONT_PATH, size)


@lru_cache(maxsize=32)
def _font_charset(path: str) -> frozenset:
    """フォントが持っている文字の集合（絵文字などの文字化け防止用）"""
    try:
        from fontTools.ttLib import TTFont
        font = TTFont(path, fontNumber=0, lazy=True)
        return frozenset(font.getBestCmap() or {})
    except Exception:
        return frozenset()


def font_supports(path: str, text: str) -> bool:
    charset = _font_charset(path)
    return all(ord(c) in charset for c in text if not c.isspace())


def validate_font_file(path: str):
    """(読み込めるか, 日本語のかなを含むか)"""
    try:
        ImageFont.truetype(path, 20)
    except OSError:
        return False, False
    return True, font_supports(path, "あア漢")


def _segments(text: str, primary: str):
    """主フォントに無い文字はデフォルトフォントへ。どちらにも無い文字（絵文字など）は捨てる"""
    prim_set = _font_charset(primary)
    fallback = config.DEFAULT_FONT_PATH
    fb_set = _font_charset(fallback)
    segs = []
    for ch in text:
        if ch.isspace() or ord(ch) in prim_set:
            path = primary
        elif ord(ch) in fb_set:
            path = fallback
        else:
            continue
        if segs and segs[-1][0] == path:
            segs[-1][1] += ch
        else:
            segs.append([path, ch])
    return segs


def text_width(text: str, font_path: str, size: int) -> int:
    return sum(int(load_font(p, size).getlength(s)) for p, s in _segments(text, font_path))


def draw_text(draw, xy, text, font_path, size, fill, anchor_right=False, shadow=True):
    x, y = xy
    if anchor_right:
        x -= text_width(text, font_path, size)
    for path, seg in _segments(text, font_path):
        font = load_font(path, size)
        if shadow:
            draw.text((x + 2 * SCALE, y + 2 * SCALE), seg, font=font, fill=(0, 0, 0, 150))
        draw.text((x, y), seg, font=font, fill=fill)
        x += font.getlength(seg)


def fit_size(text, font_path, max_size, max_width, min_size=12):
    size = max_size
    while size > min_size and text_width(text, font_path, size) > max_width:
        size -= 2
    return size


def truncate(text, font_path, size, max_width):
    if text_width(text, font_path, size) <= max_width:
        return text
    while text and text_width(text + "…", font_path, size) > max_width:
        text = text[:-1]
    return text + "…"


# ==========================================
# 色・背景
# ==========================================
def hex_to_rgb(value: str, default=config.DEFAULT_ACCENT):
    value = (value or default).strip().lstrip("#")
    try:
        return tuple(int(value[i:i + 2], 16) for i in (0, 2, 4))
    except (ValueError, IndexError):
        return hex_to_rgb(default)


def _mix(c1, c2, t):
    return tuple(int(a + (b - a) * t) for a, b in zip(c1, c2))


def generate_background(color_a: str, color_b: str, glow: str = None, size=(CARD_W, CARD_H)) -> Image.Image:
    """2色の斜めグラデーション＋光のにじみ＋斜めストライプ"""
    w, h = size
    a, b = hex_to_rgb(color_a), hex_to_rgb(color_b)
    # 大きめの正方形で回転してから中央を切り出す（回転で生じる黒い角を入れない）
    side = w + h
    grad = Image.linear_gradient("L").resize((side, side)).rotate(-35, resample=Image.BICUBIC)
    grad = grad.crop(((side - w) // 2, (side - h) // 2, (side - w) // 2 + w, (side - h) // 2 + h))
    base = Image.composite(Image.new("RGB", size, b), Image.new("RGB", size, a), grad)

    layer = Image.new("RGBA", size, (0, 0, 0, 0))
    d = ImageDraw.Draw(layer)
    g = hex_to_rgb(glow or color_a)
    d.ellipse((w * 0.55, -h * 0.4, w * 1.25, h * 0.7), fill=(*g, 120))
    d.ellipse((-w * 0.2, h * 0.55, w * 0.35, h * 1.4), fill=(*_mix(g, b, 0.4), 90))
    layer = layer.filter(ImageFilter.GaussianBlur(90))

    stripes = Image.new("RGBA", size, (0, 0, 0, 0))
    sd = ImageDraw.Draw(stripes)
    for i, x in enumerate(range(int(w * 0.45), w + h, 46)):
        alpha = 22 if i % 3 else 40
        sd.polygon([(x, 0), (x + 14, 0), (x + 14 - h, h), (x - h, h)], fill=(255, 255, 255, alpha))
    mask = Image.linear_gradient("L").rotate(90).resize(size)  # 右ほど濃い
    stripes = Image.composite(stripes, Image.new("RGBA", size, (0, 0, 0, 0)), mask)

    out = Image.alpha_composite(base.convert("RGBA"), layer)
    out = Image.alpha_composite(out, stripes)
    return out.convert("RGB")


@lru_cache(maxsize=16)
def _default_background(accent: str) -> Image.Image:
    return generate_background(accent, "#0F1923", glow=accent)


def prepare_background_upload(data: bytes, dest_path: str):
    """アップロード画像をカードサイズに切り抜いて保存"""
    img = Image.open(BytesIO(data))
    img = ImageOps.exif_transpose(img).convert("RGB")
    img = ImageOps.fit(img, (CARD_W, CARD_H), Image.LANCZOS)
    os.makedirs(os.path.dirname(dest_path), exist_ok=True)
    img.save(dest_path, "PNG", optimize=True)


# ==========================================
# プロフィールカード
# ==========================================
def _fmt_vc(seconds: int) -> str:
    hours, minutes = divmod(int(seconds) // 60, 60)
    return f"{hours}h {minutes}m" if hours else f"{minutes}m"


def _is_light(rgb) -> bool:
    r, g, b = rgb
    return (0.299 * r + 0.587 * g + 0.114 * b) > 170


def _overlay(img: Image.Image, fn) -> Image.Image:
    """半透明の図形・文字を別レイヤーに描いて合成する。
    Pillow は RGBA 画像へ直接描くと色を重ね合わせないため、必ずこれを通す"""
    layer = Image.new("RGBA", img.size, (0, 0, 0, 0))
    fn(ImageDraw.Draw(layer))
    return Image.alpha_composite(img.convert("RGBA"), layer).convert("RGB")


def _load_background(data: CardData) -> Image.Image:
    if data.background_path and os.path.exists(data.background_path):
        try:
            return Image.open(data.background_path).convert("RGB")
        except OSError:
            pass
    return _default_background(data.accent or config.DEFAULT_ACCENT)


def _cut_corner_mask(size: int) -> Image.Image:
    """右上と左下の角を斜めに落とした四角形のマスク"""
    mask = Image.new("L", (size, size), 0)
    c = size * 0.16
    ImageDraw.Draw(mask).polygon([(0, 0), (size - c, 0), (size, c), (size, size), (c, size), (0, size - c)], fill=255)
    return mask


def render_profile_card(data: CardData) -> BytesIO:
    """A案「AGENT SELECT」— VALORANTのエージェント選択画面風"""
    S = SCALE
    W, H = CARD_W * S, CARD_H * S
    accent = hex_to_rgb(data.accent)
    light_accent = _is_light(accent)
    on_accent = (15, 25, 35) if light_accent else (245, 246, 248)  # 色帯の上に載せる色
    font_path = data.font_path or config.DEFAULT_FONT_PATH
    base_font = config.DEFAULT_FONT_PATH
    x = 560        # 右側の情報エリアの左端
    right = CARD_W - 60

    def T(draw, px, py, text, size, fill, font=base_font, anchor_right=False, shadow=False):
        draw_text(draw, (px * S, py * S), text, font, size * S, fill, anchor_right=anchor_right, shadow=shadow)

    # --- 背景: 装備中の背景を右側に大きく見せ、文字の下だけ暗くする ---
    card = Image.new("RGB", (W, H), (15, 25, 35))
    bg = ImageOps.fit(_load_background(data), (W, H), Image.LANCZOS)
    ramp = Image.linear_gradient("L").rotate(90).resize((W, H)).point(lambda v: int(90 + v * 0.65))  # 右ほど背景が見える
    card.paste(bg, (0, 0), ramp)
    card = _overlay(card, lambda d: d.rectangle((x * S - 40 * S, 0, W, H), fill=(8, 12, 18, 110)))

    # --- 左の斜めの色帯 ---
    def slab(d):
        d.polygon([(0, 0), (470 * S, 0), (360 * S, H), (0, H)], fill=(*accent, 240))
        d.polygon([(482 * S, 0), (500 * S, 0), (390 * S, H), (372 * S, H)], fill=(*accent, 120))
        for i in range(14):
            lx = (40 + i * 22) * S
            d.line([(lx, (H - 40 * S)), (lx + 12 * S, (H - 52 * S))], fill=(*on_accent, 70), width=2 * S)
    card = _overlay(card, slab)

    # 透かしの大きなレベル数字（色帯の内側に収める）
    lv_text = f"{data.level:02d}"
    lv_size = fit_size(lv_text, base_font, 250 * S, 330 * S, min_size=120 * S) // S
    card = _overlay(card, lambda d: T(d, -8, 634 - lv_size, lv_text, lv_size, (*on_accent, 50)))

    # --- アバター（角を落とした四角＋縁取り） ---
    av_size, av_x, av_y = 300, 90, 80
    try:
        avatar = Image.open(BytesIO(data.avatar_bytes)).convert("RGBA")
    except Exception:
        avatar = Image.new("RGBA", (256, 256), (60, 64, 72, 255))
    flat = Image.new("RGBA", (av_size * S, av_size * S), (15, 25, 35, 255))
    flat.alpha_composite(ImageOps.fit(avatar, flat.size, Image.LANCZOS))
    border = 6
    card.paste(Image.new("RGB", ((av_size + border * 2) * S,) * 2, on_accent), ((av_x - border) * S, (av_y - border) * S), _cut_corner_mask((av_size + border * 2) * S))
    card.paste(flat.convert("RGB"), (av_x * S, av_y * S), _cut_corner_mask(av_size * S))

    # --- ヘッダー ---
    draw = ImageDraw.Draw(card, "RGBA")
    T(draw, x, 56, f"PLAYER PROFILE  //  {config.BRAND_NAME}", 18, (*SUB, 255))
    card = _overlay(card, lambda d: d.line([(x * S, 88 * S), (right * S, 88 * S)], fill=(255, 255, 255, 70), width=2 * S))
    draw = ImageDraw.Draw(card, "RGBA")
    for i in range(6):
        draw.rectangle(((right - i * 14) * S - 6 * S, 82 * S, (right - i * 14) * S, 94 * S), fill=(*accent, 255))

    # --- 名前・称号 ---
    name_max = (right - x) * S
    name_size = fit_size(data.display_name, font_path, 76 * S, name_max, min_size=40 * S) // S
    name = truncate(data.display_name, font_path, name_size * S, name_max)
    T(draw, x, 100, name, name_size, (*TEXT, 255), font=font_path, shadow=True)
    y = 124 + name_size
    if data.title:
        # 称号は枠で囲ったラベル
        title = truncate(data.title, font_path, 22 * S, name_max - 32 * S)
        tw = text_width(title, font_path, 22 * S) / S
        box = (x * S, (y - 4) * S, (x + tw + 32) * S, (y + 34) * S)
        card = _overlay(card, lambda d: d.rounded_rectangle(box, radius=19 * S, fill=(*accent, 34), outline=(*accent, 255), width=2 * S))
        draw = ImageDraw.Draw(card, "RGBA")
        T(draw, x + 16, y + 2, title, 22, (*accent, 255), font=font_path)
        y += 46
    T(draw, x, y, f"@{data.username}", 20, (*MUTED, 255))

    # --- LEVEL / RANK / DP ---
    y = 290
    cols = [("LEVEL", str(data.level)), ("RANK", f"#{data.rank}"),
            ("DALZ POINTS", f"{data.dp:,}" if data.wallet else "財布未作成")]
    cx = x
    seps = []
    for i, (label, value) in enumerate(cols):
        v_size = 46 if i < 2 else fit_size(value, base_font, 46 * S, (right - cx) * S, min_size=24 * S) // S
        T(draw, cx, y, label, 16, (*MUTED, 255))
        T(draw, cx, y + 22 + (46 - v_size) // 2, value, v_size, (*TEXT, 255))
        width = max(text_width(value, base_font, v_size * S), text_width(label, base_font, 16 * S)) / S
        cx += width + 34
        if i < len(cols) - 1:
            seps.append(cx - 18)
    card = _overlay(card, lambda d: [d.line([(sx * S, (y + 4) * S), (sx * S, (y + 70) * S)], fill=(255, 255, 255, 60), width=2 * S) for sx in seps])
    draw = ImageDraw.Draw(card, "RGBA")

    # --- EXPERIENCE: 両端を斜めに切ったひとつながりのゲージ ---
    y = 410
    T(draw, x, y, "EXPERIENCE", 16, (*MUTED, 255))
    T(draw, right, y - 2, f"{data.xp_in_level:,} / {data.xp_needed:,} XP", 20, (*TEXT, 255), anchor_right=True)
    gy0, gy1, skew = y + 38, y + 62, 10

    def slanted(x0, x1):
        return [(x0 + skew) * S, gy0 * S, x1 * S, gy0 * S, (x1 - skew) * S, gy1 * S, x0 * S, gy1 * S]

    card = _overlay(card, lambda d: d.polygon(slanted(x, right), fill=(255, 255, 255, 34), outline=(255, 255, 255, 70), width=S))
    ratio = max(0.0, min(1.0, data.progress))
    if ratio > 0:
        fill_x1 = x + max(skew * 2, (right - x) * ratio)
        w, h = int((fill_x1 - x) * S), int((gy1 - gy0) * S)
        grad = Image.linear_gradient("L").rotate(90).resize((w, h))  # 右端ほど明るく
        strip = Image.composite(Image.new("RGB", (w, h), _mix(accent, (255, 255, 255), 0.45)), Image.new("RGB", (w, h), accent), grad)
        mask = Image.new("L", (w, h), 0)
        ImageDraw.Draw(mask).polygon([(skew * S, 0), (w, 0), (w - skew * S, h), (0, h)], fill=255)
        card.paste(strip, (x * S, gy0 * S), mask)

    # --- 下段のスタッツ ---
    y = 500
    card = _overlay(card, lambda d: d.line([(x * S, y * S), (right * S, y * S)], fill=(255, 255, 255, 50), width=2 * S))
    draw = ImageDraw.Draw(card, "RGBA")
    stats = [("MESSAGES", f"{data.messages:,}"), ("VOICE", _fmt_vc(data.vc_seconds)),
             ("ACHIEVEMENTS", f"{data.achievements}/{data.achievements_total}")]
    cw = (right - x) / 3
    for i, (label, value) in enumerate(stats):
        T(draw, x + cw * i, y + 18, label, 15, (*MUTED, 255))
        T(draw, x + cw * i, y + 40, value, fit_size(value, base_font, 30 * S, (cw - 20) * S) // S, (*TEXT, 255))

    if data.bio:
        T(draw, x, 594, truncate(f"“{data.bio}”", base_font, 18 * S, (right - x) * S), 18, (*SUB, 255))

    out = card.resize((CARD_W, CARD_H), Image.LANCZOS)
    buf = BytesIO()
    out.save(buf, "PNG", optimize=True)
    buf.seek(0)
    return buf


async def render_profile_card_async(data: CardData) -> BytesIO:
    loop = asyncio.get_running_loop()
    return await loop.run_in_executor(_executor, render_profile_card, data)
