"""実績（クエスト）関連の画像: クエストボード・クエスト一覧・解除通知"""
import asyncio
import datetime
import math
from dataclasses import dataclass
from io import BytesIO

from PIL import Image, ImageChops, ImageDraw, ImageFilter, ImageOps

from economy import config
from economy.achievements import CATEGORY_MAP, Achievement, Unlock
from economy.render import (SCALE as S, _executor, _overlay, draw_text, fit_size, generate_background,
                            hex_to_rgb, text_width, truncate, _mix)

BASE = config.DEFAULT_FONT_PATH
BG_DARK = (12, 16, 24)
WHITE = (245, 246, 248)
SUB = (205, 210, 220)
MUTED = (140, 148, 162)
LOCKED = (70, 76, 88)


@dataclass
class Entry:
    """一覧に並べる1件分の情報"""
    ach: Achievement
    current: int
    goal: int
    unlocked_at: str = None
    rate: float = 0.0  # サーバー内の達成率 0〜1
    label: str = ""    # 進捗の文字（例: 7 / 10、現在 12位 / TOP10）

    @property
    def color(self):
        return hex_to_rgb(CATEGORY_MAP[self.ach.category].color)

    @property
    def icon(self) -> str:
        if self.ach.secret and not self.done:
            return "lock"
        return CATEGORY_MAP[self.ach.category].icon

    @property
    def done(self) -> bool:
        return self.unlocked_at is not None

    @property
    def ratio(self) -> float:
        return 1.0 if self.done else (self.current / self.goal if self.goal else 0.0)


@dataclass
class CategorySummary:
    key: str
    done: int
    total: int


# ==========================================
# 描画の部品
# ==========================================
def T(draw, x, y, text, size, fill=WHITE, font=BASE, right=False, shadow=False):
    draw_text(draw, (x * S, y * S), text, font, size * S, (*fill, 255), anchor_right=right, shadow=shadow)


def _hex_points(cx, cy, r):
    return [((cx + r * math.cos(math.radians(-90 + 60 * i))) * S, (cy + r * math.sin(math.radians(-90 + 60 * i))) * S) for i in range(6)]


# ==========================================
# アイコン（図形で描く。座標は中心を(0,0)、半径を1とした相対値）
# ==========================================
def draw_icon(draw, key, cx, cy, r, fg, bg):
    def P(x, y):
        return ((cx + x * r) * S, (cy + y * r) * S)

    def B(x0, y0, x1, y1):
        return [*P(x0, y0), *P(x1, y1)]

    def W(w):
        return max(1, int(w * r * S))

    if key == "chat":  # 吹き出し
        draw.rounded_rectangle(B(-0.86, -0.72, 0.86, 0.44), radius=W(0.32), fill=fg)
        draw.polygon([P(-0.48, 0.3), P(-0.66, 0.86), P(-0.04, 0.4)], fill=fg)
        for x in (-0.42, 0, 0.42):
            draw.ellipse(B(x - 0.12, -0.26, x + 0.12, -0.02), fill=bg)
    elif key == "reaction":  # ハート
        draw.ellipse(B(-0.84, -0.66, 0.04, 0.22), fill=fg)
        draw.ellipse(B(-0.04, -0.66, 0.84, 0.22), fill=fg)
        draw.polygon([P(-0.8, -0.04), P(0.8, -0.04), P(0, 0.86)], fill=fg)
    elif key == "voice":  # マイク
        draw.rounded_rectangle(B(-0.3, -0.88, 0.3, 0.24), radius=W(0.3), fill=fg)
        draw.line([P(-0.3, -0.42), P(-0.1, -0.42)], fill=bg, width=W(0.08))
        draw.line([P(-0.3, -0.18), P(-0.1, -0.18)], fill=bg, width=W(0.08))
        draw.arc(B(-0.6, -0.42, 0.6, 0.5), 0, 180, fill=fg, width=W(0.13))
        draw.line([P(0, 0.48), P(0, 0.72)], fill=fg, width=W(0.13))
        draw.rounded_rectangle(B(-0.38, 0.68, 0.38, 0.84), radius=W(0.08), fill=fg)
    elif key == "level":  # 二重の上向き矢印
        for dy in (-0.2, 0.42):
            draw.polygon([P(-0.74, 0.14 + dy), P(0, -0.6 + dy), P(0.74, 0.14 + dy),
                          P(0.5, 0.38 + dy), P(0, -0.12 + dy), P(-0.5, 0.38 + dy)], fill=fg)
    elif key == "daily":  # チェック付きカレンダー
        draw.rounded_rectangle(B(-0.8, -0.62, 0.8, 0.82), radius=W(0.16), fill=fg)
        draw.rounded_rectangle(B(-0.62, -0.22, 0.62, 0.64), radius=W(0.06), fill=bg)
        for x in (-0.38, 0.38):
            draw.rounded_rectangle(B(x - 0.1, -0.9, x + 0.1, -0.44), radius=W(0.08), fill=bg)
            draw.rounded_rectangle(B(x - 0.06, -0.86, x + 0.06, -0.48), radius=W(0.06), fill=fg)
        draw.line([P(-0.36, 0.2), P(-0.08, 0.46), P(0.38, -0.02)], fill=fg, width=W(0.16), joint="curve")
    elif key == "economy":  # コイン
        draw.ellipse(B(-0.86, -0.86, 0.86, 0.86), fill=fg)
        draw.ellipse(B(-0.64, -0.64, 0.64, 0.64), outline=bg, width=W(0.1))
        draw.polygon([P(0, -0.38), P(0.27, 0), P(0, 0.38), P(-0.27, 0)], fill=bg)
    elif key == "ranking":  # トロフィー
        draw.arc(B(-0.86, -0.7, -0.26, -0.06), 90, 270, fill=fg, width=W(0.13))
        draw.arc(B(0.26, -0.7, 0.86, -0.06), 270, 90, fill=fg, width=W(0.13))
        draw.rectangle(B(-0.5, -0.8, 0.5, -0.2), fill=fg)
        draw.chord(B(-0.5, -0.8, 0.5, 0.32), 0, 180, fill=fg)
        draw.rectangle(B(-0.09, 0.24, 0.09, 0.56), fill=fg)
        draw.rounded_rectangle(B(-0.44, 0.54, 0.44, 0.8), radius=W(0.07), fill=fg)
        star = []
        for i in range(10):
            a = math.radians(-90 + i * 36)
            rr = 0.22 if i % 2 == 0 else 0.09
            star.append(P(rr * math.cos(a), -0.36 + rr * math.sin(a)))
        draw.polygon(star, fill=bg)
    elif key == "community":  # 2人のシルエット
        draw.ellipse(B(0.1, -0.74, 0.58, -0.26), fill=fg)
        draw.chord(B(-0.12, -0.14, 0.8, 0.94), 180, 360, fill=fg)
        draw.ellipse(B(-0.74, -0.68, -0.02, 0.04), fill=bg)
        draw.chord(B(-1.0, 0.0, 0.26, 1.24), 180, 360, fill=bg)
        draw.ellipse(B(-0.66, -0.6, -0.1, -0.04), fill=fg)
        draw.chord(B(-0.92, 0.08, 0.18, 1.16), 180, 360, fill=fg)
    elif key == "sparkle":  # きらめき（シークレット達成）
        draw.polygon([P(0, -0.92), P(0.2, -0.2), P(0.92, 0), P(0.2, 0.2), P(0, 0.92), P(-0.2, 0.2), P(-0.92, 0), P(-0.2, -0.2)], fill=fg)
        draw.polygon([P(0.6, -0.86), P(0.67, -0.67), P(0.86, -0.6), P(0.67, -0.53), P(0.6, -0.34), P(0.53, -0.53), P(0.34, -0.6), P(0.53, -0.67)], fill=fg)
    elif key == "lock":  # 鍵（未解除のシークレット）
        draw.arc(B(-0.44, -0.9, 0.44, -0.02), 180, 360, fill=fg, width=W(0.15))
        for x in (-0.365, 0.365):
            draw.line([P(x, -0.46), P(x, -0.2)], fill=fg, width=W(0.15))
        draw.rounded_rectangle(B(-0.64, -0.26, 0.64, 0.8), radius=W(0.14), fill=fg)
        draw.ellipse(B(-0.14, 0.0, 0.14, 0.28), fill=bg)
        draw.polygon([P(-0.07, 0.2), P(0.07, 0.2), P(0.11, 0.56), P(-0.11, 0.56)], fill=bg)
    elif key == "flame":  # 炎（あと少しのクエスト）
        draw.ellipse(B(-0.56, -0.06, 0.56, 0.86), fill=fg)
        draw.polygon([P(-0.56, 0.4), P(-0.14, -0.92), P(0.1, -0.36), P(0.3, -0.64), P(0.56, 0.4)], fill=fg)
        draw.ellipse(B(-0.25, 0.3, 0.25, 0.76), fill=bg)
        draw.polygon([P(-0.25, 0.52), P(0, 0.0), P(0.25, 0.52)], fill=bg)


def badge(img, cx, cy, r, icon, color, locked=False):
    """六角形のバッジ＋アイコン。解除済みは色付き、未解除はグレー"""
    outer = LOCKED if locked else color
    inner = (26, 30, 38) if locked else _mix(color, BG_DARK, 0.7)
    fg = (104, 112, 126) if locked else _mix(color, WHITE, 0.25)
    draw = ImageDraw.Draw(img, "RGBA")
    draw.polygon(_hex_points(cx, cy, r), fill=outer)
    draw.polygon(_hex_points(cx, cy, r * 0.84), fill=inner)
    draw.polygon(_hex_points(cx, cy, r * 0.74), outline=(*outer, 150), width=max(1, int(r * 0.04 * S)))
    draw_icon(draw, icon, cx, cy, r * 0.46, fg, inner)


def gauge(img, x0, y0, x1, h, ratio, color, skew=0):
    """進捗ゲージ（skew>0 で両端を斜めにカット）"""
    def shape(a, b):
        return [((a + skew) * S, y0 * S), (b * S, y0 * S), ((b - skew) * S, (y0 + h) * S), (a * S, (y0 + h) * S)]
    img = _overlay(img, lambda d: d.polygon(shape(x0, x1), fill=(255, 255, 255, 30)))
    ratio = max(0.0, min(1.0, ratio))
    if ratio > 0:
        end = x0 + max(skew * 2 + 2, (x1 - x0) * ratio)
        w, hh = int((end - x0) * S), int(h * S)
        grad = Image.linear_gradient("L").rotate(90).resize((w, hh))
        strip = Image.composite(Image.new("RGB", (w, hh), _mix(color, WHITE, 0.4)), Image.new("RGB", (w, hh), color), grad)
        mask = Image.new("L", (w, hh), 0)
        ImageDraw.Draw(mask).polygon([(skew * S, 0), (w, 0), (w - skew * S, hh), (0, hh)], fill=255)
        img.paste(strip, (int(x0 * S), int(y0 * S)), mask)
    return img


def pill(img, x, y, text, size, color, filled=False, right=False):
    """角丸の枠ラベル。右端揃えにもできる。描いたラベルの幅を返す"""
    tw = text_width(text, BASE, size * S) / S
    w, h = tw + size * 1.2, size * 1.7
    x0 = x - w if right else x
    box = (x0 * S, y * S, (x0 + w) * S, (y + h) * S)
    img = _overlay(img, lambda d: d.rounded_rectangle(box, radius=int(h / 2 * S), fill=(*color, 255 if filled else 30), outline=(*color, 255), width=2 * S))
    T(ImageDraw.Draw(img, "RGBA"), x0 + size * 0.6, y + h * 0.18, text, size, BG_DARK if filled else color)
    return img, w


def panel(img, box, radius=18, alpha=16, outline=34, stripe=None):
    x0, y0, x1, y1 = box

    def draw(d):
        d.rounded_rectangle([v * S for v in box], radius=radius * S, fill=(255, 255, 255, alpha), outline=(255, 255, 255, outline), width=2 * S)
        if stripe:
            d.rounded_rectangle((x0 * S, (y0 + 14) * S, (x0 + 5) * S, (y1 - 14) * S), radius=3 * S, fill=(*stripe, 255))
    return _overlay(img, draw)


def background(w, h, accent):
    img = Image.new("RGB", (w * S, h * S), BG_DARK)
    glow = ImageOps.fit(generate_background(_hex(accent), "#0B0F17", _hex(accent), size=(w, h)), (w * S, h * S))
    img.paste(glow, (0, 0), Image.new("L", img.size, 70))
    return img


def _hex(rgb):
    return "#%02X%02X%02X" % rgb


def cut_avatar(img, avatar_bytes, x, y, size, frame):
    try:
        av = Image.open(BytesIO(avatar_bytes)).convert("RGBA")
    except Exception:
        av = Image.new("RGBA", (128, 128), (60, 64, 72, 255))
    flat = Image.new("RGBA", (size * S, size * S), BG_DARK + (255,))
    flat.alpha_composite(ImageOps.fit(av, flat.size, Image.LANCZOS))

    def mask(n):
        m = Image.new("L", (n, n), 0)
        c = n * 0.18
        ImageDraw.Draw(m).polygon([(0, 0), (n - c, 0), (n, c), (n, n), (c, n), (0, n - c)], fill=255)
        return m
    b = 4
    img.paste(Image.new("RGB", ((size + b * 2) * S,) * 2, frame), ((x - b) * S, (y - b) * S), mask((size + b * 2) * S))
    img.paste(flat.convert("RGB"), (x * S, y * S), mask(size * S))


def finish(img, w, h) -> BytesIO:
    out = img.resize((w, h), Image.LANCZOS)
    buf = BytesIO()
    out.save(buf, "PNG", optimize=True)
    buf.seek(0)
    return buf


def reward_text(ach: Achievement, wallet=True) -> str:
    dp = f"+{ach.reward_dp:,} FP" if wallet else "FP（財布作成後）"
    return f"{dp}   +{ach.reward_xp} XP"


# ==========================================
# クエストボード（全体のまとめ）
# ==========================================
def render_board(name, avatar_bytes, accent_hex, categories: list, near: list, done: int, total: int) -> BytesIO:
    W, H = 1200, 800
    accent = hex_to_rgb(accent_hex)
    img = background(W, H, accent)
    d = ImageDraw.Draw(img, "RGBA")

    # --- ヘッダー ---
    T(d, 60, 40, f"QUEST BOARD  //  {config.BRAND_NAME}", 18, SUB)
    cut_avatar(img, avatar_bytes, 64, 80, 76, accent)
    d = ImageDraw.Draw(img, "RGBA")
    name_size = fit_size(name, BASE, 46 * S, 640 * S, 28 * S) // S
    T(d, 168, 76, truncate(name, BASE, name_size * S, 640 * S), name_size, WHITE, shadow=True)
    T(d, 168, 134, f"クリア  {done} / {total}", 20, SUB)
    pct = int(done / total * 100) if total else 0
    T(d, W - 60, 46, f"{pct}%", 76, accent, right=True)
    T(d, W - 60, 136, "COMPLETE", 18, MUTED, right=True)
    img = gauge(img, 60, 182, W - 60, 22, done / total if total else 0, accent, skew=10)

    # --- カテゴリーのタイル（3列） ---
    cols, gap, th, top = 3, 18, 118, 236
    tw = (W - 120 - gap * (cols - 1)) / cols
    for i, cat in enumerate(categories):
        meta = CATEGORY_MAP[cat.key]
        color = hex_to_rgb(meta.color)
        x0 = 60 + (i % cols) * (tw + gap)
        y0 = top + (i // cols) * (th + gap)
        complete = cat.total and cat.done == cat.total
        img = panel(img, (x0, y0, x0 + tw, y0 + th), stripe=color if complete else None)
        badge(img, x0 + 58, y0 + th / 2, 38, meta.icon, color, locked=cat.done == 0)
        d = ImageDraw.Draw(img, "RGBA")
        name_room = tw - 112 - (126 if complete else 96)  # 右側の「COMPLETE」や個数に重ならない幅
        T(d, x0 + 112, y0 + 22, meta.name, fit_size(meta.name, BASE, 24 * S, name_room * S, 14 * S) // S, WHITE)
        if complete:
            img, _ = pill(img, x0 + tw - 18, y0 + 20, "COMPLETE", 13, (255, 201, 74), filled=True, right=True)
            d = ImageDraw.Draw(img, "RGBA")
        else:
            T(d, x0 + tw - 20, y0 + 22, f"{cat.done} / {cat.total}", 22, SUB, right=True)
        img = gauge(img, x0 + 112, y0 + 74, x0 + tw - 20, 12, cat.done / cat.total if cat.total else 0, color, skew=4)

    # --- あと少しのクエスト ---
    y = 652
    d = ImageDraw.Draw(img, "RGBA")
    T(d, 60, y, "NEXT QUESTS", 18, accent)
    T(d, 60 + text_width("NEXT QUESTS", BASE, 18 * S) / S + 16, y, "あと少しで達成できるクエスト", 18, MUTED)
    if not near:
        T(d, 60, y + 52, "すべてのクエストをクリアしました！", 24, WHITE)
    cw = (W - 120 - gap * 2) / 3
    for i, entry in enumerate(near[:3]):
        x0, y0 = 60 + i * (cw + gap), y + 36
        color = entry.color
        img = panel(img, (x0, y0, x0 + cw, y0 + 92), radius=16)
        badge(img, x0 + 44, y0 + 46, 28, entry.icon, color)
        d = ImageDraw.Draw(img, "RGBA")
        T(d, x0 + 84, y0 + 14, truncate(entry.ach.name, BASE, 20 * S, (cw - 160) * S), 20, WHITE)
        T(d, x0 + cw - 16, y0 + 14, f"{int(entry.ratio * 100)}%", 20, color, right=True)
        T(d, x0 + 84, y0 + 42, entry.label, 15, MUTED)
        img = gauge(img, x0 + 84, y0 + 68, x0 + cw - 16, 9, entry.ratio, color, skew=3)
    return finish(img, W, H)


# ==========================================
# クエスト一覧（カテゴリー別・未達成・あと少し など）
# ==========================================
ROW_H, ROW_GAP, LIST_TOP = 112, 14, 168


def render_list(title, subtitle, icon, color_hex, entries: list, wallet: bool) -> BytesIO:
    W = 1200
    H = LIST_TOP + max(1, len(entries)) * (ROW_H + ROW_GAP) + 30
    color = hex_to_rgb(color_hex)
    img = background(W, H, color)

    # --- ヘッダー ---
    badge(img, 104, 84, 46, icon, color)
    d = ImageDraw.Draw(img, "RGBA")
    T(d, 172, 44, title, 40, WHITE, shadow=True)
    T(d, 174, 104, subtitle, 18, SUB)
    img = _overlay(img, lambda dd: dd.line([(60 * S, 146 * S), ((W - 60) * S, 146 * S)], fill=(255, 255, 255, 50), width=2 * S))

    if not entries:
        T(ImageDraw.Draw(img, "RGBA"), 60, LIST_TOP + 30, "表示するクエストはありません。", 24, SUB)

    for i, e in enumerate(entries):
        y = LIST_TOP + i * (ROW_H + ROW_GAP)
        row_color = e.color
        hidden = e.ach.secret and not e.done
        img = panel(img, (60, y, W - 60, y + ROW_H), alpha=22 if e.done else 12, stripe=row_color if e.done else None)
        badge(img, 118, y + ROW_H / 2, 40, e.icon, row_color, locked=not e.done)
        d = ImageDraw.Draw(img, "RGBA")

        name = "？？？" if hidden else e.ach.name
        T(d, 180, y + 14, truncate(name, BASE, 26 * S, 600 * S), 26, WHITE if e.done else SUB)
        desc = f"ヒント: {e.ach.hint}" if hidden else e.ach.desc
        T(d, 180, y + 50, truncate(desc, BASE, 17 * S, 600 * S), 17, MUTED if not e.done else SUB)

        # 進捗
        if e.done:
            img = gauge(img, 180, y + 84, 640, 10, 1.0, row_color, skew=3)
            T(ImageDraw.Draw(img, "RGBA"), 656, y + 78, "CLEAR", 16, row_color)
        elif hidden:
            img = gauge(img, 180, y + 84, 640, 10, 0, row_color, skew=3)
            T(ImageDraw.Draw(img, "RGBA"), 656, y + 78, "???", 16, MUTED)
        else:
            img = gauge(img, 180, y + 84, 640, 10, e.ratio, row_color, skew=3)
            T(ImageDraw.Draw(img, "RGBA"), 656, y + 78, truncate(e.label, BASE, 16 * S, 160 * S), 16, SUB)

        # 報酬・状態
        d = ImageDraw.Draw(img, "RGBA")
        T(d, 830, y + 16, "REWARD", 13, MUTED)
        T(d, 830, y + 36, reward_text(e.ach, wallet), 19, WHITE if e.done else SUB)
        if e.ach.reward_title:
            T(d, 830, y + 64, truncate(f"限定称号「{'？？？' if hidden else e.ach.reward_title}」", BASE, 15 * S, 300 * S), 15, (255, 201, 74))
        status = (datetime.datetime.fromisoformat(e.unlocked_at).astimezone(datetime.timezone(datetime.timedelta(hours=9))).strftime("%Y/%m/%d 達成")
                  if e.done else f"サーバー達成率 {int(e.rate * 100)}%")
        T(d, W - 76, y + 86, status, 13, MUTED, right=True)
        if e.done:
            img, _ = pill(img, W - 76, y + 14, "CLEAR", 14, row_color, filled=True, right=True)
    return finish(img, W, H)


# ==========================================
# 解除通知
# ==========================================
def render_unlock(unlock: Unlock, player_name: str) -> BytesIO:
    W, H = 1000, 280
    ach = unlock.achievement
    category = CATEGORY_MAP[ach.category]
    color = hex_to_rgb(category.color)  # 光とラベルの色（カテゴリーの色）
    img = Image.new("RGB", (W * S, H * S), BG_DARK)

    # 左側からバッジの色の光が広がる
    glow = Image.new("L", img.size, 0)
    ImageDraw.Draw(glow).ellipse((-200 * S, -160 * S, 560 * S, 440 * S), fill=80)
    glow = glow.filter(ImageFilter.GaussianBlur(110 * S))
    img.paste(Image.new("RGB", img.size, color), (0, 0), glow)

    # バッジから放射状に伸びる光線（外側ほど薄く消える）
    rays = Image.new("L", img.size, 0)
    rd = ImageDraw.Draw(rays)
    for i in range(12):
        a = math.radians(i * 30 + 15)
        rd.polygon([(140 * S, 140 * S), ((140 + 600 * math.cos(a - 0.08)) * S, (140 + 600 * math.sin(a - 0.08)) * S),
                    ((140 + 600 * math.cos(a + 0.08)) * S, (140 + 600 * math.sin(a + 0.08)) * S)], fill=255)
    fade = glow.point(lambda v: min(255, v * 3))
    img.paste(Image.new("RGB", img.size, color), (0, 0), ImageChops.multiply(rays, fade).point(lambda v: int(v * 0.16)))
    img = _overlay(img, lambda d: d.rectangle((0, 0, W * S, 6 * S), fill=(*color, 255)))
    badge(img, 140, 140, 84, category.icon, color)

    d = ImageDraw.Draw(img, "RGBA")
    T(d, 270, 36, "ACHIEVEMENT UNLOCKED", 20, color)
    T(d, W - 40, 36, truncate(player_name, BASE, 18 * S, 300 * S), 18, MUTED, right=True)
    size = fit_size(ach.name, BASE, 48 * S, (W - 310) * S, 28 * S) // S
    T(d, 270, 70, ach.name, size, WHITE, shadow=True)
    T(d, 272, 84 + size, truncate(ach.desc, BASE, 19 * S, (W - 320) * S), 19, SUB)

    x = 270
    img, w = pill(img, x, 196, category.name, 15, color, filled=True)
    x += w + 12
    rewards = []
    if unlock.dp:
        rewards.append(f"+{unlock.dp:,} FP")
    rewards.append(f"+{unlock.xp} XP")
    if unlock.title:
        rewards.append(f"称号「{unlock.title}」")
    for text in rewards:
        img, w = pill(img, x, 196, text, 15, WHITE)
        x += w + 12
    return finish(img, W, H)


async def run(func, *args) -> BytesIO:
    loop = asyncio.get_running_loop()
    return await loop.run_in_executor(_executor, func, *args)
