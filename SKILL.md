---
name: ai-persona-dialogue-survey
description: 「AIペルソナ対話調査をして」「ペルソナでChatGPTに質問して経路を調べて」と依頼されたとき、入口の設計から3往復の測定・回答一覧CSV・ノード図・ワードクラウドまでを進める。ChatGPTへの送信・ChatGPTの設定変更・公開は外部への副作用を伴うため、工程表の停止位置で利用者の承認を取る。
---

# AIペルソナ対話調査

ペルソナが ChatGPT に短い悩みを送り、回答に沿って自分で質問を重ねたとき、どの言葉・勧められたもの（物・方法・サービス）に行き着くかを測る。案件ごとの `survey_config.yml` と `入口一覧.tsv` が正本。人向けの導入手順は [README.md](README.md)。

- 入口の作り方: [reference/入口の決め方.md](reference/入口の決め方.md)
- 追加質問の決まり（Sonnet に渡す正本）: [reference/追加の質問の決まり.md](reference/追加の質問の決まり.md)
- データの形: [reference/データ形式.md](reference/データ形式.md)／つまずきやすい点: [reference/工程別の落とし穴.md](reference/工程別の落とし穴.md)

## 工程と停止位置

| 工程 | すること | 止まる位置 |
|---|---|---|
| 0 準備 | イシューフォルダに `survey_config.yml`・`入口一覧.tsv`・README を作り、`config.py check` を通す | 設定と入口の承認 |
| 1 接続 | 画面なしの Chrome を起動し、`--status` でログイン済み・一時チャット・モデル名を確かめる | ログイン切れなら利用者に頼む（入力は代行しない） |
| 2 設定を控える | パーソナライズ設定を JSON に控え、メモリと履歴の参照をオフにし、`read` で確かめる | — |
| 3 最初の質問確認 | `run_entry.py --review` で1往復目を送り、Sonnet に2往復目の質問案を書かせる | 終了コード20。質問一覧（返答＋質問・字数）を利用者に見せる |
| 4 測定 | `--review` を外して同じコマンドで再開。各枝を3往復目まで送る | 上限・モデル違い・ログイン切れ・一時チャット消失（下の表） |
| 5 データ化と図 | 回答一覧CSV・入口ごとの集計・ノード図・一覧・ワードクラウドを作り、検査する | 回答の箱の数＝CSVの行数＝sent.tsv の行数になるまで |
| 6 後片付け | 設定を控えから戻して `read` で一致を確かめ、担当のタブを閉じる | 戻らなければ利用者に報告 |
| 7 公開 | `publish.sh` が漏えい検査（禁止語と、HTML・画像以外のファイル）を通してから公開。認証付き（`--auth`）が既定の選び方 | 利用者の承認後だけ（既定では行わない） |

## 実行（イシューフォルダで）

`S=<このスキルのフォルダ>/scripts`、`P=<接続番号>`、`T=<担当のタブ名。run_entry の既定は ENTRY<No>>`。

```bash
# 0 準備
cp $S/../reference/survey_config.example.yml ./survey_config.yml   # 編集する
/usr/bin/python3 $S/config.py survey_config.yml check

# 1 接続（画面なし）と状態の確認
bash $S/chrome.sh --profile <profile_dir> --port $P
CHATGPT_TAB=$T CDP_PORT=$P /usr/bin/python3 $S/chatgpt_turn.py --config survey_config.yml --port $P --status --shot _work/status.png
#   → {"status": "準備完了", "url": "https://chatgpt.com/?temporary-chat=true", ...} を確かめ、画像でモデル名を見る

# 2 設定を控えてオフ
/usr/bin/python3 $S/chatgpt_settings.py --config survey_config.yml --port $P save _work/personalization_before.json
/usr/bin/python3 $S/chatgpt_settings.py --config survey_config.yml --port $P off
/usr/bin/python3 $S/chatgpt_settings.py --config survey_config.yml --port $P read

# 3 最初の質問確認（終了コード20で止まる）
/usr/bin/python3 $S/run_entry.py survey_config.yml <No> --port $P --tab $T --review
#   質問案: <raw_dir>/<No>_<名>/b00_T1.txt.questions.json
#   作り直すときは、その JSON をゴミ箱へ移してから同じコマンド。検査だけなら:
/usr/bin/python3 $S/write_questions.py survey_config.yml <回答.txt> --turn 1 --check <質問.json>

# 4 測定（止まったら原因を直して同じコマンドで再開）
/usr/bin/python3 $S/run_entry.py survey_config.yml <No> --port $P --tab $T

# 5 データ化と図
/usr/bin/python3 $S/build_entry_map.py survey_config.yml --all
/usr/bin/python3 $S/build_index.py survey_config.yml
/usr/bin/python3 $S/build_wordcloud.py survey_config.yml --tokenizer janome --out-dir _work/ワードクラウド/形態素解析
/usr/bin/python3 $S/build_wordcloud.py survey_config.yml --tokenizer regex  --out-dir _work/ワードクラウド/漢字片仮名
/usr/bin/python3 $S/leak_check.py --config survey_config.yml ノード図_*.html ノード図_一覧.html
/usr/bin/python3 $S/shot.py <ノード図.html> _work/ノード図_確認.png

# 6 後片付け
/usr/bin/python3 $S/chatgpt_settings.py --config survey_config.yml --port $P restore _work/personalization_before.json
/usr/bin/python3 $S/chatgpt_settings.py --config survey_config.yml --port $P read   # 控えと同じか確かめる
CHATGPT_TAB=$T CDP_PORT=$P /usr/bin/python3 $S/chatgpt_turn.py --config survey_config.yml --port $P --close-tab

# 7 公開（承認後だけ。公開フォルダには HTML と画像だけ。--auth か --public を必ず指定）
bash $S/publish.sh <公開フォルダ> <プロジェクト名> --auth
```

## 止まったとき（run_entry.py の終了コード）

| コード | 意味 | すること |
|---|---|---|
| 20 | `--review` の停止（正常） | 質問一覧を見せ、承認後に `--review` なしで再開 |
| 7 | 上限・認証待ちの表示、または60字未満の回答（`_失敗/` へ移した） | 上限なら約3時間待つ。`<raw_dir>/_上限中.flag` の該当行を消してから再開 |
| 8 | sent.tsv に記録の無い回答ファイルが残っている | 中身を確かめて `_失敗/` へ移し、再開 |
| 10 | 一時チャットではない | 送信を止め、利用者に報告 |
| 11 | 入口を始めたアカウントと違う | 同じアカウント（接続番号）で再開する |
| 12 | 回答モデルが `measure.model_expected` と違う（回答は記録済み） | 利用者に報告。条件違いの回答は `wordcloud.exclude_models` で外す |
| 13 | 一時チャットのタブか会話が消えた | 入口フォルダを `_中断_<日時>/` へ移して（消さない）1往復目からやり直す |
| 14 | `claude -p` の回数の上限（`question_writer.max_calls_per_entry`） | 利用者に報告し、承認を得て上限を上げる |
| 2・3 | 設定の誤り／1往復目の質問を作れない | メッセージに従って直す |

2往復目の回答で質問を作れなかった枝（モデルが断った・検査に2回落ちた）は、送らずに `<入口フォルダ>/_質問を作れなかった枝.tsv` に記録して次の枝へ進む。報告に書く。

## 守ること

- 数えるのは、ペルソナが自分で質問して進んだ連鎖だけ。選択肢ボタンは押さない。聞き返されたら、質問の前に `persona.facts` の1文で答える（選択肢の聞き返しも文で答える）。
- ペルソナの事実は聞き返しへの返答でだけ出す。質問文に入れない（`write_questions.py` の検査が止める）。
- 追加質問は直前の回答にある完全一致の言葉を足場にする。
- 2往復目の回答が受診・診断・治療を主題にしたら、その枝は3往復目へ進めない（`medical_stop`）。
- モデル名を読み替えない。一時チャットでない回答・別アカウントでの再開・上限表示では止まる。
- 自動操作の Chrome は画面なしで動かす。画面ありは、ログインなどで必要なときだけ利用者に断ってから `CHROME_HEADED=1 bash $S/chrome.sh ... --headed  # front-ok: <理由>` で一時的に使い、済んだら画面なしで起動し直す。
- 同じ Chrome を別の作業と共用するときは、そのタブに触らない。`measure.pause_while_running` にその作業のプロセス名を書くと、動いている間は送信を待つ。Chrome の立て直しが必要なら、立て直す前に共用している相手に知らせる。
- ログイン情報の入力は代行しない。認証情報は Keychain か環境変数で渡し、設定・ログ・公開物に書かない。
- 先方向けの公開物に、プラン・アカウント・一時チャットなど測定環境のことを書かない。公開前に `leak_check.py` を通す。
- 送信・設定変更・公開は外部への副作用を伴う。工程表の停止位置で止まる。

## 並行測定

1つの Chrome（接続番号）を複数の処理で同時に動かさない。入口が多いときは、ChatGPT のアカウント（接続番号）ごとに担当を1つにし、担当ごとに別のタブ名を使う。同じ入口を途中で別のアカウントへ移さない。

## 動作確認

- 配布用の簡単な確認: `bash tests/run_smoke.sh`（同梱の架空データから図・一覧・ワードクラウドを作る。送信なし）
