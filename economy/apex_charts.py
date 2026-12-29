"""Apex の情報の画像（ランク分布の棒グラフ・プレデターのボーダーの折れ線グラフ）。

文字は英数字だけ（ランク名・機種名・数字）。フォントは matplotlib に入っている DejaVu Sans を使う
（data/font.ttf が無い環境でも同じ見た目になる）。
"""
from __future__ import annotations

import datetime
import io
import os

from PIL import Image, ImageDraw, ImageFont

BG = (24, 25, 29)
GRID = (44, 46, 52)
AXIS = (60, 62, 68)
TEXT = (255, 255, 255)
SUB = (150, 154, 162)

RANK_COLORS = {
    "Rookie": (74, 77, 85), "Bronze": (205, 127, 50), "Silver": (192, 192, 192), "Gold": (255, 215, 0),
    "Platinum": (179, 245, 248), "Diamond": (54, 140, 231), "Master": (155, 48, 224), "Apex Predator": (224, 25, 58),
}
RANK_SHORT = {"Apex Predator": "Predator"}
PLATFORM_COLORS = {"PS4": (59, 130, 246), "X1": (34, 197, 94), "SWITCH": (239, 68, 68), "PC": (249, 115, 22)}
PLATFORM_LABELS = {"PS4": "PlayStation", "X1": "Xbox", "SWITCH": "Nintendo Switch", "PC": "PC"}
LEGEND_ORDER = ["PS4", "X1", "SWITCH", "PC"]


def _font(size: int, bold: bool = False):
    try:
        import matplotlib
        name = "DejaVuSans-Bold.ttf" if bold else "DejaVuSans.ttf"
        return ImageFont.truetype(os.path.join(matplotlib.get_data_path(), "fonts", "ttf", name), size)
    except Exception:
        try:
            return ImageFont.load_default(size)
        except TypeError:  # 古い Pillow
            return ImageFont.load_default()


def _png(img: Image.Image) -> bytes:
    out = io.BytesIO()
    img.save(out, format="PNG", optimize=True)
    return out.getvalue()


def _center(draw, xy, text, font, fill):
    x, y = xy
    w = draw.textlength(text, font=font)
    draw.text((x - w / 2, y), text, font=font, fill=fill)


def render_distribution(tiers: list[dict]) -> bytes:
    """tiers: [{"rank", "pct"}]（ランクの低い順）→ 1200x480 の PNG"""
    W, H = 1200, 480
    img = Image.new("RGB", (W, H), BG)
    d = ImageDraw.Draw(img)
    left, right, base, top = 30, W - 30, 380, 110
    d.line([(left, base), (right, base)], fill=AXIS, width=2)
    n = max(1, len(tiers))
    slot = (right - left) / n
    bar_w = min(96, slot * 0.7)
    peak = max([t["pct"] for t in tiers] + [1])
    value_font, label_font = _font(21, True), _font(17, True)
    for i, t in enumerate(tiers):
        cx = left + slot * (i + 0.5)
        h = max(10, (base - top) * t["pct"] / peak)
        x0, x1 = cx - bar_w / 2, cx + bar_w / 2
        d.rounded_rectangle([x0, base - h, x1, base], radius=6, fill=RANK_COLORS.get(t["rank"], (120, 120, 120)))
        d.rectangle([x0, base - min(h, 6), x1, base], fill=RANK_COLORS.get(t["rank"], (120, 120, 120)))  # 下は角を丸めない
        _center(d, (cx, base - h - 32), f"{t['pct']:.1f}%", value_font, TEXT)
        _center(d, (cx, base + 20), RANK_SHORT.get(t["rank"], t["rank"]), label_font, SUB)
    return _png(img)


def _nice_ticks(lo: float, hi: float, count: int = 6) -> list[float]:
    if hi <= lo:
        hi = lo + 1
    step = (hi - lo) / (count - 1)
    return [lo + step * i for i in range(count)]


def render_predator(dates: list[datetime.date], series: dict[str, list], split_at: datetime.date | None = None) -> bytes:
    """日ごとのボーダー（機種ごと）の折れ線 → 1400x800 の PNG"""
    W, H = 1400, 800
    img = Image.new("RGB", (W, H), BG)
    d = ImageDraw.Draw(img)
    left, right, top, bottom = 110, W - 60, 60, 650
    values = [v for s in series.values() for v in s if v is not None]
    tick_font, legend_font = _font(18), _font(19)
    if not dates or not values:
        _center(d, (W / 2, H / 2 - 12), "No data", _font(28, True), SUB)
        return _png(img)
    lo, hi = min(values), max(values)
    pad = max(200, (hi - lo) * 0.12)
    lo, hi = lo - pad, hi + pad
    ticks = _nice_ticks(lo, hi)

    def y_of(v):
        return bottom - (v - lo) / (hi - lo) * (bottom - top)

    def x_of(i):
        return left + (right - left) * (i / (len(dates) - 1) if len(dates) > 1 else 0.5)

    for v in ticks:
        y = y_of(v)
        d.line([(left, y), (right, y)], fill=GRID, width=1)
        label = f"{round(v):,} RP"
        d.text((left - 14 - d.textlength(label, font=tick_font), y - 11), label, font=tick_font, fill=SUB)
    # 日付は 7 日ごと（最後の日も出す）
    marks = list(range(0, len(dates), 7))
    if len(dates) - 1 not in marks:
        if marks and len(dates) - 1 - marks[-1] < 4:
            marks.pop()
        marks.append(len(dates) - 1)
    for i in marks:
        _center(d, (x_of(i), bottom + 32), dates[i].strftime("%m/%d"), tick_font, SUB)
    if split_at and dates[0] < split_at <= dates[-1]:
        i = next(k for k, day in enumerate(dates) if day >= split_at)
        x = x_of(i)
        for y in range(top, bottom, 12):
            d.line([(x, y), (x, min(y + 6, bottom))], fill=AXIS, width=2)
        d.text((x + 8, top), "Split 2", font=tick_font, fill=SUB)
    dot = 4 if len(dates) <= 70 else 0
    for code in ["SWITCH", "X1", "PS4", "PC"]:  # PC をいちばん上に描く
        vals = series.get(code)
        if not vals:
            continue
        color = PLATFORM_COLORS[code]
        pts = [(x_of(i), y_of(v)) for i, v in enumerate(vals) if v is not None]
        if len(pts) > 1:
            d.line(pts, fill=color, width=4, joint="curve")
        for x, y in pts if dot else []:
            d.ellipse([x - dot - 1, y - dot - 1, x + dot + 1, y + dot + 1], fill=color)
    x = left
    for code in LEGEND_ORDER:
        if code not in series:
            continue
        d.rectangle([x, 735, x + 20, 755], fill=PLATFORM_COLORS[code])
        d.text((x + 30, 734), PLATFORM_LABELS[code], font=legend_font, fill=(230, 232, 236))
        x += 270
    return _png(img)
