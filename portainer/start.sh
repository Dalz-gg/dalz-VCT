#!/bin/sh
# Portainer で起動するときの入り口（docker-compose.portainer.yml の bot から呼ばれる）
#   1. AUTO_UPDATE=1 なら GitHub の最新版へプログラムを入れ替える（失敗しても今のまま続ける）
#   2. requirements.txt が変わっていたらパッケージを入れ直す
#   3. BOT を起動する（止まったら Docker が自動で起動し直す）
cd /app || exit 1

if [ ! -f .env ]; then
  echo "[error] .env がありません。BOT のフォルダに .env を置いてください（.env.example が見本）"
  sleep 60
  exit 1
fi

if [ "${AUTO_UPDATE:-1}" = "1" ]; then
  python /app/portainer/update.py || echo "[update] 更新できませんでした。今のファイルのまま起動します"
fi

if [ ! -x /venv/bin/python ]; then
  echo "[setup] Python の環境を作ります"
  python -m venv /venv || exit 1
fi
REQ_HASH=$(sha256sum requirements.txt | cut -d' ' -f1)
if [ "$(cat /venv/.requirements 2>/dev/null)" != "$REQ_HASH" ]; then
  echo "[setup] パッケージを入れています（数分かかることがあります）"
  /venv/bin/pip install --no-cache-dir -r requirements.txt || exit 1
  echo "$REQ_HASH" > /venv/.requirements
fi

echo "[start] $(date '+%Y-%m-%d %H:%M:%S')"
exec /venv/bin/python main.py
