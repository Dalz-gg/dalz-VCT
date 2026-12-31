"""Apex の情報の画像（ランク分布の棒グラフ・プレデターのボーダーの折れ線グラフ）。

文字は英数字だけ（ランク名・機種名・数字）。フォントは matplotlib に入っている DejaVu Sans を使う
（data/font.ttf が無い環境でも同じ見た目になる）。
"""
from __future__ import annotations

import datetime
import io
import math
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
    """tiers: [{"rank", "pct"}]（ランクの低い順）→ 1000x560 の PNG（スマホでも読める大きさの文字）"""
    W, H = 1000, 560
    img = Image.new("RGB", (W, H), BG)
    d = ImageDraw.Draw(img)
    left, right, base, top = 20, W - 20, 460, 110
    d.line([(left, base), (right, base)], fill=AXIS, width=2)
    n = max(1, len(tiers))
    slot = (right - left) / n
    bar_w = min(92, slot * 0.72)
    peak = max([t["pct"] for t in tiers] + [1])
    value_font, label_font = _font(30, True), _font(20, True)
    for i, t in enumerate(tiers):
        cx = left + slot * (i + 0.5)
        h = max(10, (base - top) * t["pct"] / peak)
        x0, x1 = cx - bar_w / 2, cx + bar_w / 2
        d.rounded_rectangle([x0, base - h, x1, base], radius=6, fill=RANK_COLORS.get(t["rank"], (120, 120, 120)))
        d.rectangle([x0, base - min(h, 6), x1, base], fill=RANK_COLORS.get(t["rank"], (120, 120, 120)))  # 下は角を丸めない
        _center(d, (cx, base - h - 42), f"{t['pct']:.1f}%", value_font, TEXT)
        _center(d, (cx, base + 22), RANK_SHORT.get(t["rank"], t["rank"]), label_font, SUB)
    return _png(img)


def _nice_ticks(lo: float, hi: float, count: int = 6) -> list[float]:
    """lo〜hi を、切りのいい数（1・2・2.5・5 の 10 の何乗倍）の間隔で区切る"""
    if hi <= lo:
        hi = lo + 1
    raw = (hi - lo) / (count - 1)
    power = 10 ** math.floor(math.log10(raw))
    step = next(m * power for m in (1, 2, 2.5, 3, 4, 5, 10) if m * power >= raw)
    first = math.floor(lo / step) * step
    last = math.ceil(hi / step) * step
    return [first + step * i for i in range(int(round((last - first) / step)) + 1)]


def render_predator(dates: list[datetime.date], series: dict[str, list], split_at: datetime.date | None = None) -> bytes:
    """日ごとのボーダー（機種ごと）の折れ線 → 1000x720 の PNG（スマホでも読める大きさの文字）"""
    W, H = 1000, 720
    img = Image.new("RGB", (W, H), BG)
    d = ImageDraw.Draw(img)
    left, right, top, bottom = 104, W - 36, 64, 580
    values = [v for s in series.values() for v in s if v is not None]
    tick_font, legend_font = _font(24), _font(24, True)
    if not dates or not values:
        _center(d, (W / 2, H / 2 - 12), "No data", _font(28, True), SUB)
        return _png(img)
    lo, hi = min(values), max(values)
    pad = max(100, (hi - lo) * 0.04)
    ticks = _nice_ticks(lo - pad, hi + pad)
    lo, hi = ticks[0], ticks[-1]

    def y_of(v):
        return bottom - (v - lo) / (hi - lo) * (bottom - top)

    def x_of(i):
        return left + (right - left) * (i / (len(dates) - 1) if len(dates) > 1 else 0.5)

    for v in ticks:
        y = y_of(v)
        d.line([(left, y), (right, y)], fill=GRID, width=1)
        label = f"{round(v):,}"
        d.text((left - 14 - d.textlength(label, font=tick_font), y - 14), label, font=tick_font, fill=SUB)
    d.text((left - 14 - d.textlength("RP", font=tick_font), top - 52), "RP", font=tick_font, fill=SUB)
    # 日付は 7 日ごと（長いときは 14 日ごと。最後の日も出す）
    every = 7 if len(dates) <= 42 else 14
    marks = list(range(0, len(dates), every))
    if len(dates) - 1 not in marks:
        if marks and len(dates) - 1 - marks[-1] < every * 0.6:
            marks.pop()
        marks.append(len(dates) - 1)
    for i in marks:
        label = dates[i].strftime("%m/%d")
        w = d.textlength(label, font=tick_font)
        d.text((min(x_of(i) - w / 2, W - 8 - w), bottom + 18), label, font=tick_font, fill=SUB)
    if split_at and dates[0] < split_at <= dates[-1]:
        i = next(k for k, day in enumerate(dates) if day >= split_at)
        x = x_of(i)
        for y in range(top, bottom, 12):
            d.line([(x, y), (x, min(y + 6, bottom))], fill=AXIS, width=2)
        d.text((x + 8, top - 4), "Split 2", font=tick_font, fill=SUB)
    dot = 4 if len(dates) <= 70 else 0
    for code in ["SWITCH", "X1", "PS4", "PC"]:  # PC をいちばん上に描く
        vals = series.get(code)
        if not vals:
            continue
        color = PLATFORM_COLORS[code]
        pts = [(x_of(i), y_of(v)) for i, v in enumerate(vals) if v is not None]
        if len(pts) > 1:
            d.line(pts, fill=color, width=5, joint="curve")
        for x, y in pts if dot else []:
            d.ellipse([x - dot - 1, y - dot - 1, x + dot + 1, y + dot + 1], fill=color)
    x = left
    for code in LEGEND_ORDER:
        if code not in series:
            continue
        d.rectangle([x, 652, x + 22, 674], fill=PLATFORM_COLORS[code])
        d.text((x + 32, 649), PLATFORM_LABELS[code], font=legend_font, fill=(230, 232, 236))
        x += 32 + d.textlength(PLATFORM_LABELS[code], font=legend_font) + 44
    return _png(img)


ACCENT = (218, 41, 42)       # Apex の赤
TRACK = (52, 54, 61)


def _cut_rect(d, box, cut, fill):
    """右上と左下を斜めに切った四角"""
    x0, y0, x1, y1 = box
    d.polygon([(x0, y0), (x1 - cut, y0), (x1, y0 + cut), (x1, y1), (x0 + cut, y1), (x0, y1 - cut)], fill=fill)


def render_season(season: dict, now: float) -> bytes:
    """シーズンのカード: 名前・スプリット・残り日数と、開始〜スプリット〜終了の帯 → 900x420 の PNG（スマホでも読める大きさの文字）"""
    W, H = 900, 420
    img = Image.new("RGB", (W, H), BG)
    d = ImageDraw.Draw(img)
    tz = datetime.timezone(datetime.timedelta(hours=9))

    def md(ts):
        return datetime.datetime.fromtimestamp(ts, tz).strftime("%m/%d")

    _cut_rect(d, (0, 0, 14, H), 0, ACCENT)
    d.text((56, 40), f"SEASON {season['number']}", font=_font(34, True), fill=ACCENT)
    d.text((52, 80), str(season["title"]).upper(), font=_font(84, True), fill=TEXT)
    chip_font = _font(28, True)
    chip = f"RANKED  SPLIT {season['split']}"
    cw = d.textlength(chip, font=chip_font)
    _cut_rect(d, (56, 190, 56 + cw + 40, 238), 12, (60, 24, 26))
    d.text((76, 198), chip, font=chip_font, fill=(255, 130, 130))

    end = season.get("ranked_end") or season["end"]
    days = max(0, int((end - now) // 86400))
    big, small = _font(110, True), _font(28, True)
    num = str(days)
    nw = d.textlength(num, font=big)
    d.text((W - 50 - nw, 30), num, font=big, fill=TEXT)
    label = "DAYS LEFT" if days != 1 else "DAY LEFT"
    lw = d.textlength(label, font=small)
    d.text((W - 50 - lw, 160), label, font=small, fill=SUB)
    hint = f"UNTIL {md(end)}"
    hw = d.textlength(hint, font=small)
    d.text((W - 50 - hw, 196), hint, font=small, fill=SUB)

    left, right, y = 56, W - 50, 318
    start, finish = season["start"], season["end"]
    span = max(1, finish - start)

    def x_at(ts):
        return left + (right - left) * min(1, max(0, (ts - start) / span))

    d.rectangle((left, y - 7, right, y + 7), fill=TRACK)
    nx = x_at(now)
    d.rectangle((left, y - 7, nx, y + 7), fill=ACCENT)
    label_font, date_font = _font(24, True), _font(30, True)
    marks = [(start, "START"), (finish, "END")]
    if season.get("split_at"):
        marks.insert(1, (season["split_at"], f"SPLIT {2 if season['split'] >= 2 else season['split'] + 1}"))
    for ts, name in marks:
        x = x_at(ts)
        d.rectangle((x - 3, y - 18, x + 3, y + 18), fill=TEXT if ts <= now else SUB)
        anchor = "left" if ts == start else "right" if ts == finish else "center"
        for text, font, fill, ty in ((name, label_font, SUB, y + 28), (md(ts), date_font, TEXT, y + 56)):
            w = d.textlength(text, font=font)
            tx = x if anchor == "left" else x - w if anchor == "right" else x - w / 2
            d.text((tx, ty), text, font=font, fill=fill)
    pct = round(min(1, max(0, (now - start) / span)) * 100)
    d.polygon([(nx, y - 14), (nx - 13, y - 32), (nx + 13, y - 32)], fill=TEXT)
    tag = f"NOW {pct}%"
    tw = d.textlength(tag, font=label_font)
    tx = min(max(left, nx - tw / 2), right - tw)
    d.text((tx, y - 64), tag, font=label_font, fill=TEXT)
    return _png(img)


def render_rp_history(points: list[tuple[float, int]], since: float, now: float) -> bytes:
    """RP の推移（階段の線）。points: (時刻, RP) の古い順 → 900x480 の PNG（スマホでも読める大きさの文字）"""
    W, H = 900, 480
    img = Image.new("RGB", (W, H), BG)
    d = ImageDraw.Draw(img)
    left, right, top, bottom = 132, W - 30, 36, 400
    tick_font = _font(30)
    if len(points) < 2:
        _center(d, (W / 2, H / 2 - 14), "No data yet", _font(30, True), SUB)
        return _png(img)
    values = [v for _, v in points]
    lo, hi = min(values), max(values)
    pad = max(50, (hi - lo) * 0.08)
    ticks = _nice_ticks(lo - pad, hi + pad, count=5)
    lo, hi = ticks[0], ticks[-1]
    span = max(1, now - since)

    def x_of(t):
        return left + (right - left) * min(1, max(0, (t - since) / span))

    def y_of(v):
        return bottom - (v - lo) / (hi - lo) * (bottom - top)

    for v in ticks:
        y = y_of(v)
        d.line([(left, y), (right, y)], fill=GRID, width=1)
        label = f"{round(v):,}"
        d.text((left - 14 - d.textlength(label, font=tick_font), y - 17), label, font=tick_font, fill=SUB)
    tz = datetime.timezone(datetime.timedelta(hours=9))
    days = max(1, round(span / 86400))
    step = 1 if days <= 5 else 3 if days <= 14 else 7
    first = datetime.datetime.fromtimestamp(since, tz).replace(hour=0, minute=0, second=0, microsecond=0) + datetime.timedelta(days=1)
    day = first
    while day.timestamp() <= now:
        x = x_of(day.timestamp())
        label = day.strftime("%m/%d")
        w = d.textlength(label, font=tick_font)
        if left <= x - w / 2 and x + w / 2 <= W - 8:
            d.text((x - w / 2, bottom + 18), label, font=tick_font, fill=SUB)
        day += datetime.timedelta(days=step)
    pts = []
    for (t, v), nxt in zip(points, points[1:] + [(now, points[-1][1])]):
        pts += [(x_of(t), y_of(v)), (x_of(nxt[0]), y_of(v))]
    d.line(pts, fill=ACCENT, width=5, joint="curve")
    for t, v in points[1:]:
        x, y = x_of(t), y_of(v)
        d.ellipse([x - 4, y - 4, x + 4, y + 4], fill=ACCENT)
    lx, ly = x_of(now), y_of(points[-1][1])
    d.ellipse([lx - 8, ly - 8, lx + 8, ly + 8], fill=TEXT)
    return _png(img)
