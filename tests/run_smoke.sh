#!/bin/bash
# 動作確認: 同梱の架空データ（tests/smoke_data。入口1本・回答3件）から、
# 回答一覧CSV・ノード図・一覧・ワードクラウドを作り、件数と漏えい検査を確かめる。
# ChatGPT への送信・Chrome の起動・claude -p の呼び出し・公開はしない。
#
# 使い方: bash tests/run_smoke.sh
#   作業フォルダは ${TMPDIR:-/tmp} の下に作り、終わっても消さない（中身を見られるように）。
set -u
set -o pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
S="$ROOT/scripts"
PY=/usr/bin/python3
export PYTHONDONTWRITEBYTECODE=1

for module in yaml; do
  $PY -c "import $module" 2>/dev/null || { echo "Python の $module がありません。README の「1. 必要なもの」を見てください" >&2; exit 2; }
done

WORK="$(mktemp -d "${TMPDIR:-/tmp}/aipds-smoke-XXXXXX")" || exit 2
cp -R "$ROOT/tests/smoke_data/." "$WORK/" || exit 2
cd "$WORK" || exit 2
echo "作業フォルダ: ${WORK}"

fail() { echo "FAIL: $1" >&2; exit 1; }

# シェル台本の書き方の検査: macOS の bash 3.2（日本語のロケール）は「$変数（」のように変数の直後に
# 全角の文字があると、その1バイト目まで変数名に含めてしまい、set -u の下で止まる。${変数} と書く。
BAD="$(perl -ne 'print "$ARGV:$.: $_" if /\$[A-Za-z_][A-Za-z_0-9]*[^\x00-\x7F]/; close ARGV if eof' "$ROOT"/scripts/*.sh "$ROOT"/tests/*.sh)"
[ -z "$BAD" ] || { echo "$BAD" >&2; fail "シェル台本に「\$変数」の直後が全角の文字になっている行がある（\${変数} と書く）"; }
# 空の配列を "${A[@]}" で展開すると set -u の下で止まる（bash 3.2）。${A[@]+"${A[@]}"} と書く
BAD="$(perl -ne 'print "$ARGV:$.: $_" if /(?<!\+)"\$\{[A-Za-z_]+\[\@\]\}"/; close ARGV if eof' "$ROOT"/scripts/send.sh)"
[ -z "$BAD" ] || { echo "$BAD" >&2; fail "send.sh で空になりうる配列をそのまま展開している"; }

$PY "$S/config.py" survey_config.yml check >/dev/null || fail "設定の検査"
$PY "$S/build_entry_map.py" survey_config.yml --all > build_entry_map.log 2>&1 || { tail -20 build_entry_map.log >&2; fail "ノード図・回答一覧CSV"; }
$PY "$S/build_index.py" survey_config.yml > build_index.log 2>&1 || { tail -20 build_index.log >&2; fail "一覧"; }
$PY "$S/build_wordcloud.py" survey_config.yml --tokenizer regex --out-dir _work/ワードクラウド/漢字片仮名 > wordcloud_regex.log 2>&1 \
  || { tail -20 wordcloud_regex.log >&2; fail "ワードクラウド（漢字・片仮名）"; }
if $PY -c "import janome" 2>/dev/null; then
  $PY "$S/build_wordcloud.py" survey_config.yml --tokenizer janome --out-dir _work/ワードクラウド/形態素解析 > wordcloud_janome.log 2>&1 \
    || { tail -20 wordcloud_janome.log >&2; fail "ワードクラウド（形態素解析）"; }
  JANOME="作成"
else
  JANOME="janome が無いため省略"
fi

$PY - <<'PY' || fail "件数の照合"
import csv, glob, json, re
log = open("build_entry_map.log", encoding="utf-8").read()
check = json.loads(log[log.index("{"):])["check"]
rows = list(csv.DictReader(open(glob.glob("_work/データ/回答一覧_*.csv")[0], encoding="utf-8-sig")))
html = open(glob.glob("ノード図_No*.html")[0], encoding="utf-8").read()
nodes = json.loads(re.search(r'(\[\{"id":.*?\}\])\s*;', html, re.S).group(1))
ids = {n["id"] for n in nodes}
answers = sum(1 for n in nodes if n["k"] == "a")
assert check["回答ファイル"] == check["sent行"] == check["回答の箱"] == len(rows) == answers == 3, (check, len(rows), answers)
assert all(not n["p"] or n["p"] in ids for n in nodes), "親の無い箱がある"
words = {r["語"]: int(r["出た回答数"]) for r in csv.DictReader(open("_work/ワードクラウド/漢字片仮名/語の集計.tsv", encoding="utf-8"), delimiter="\t")}
assert words.get("散歩") == 3 and words.get("図書館") == 2, words
# 回答（外部の文）に入った </script> で、埋め込んだデータが <script> を抜け出していないか
assert "</script><img" not in html and "<!-- ）" not in html, "回答の文字列が <script> の外に出ている"
print("件数: 回答3件＝sent.tsv 3行＝図の回答の箱3＝CSV 3行。親の無い箱なし。語の集計 散歩3・図書館2。回答の </script> は無害化")
PY

$PY "$S/leak_check.py" --config survey_config.yml ノード図_*.html ノード図_一覧.html _work/ワードクラウド/漢字片仮名/ワードクラウド_試し.html || fail "漏えい検査"

echo "ワードクラウド（形態素解析）: ${JANOME}"
echo "PASS: 架空データから回答一覧CSV・ノード図・一覧・ワードクラウドを作れました（${WORK}）"
