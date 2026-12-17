#!/bin/bash
# Mac で定期実行するときに launchd から呼ばれるスクリプト。
# Webhook URL は mac/webhook_url.txt に1行で保存してください（このファイルは他人に渡さないこと）。
set -u
DIR="$(cd "$(dirname "$0")/.." && pwd)"
URL_FILE="$DIR/mac/webhook_url.txt"

if [ ! -f "$URL_FILE" ]; then
  echo "$(date '+%F %T') webhook_url.txt がありません" >&2
  exit 1
fi

export DISCORD_WEBHOOK_URL="$(tr -d '[:space:]' < "$URL_FILE")"
cd "$DIR" || exit 1
echo "---- $(date '+%F %T') ----"
/usr/bin/python3 "$DIR/notifier.py" "$@"
