# VCT FAN JP（Discord BOT）— AI 向けの説明書

ChatGPT（Codex）・Gemini（Jules / Gemini CLI）・Claude など、どの AI でもこのファイルを最初に読んでください。
運営者は 1 人で、プログラマーではありません。AI が設計・コード・手順の説明まで受け持ちます。

> 人間向けの使い方は [docs/AI_OPERATOR_GUIDE.md](docs/AI_OPERATOR_GUIDE.md)、AI に最初に貼る文章は [docs/AI_HANDOVER_PROMPT.md](docs/AI_HANDOVER_PROMPT.md)。

---

## 0. 最初に守ること（いちばん大事）

1. **このリポジトリは公開（public）**。トークン・API キー・パスワード・サーバーのフォルダの場所・メールアドレスを、コード・コミット・PR・Issue に書かない。
2. **秘密の値をチャットに貼らせない**。キーは運営者が Portainer の環境変数（`.env`）に直接入れる。AI は「名前」だけ伝える。
3. **返事は日本語で短く**。手順は「どの画面で・何を押すか」まで書く。専門用語には一言説明を付ける。
4. **FP（FAN Point）はお金で買えない・お金に換えられない・現実の景品と交換できない**。この前提を崩す機能は作らない。
5. コミットや PR に AI のモデル名を書かない。
6. 分からないこと・決めるべきことは、推測で進めずに運営者に聞く（選択肢とおすすめを添える）。

---

## 1. 全体像

```
Discord サーバー ─┬─ BOT「VCT FAN JP」（このリポジトリ。Python）
                 │     ├─ data/economy.db など（SQLite。レベル・FP・実績・設定）
                 │     └─ Web ダッシュボード（同じプロセス。aiohttp・ポート 8080）
                 │           ├─ 管理画面（サーバー管理の権限がある人）
                 │           ├─ マイページ /me（それ以外のメンバー）
                 │           └─ サイト用 API /api/site/v1（ファンサイトから呼ばれる）
                 │
ファンサイト「VCT FAN」https://vct-sigma.vercel.app/（別リポジトリ Dalz-gg/VCT。Next.js + Supabase）
                 ├─ 試合・ニュースのデータを BOT に渡す（BOT は /news/feed.xml などを読む）
                 └─ マイページで BOT の API を呼ぶ（レベル・FP・ショップ・ブラックジャックなど）
```

- 言語・ライブラリ: Python 3.11 / discord.py 2.7 / aiohttp / aiosqlite / Pillow / matplotlib
- 起動: `main.py` が `cogs/` の中のファイルを全部読み込む
- 外への公開: Tailscale Funnel（URL は環境変数 `DASHBOARD_URL`）

### 動いている場所と更新のしかた

- 運営者の知人のサーバーの **Portainer**（Docker の管理画面）で、スタックとして動いている。
- **BOT の更新 = Portainer → Containers → `dalz-bot` → Restart**。起動のたびに GitHub の `main` の最新版を取ってきて、コードを入れ替える（`portainer/boot.sh` と `portainer/update.py`）。`data/` と `.env` は上書きしない。
- つまり **`main` にマージした内容は、Restart した瞬間に本番になる**。壊れたコードを `main` に入れない。
- `.env`（環境変数）を変えたときは、スタックの Editor で「Update the stack」。
- 詳しくは [portainer/README.md](portainer/README.md)。

---

## 2. フォルダの地図

| 場所 | 中身 |
| --- | --- |
| `main.py` | 起動。Intents、コマンドの機能チェック（機能が OFF のコマンドを止める） |
| `cogs/` | 機能ごとのファイル（下の表） |
| `economy/` | レベル・FP・ショップ・実績・予想・ブラックジャックなどの中身（Discord に依存しない処理が多い） |
| `economy/config.py` | **数値の設定**（XP・FP の量、デイリー、ブラックジャックの上限など） |
| `economy/db.py` | SQLite の表の定義と読み書き（`EconomyDB`） |
| `economy/features.py` | 機能の ON/OFF の一覧と、コマンド → 機能の対応表 `COMMANDS` |
| `economy/achievements.py` | 実績の定義 |
| `economy/antispam.py` | 荒らし対策のルールの定義・判定・設定の保存（Discord への操作は `cogs/antispam.py`） |
| `vctfan/` | ファンサイトからデータを読む（試合・ニュース）、サイトへのスナップショット送信 |
| `web/server.py` | ダッシュボード（Discord ログイン・管理画面の API） |
| `web/site_api.py` | サイト用 API（`/api/site/v1/...`）。サイト側のコードと形を合わせている |
| `web/member_api.py` | マイページ用 API（`/api/my/...`。中身は site_api と同じ処理） |
| `web/static/` | ダッシュボードの画面（`app.js` / `app.css` / `index.html`） |
| `web/static/me/` | マイページ（`me.js` / `me.css`）。`site/*.css` はサイトの CSS の写し |
| `portainer/` | 本番の起動と自動更新 |
| `tests/` | テスト（pytest） |
| `data/` | 本番のデータ（**ほとんどはコミットしない**。下の「コミットしてはいけないもの」） |

### cogs（機能）の主なもの

| ファイル | 機能 |
| --- | --- |
| `card.py` | レベル・FP の記録（チャット・リアクション・VC）、`/profile` `/daily` `/ranking`、レベルアップ通知 |
| `achievements.py` | 実績の判定・通知、`/achievement` |
| `shop.py` | `/shop` `/customize`（プロフィールカードの着せ替え） |
| `blackjack.py` | `/blackjack`（FP を賭ける） |
| `predict.py` | VCT の試合予想 |
| `vct.py` | `/vct`、ライブパネル、ニュース・試合開始・結果の自動お知らせ（結果には `vctfan/result_card.py` のカード画像を付ける。描けなければ埋め込みだけ） |
| `intro.py` | 自己紹介 |
| `poll.py` | 投票パネル |
| `sticky.py` | パネルを常にチャンネルの一番下に置く |
| `compose.py` | ダッシュボードで作ったメッセージのボタン |
| `dashboard.py` | ダッシュボードの起動 |
| `community_sync.py` | サイトへコミュニティの集計を送る |
| `valo.py` `newvalo.py` `vc_recruitment.py` など | VALORANT 戦績・募集・VC 関連 |
| `apex.py` | Apex のマップローテーション（`/map`・固定表示 `/map_auto`。環境変数 `APEX_API_KEY` が必要）。インフォボードの「マップ」ボタンは `send_schedule`: カジュアル・ランクのカードに、今とこのあと 4 つ。API は今と次しか返さないので、見たローテーションを `data/apex_map_history.json` に記録し（1 分ごと。固定表示を使っていなくても）、同じ並びが前にあればその続きで 3 つ目から先を「予想」として出す（`economy/apex_maps.py`） |
| `apex_link.py` | Apex のアカウント連携・ランクロールの自動付与・サーバー内ランキング・オンライン状況、シーズン・サーバー状況・プレデターのボーダー・ランク分布・ランダム（`/apex`）。固定のボードは 2 つ: UID 連携・戦績・ランキング・オンラインの「Apex 連携ボード」（`apex_panel`）と、今のシーズンの名前と画像（公式サイトのシーズンのページから）に、シーズン・マップ（`cogs/apex.py` の `send_schedule`）・プレデター・ランク分布・サーバー・ランダムのボタンがある「Apex インフォボード」（`apex_board`。プレデターは機種ごとに「マスターの絵文字 +何 RP（マスター以上の人数）」だけを出す。説明文や出典の文字は出さない）。画像はリンクで渡すと出ないことがあるので、`economy/apex_images.py` で取ってきて `data/apex_images/` に保存し、ファイルとして送る。戦績の記録: 取り直すたびに前と変わっていれば `apex_history` に 1 行足し（Apex の API に試合ごとの記録が無いため。120 日で消す・解除で消す）、「自分の戦績」で前回の変化・今日／7日間／今スプリットの成績・14 日間の RP のグラフ、「最近の記録」ボタンで一覧を出す。ランダムのロードアウトは、レジェンド・武器 2 つ・マップをそれぞれ画像つきのカードで出す。ランダムのレジェンド・武器・マップの一覧（日本語版の正式な名前と画像のリンク）は `economy/apex_random.py`。新しいレジェンドなどが出たら足す。色の印・機種の絵は BOT のカスタム絵文字（`economy/emoji_art.py`）。ランクの絵文字は実際のランクの画像（Apex Legends Status の画像置き場）を起動時に取ってきて登録する（`economy/emojis.py` の `URL_EMOJIS`。ランクごととディビジョンごと。取れないときは描いた絵で代わりに登録）。全体の情報の取得は `economy/apex_info.py`（取ったものはしばらく使い回す）、画像は `economy/apex_charts.py`。データと API は `economy/apex_link.py`。`APEX_API_KEY` を使う。API の回数制限があるので、情報は少しずつ順番に取り直す |
| `twitch_notify.py` | Twitch の配信通知。設定はダッシュボードの「Twitch通知」（通知のチャンネル・メンションするロール・通知の文・配信者の一覧。コマンドは作らない）。2 分ごとに Helix の streams で調べ、始まったら通知（ヘッダーに ONLINE／OFFLINE と丸い画像 `data/images/twitch_online.png`・`twitch_offline.png`、配信者名、タイトルのリンク、カテゴリー・視聴者数、フッターに配信時間。配信中は 2 分ごとに書き換える）、続けて 2 回見つからなければ「配信終了」（配信時間つき）に書き換える（最大視聴者数つき）。15 分以内に始め直したら前の通知を配信中に戻す。データと API は `economy/twitch_notify.py`（`twitch_settings` / `twitch_live`）。キーは `TWITCH_CLIENT_ID` と `TWITCH_CLIENT_SECRET`（アプリのトークンを自分で取り直す）。|
| `twitch.py` | Twitch の配信情報の編集パネル（`/setup_twitch_panel` で設置。配信のタイトル・カテゴリーを変える）。配信者本人の Twitch はダッシュボードの「Twitch通知」で連携（`/twitch/connect` → Twitch の許可 → `/twitch/callback`。スコープは `channel:manage:broadcast`。アプリに「OAuth のリダイレクト URL」として `DASHBOARD_URL/twitch/callback` を登録する）。トークンは `twitch_broadcaster` に保存し、切れる前に BOT が取り直す（`economy/twitch_notify.py` の `BroadcasterAPI`）。使えるロールは設定の `twitch_role` |
| `antispam.py` | 荒らし対策（連投・NGワード・招待リンク・レイドなど）。設定はダッシュボードの「荒らし対策」タブだけ（コマンドは無い） |

---

## 3. 設定の 3 つの置き場所

何かを変えたいときは、まずどこで変えるものかを見分ける。

| 置き場所 | 何を変えるか | 誰がどう変えるか |
| --- | --- | --- |
| **ダッシュボード** | 機能の ON/OFF、荒らし対策のルール、通知・パネルのチャンネル、ショップの商品、メンバーの FP 編集、投票、投稿など（サーバーごと） | 運営者がブラウザで操作。**コードの変更は要らない** |
| **`economy/config.py`** | XP・FP の量、デイリー（金額・毎朝の更新時刻）、ブラックジャックの上限など（全サーバー共通） | コードを変えて PR → マージ → Restart |
| **`.env`（環境変数）** | トークン・API キー・URL | 運営者がサーバーの BOT のコードのフォルダ（`BOT_SRC_DIR`）の `.env` を書き換え → Portainer でスタックの Update the stack。Portainer の画面の「Environment variables」は compose の置き換え用（`BOT_SRC_DIR` など）で、BOT には届かない。**AI は値を見ない・聞かない** |

決まり: **ダッシュボードで設定できることは、スラッシュコマンドを作らない**（ダッシュボードに寄せる）。

### 環境変数の名前（値は書かない）

`DISCORD_TOKEN` / `DISCORD_CLIENT_SECRET` / `DASHBOARD_URL` / `DASHBOARD_PORT` / `TS_AUTHKEY` / `SITE_API_SECRET` / `VCTFAN_URL` / `VCTFAN_SYNC_SECRET` / `VCTFAN_GUILD_ID` / `TWITCH_CLIENT_ID` / `TWITCH_CLIENT_SECRET` / `HENRIK_API_KEY` / `APEX_API_KEY`
（説明は `.env.example`。Portainer 側には `BOT_SRC_DIR` `BOT_DATA_DIR` `AUTO_UPDATE` もある）

---

## 4. BOT の決まりごと

- 埋め込み（Embed）に **fields を使わない**。`description` 1 つに見出しと Markdown で書く。
- エラーは本人だけに見える形（ephemeral）で返す。
- 管理用コマンドは `@app_commands.default_permissions(administrator=True)`（グループなら Group 側）で管理者だけに見せ、説明の先頭に「【管理者】」を付ける。
- メンバーに見えるコマンドはなるべく増やさない。
- 機能に属するコマンドを足したら `economy/features.py` の `COMMANDS` にも書く。自動の処理やパネルのボタンは `features.is_on` / `features.deny` で止める。
- 絵文字は BOT のアプリ絵文字（`economy/emojis.py` の `e("名前")`）を使う。他のサーバーの絵文字 ID を直接書かない（BOT が変わると表示されない）。
- 見た目は VALORANT 風（角を斜めに切った四角）。丸い「AI っぽい」UI やカラフルな絵文字は使わない。Discord のメッセージでも標準の絵文字（🟢🥇 など）は使わず、BOT のカスタム絵文字（`economy/emoji_art.py`、`e("キー")`）を使う。
- マイページ（`web/static/me/`）はサイトのマイページと同じ見た目。`web/static/me/site/*.css` はサイト（Dalz-gg/VCT の `web/app/styles`）の写しなので、直接いじらず、色などは `me.css` で上書きする。ダッシュボードのマイページは青・水色が基調（サイトは赤）。
- サイト用 API（`web/site_api.py`）の返す形を変えるときは、サイト側（Dalz-gg/VCT の `web/lib/bot/`）も合わせて直す必要がある。片方だけ変えない。

### コミットしてはいけないもの

`.env`、`tailscale/state/`、`*.db`、`data/*.json`、`data/shop/`、`data/dashboard_uploads/`、`data/apex_images/`、`data/font.ttf`
（運営者のサーバーのフォルダの場所も書かない。compose では変数にしてある）

---

## 5. 変更の進め方

### 基本の流れ

1. 運営者の要望を短く言い直して確認する（あいまいなら質問する）。
2. **機能ごとに 1 つのブランチ・1 つの PR**。`main` に直接コミットしない。
3. コードを変え、テストを足す（`tests/`）。
4. テストを動かす: `python -m pytest -q`
   - `data/font.ttf` が無い環境では `test_intro` の wrap_text と `test_sticky_emoji` の 2 件が落ちる（既知。気にしない）。
5. PR を作る。説明は日本語で「何を変えたか・なぜか・どう確かめたか」。
6. 運営者に「マージしてよいか」を確認してから **Squash and merge**。
7. マージ後、運営者に「Portainer で **dalz-bot を Restart** してください」と伝える。
8. `main` を取り込むときは `git merge origin/main`（force push しない・履歴を書き換えない）。

### AI が GitHub に直接書けないとき（ChatGPT や Gemini のチャットなど）

運営者が GitHub の Web 画面で貼り付ける。AI は次の形で渡す:

- 変えるファイルのパスと、**ファイル全体**（部分だけだと貼り間違いが起きる）。長すぎるファイルは「どの行の何を何に変えるか」を、前後の行ごと示す。
- 運営者の手順（[docs/AI_OPERATOR_GUIDE.md](docs/AI_OPERATOR_GUIDE.md) の「GitHub の Web 画面で直す」）に沿って、どのボタンを押すかまで書く。
- テストを自分で動かせない場合は、そう伝える。このリポジトリには GitHub 上で自動でテストを動かす仕組み（CI）が無いので、変更は小さく分け、Restart 後に運営者が確かめる項目（どのコマンドを打つ・どの画面を開く）を書く。

### 戻し方（壊れたとき）

GitHub → Pull requests → Closed → 原因の PR を開く → 「Revert」→ できた PR をマージ → dalz-bot を Restart。

---

## 6. よくある作業

| やりたいこと | どこを変えるか |
| --- | --- |
| XP・FP の量、デイリーの金額や更新時刻を変える | `economy/config.py`（数値だけ。テストの期待値もずれることがある） |
| 機能を止める・使う | ダッシュボード → BOT設定 → 機能の ON/OFF（コード変更なし） |
| ショップの商品を足す・値段を変える | ダッシュボード → ショップ（コード変更なし） |
| 通知やパネルのチャンネルを決める | ダッシュボード → BOT設定（コード変更なし） |
| 実績を足す | `economy/achievements.py`（定義を足す）＋必要なら判定の処理。テストあり |
| 新しいコマンドを作る | `cogs/` にファイルかメソッドを足す → `features.COMMANDS` → 管理用なら管理者だけに見せる |
| マイページの見た目・文言 | `web/static/me/me.js` / `me.css`（サイトと同じ見た目を保つ） |
| ダッシュボードの画面 | `web/static/app.js` / `app.css`、API は `web/server.py` |
| ニュース・試合の自動お知らせの動き | `cogs/vct.py`（データはサイトから読む） |

---

## 7. 困ったとき

| 症状 | まず見るところ |
| --- | --- |
| BOT が反応しない | Portainer → Containers → `dalz-bot` が running か。Logs の最後のエラー |
| Restart 後に起動しない | Logs の `Traceback`。直前にマージした PR を Revert して Restart |
| ダッシュボードが開かない | `tailscale` コンテナが running か。`DASHBOARD_URL` |
| サイトのマイページで「BOT がオフライン」 | BOT が動いているか。`SITE_API_SECRET` がサイト側と同じか |
| 自動のお知らせが来ない | ダッシュボードの投稿先の設定、機能の ON/OFF、BOT のチャンネル権限 |

Logs の見方: Portainer → Containers → `dalz-bot` → Logs（右上で行数を増やせる）。エラーの文章は運営者にそのまま貼ってもらってよい（**トークンなどの秘密が写っていないか確認してもらう**）。

---

## 8. してはいけないこと

- 秘密の値を探す・表示する・保存する・チャットに貼らせる。
- `main` に直接コミットする、force push する、履歴を書き換える。
- 運営者の確認なしにデータを消す処理を動かす（`data/` の DB は本番のメンバーのデータ）。
- VLR.gg と Liquipedia を自動・定期で取得する（利用規約）。
- FP を現金・景品と結びつける機能。
- 運営者のメールアドレスを外部へのリクエストに入れる。
