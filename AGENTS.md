# AGENTS.md — このリポジトリを触る AI 向けの作業ルール

ChatGPT（Codex）・Gemini（Gemini CLI / Jules）・Cursor など、どの AI でもこのファイルを最初に読んでください。
運営者向けの説明と、チャットに貼る引き継ぎプロンプトは `docs/AI_HANDOFF.md` にあります。
（Claude 向けの同じ内容が `CLAUDE.md` にあります。ルールを変えるときは両方そろえてください。）

## これは何か
- VCT（VALORANT のプロリーグ）ファンの Discord コミュニティ「VCT FAN JP」用の BOT と、その Web ダッシュボード。
- ファンサイト（別リポジトリ `Dalz-gg/VCT`、Next.js）は BOT の API を呼んでいる。サイトの変更はこのリポジトリではしない。
- **このリポジトリは公開**。トークン・キー・サーバーの ID・運営者の個人情報・サーバーのフォルダの場所を書かない。

## 運営者について
- 運営者はプログラマーではない。返事は **日本語で短く**。
- 手順は「どの画面で何を押すか」まで書く（例: 「Portainer → Containers → dalz-bot → Restart を押す」）。
- トークンやキーをチャットに貼らせない。必要なら「Portainer のスタックの環境変数に直接入れてください」と案内する。

## 構成
| 場所 | 中身 |
|---|---|
| `main.py` | 起動。`cogs/` の .py を全部読み込む。`Tree` クラスで、OFF の機能のコマンドを止める |
| `cogs/` | Discord の機能（1 ファイル 1 機能）。例: `card.py`（レベル・FP・プロフィール）、`achievements.py`（実績）、`shop.py`、`blackjack.py`、`predict.py`（試合予想）、`poll.py`（投票）、`vct.py`（VCT 情報）、`intro.py`（自己紹介） |
| `economy/` | データと計算。`db.py`（SQLite）、`config.py`（**数値はすべてここ**）、`features.py`（機能の ON/OFF）、`settings.py`（サーバーごとのチャンネル・ロール設定）、`achievements.py`、`blackjack.py`、`polls.py`、`predictions.py` など |
| `web/server.py` | 管理ダッシュボード（Discord でログイン。aiohttp、ポート 8080） |
| `web/static/app.js` ほか | ダッシュボードの画面（素の JavaScript。ビルド不要） |
| `web/static/me/` | メンバー用マイページ（サーバー管理の権限が無い人がログインしたとき）。`me/site/*.css` はサイトの CSS の写し |
| `web/member_api.py` | マイページ用 API（`/api/my/...`）。中身は `web/site_api.py` と同じ処理で、本人はログインで決める |
| `web/site_api.py` | ファンサイトから呼ぶ API（`/api/site/v1/...`。`SITE_API_SECRET` で認証） |
| `vctfan/` | ファンサイトの公開 API の読み取り（試合・ニュース） |
| `portainer/` | 本番の起動（`boot.sh`）と自動更新（`update.py`） |
| `tests/` | pytest |
| `.env.example` | 環境変数の見本（値は入っていない） |

## 本番の動き（大事）
- 本番は運営者の知人のサーバーの Portainer（Docker スタック）で動き、Tailscale Funnel で外に公開している。
- **BOT の更新 = Portainer の Containers で `dalz-bot` を Restart**。起動時に GitHub の `main` を取ってきて入れ替える。
  - つまり **main にマージした内容がそのまま本番に出る**。壊れたものを main に入れない。
  - `data/`（DB・設定）は上書きされない。
  - `requirements.txt` が変わっていれば、起動時に入れ直される。
- `.env`（環境変数）を変えたときは、Portainer の Stacks でスタックを Update する。

## 作業の流れ
1. `main` から作業用のブランチを作る（`main` に直接 push しない）。
2. 変更する。**機能ごとに 1 つの Pull Request**。
3. テストを通す: `pip install -r requirements.txt pytest` → `python -m pytest -q`
   - `data/font.ttf` が無い環境では `test_intro` の wrap_text と `test_sticky_emoji` の 2 件が落ちる（既知。ほかは全部通すこと）。
4. Pull Request を作り、内容を日本語で書く（何を変えたか・どう確かめたか）。
5. Squash and merge する（自分でマージできない AI は、運営者に「GitHub の Pull Request 画面で Squash and merge を押してください」と頼む）。
6. 運営者に「Portainer → Containers → dalz-bot → Restart を押してください」と伝える。
- force push しない。`main` を取り込むときは `git merge origin/main`。
- コミットや Pull Request に AI のモデル名を書かない。

## コミットしてはいけないもの
`.env`、`tailscale/state/`、`*.db`、`data/*.json`、`data/shop/`、`data/dashboard_uploads/`、`data/font.ttf`
（`.gitignore` 済み。運営者のサーバーのフォルダの場所も書かない。compose では変数にしてある）

## BOT の決まりごと
- Embed（埋め込み）に **fields を使わない**。description 1 つに、見出し（`##` `###`）と Markdown で書く。
- エラーや本人だけに関係する返事は **ephemeral（本人だけに見える）** で返す。
- **FP（FAN Point）は買えない・お金に換えられない・現実の景品と交換できない。** この前提を崩す機能は作らない（賭けはサーバー内の FP だけ）。
- 数値（XP・FP の量、上限など）は `economy/config.py` に置き、説明文もそこから作る。
- 文字は日本語。運営者やメンバーが読む文は、短く分かりやすく。

## コマンドの決まりごと
- **ダッシュボードで設定できることは、スラッシュコマンドを作らない**（ダッシュボードに寄せる）。
- 管理用コマンドは `@app_commands.default_permissions(administrator=True)`（グループなら Group 側に付ける）で管理者だけに見せ、説明の先頭に「【管理者】」を付ける。
- メンバーに見えるコマンドはなるべく増やさない。
- 機能に属するコマンドを足したら `economy/features.py` の `COMMANDS` にも書く。自動の処理やパネルのボタンは `features.is_on` / `features.deny` で止める（機能の ON/OFF はダッシュボードでサーバーごとに切り替える）。
- 新しい機能をまるごと足すときは `features.py` の `FEATURES` にも足すと、ダッシュボードで ON/OFF できる。

## ダッシュボードの決まりごと
- サーバー管理の権限がある人 → 設定画面（`web/static/app.js`）。無い人 → マイページ（`/me`）。
- 画面に入れる文字（利用者が入力した名前など）は `textContent` で入れ、HTML として扱わない。
- 書き換えの API は、ログインと Origin（自分のサイトからの送信か）を確かめている（`Dashboard.guard`）。この確認を外さない。
- メンバーデータの書き換えは「管理者」権限が要る（`member_of(request, admin=True)`）。
- 運営の操作は操作ログ（`EconomyDB.log_admin` / `Dashboard.log`）に残す。

## よくある作業の入口
- 数値を変える（XP・FP・デイリーなど）: `economy/config.py`
- 実績を足す・変える: `economy/achievements.py`（`ACHIEVEMENTS`）
- ショップのスターター商品: `economy/catalog.py`
- BOT が使うチャンネル・ロールの項目を足す: `economy/settings.py`（`SETTINGS` と `PAGES`。ダッシュボードの「BOT設定」に自動で出る）
- 案内パネル（チャンネルの一番下に固定）を足す: `@sticky_panel("種類", "名前")`（`economy/sticky.py`）＋ `web/server.py` の `PANEL_KINDS` ＋ `app.js` の `settingsPage`
- アイコン・絵文字の絵: `economy/emoji_art.py`（変えたら `ICON_VERSION` を上げる）、トランプは `economy/card_art.py`（`CARD_VERSION`）

## 既知のこと
- `data/font.ttf` はリポジトリに無い（ライセンスのため）。本番には置いてある。
- テストは `edb.DB_PATH` を一時フォルダに差し替えて動く。本物の Discord には送らない（偽物のオブジェクトを使う）。
