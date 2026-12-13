# Portainer で BOT を動かす

ファイルブラウザで見える1つのフォルダを、そのまま BOT のフォルダとして使います。
Portainer のスタックは `docker-compose.portainer.yml` を使います（PC で動かすときの `docker-compose.yml` とは別のファイルです）。

## 1. 先に PC の BOT を止める

同じトークンで2か所から動かすと、コマンドに二重に反応したり、FP などのデータがずれたりします。
PC の BOT（start.bat のウィンドウ、または `docker compose down`）を止めてから移してください。

## 2. フォルダにファイルを入れる

ファイルブラウザに BOT 用のフォルダ（例：`discord-bot-dalz`）を作り、次のものを入れます。

| 入れるもの | どこから |
| --- | --- |
| プログラム一式 | GitHub の Dalz-gg/dalz-VCT（Code → Download ZIP を展開した中身） |
| `.env` | PC の BOT フォルダ（鍵が入っているので人に見せない） |
| `data/` の中身すべて | PC の BOT フォルダ（`economy.db`・`valorant_system.db`・`*.json`・`shop/`・`dashboard_uploads/`・`font.ttf` など） |
| `tailscale/state/` | PC の BOT フォルダ（これがあるとダッシュボードとサイト用APIの URL が今のまま） |

最初の1回だけプログラム一式が必要です。2回目からは起動するたびに GitHub の最新版へ自動で入れ替わります。

## 3. スタックを作る

1. Portainer → Stacks → Add stack
2. Web editor に `docker-compose.portainer.yml` の中身を貼る
3. Environment variables に次を入れる

| 名前 | 値 |
| --- | --- |
| `BOT_DIR` | 2 のフォルダの**サーバー上の絶対パス**（例：`/srv/files/discord-bot-dalz`）。ファイルブラウザに見えるパスとは違うことがあるので、サーバーの管理者に確認 |
| `AUTO_UPDATE` | 自動更新しないときだけ `0` |
| `TS_AUTHKEY` | `tailscale/state/` を持ってこられなかったときだけ（Tailscale の管理画面で作る認証キー） |

4. Deploy the stack

Tailscale のコンテナには `/dev/net/tun` と `NET_ADMIN` の権限が必要です。サーバーで許可されていないと起動しません。

## 4. 動いているか確かめる

- Portainer → Containers → bot のログに `[start]` と BOT のログイン表示が出る
- 初回はパッケージを入れるので数分かかります（2回目からはすぐ）
- Discord で `/me` などが動く・サイトのマイページが開ける

## 更新するとき

Portainer でスタック（または bot のコンテナ）を再起動するだけです。起動時に GitHub（main）の最新版をダウンロードしてプログラムを入れ替えます。

- `.env`・`data/` のデータ・`tailscale/state/` には触りません
- `cogs/` `economy/` `web/` `vctfan/` `portainer/` `tests/` はフォルダごと入れ替えます（自分で足したファイルは消えます）
- ダウンロードに失敗したときは、今のファイルのまま起動します

`.env` やデータを差し替えたときも、再起動で反映されます。

## URL が変わったとき（tailscale/state/ を移せなかったなど）

新しい URL（`https://dalz-dashboard.<tailnet名>.ts.net`）に合わせて、次の3か所を書き換えます。

- BOT の `.env` の `DASHBOARD_URL`
- Discord Developer Portal → OAuth2 → Redirects（`新しいURL/callback`）
- サイト（Vercel）の環境変数 `BOT_API_URL`
