# VCT FAN JP（Discord BOT）— Claude 向けメモ

VCT ファンの Discord コミュニティ用 BOT。サイト（Dalz-gg/VCT）の話はそちらのチャットで扱う。
**このリポジトリは公開**。秘密の値やサーバー固有の情報を書かない。
ほかの AI 向けの説明書は `AGENTS.md`（Gemini は `GEMINI.md`、人への手順は `docs/AI_OPERATOR_GUIDE.md`）。仕組みや決まりを変えたら、そちらも直す。

## 話し方
- 返事は日本語で短く。運営者はプログラマーではないので、手順は「どの画面で何を押すか」まで書く。

## 構成
- Python / discord.py / aiohttp / SQLite。`main.py` → `cogs/` を全部読み込む。
- `economy/` … FP（FAN Point）・XP・レベル・ショップ・実績・予想・ブラックジャック。数値は `economy/config.py`。
- `economy/features.py` … サーバーごとの機能の ON/OFF（ダッシュボードで切り替え）。コマンドは `main.py` の Tree で止める。
- `web/server.py` … 管理ダッシュボード（Discord ログイン）。`web/site_api.py` … サイトから呼ぶ API。同じ aiohttp アプリでポート 8080。
- ダッシュボードは、サーバー管理の権限がある人には設定画面、無いメンバーにはマイページ（`/me`。`web/static/me/`）を出す。マイページはサイトのマイページと同じ見た目・動き（`web/static/me/site/*.css` はサイトの `web/app/styles` の写し。サイト側の見た目を変えたら写し直す）。API は `web/member_api.py`（サイト用 API と同じ処理で、本人はログインで決める）。
- `portainer/` … 本番の起動（`boot.sh`）と自動更新（`update.py`）。

## 本番の動き
- 知人のサーバーの Portainer（スタック）で動き、Tailscale Funnel で外に出している（URL は環境変数 `DASHBOARD_URL`）。
- **BOT の更新 = Portainer の Containers で dalz-bot を Restart**。起動時に GitHub の main を取ってきて入れ替える（data/ は上書きしない）。
- `.env` を変えたときはスタックの Update。

## 作業の流れ
- 機能ごとに 1 PR。作ったら自分で「Squash and merge」までする:
  `gh api -X PUT repos/Dalz-gg/dalz-VCT/pulls/N/merge -f merge_method=squash -f commit_title="... (#N)"`
- force push しない。main を取り込むときは `git merge origin/main`。
- テスト: `python -m pytest -q`。`data/font.ttf` が無い環境では test_intro の wrap_text と test_sticky_emoji の 2 件が落ちる（既知）。
- マージ後は運営者に「dalz-bot を Restart してください」と伝える。

## BOT の決まりごと
- 埋め込み（Embed）に fields を使わない。description 1 つに見出しと Markdown で書く。
- エラーは本人だけに見える（ephemeral）で返す。
- Discord の標準のカラフルな絵文字（🟢🔴🥇🔎 など）は使わない。印やアイコンは BOT のカスタム絵文字（`economy/emoji_art.py` に描き、`e("キー")` / `pe("キー")` で使う）。
- FP は買えない・お金に換えられない・現実の景品と交換できない。この前提を崩す機能は作らない。

## コミットしてはいけないもの
`.env`、`tailscale/state/`、`*.db`、`data/*.json`、`data/shop/`、`data/dashboard_uploads/`、`data/apex_images/`、`data/font.ttf`
（運営者のサーバーのフォルダの場所も書かない。compose では変数にしてある）

## コマンドの決まりごと
- ダッシュボードで設定できることは、スラッシュコマンドを作らない（ダッシュボードに寄せる）。
- 管理用コマンドは `@app_commands.default_permissions(administrator=True)`（グループなら Group 側に付ける）で管理者だけに見せ、説明の先頭に「【管理者】」を付ける。
- メンバーに見えるコマンドはなるべく増やさない。
- 機能に属するコマンドを足したら `economy/features.py` の `COMMANDS` にも書く。自動の処理やパネルのボタンは `features.is_on` / `features.deny` で止める。

## してはいけないこと
- トークンやキーをチャットに貼らせない（Portainer の環境変数に直接入れてもらう）。
- 運営者のメールアドレスを外部へのリクエストに入れない。
- コミットや PR に AI のモデル名を書かない。
