#!/bin/bash
# 漏えい検査に通った静的ファイルだけをCloudflare Pagesへ公開する。
set -u

if [ "$#" -ne 3 ] || { [ "$3" != "--auth" ] && [ "$3" != "--public" ]; }; then
  echo '使い方: publish.sh <公開フォルダ> <プロジェクト名> --auth|--public' >&2
  echo '  --auth   … Basic 認証付きで公開する（既定の選び方。先方・社外に見せるものはこちら）' >&2
  echo '  --public … 認証なしで、誰でも読める URL に公開する（責任者の承認があるときだけ）' >&2
  exit 2
fi
DIR="$1"; PROJECT="$2"; MODE="$3"
SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
CFG="${SURVEY_CONFIG:-}"
if [ -z "$CFG" ]; then
  for candidate in "$DIR/survey_config.yml" "$(dirname "$DIR")/survey_config.yml" "$(dirname "$(dirname "$DIR")")/survey_config.yml"; do
    if [ -f "$candidate" ]; then CFG="$candidate"; break; fi
  done
fi
LEAK_ARGS=("$SCRIPT_DIR/leak_check.py" "$DIR")
[ -n "$CFG" ] && LEAK_ARGS+=(--config "$CFG")
/usr/bin/python3 "${LEAK_ARGS[@]}" || exit $?

if [ "$MODE" = "--auth" ]; then
  HELPER="$HOME/.claude/skills/cloudflare-share/deploy_with_auth.sh"
  if [ -f "$HELPER" ]; then
    bash "$HELPER" "$DIR" "$PROJECT"
    exit $?
  fi
  echo '認証付き公開の補助台本がありません。次の手順を手動で行ってください:' >&2
  echo '1. Cloudflare Pages Functions にBasic認証のミドルウェアを置く' >&2
  echo '2. ユーザー名とパスワードをPagesのsecretとして登録する（値をファイルへ書かない）' >&2
  echo '3. 静的ファイルとFunctionsを同じプロジェクトへ公開する' >&2
  exit 3
fi
echo '認証なしで公開します（--public）。URL を知っている人は誰でも読めます' >&2
HELPER="$HOME/.claude/skills/_lib/cloudflare-deploy.sh"
if [ -f "$HELPER" ]; then
  bash "$HELPER" deploy "$DIR" "$PROJECT"
  exit $?
fi
if ! command -v wrangler >/dev/null 2>&1; then
  echo 'wrangler がありません。`npm install -g wrangler` と `wrangler login` の後に再実行してください' >&2
  exit 3
fi
wrangler pages deploy "$DIR" --project-name "$PROJECT"
