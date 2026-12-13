# Portainer で BOT を動かす

Portainer のスタックは `docker-compose.portainer.yml` を使います（PC で動かすときの `docker-compose.yml` とは別のファイルです）。

- BOT のコードと `.env` のあるフォルダからイメージを作り、データは別のフォルダに置きます
- 外への公開は Tailscale Funnel です。URL は PC で動かしていたときと同じ `https://dalz-dashboard.<tailnet名>.ts.net` にできます
- 起動するたびに GitHub（main）の最新版へ自動で入れ替わるので、**更新は BOT のコンテナを Restart するだけ**です

## 1. 先に PC の BOT を止める

同じトークンで2か所から動かすと、コマンドに二重に反応したり、FP などのデータがずれたりします。
Tailscale も同じ名前（dalz-dashboard）を取り合います。PC の Docker（bot と tailscale）を止めてから移してください。

## 2. フォルダにファイルを入れる

| フォルダ | 入れるもの |
| --- | --- |
| コードのフォルダ（`BOT_SRC_DIR`） | GitHub の Dalz-gg/dalz-VCT の中身（Code → Download ZIP を展開したもの）と、PC の `.env` |
| データのフォルダ（`BOT_DATA_DIR`） | PC の `data/` の中身すべて（`economy.db`・`valorant_system.db`・`*.json`・`shop/`・`dashboard_uploads/`・`font.ttf`・`images/`・`rank/` など） |

- `.env` には鍵が入っているので、人に見せない・GitHub に上げない
- `BOT_DATA_DIR` は**サーバー上の絶対パス**です。ファイルブラウザや Portainer に見えるパスと違うことがあるので、サーバーの管理者に確認してください（違うパスだと「not a directory」などで起動しません）
- コードは最初の1回だけ必要です。2回目からは起動のたびに GitHub の最新版になります

## 3. Tailscale の準備

URL を今のまま使うための作業です。**スタックを作る前に**やってください。

1. [Machines](https://login.tailscale.com/admin/machines) で PC の `dalz-dashboard` を「…」→ Remove（消さないと新しい方が `dalz-dashboard-1` になり、URL が変わります）
2. [Keys](https://login.tailscale.com/admin/settings/keys) → Generate auth key…（Reusable：オフ、Ephemeral：**オフ**、Tags：なし）でキーを作り、コピーしておく

## 4. スタックを作る

1. Portainer → Stacks → Add stack
2. Web editor に `docker-compose.portainer.yml` の中身を貼る
3. Environment variables に次を入れる

| 名前 | 値 |
| --- | --- |
| `BOT_SRC_DIR` | コードのフォルダ |
| `BOT_DATA_DIR` | データのフォルダ（サーバー上の絶対パス） |
| `TS_AUTHKEY` | 3 で作ったキー |
| `AUTO_UPDATE` | 自動更新しないときだけ `0` |

4. Deploy the stack
5. Machines に新しい `dalz-dashboard` が出たら、「…」→ **Disable key expiry**（しないと約180日で切れます）

## 5. 動いているか確かめる

- Containers の `tailscale` と `dalz-bot` が running のまま（`restarting` を繰り返さない）
- dalz-bot のログに `[update] 最新版にしました` と `[start]`、BOT のログイン表示が出る
- `https://dalz-dashboard.<tailnet名>.ts.net/api/site/v1/health` を開くと `unauthorized` が出る（BOT まで届いている）
- ダッシュボードに Discord でログインできる・サイトのマイページが開ける・Discord で `/me` が1回だけ反応する

## 更新するとき

**BOT のコード：** Portainer で dalz-bot のコンテナを **Restart** するだけです。起動時に GitHub（main）の最新版をダウンロードしてコードを入れ替えます。

- 入れ替えるのはコンテナの中のコードだけです。`.env` とデータのフォルダの中身は上書きしません（GitHub にある画像は、データのフォルダに無いときだけ足します）
- `requirements.txt` が変わったときは、起動時にパッケージを入れ直します（数分かかることがあります）
- ダウンロードに失敗したときは、今のコードのまま起動します

**`.env`：** コードのフォルダの `.env` を書き換えてから、スタックの Editor で **Update the stack** を押します（イメージを作り直して反映します）。

## うまくいかないとき

| 症状 | 原因と対処 |
| --- | --- |
| tailscale が `restarting` を繰り返し、ログに `panic` と `storeHTTPSEndpoint` | 古い tailscale（v1.78）の不具合。`image:` を `tailscale/tailscale:stable` にする |
| 起動時に `not a directory` | マウントするパスがサーバー上に無い。`BOT_DATA_DIR` をサーバー上の絶対パスにする |
| `A stack with the name ... is already running` | 同じ名前の止まったコンテナが残っている。そのコンテナを Remove してから Start this stack |
| ダッシュボードのログイン後に別のアドレスへ飛ぶ | `.env` の `DASHBOARD_URL` が違う。直して Update the stack |
| Machines の名前が `dalz-dashboard-1` | 古い端末が残っていた。古い方を Remove し、新しい方を Edit machine name… で `dalz-dashboard` に |

## URL が変わったとき

新しい URL（`https://dalz-dashboard.<tailnet名>.ts.net`）に合わせて、次の3か所を書き換えます。

- BOT の `.env` の `DASHBOARD_URL`
- Discord Developer Portal → OAuth2 → Redirects（`新しいURL/callback`）
- サイト（Vercel）の環境変数 `BOT_API_URL`（変えたら Redeploy）
