#!/bin/sh
# Portainer で BOT を動かすときの入り口（docker-compose.portainer.yml の dalz-bot から呼ばれる）
#   1. AUTO_UPDATE=1 なら GitHub の最新版へプログラムを入れ替える
#        入れ替えるのはコンテナの中のコードだけ。.env とデータフォルダの中身は上書きしない
#        ダウンロードできなければ今のコードのまま起動する
#   2. requirements.txt が変わっていたらパッケージを入れ直す
#   3. BOT を起動する
# 最新版にしたいときは、Portainer でコンテナを Restart するだけでよい
cd /app || exit 1

# イメージを作ったときに入れたパッケージの目印（コンテナを作り直すと消えるので、そのときの requirements.txt で付け直す）
MARK=/var/lib/dalz-bot-requirements
if [ ! -f "$MARK" ]; then
  sha256sum requirements.txt | cut -d' ' -f1 > "$MARK"
fi

if [ "${AUTO_UPDATE:-1}" = "1" ]; then
  UPDATE_DATA=missing UPDATE_CHOWN=0 python portainer/update.py \
    || echo "[update] 更新できませんでした。今のコードのまま起動します"
fi

REQ_HASH=$(sha256sum requirements.txt | cut -d' ' -f1)
if [ "$(cat "$MARK")" != "$REQ_HASH" ]; then
  echo "[setup] パッケージを入れ直しています（数分かかることがあります）"
  if pip install --no-cache-dir -q -r requirements.txt; then
    echo "$REQ_HASH" > "$MARK"
  else
    echo "[setup] 入れ直しに失敗しました。今のパッケージのまま起動します"
  fi
fi

echo "[start] $(date '+%Y-%m-%d %H:%M:%S')"
exec python main.py
