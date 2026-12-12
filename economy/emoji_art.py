"""BOT専用のカスタム絵文字（アイコン）を描く。

角を丸めた黒い正方形のタイルに、上が明るく下が濃い赤のグラデーションでアイコンを描く。
色に意味があるもの（勝敗の丸・順位メダル・実績カテゴリー）はタイルを付けず、背景透過でその色を使う。
絵柄を変えたら ICON_VERSION を上げると、次の起動時にDiscord側の絵文字も描き直される。
"""
import math
from io import BytesIO

from PIL import Image, ImageDraw, ImageFont

from economy import config
from economy.achievement_render import draw_icon
from economy.achievements import CATEGORIES
from economy.render import SCALE, hex_to_rgb

ICON_VERSION = 3
SIZE = 128          # Discordにアップロードする大きさ
R = 4               # 描くときの倍率（縮小してなめらかにする）
N = SIZE * R

TILE_TOP = (26, 26, 30)       # 黒いタイル（上がほんの少し明るい）
TILE_BOTTOM = (8, 8, 10)
TILE_EDGE = (255, 255, 255, 22)  # ダークモードでもタイルの形が分かるよう、ふちを薄く明るくする
ROUND = 0.22                 # 角の丸み（タイルの一辺に対する割合）
WHITE = (245, 246, 248, 255)
HOLE = (0, 0, 0, 0)          # くり抜き（下のタイルが見える）
RED = "#FF4655"              # VALORANTレッド


def _tile() -> Image.Image:
    img = Image.new("RGBA", (N, N), (0, 0, 0, 0))
    grad = Image.linear_gradient("L").resize((N, N))
    fill = Image.composite(Image.new("RGBA", (N, N), (*TILE_BOTTOM, 255)), Image.new("RGBA", (N, N), (*TILE_TOP, 255)), grad)
    m = 2 * R
    box, rad = (m, m, N - 1 - m, N - 1 - m), int(N * ROUND)
    mask = Image.new("L", (N, N), 0)
    ImageDraw.Draw(mask).rounded_rectangle(box, radius=rad, fill=255)
    img.paste(fill, (0, 0), mask)
    ImageDraw.Draw(img).rounded_rectangle(box, radius=rad, outline=TILE_EDGE, width=R)
    return img


def _mix(rgb, to, t):
    return tuple(round(a + (b - a) * t) for a, b in zip(rgb, to))


def _gradient(color: str, top: int, bottom: int) -> Image.Image:
    """上は少し明るく、下は濃くした color の縦グラデーション（top〜bottom の範囲で変化させる）"""
    rgb = hex_to_rgb(color)
    light, dark = _mix(rgb, (255, 255, 255), 0.28), _mix(rgb, (0, 0, 0), 0.38)
    h = max(1, bottom - top)
    ramp = Image.new("L", (1, N))
    ramp.putdata([min(255, max(0, round((y - top) * 255 / h))) for y in range(N)])
    t = ramp.resize((N, N))
    return Image.composite(Image.new("RGBA", (N, N), (*dark, 255)), Image.new("RGBA", (N, N), (*light, 255)), t)


def _paint(glyph: Image.Image, color: str) -> Image.Image:
    """白で描いたアイコンの形を、color のグラデーションで塗り直す"""
    box = glyph.getbbox() or (0, 0, N, N)
    out = _gradient(color, box[1], box[3])
    out.putalpha(glyph.getchannel("A"))
    return out


class Pen:
    """中心(0,0)・半径1の座標で太線を描く（端は丸くする）。HOLE で描くとくり抜きになる"""

    def __init__(self, img, scale=0.29, width=0.13):
        self.d = ImageDraw.Draw(img)  # 透明なレイヤーにそのまま書き込む（HOLE が透明になる）
        self.r = N * scale
        self.w = max(1, int(self.r * width * 2))
        self.cx = self.cy = N / 2

    def P(self, x, y):
        return (self.cx + x * self.r, self.cy + y * self.r)

    def B(self, x0, y0, x1, y1):
        return [*self.P(x0, y0), *self.P(x1, y1)]

    def dot(self, x, y, rad=None, fill=WHITE):
        rad = (self.w / 2) if rad is None else rad * self.r
        px, py = self.P(x, y)
        self.d.ellipse((px - rad, py - rad, px + rad, py + rad), fill=fill)

    def line(self, *pts, fill=WHITE):
        self.d.line([self.P(*p) for p in pts], fill=fill, width=self.w, joint="curve")
        for p in pts:
            self.dot(*p, fill=fill)

    def arc(self, rad, start, end, fill=WHITE, caps=(True, True), cx=0, cy=0):
        self.d.arc(self.B(cx - rad, cy - rad, cx + rad, cy + rad), start, end, fill=fill, width=self.w)
        for a, cap in zip((start, end), caps):
            if cap:
                self.dot(cx + rad * math.cos(math.radians(a)), cy + rad * math.sin(math.radians(a)), fill=fill)

    def poly(self, *pts, fill=WHITE):
        self.d.polygon([self.P(*p) for p in pts], fill=fill)

    def rect(self, x0, y0, x1, y1, radius=0.0, fill=WHITE, outline=False):
        if outline:
            self.d.rounded_rectangle(self.B(x0, y0, x1, y1), radius=int(self.r * radius), outline=fill, width=self.w)
        else:
            self.d.rounded_rectangle(self.B(x0, y0, x1, y1), radius=int(self.r * radius), fill=fill)

    def text(self, x, y, s, size, fill=HOLE):
        font = ImageFont.truetype(config.DEFAULT_FONT_PATH, int(self.r * size))
        self.d.text(self.P(x, y), s, font=font, fill=fill, anchor="mm")


def _arrow_head(p: Pen, rad, angle, clockwise=True, cx=0, cy=0):
    """円弧の端に付ける矢じり（進む向きに尖らせる）"""
    a = math.radians(angle)
    x, y = cx + rad * math.cos(a), cy + rad * math.sin(a)
    tx, ty = (-math.sin(a), math.cos(a)) if clockwise else (math.sin(a), -math.cos(a))  # 進む向き
    nx, ny = math.cos(a), math.sin(a)                                                    # 外向き
    s = 0.42
    p.poly((x + tx * s * 0.9, y + ty * s * 0.9), (x + nx * s - tx * s * 0.25, y + ny * s - ty * s * 0.25),
           (x - nx * s - tx * s * 0.25, y - ny * s - ty * s * 0.25))


# ==========================================
# 汎用アイコン
# ==========================================
def _intro(p):  # 名刺（自己紹介）
    p.rect(-1.05, -0.74, 1.05, 0.74, 0.2, outline=True)
    p.dot(-0.45, -0.18, 0.24)
    p.d.chord(p.B(-0.85, 0.12, -0.05, 0.86), 180, 360, fill=WHITE)
    p.line((0.18, -0.2), (0.66, -0.2))
    p.line((0.18, 0.2), (0.48, 0.2))


def _edit(p):  # ペン
    a = math.radians(-45)
    ux, uy = math.cos(a), math.sin(a)   # ペン先 → 後ろ の向き
    vx, vy = -uy, ux                    # 太さの向き
    t = 0.24

    def at(s, k):
        return (-0.62 + ux * s + vx * k, 0.62 + uy * s + vy * k)
    p.poly(at(0, 0), at(0.42, t), at(0.42, -t))                       # ペン先
    p.poly(at(0.52, t), at(1.36, t), at(1.36, -t), at(0.52, -t))      # 軸
    p.poly(at(1.48, t), at(1.72, t), at(1.72, -t), at(1.48, -t))      # 後ろのキャップ
    p.line((0.12, 0.86), (0.86, 0.86))


def _refresh(p):  # 回転する2本の矢印
    rad = 0.74
    p.arc(rad, 205, 318, caps=(True, False))
    p.arc(rad, 25, 138, caps=(True, False))
    _arrow_head(p, rad, 320)
    _arrow_head(p, rad, 140)


def _reset(p):  # 1本の矢印でぐるっと戻る（リセット）
    rad = 0.7
    p.arc(rad, 300, 230, caps=(False, True))
    _arrow_head(p, rad, 300, clockwise=False)


def _back(p):  # 戻る（Uターンの矢印）
    p.line((-0.5, -0.38), (0.25, -0.38))
    p.arc(0.48, 270, 90, caps=(False, False), cx=0.25, cy=0.1)
    p.line((0.25, 0.58), (-0.45, 0.58))
    p.poly((-0.95, -0.38), (-0.38, -0.82), (-0.38, 0.06))


def _check(p):
    p.line((-0.72, 0.04), (-0.22, 0.54), (0.78, -0.5))


def _cross(p):
    p.line((-0.62, -0.62), (0.62, 0.62))
    p.line((-0.62, 0.62), (0.62, -0.62))


def _alert(p):  # 注意（三角に！）
    p.poly((0, -0.96), (1.0, 0.8), (-1.0, 0.8))
    p.line((0, -0.38), (0, 0.18), fill=HOLE)
    p.dot(0, 0.5, 0.1, fill=HOLE)


def _chat(p):  # 吹き出し
    p.rect(-0.98, -0.78, 0.98, 0.5, 0.36)
    p.poly((-0.52, 0.36), (-0.7, 0.96), (-0.06, 0.44))
    for x in (-0.46, 0, 0.46):
        p.dot(x, -0.14, 0.13, fill=HOLE)


def _command(p):  # スラッシュコマンド
    p.rect(-1.0, -0.82, 1.0, 0.82, 0.24, outline=True)
    p.line((0.12, -0.38), (-0.18, 0.38))
    p.line((0.32, 0.38), (0.6, 0.38))


def _board(p):  # クエストボード（4つのタイル）
    for x, y in ((-0.88, -0.88), (0.08, -0.88), (-0.88, 0.08), (0.08, 0.08)):
        p.rect(x, y, x + 0.8, y + 0.8, 0.16)
    p.rect(0.26, 0.26, 0.7, 0.7, 0.08, fill=HOLE)


def _list(p):  # 一覧・ログ
    for y in (-0.56, 0, 0.56):
        p.dot(-0.72, y, 0.15)
        p.line((-0.3, y), (0.82, y))


def _prev(p):
    p.line((0.28, -0.66), (-0.36, 0), (0.28, 0.66))


def _next(p):
    p.line((-0.28, -0.66), (0.36, 0), (-0.28, 0.66))


def _lock(p):  # 自分以外は操作できない
    p.arc(0.44, 180, 360, caps=(False, False), cy=-0.46)
    p.line((-0.44, -0.46), (-0.44, -0.2))
    p.line((0.44, -0.46), (0.44, -0.2))
    p.rect(-0.72, -0.24, 0.72, 0.86, 0.16)
    p.dot(0, 0.22, 0.15, fill=HOLE)
    p.poly((-0.07, 0.3), (0.07, 0.3), (0.1, 0.6), (-0.1, 0.6), fill=HOLE)


def _bell(p):  # 通知・リクエスト
    p.d.chord(p.B(-0.62, -0.78, 0.62, 0.3), 180, 360, fill=WHITE)
    p.poly((-0.62, -0.24), (0.62, -0.24), (0.74, 0.48), (-0.74, 0.48))
    p.line((-0.86, 0.5), (0.86, 0.5))
    p.dot(0, 0.76, 0.17)
    p.dot(0, -0.84, 0.12)


def _gift(p):  # プレゼント・報酬
    p.rect(-0.78, -0.12, 0.78, 0.88, 0.08)
    p.rect(-0.94, -0.5, 0.94, -0.12, 0.08)
    p.rect(-0.94, -0.16, 0.94, -0.05, fill=HOLE)
    p.rect(-0.1, -0.5, 0.1, 0.88, fill=HOLE)
    p.arc(0.22, 180, 360, caps=(False, False), cx=-0.3, cy=-0.62)
    p.arc(0.22, 180, 360, caps=(False, False), cx=0.3, cy=-0.62)


def _cart(p):  # ショップ
    p.line((-0.98, -0.72), (-0.68, -0.72), (-0.42, 0.34), (0.68, 0.34))
    p.poly((-0.58, -0.42), (0.94, -0.42), (0.74, 0.14), (-0.44, 0.14))
    p.dot(-0.3, 0.72, 0.17)
    p.dot(0.56, 0.72, 0.17)


def _palette(p):  # 着せ替え・カラー
    p.dot(0, 0, 0.9)
    p.dot(0.66, 0.5, 0.34, fill=HOLE)
    for x, y in ((-0.42, -0.36), (0.12, -0.52), (-0.54, 0.22)):
        p.dot(x, y, 0.15, fill=HOLE)


def _image(p):  # 背景
    p.rect(-1.0, -0.78, 1.0, 0.78, 0.18, outline=True)
    p.poly((-0.7, 0.5), (-0.22, -0.12), (0.1, 0.28), (0.34, 0.02), (0.7, 0.5))
    p.dot(0.42, -0.36, 0.15)


def _font(p):  # フォント（A）
    p.line((-0.74, 0.8), (0, -0.82), (0.74, 0.8))
    p.line((-0.4, 0.26), (0.4, 0.26))


def _tag(p):  # 称号
    p.poly((-0.86, -0.86), (0.08, -0.86), (0.9, -0.04), (-0.04, 0.9), (-0.86, 0.08))
    p.dot(-0.44, -0.44, 0.16, fill=HOLE)


def _equipped(p):  # 装備中（丸にチェック）
    p.dot(0, 0, 0.9)
    p.line((-0.42, 0.02), (-0.12, 0.32), (0.44, -0.28), fill=HOLE)


def _bag(p):  # 所持アイテム
    p.arc(0.36, 180, 360, caps=(True, True), cy=-0.3)
    p.rect(-0.8, -0.32, 0.8, 0.88, 0.22)
    p.line((-0.36, 0.3), (0.36, 0.3), fill=HOLE)


def _folder(p):  # データ
    p.poly((-0.96, -0.74), (-0.3, -0.74), (-0.12, -0.52), (0.96, -0.52), (0.96, 0.78), (-0.96, 0.78))
    p.line((-0.96, -0.28), (0.96, -0.28), fill=HOLE)


def _medal(num, color):
    """順位メダル。小さくても順位が分かるよう、メダルだけは金・銀・銅の色で塗る"""
    def draw(p):
        ribbon = (*_mix(hex_to_rgb(color), (0, 0, 0), 0.4), 255)
        p.poly((-0.62, -0.98), (-0.2, -0.98), (0.12, -0.3), (-0.3, -0.3), fill=ribbon)
        p.poly((0.62, -0.98), (0.2, -0.98), (-0.12, -0.3), (0.3, -0.3), fill=ribbon)
        p.dot(0, 0.32, 0.64, fill=(*hex_to_rgb(color), 255))
        p.dot(0, 0.32, 0.5, fill=(*_mix(hex_to_rgb(color), (255, 255, 255), 0.25), 255))
        p.text(0, 0.34, str(num), 0.8, fill=(*_mix(hex_to_rgb(color), (0, 0, 0), 0.65), 255))
    return draw


# ==========================================
# VALORANT・VC・掲示板まわり
# ==========================================
def _rrect_pts(cx, cy, w, h, r, angle, steps=6):
    """回転させた角丸四角形の輪郭の点"""
    pts = []
    for qx, qy, a0 in ((1, -1, -90), (1, 1, 0), (-1, 1, 90), (-1, -1, 180)):
        ox, oy = qx * (w / 2 - r), qy * (h / 2 - r)
        for i in range(steps + 1):
            a = math.radians(a0 + 90 * i / steps)
            pts.append((ox + r * math.cos(a), oy + r * math.sin(a)))
    ca, sa = math.cos(math.radians(angle)), math.sin(math.radians(angle))
    return [(cx + x * ca - y * sa, cy + x * sa + y * ca) for x, y in pts]


def _door(p):
    p.rect(-0.55, -0.92, 0.55, 0.84, 0.1)
    p.dot(0.26, 0.0, 0.11, fill=HOLE)
    p.line((-0.92, 0.9), (0.92, 0.9))


def _stream(p):  # 配信（画面に再生マーク）
    p.rect(-1.0, -0.72, 1.0, 0.58, 0.16, outline=True)
    p.poly((-0.22, -0.4), (0.38, -0.07), (-0.22, 0.26))
    p.line((-0.42, 0.9), (0.42, 0.9))


def _plus(p):
    p.line((0, -0.72), (0, 0.72))
    p.line((-0.72, 0), (0.72, 0))


def _speaker(p):  # VC
    p.poly((-1.0, -0.3), (-0.58, -0.3), (-0.1, -0.78), (-0.1, 0.78), (-0.58, 0.3), (-1.0, 0.3))
    for rad in (0.4, 0.82):  # 音の波（点を細かく打って太線でなめらかにつなぐ）
        p.line(*[(0.02 + rad * math.cos(math.radians(a)), rad * math.sin(math.radians(a))) for a in range(-40, 41, 8)])


def _gamepad(p):
    p.rect(-1.0, -0.52, 1.0, 0.62, 0.48)
    p.rect(-0.7, -0.04, -0.22, 0.12, fill=HOLE)
    p.rect(-0.54, -0.2, -0.38, 0.28, fill=HOLE)
    p.dot(0.42, -0.08, 0.11, fill=HOLE)
    p.dot(0.66, 0.16, 0.11, fill=HOLE)


def _bolt(p):  # フルパ・スイフト
    p.poly((0.2, -0.98), (-0.64, 0.14), (-0.06, 0.14), (-0.22, 0.98), (0.64, -0.18), (0.06, -0.18))


def _globe(p):
    p.arc(0.86, 0, 360, caps=(False, False))
    p.d.ellipse(p.B(-0.36, -0.86, 0.36, 0.86), outline=WHITE, width=p.w)
    p.line((-0.84, 0), (0.84, 0))


def _crosshair(p):  # 照準（VALORANT・デスマッチ）
    p.d.ellipse(p.B(-0.66, -0.66, 0.66, 0.66), outline=WHITE, width=p.w)
    for a, b in (((0, -1.0), (0, -0.56)), ((0, 0.56), (0, 1.0)), ((-1.0, 0), (-0.56, 0)), ((0.56, 0), (1.0, 0))):
        p.line(a, b)
    p.dot(0, 0, 0.13)


def _link(p):  # リンク（鎖）
    for cx, cy in ((-0.3, 0.3), (0.3, -0.3)):
        pts = _rrect_pts(cx, cy, 1.15, 0.6, 0.3, -45)
        p.d.line([p.P(*q) for q in pts + pts[:1]], fill=WHITE, width=p.w, joint="curve")


def _chart(p):  # 戦績
    for x0, y0 in ((-0.84, 0.1), (-0.2, -0.36), (0.44, -0.82)):
        p.rect(x0, y0, x0 + 0.4, 0.86, 0.08)


def _shield(p):  # ポータル・管理機能
    p.poly((0, -0.96), (0.84, -0.62), (0.74, 0.22), (0, 0.96), (-0.74, 0.22), (-0.84, -0.62))
    p.line((-0.32, 0.0), (-0.06, 0.26), (0.36, -0.2), fill=HOLE)


def _flag(p):  # 試合結果
    p.line((-0.62, -0.9), (-0.62, 0.94))
    p.poly((-0.62, -0.86), (0.84, -0.86), (0.46, -0.46), (0.84, -0.06), (-0.62, -0.06))


def _clock(p):
    p.arc(0.84, 0, 360, caps=(False, False))
    p.line((0, -0.46), (0, 0), (0.36, 0.22))


def _map(p):  # 折りたたんだ地図
    p.poly((-0.96, -0.68), (-0.38, -0.9), (-0.38, 0.68), (-0.96, 0.9))
    p.poly((-0.26, -0.9), (0.26, -0.68), (0.26, 0.9), (-0.26, 0.68))
    p.poly((0.38, -0.68), (0.96, -0.9), (0.96, 0.68), (0.38, 0.9))


def _trash(p):
    p.line((-0.82, -0.6), (0.82, -0.6))
    p.line((-0.26, -0.6), (-0.26, -0.86), (0.26, -0.86), (0.26, -0.6))
    p.poly((-0.64, -0.4), (0.64, -0.4), (0.52, 0.94), (-0.52, 0.94))
    for x in (-0.2, 0.2):
        p.rect(x - 0.06, -0.16, x + 0.06, 0.7, fill=HOLE)


def _megaphone(p):  # 募集
    p.poly((-0.5, -0.32), (0.78, -0.86), (0.78, 0.86), (-0.5, 0.32))
    p.rect(-0.94, -0.32, -0.46, 0.32, 0.1)
    p.line((-0.5, 0.36), (-0.28, 0.88))


def _gear(p):  # 設定
    for k in range(8):
        a = math.radians(k * 45)
        ux, uy, vx, vy = math.cos(a), math.sin(a), -math.sin(a), math.cos(a)
        w = 0.17
        p.poly(*[(ux * r + vx * s, uy * r + vy * s) for r, s in ((0.5, -w), (0.96, -w), (0.96, w), (0.5, w))])
    p.dot(0, 0, 0.7)
    p.dot(0, 0, 0.28, fill=HOLE)


def _predict(p):  # 予想（水晶玉）
    p.dot(0, -0.16, 0.72)
    p.dot(-0.26, -0.42, 0.14, fill=HOLE)
    p.poly((-0.56, 0.6), (0.56, 0.6), (0.72, 0.94), (-0.72, 0.94))


def _dot(color):
    """勝敗・チームなどの色の印"""
    def draw(p):
        p.dot(0, 0, 0.75, fill=(*hex_to_rgb(color), 255))
    return draw


def _eye(p, closed=False):
    xs = [i / 20 - 1 for i in range(41)]
    top = [(x, -0.62 * (1 - x * x) ** 0.9) for x in xs]
    p.poly(*top, *[(x, -y) for x, y in reversed(top)])  # アーモンド形
    p.dot(0, 0, 0.36, fill=HOLE)
    p.dot(0, 0, 0.18)
    if closed:  # 斜線で「非表示」
        w = p.w
        p.w = int(w * 2.2)
        p.line((-0.86, -0.86), (0.86, 0.86), fill=HOLE)
        p.w = w
        p.line((-0.86, -0.86), (0.86, 0.86))


def _user_add(p):  # 個別に許可
    p.dot(-0.26, -0.38, 0.32)
    p.d.chord(p.B(-0.88, 0.06, 0.36, 1.2), 180, 360, fill=WHITE)
    p.line((0.7, -0.3), (0.7, 0.3))
    p.line((0.4, 0), (1.0, 0))


def _mail(p):
    p.rect(-0.96, -0.66, 0.96, 0.66, 0.12)
    p.line((-0.72, -0.44), (0, 0.1), (0.72, -0.44), fill=HOLE)


def _unlock(p):
    p.arc(0.44, 180, 360, caps=(True, False), cy=-0.66, cx=0.44)
    p.line((0.88, -0.66), (0.88, -0.4))
    p.rect(-0.72, -0.24, 0.72, 0.86, 0.16)
    p.dot(0, 0.22, 0.15, fill=HOLE)
    p.poly((-0.07, 0.3), (0.07, 0.3), (0.1, 0.6), (-0.1, 0.6), fill=HOLE)


def _badge(key):
    """実績のバッジと同じ絵柄（economy/achievement_render.py）をそのまま使う"""
    def draw(p):
        draw_icon(p.d, key, N / 2 / SCALE, N / 2 / SCALE, p.r * 1.08 / SCALE, WHITE, HOLE)
    return draw


# キー → (描き方, 色)
ICONS = {
    "intro": (_intro, RED),
    "edit": (_edit, RED),
    "refresh": (_refresh, RED),
    "reset": (_reset, RED),
    "back": (_back, RED),
    "check": (_check, RED),
    "cross": (_cross, RED),
    "alert": (_alert, RED),
    "chat": (_chat, RED),
    "command": (_command, RED),
    "board": (_board, RED),
    "list": (_list, RED),
    "prev": (_prev, RED),
    "next": (_next, RED),
    "lock": (_lock, RED),
    "bell": (_bell, RED),
    "gift": (_gift, RED),
    "cart": (_cart, RED),
    "palette": (_palette, RED),
    "image": (_image, RED),
    "font": (_font, RED),
    "tag": (_tag, RED),
    "equipped": (_equipped, RED),
    "bag": (_bag, RED),
    "folder": (_folder, RED),
    "trophy": (_badge("ranking"), RED),
    "coin": (_badge("economy"), RED),
    "levelup": (_badge("level"), RED),
    "flame": (_badge("flame"), RED),
    **{f"medal{n}": (_medal(n, color), color) for n, color in ((1, "#FFC94A"), (2, "#C9D1DC"), (3, "#D08A4E"))},
    # VALORANT・VC・掲示板
    "door": (_door, RED),
    "stream": (_stream, RED),
    "plus": (_plus, RED),
    "speaker": (_speaker, RED),
    "gamepad": (_gamepad, RED),
    "bolt": (_bolt, RED),
    "globe": (_globe, RED),
    "crosshair": (_crosshair, RED),
    "link": (_link, RED),
    "chart": (_chart, RED),
    "shield": (_shield, RED),
    "flag": (_flag, RED),
    "clock": (_clock, RED),
    "calendar": (_badge("daily"), RED),
    "map": (_map, RED),
    "trash": (_trash, RED),
    "megaphone": (_megaphone, RED),
    "gear": (_gear, RED),
    "predict": (_predict, RED),
    "users": (_badge("community"), RED),
    "eye": (_eye, RED),
    "eye_off": (lambda p: _eye(p, closed=True), RED),
    "user_add": (_user_add, RED),
    "mail": (_mail, RED),
    "unlock": (_unlock, RED),
    "dot_red": (_dot("#FF4655"), "#FF4655"),
    "dot_blue": (_dot("#4DA3FF"), "#4DA3FF"),
    "dot_green": (_dot("#2ECC71"), "#2ECC71"),
    # 実績カテゴリー（cat_<カテゴリーキー>）。カテゴリーの色で描く
    **{f"cat_{c.key}": (_badge(c.icon), c.color) for c in CATEGORIES},
}


# 色に意味があるものはタイルを付けず（背景透過）、その色で描く。メダルは絵柄に色が付いているのでそのまま
PAINTED = {"medal1", "medal2", "medal3"}
TRANSPARENT = PAINTED | {"dot_red", "dot_blue", "dot_green"} | {f"cat_{c.key}" for c in CATEGORIES}


def render_icon(key: str) -> bytes:
    draw, color = ICONS[key]
    glyph = Image.new("RGBA", (N, N), (0, 0, 0, 0))
    draw(Pen(glyph))
    if key in TRANSPARENT:
        img = glyph if key in PAINTED else _paint(glyph, color)
    else:
        img = _tile()
        img.alpha_composite(_paint(glyph, color))
    out = img.resize((SIZE, SIZE), Image.LANCZOS)
    buf = BytesIO()
    out.save(buf, "PNG", optimize=True)
    return buf.getvalue()
