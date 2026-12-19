#!/bin/bash
# 1往復の送信、回答保存、sent.tsv追記、上限・一時チャット・モデル・アカウント検査をまとめる。
set -u

usage() {
  echo '使い方: send.sh <設定.yml> <担当タブ> <入口フォルダ> <保存名> <往復> <送信文> <テーマ> <親回答> <new|send|edit>' >&2
  exit 9
}

[ "$#" -eq 9 ] || usage
CFG="$1"; TAB="$2"; ENTRY="$3"; STEM="$4"; TURN="$5"; SENT="$6"; THEME="$7"; PARENT="$8"; MODE="$9"
DIR="$(cd "$(dirname "$0")" && pwd)"
PY=/usr/bin/python3

PORT="${CDP_PORT:-}"
if [ -z "$PORT" ]; then
  PORT="$($PY "$DIR/config.py" "$CFG" get measure.accounts | $PY -c 'import json,sys; print(json.load(sys.stdin)[0]["port"])')" || exit 9
fi
ACCOUNT_JSON="$($PY "$DIR/config.py" "$CFG" account "$PORT")" || exit 9
ACCOUNT="$($PY -c 'import json,sys; print(json.load(sys.stdin)["label"])' <<<"$ACCOUNT_JSON")"
EXPECTED_MODEL="$($PY "$DIR/config.py" "$CFG" get measure.model_expected)" || exit 9
TEMPORARY="$($PY "$DIR/config.py" "$CFG" get measure.temporary_chat)" || exit 9

mkdir -p "$ENTRY"
ACCOUNT_FILE="$ENTRY/_アカウント.txt"
if [ ! -f "$ACCOUNT_FILE" ]; then
  printf '%s\n' "$ACCOUNT" > "$ACCOUNT_FILE"
fi
if [ "$(cat "$ACCOUNT_FILE")" != "$ACCOUNT" ]; then
  echo "この入口は別のアカウントで始めています。記録=$(cat "$ACCOUNT_FILE")、現在=$ACCOUNT" >&2
  exit 11
fi

FLAG="$(dirname "$ENTRY")/_上限中.flag"
if [ -f "$FLAG" ]; then
  if grep -qF "アカウント=$ACCOUNT" "$FLAG" || grep -E '^[0-9]{2}/[0-9]{2} ' "$FLAG" | grep -qv 'アカウント='; then
    echo "このアカウントは上限中です。解除を確認してから同じコマンドで再開してください" >&2
    exit 7
  fi
fi

OUT_FILE="$ENTRY/$STEM.txt"
if [ -e "$OUT_FILE" ]; then
  echo "既に回答があります: $OUT_FILE" >&2
  exit 8
fi
TSV="$ENTRY/sent.tsv"
if [ ! -f "$TSV" ]; then
  printf 'file\t往復\tチャット\t送った文\t拾ったテーマ\t親の回答のファイル\t送り直しか\t医療の判定\t足場が消えた\t時刻\t秒\t操作\tモデル\t一時チャット\n' > "$TSV"
fi

case "$MODE" in
  new) MODE_ARGS=(--new-chat --temp) ;;
  send) MODE_ARGS=() ;;
  edit) MODE_ARGS=(--edit-user "$TURN") ;;
  *) echo "操作は new / send / edit のいずれかです: $MODE" >&2; exit 9 ;;
esac

START="$(date +%s)"
export CHATGPT_TAB="$TAB" CDP_PORT="$PORT"
TURN_OUT="$($PY "$DIR/chatgpt_turn.py" --config "$CFG" --port "$PORT" --out "$OUT_FILE" \
  ${MODE_ARGS[@]+"${MODE_ARGS[@]}"} --prompt "$SENT" --branch-note "$PARENT" 2>>"$ENTRY/stderr.log")"
RC=$?
printf '%s\n' "$TURN_OUT"
BLOCK_WORD="$($PY -c 'import json,sys
try: print(json.loads(sys.stdin.read().splitlines()[-1]).get("block_word") or "")
except Exception: print("")' <<<"$TURN_OUT")"
if [ -n "$BLOCK_WORD" ]; then
  printf '%s %s %s アカウント=%s\n' "$(date '+%m/%d %H:%M')" "$TAB" "$STEM" "$ACCOUNT" >> "$FLAG"
  echo "上限または認証待ちの表示を検出しました: $BLOCK_WORD" >&2
  exit 7
fi
if [ "$RC" -ne 0 ]; then
  echo "送信処理が止まりました: rc=$RC" >&2
  exit "$RC"
fi
if [ ! -f "$OUT_FILE" ] || [ "$(wc -m < "$OUT_FILE")" -lt 60 ]; then
  mkdir -p "$ENTRY/_失敗"
  for file in "$OUT_FILE" "$OUT_FILE".*; do
    [ -e "$file" ] && mv "$file" "$ENTRY/_失敗/"
  done
  echo "回答が60字未満のため記録せず、_失敗へ移しました" >&2
  exit 7
fi

META="$OUT_FILE.meta.json"
MODEL="$($PY -c 'import json,sys; print(json.load(open(sys.argv[1],encoding="utf-8")).get("model",""))' "$META")"
IS_TEMP="$($PY -c 'import json,sys; print(json.load(open(sys.argv[1],encoding="utf-8")).get("temporary"))' "$META")"
if [ "$TEMPORARY" = "true" ] && [ "$IS_TEMP" != "True" ]; then
  echo "一時チャットではないため停止します" >&2
  exit 10
fi
printf '%s\t%s\t%s\t%s\t%s\t%s\t新規\t\t\t%s\t%s\t%s\t%s\t%s\n' \
  "$(basename "$OUT_FILE")" "$TURN" "${STEM%%_*}" "$SENT" "$THEME" "$PARENT" \
  "$(date +%H:%M)" "$(( $(date +%s) - START ))" "$MODE" "$MODEL" "$IS_TEMP" >> "$TSV"
$PY "$DIR/opts.py" --config "$CFG" --port "$PORT" > "$OUT_FILE.opts" 2>/dev/null || printf 'フォームなし\n' > "$OUT_FILE.opts"
$PY "$DIR/show.py" "$CFG" "$OUT_FILE"
# モデルの検査は sent.tsv に記録した後に行う（元の s11.sh → chain12m.sh と同じ順）。
# 先に止めると回答ファイルだけ残り、sent.tsv に無い回答ができるため。
MODEL_OK="$($PY - "$EXPECTED_MODEL" "$MODEL" <<'PY'
import json
import re
import sys

raw, actual = sys.argv[1:]
try:
    expected = json.loads(raw)
except Exception:
    expected = raw
if not isinstance(expected, list):
    expected = [expected]
normalize = lambda value: re.sub(r"\s+", " ", str(value)).strip()
print("1" if normalize(actual) in {normalize(value) for value in expected} else "0")
PY
)"
if [ -n "$MODEL" ] && [ "$MODEL_OK" != "1" ]; then
  echo "モデルが設定値と違います。期待=${EXPECTED_MODEL}、実測=$MODEL" >&2
  exit 12
fi

exit 0
