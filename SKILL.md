---
name: ai-persona-dialogue-survey
description: 「AIペルソナ対話調査をして」「ペルソナでChatGPTに質問して経路を調べて」と依頼されたとき、入口の設計から3往復の測定・回答一覧CSV・ノード図・ワードクラウドまでを進める（Mac・Windows、ChatGPT は有料版・無料版・ログインなし）。ChatGPTへの送信・ChatGPTの設定変更は外部への副作用を伴うため、工程表の停止位置で利用者の承認を取る。公開はしない。
---

# AIペルソナ対話調査

ペルソナが ChatGPT に短い悩みを送り、回答に沿って自分で質問を重ねたとき、どの言葉・勧められたもの（物・方法・サービス）に行き着くかを測る。案件ごとの `survey_config.yml` と `入口一覧.tsv` が正本。人向けの導入手順は [README.md](README.md)。

- 入口の作り方: [reference/入口の決め方.md](reference/入口の決め方.md)
- 追加質問の決まり（Sonnet に渡す正本）: [reference/追加の質問の決まり.md](reference/追加の質問の決まり.md)
- データの形: [reference/データ形式.md](reference/データ形式.md)／つまずきやすい点: [reference/工程別の落とし穴.md](reference/工程別の落とし穴.md)

## 工程と停止位置

| 工程 | すること | 止まる位置 |
|---|---|---|
| 0 準備 | スキルのフォルダに `.venv` が無ければ `setup_env.py` で作り、`doctor.py` で点検する。イシューフォルダに `survey_config.yml`・`入口一覧.tsv`・README を作り、`config.py check` を通す。ChatGPT の使い方（`measure.account_type`）と枝の作り方（`branch_method`）を決める | 設定と入口の承認 |
| 1 接続 | `chrome.py` で画面なしの Chrome を起動し、`--status` でログイン・一時チャット・モデル名を確かめる | ログイン切れなら利用者に頼む（入力は代行しない） |
| 2 設定を控える | ログインありのとき、パーソナライズ設定を JSON に控え、メモリと履歴の参照をオフにし、`read` で確かめる（ログインなしは台本が飛ばす） | — |
| 3 最初の質問確認 | `run_entry.py --review` で1往復目を送り、Sonnet に2往復目の質問案を書かせる | 終了コード20。質問一覧（返答＋質問・字数）を利用者に見せる |
| 4 測定 | `--review` を外して同じコマンドで再開。各枝を3往復目まで送る | 上限・モデル違い・ログイン切れ・一時チャット消失（下の表） |
| 5 データ化と図 | 回答一覧CSV・入口ごとの集計・ノード図・一覧・ワードクラウドを作り、検査する | 回答ファイルの数＝CSVの行数＝sent.tsv の行数＝箱＋送り直し になるまで |
| 6 後片付けと受け渡し | 設定を控えから戻して `read` で一致を確かめ、担当のタブを閉じる。このスキルでは公開しない。図は手元で開き、人に渡す前に `leak_check.py` を通す | 戻らなければ利用者に報告 |

## 実行（イシューフォルダで）

`PY=<このスキルのフォルダ>/.venv/bin/python`（Windows は `.venv\Scripts\python.exe`）、`S=<このスキルのフォルダ>/scripts`、`T=<担当のタブ名。run_entry の既定は ENTRY<No>>`。接続番号は設定 `measure.accounts` の先頭が既定（`--port` で替えられる）。

```bash
# 0 準備
python3 $S/setup_env.py && $PY $S/doctor.py      # .venv が無いときだけ。以後は $PY で動かす
cp $S/../reference/survey_config.example.yml ./survey_config.yml   # 編集する
$PY $S/config.py survey_config.yml check
$PY $S/doctor.py --config survey_config.yml      # Chrome の場所・claude・接続番号の持ち主

# 1 接続（画面なし）と状態の確認
$PY $S/chrome.py --config survey_config.yml
$PY $S/chatgpt_turn.py --config survey_config.yml --tab $T --status --shot _work/status.png
#   → {"status": "準備完了", "logged_in": true, "url": "https://chatgpt.com/?temporary-chat=true", ...} を確かめ、画像でモデル名を見る

# 2 設定を控えてオフ（ログインなしでは何もしない）
$PY $S/chatgpt_settings.py --config survey_config.yml save _work/personalization_before.json
$PY $S/chatgpt_settings.py --config survey_config.yml off
$PY $S/chatgpt_settings.py --config survey_config.yml read

# 3 最初の質問確認（終了コード20で止まる）
$PY $S/run_entry.py survey_config.yml <No> --tab $T --review
#   質問案: <raw_dir>/<No>_<名>/b00_T1.txt.questions.json
#   作り直すときは、その JSON をゴミ箱へ移してから同じコマンド。検査だけなら:
$PY $S/write_questions.py survey_config.yml <回答.txt> --turn 1 --check <質問.json>

# 4 測定（止まったら原因を直して同じコマンドで再開。試しは --max-sends N --max-t3 N）
$PY $S/run_entry.py survey_config.yml <No> --tab $T

# 5 データ化と図
$PY $S/build_entry_map.py survey_config.yml --all
$PY $S/build_index.py survey_config.yml
$PY $S/build_wordcloud.py survey_config.yml --tokenizer janome --out-dir _work/ワードクラウド/形態素解析
$PY $S/build_wordcloud.py survey_config.yml --tokenizer regex  --out-dir _work/ワードクラウド/漢字片仮名
$PY $S/shot.py <ノード図.html> _work/ノード図_確認.png

# 6 後片付けと受け渡し（公開はしない。人に渡すのは HTML と画像だけ）
$PY $S/chatgpt_settings.py --config survey_config.yml restore _work/personalization_before.json
$PY $S/chatgpt_settings.py --config survey_config.yml read   # 控えと同じか確かめる
$PY $S/chatgpt_turn.py --config survey_config.yml --tab $T --close-tab
$PY $S/leak_check.py --config survey_config.yml ノード図_*.html ノード図_一覧.html
```

## 使い方と枝の作り方

| `measure.account_type` | ログイン | 一時チャット | 設定の控え・オフ | 手元での確認 |
|---|---|---|---|---|
| `paid`（既定） | あり | 使う | する | 済み |
| `free` | あり | 使う（未確認） | する | 未確認（試せるアカウントが無い） |
| `logged_out` | なし | 使えない | 飛ばす | 2往復目と auto の切り替えまで（編集のボタンが無い・モデル名は `不明`） |

`measure.branch_method`: `edit`＝送った質問を編集して枝を作る／`resend`＝枝ごとに新しいチャットで入口から送り直す／`auto`（既定）＝edit で始め、編集のボタンが無ければ resend に切り替えて `_分岐の方式.txt` に書く。resend では、送り直した2往復目の回答に3往復目の足場（`anchor`）が無ければ「足場が消えた」と記録して1回だけ送り直し、2回目も無ければその3往復目を送らずに `送らなかった3往復目.tsv` に書く。1入口の送信は edit が最大49回、resend が最大120回（足場の送り直しを含めて184回）。`model_expected` を `[]` にすると「1往復目のモデル名と違ったら止まる」。

## 止まったとき（run_entry.py の終了コード）

| コード | 意味 | すること |
|---|---|---|
| 20 | `--review` の停止（正常） | 質問一覧を見せ、承認後に `--review` なしで再開 |
| 21 | `--max-sends` の回数に達した（試し） | 続けるなら外して再開 |
| 7 | 上限・認証待ちの表示、または60字未満の回答（`_失敗/` へ移した） | 上限なら待つ（有料版は約3時間、ログインなしは約15分）。`<raw_dir>/_上限中.flag` の該当行を消してから再開 |
| 8 | sent.tsv に記録の無い回答ファイルが残っている | 中身を確かめて `_失敗/` へ移し、再開 |
| 10 | 一時チャットではない | 送信を止め、利用者に報告 |
| 11 | 入口を始めたアカウントと違う | 同じアカウント（接続番号）で再開する |
| 12 | 回答モデルが `measure.model_expected`（空なら1往復目）と違う（回答は記録済み） | 利用者に報告。条件違いの回答は `wordcloud.exclude_models` で外す |
| 13 | 編集の方式で、一時チャットのタブか会話が消えた | 入口フォルダを `_中断_<日時>/` へ移して（消さない）1往復目からやり直す |
| 14 | `claude -p` の回数の上限（`question_writer.max_calls_per_entry`） | 利用者に報告し、承認を得て上限を上げる |
| 15 | `branch_method: edit` で編集のボタンが無い | 設定を auto か resend にして再開 |
| 16 | ログインが切れている（何も送っていない） | 利用者にログインを頼む |
| 2・3 | 設定の誤り／1往復目の質問を作れない | メッセージに従って直す |

2往復目の回答で質問を作れなかった枝（モデルが断った・検査に2回落ちた）は、送らずに `<入口フォルダ>/_質問を作れなかった枝.tsv` に記録して次の枝へ進む。報告に書く。

## 守ること

- 数えるのは、ペルソナが自分で質問して進んだ連鎖だけ。選択肢ボタンは押さない。聞き返されたら、質問の前に `persona.facts` の1文で答える（選択肢の聞き返しも文で答える）。
- ペルソナの事実は聞き返しへの返答でだけ出す。質問文に入れない（`write_questions.py` の検査が止める）。
- 追加質問は直前の回答にある完全一致の言葉を足場にする。
- 2往復目の回答が受診・診断・治療を主題にしたら、その枝は3往復目へ進めない（`medical_stop`）。
- モデル名を読み替えない。一時チャットでない回答・別アカウントでの再開・上限表示では止まる。
- 自動操作の Chrome は画面なしで動かす。画面ありは、ログインなどで必要なときだけ利用者に断ってから `CHROME_HEADED=1 $PY $S/chrome.py --config survey_config.yml --headed  # front-ok: <理由>` で一時的に使い、済んだら画面なしで起動し直す。
- 同じ Chrome を別の作業と共用するときは、そのタブに触らない。`measure.pause_while_running` にその作業のプロセス名を書くと、動いている間は送信を待つ。Chrome の立て直しが必要なら、立て直す前に共用している相手に知らせる。
- ログイン情報の入力は代行しない。ログイン情報は Chrome のプロファイルの中だけに置き、設定・ログ・図に書かない。
- 先方に渡す図に、プラン・アカウント・一時チャットなど測定環境のことを書かない。渡す前に `leak_check.py` を通す。このスキルでは公開しない（Cloudflare などへ出さない）。
- 送信・設定変更は外部への副作用を伴う。工程表の停止位置で止まる。

## 並行測定

1つの Chrome（接続番号）を複数の処理で同時に動かさない。入口が多いときは、ChatGPT のアカウント（接続番号）ごとに担当を1つにし、担当ごとに別のタブ名を使う。同じ入口を途中で別のアカウントへ移さない。

## 動作確認

- 配布用の確認: `$PY tests/run_smoke.py`（送信なし。書き方の検査・OS の切り替え・同梱の架空データからの図と一覧とワードクラウド・測定の流れの模擬）
- Windows の実機では未確認。Windows で使う人には、最初に `doctor.py` と `tests/run_smoke.py` を回してもらう
