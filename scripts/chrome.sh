#!/bin/bash
# 調査専用Chromeを原則画面なしで起動し、別プロファイルによる接続番号の占有を拒否する。
set -u

PROFILE=""; PORT=""; HEADED=0
while [ "$#" -gt 0 ]; do
  case "$1" in
    --profile) PROFILE="$2"; shift 2 ;;
    --port) PORT="$2"; shift 2 ;;
    --headed) HEADED=1; shift ;;
    *) echo "不明な引数です: $1" >&2; exit 2 ;;
  esac
done
[ -n "$PROFILE" ] && [ -n "$PORT" ] || { echo '--profile と --port は必須です' >&2; exit 2; }
if [ "$HEADED" -eq 1 ] && [ "${CHROME_HEADED:-0}" != "1" ]; then
  echo '--headed は、利用者の承認後に CHROME_HEADED=1 を付けたときだけ使えます' >&2
  exit 4
fi
if [ "$HEADED" -eq 1 ]; then
  echo '警告: 画面ありChromeは前面に出て、キーボードやマウスの操作を奪うことがあります。ログイン後は終了し、画面なしで起動し直してください。' >&2
fi

HELPER="$HOME/.claude/scripts/chrome_headless_ensure.sh"
if [ -f "$HELPER" ]; then
  if [ "$HEADED" -eq 1 ]; then
    CHROME_HEADED=1 bash "$HELPER" --profile "$PROFILE" --port "$PORT"
  else
    bash "$HELPER" --profile "$PROFILE" --port "$PORT"
  fi
  exit $?
fi

CHROME='/Applications/Google Chrome.app/Contents/MacOS/Google Chrome'
[ -x "$CHROME" ] || { echo 'Google Chromeが見つかりません' >&2; exit 6; }
mkdir -p "$PROFILE"
PROFILE_REAL="$(cd "$PROFILE" && pwd -P)"
PID="$(/usr/sbin/lsof -nP -iTCP:"$PORT" -sTCP:LISTEN -t 2>/dev/null | head -1)"
if [ -n "$PID" ]; then
  COMMAND="$(/bin/ps -o command= -p "$PID" 2>/dev/null)"
  if ! echo "$COMMAND" | grep -qF -- "--user-data-dir=$PROFILE" && ! echo "$COMMAND" | grep -qF -- "--user-data-dir=$PROFILE_REAL"; then
    echo "接続番号 $PORT は別のプロファイルまたは別プロセスが使用中です。自動終了はしません" >&2
    exit 5
  fi
  if [ "$HEADED" -eq 0 ] && ! echo "$COMMAND" | grep -q -- '--headless'; then
    echo "同じプロファイルですが画面ありChromeが接続番号 $PORT を使用中です。画面なしへ戻してから再実行してください" >&2
    exit 5
  fi
  echo "既存の調査用Chromeを再利用します（接続番号 ${PORT}）"
  exit 0
fi
ARGS=(--user-data-dir="$PROFILE" --remote-debugging-port="$PORT" --remote-debugging-address=127.0.0.1 --no-first-run --no-default-browser-check)
[ "$HEADED" -eq 0 ] && ARGS=(--headless=new "${ARGS[@]}")
"$CHROME" "${ARGS[@]}" about:blank >/dev/null 2>&1 &
for _ in $(seq 1 20); do
  if /usr/bin/curl -s --max-time 2 "http://127.0.0.1:$PORT/json/version" >/dev/null 2>&1; then
    echo "調査用Chromeの準備ができました（接続番号 ${PORT}）"
    exit 0
  fi
  sleep 1
done
echo 'ChromeのCDP応答を確認できません' >&2
exit 6
