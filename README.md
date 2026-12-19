# AIペルソナ対話調査：導入と1入口の回し方

ペルソナ（想定する相談者）が ChatGPT に短い悩みを送り、回答に沿って自分で質問を重ねたときに、どの言葉・勧められたもの（物・方法・サービス）に行き着くかを測る道具です。1入口あたり、1往復目1回・2往復目（回答の見出しと勧められたものから最大8本）・3往復目（各枝最大5本）を送り、回答一覧CSV・ノード図・ワードクラウドを作ります。

この README は、このフォルダを GitHub から受け取った人が、自分の Mac か Windows で1入口を回せるように書いています。Claude Code に任せるときは、このフォルダを `~/.claude/skills/ai-persona-dialogue-survey/`（Windows は `%USERPROFILE%\.claude\skills\ai-persona-dialogue-survey\`）に置き、「AIペルソナ対話調査をして」と頼むと SKILL.md の手順で進みます。

> **利用上の注意**: この道具は ChatGPT の画面を自動で操作します。OpenAI の利用規約は、利用者ご自身で確認してください。アカウントが制限される可能性があります。動作と結果は保証しません。

> **Windows の実機では未確認です。** 書き方の検査と、OS 名を Windows に差し替えた確認までしかしていません。Windows では、最初に `doctor.py` と `tests/run_smoke.py`（2 の手順）を回し、結果を共有してください。

## 1. 必要なもの

| もの | 用途 | 必須か |
|---|---|---|
| Mac か Windows | Mac（Python 3.9.6）で動作確認済み。Windows は未確認 | 必須 |
| Python 3.9 以上 | 台本を動かす。Windows は python.org の配布物（入れるときに「Add python.exe to PATH」に印を付ける） | 必須 |
| Google Chrome | ChatGPT を画面なしで操作する | 必須 |
| Claude Code（`claude` コマンドにログイン済み） | 2往復目・3往復目の質問を Sonnet に書かせる（`claude -p`） | 必須 |
| ChatGPT | 有料版・無料版（どちらもログインあり）・ログインなしから選ぶ（3 の手順） | 必須 |
| インターネットへの接続 | 部品（playwright・PyYAML・janome）を入れるときだけ使う | 導入のとき |

Python の部品は、2 の手順の導入の台本が、このフォルダの中の `.venv`（このスキル専用の Python の置き場）に入れます。Chrome は手元にインストール済みのものを使うので、playwright のブラウザのダウンロード（`playwright install`）は要りません。

### アカウントと契約

- **ChatGPT**: 使い方ごとの違いは 3 の手順の表を見てください。有料版で1アカウントを短い時間に約160回使うと約3時間送れなくなり、ログインなしは約90往復・約1時間で上限になって約15分待ちます（過去の実測）。
- **Claude Code**: `claude -p --model sonnet` を呼べる契約とログインが要ります。1入口で最大9回呼びます（1往復目の回答に1回・2往復目の回答ごとに1回。検査に落ちて聞き直すと増えます。1回あたり入力 約4千トークン）。

### 要らないもの

この道具だけで完結します。次のものは使いません。

- Cloudflare・wrangler（このスキルでは公開しません。図は手元のブラウザで開きます）
- Google Workspace のコマンド（gws）・Google ドライブ・スプレッドシート
- SEO ハーネスの案件フォルダの決まった形（`00_運用基盤/` など）。どこに作ったフォルダでも動きます
- PM モード・フック・`~/.claude/` の規則や補助台本
- 検索ボリュームの取得の仕組み: 入口一覧の「悩みの言葉」の列に、自分で調べた数値を書けば足ります

## 2. 取ってきて、部品を入れて、点検する

```bash
# Mac（ターミナル）
git clone https://github.com/ichikawa1enta/ai-persona-dialogue-survey.git ~/.claude/skills/ai-persona-dialogue-survey
cd ~/.claude/skills/ai-persona-dialogue-survey
python3 scripts/setup_env.py              # .venv を作って部品を入れる（数分）
.venv/bin/python scripts/doctor.py        # Python・部品・Chrome・claude を確かめる
.venv/bin/python tests/run_smoke.py       # 送信なしの動作確認。最後に PASS が出ればよい
```

```powershell
# Windows（PowerShell）
git clone https://github.com/ichikawa1enta/ai-persona-dialogue-survey.git "$HOME\.claude\skills\ai-persona-dialogue-survey"
cd "$HOME\.claude\skills\ai-persona-dialogue-survey"
py -3 scripts\setup_env.py                # py が無ければ python scripts\setup_env.py
.venv\Scripts\python.exe scripts\doctor.py
.venv\Scripts\python.exe tests\run_smoke.py
```

`doctor.py` は、足りないものと直し方を日本語で出します（`[要対応]` が0件ならよい）。案件の設定を作ったあとは `--config <survey_config.yml>` を付けると、Chrome の接続番号も確かめます。

以下のコマンドは Mac の書き方です。先に次の2つを決めておきます。

```bash
# Mac
PY=~/.claude/skills/ai-persona-dialogue-survey/.venv/bin/python
S=~/.claude/skills/ai-persona-dialogue-survey/scripts
```

```powershell
# Windows（PowerShell）。以下の `$PY $S/〜.py` は `& $PY $S\〜.py` と読み替える
$PY = "$HOME\.claude\skills\ai-persona-dialogue-survey\.venv\Scripts\python.exe"
$S  = "$HOME\.claude\skills\ai-persona-dialogue-survey\scripts"
```

## 3. ChatGPT の使い方を選ぶ

設定 `measure.account_type` で選びます。選んだものに合わせて、ほかの項目の既定が決まります。

| | 有料版（`paid`） | 無料版（`free`） | ログインなし（`logged_out`） |
|---|---|---|---|
| ログイン | 要る（最初の1回だけ画面ありで） | 要る | 要らない |
| 一時チャット（`temporary_chat`） | 使う | 使う（手元では未確認） | 使えない（台本が false にする） |
| メモリ・履歴の参照を切る（5 の手順） | する | する | 飛ばす（設定が無い） |
| 枝の作り方（`branch_method`） | `auto` で編集 | `auto`（編集が無ければ送り直し） | `auto`（同） |
| モデル名（`model_expected`） | 例 `[Instant, 6 Instant]` | `[]`（1往復目と違えば止まる） | `[]`（同） |
| 手元での確認 | 済み（2026-11-11。編集・送り直しとも） | **未確認**（試せるアカウントが無い） | 2往復目と、送り直しへの自動の切り替えまで（編集のボタンが無い・モデル名は読めず `不明`） |

**枝の作り方**は次の3つです。

- `edit`: 一時チャットで送った質問を編集して枝を作る。1入口の送信は最大49回（1往復目1・2往復目8・3往復目40）
- `resend`: 枝ごとに新しいチャットを開き、入口から送り直して枝を作る。送信が増え、1入口で最大120回（送り直した2往復目に3往復目の足場が無いときの送り直しを含めると最大184回）。足場が無いときは1回だけ送り直し、2回目も無ければその3往復目は送らずに `送らなかった3往復目.tsv` に書きます
- `auto`（既定）: `edit` で始め、編集のボタンが無ければ `resend` に切り替えて、切り替えたことを `_分岐の方式.txt` に書きます

無料版・ログインなしは短い時間の上限が早く来ます。上限で止まったら（終了コード7）、待ってから同じコマンドで再開します。`resend` は送信が多いので、1入口を何回かに分けて回す前提で考えてください。

## 4. 案件のフォルダを作る

案件ごとにフォルダ（例: `~/調査/<案件名>/`）を作り、次の3つを置きます。

1. `survey_config.yml`: `reference/survey_config.example.yml` を写して編集します。項目ごとの説明は例のファイルのコメントにあります。特に次を決めます。
   - `target_words`: 回答の中で数える語（`main` は図で赤い実線、`sub` は赤い点線）
   - `persona`: 聞き返されたときに答えてよい文（`facts`）。ここに無いことは「特にないです」「わからないです」と答えます。個人が特定される情報は書きません
   - `branching.item_kind_label`: 2つ目のテーマの種類（既定「勧められたもの」）
   - `measure.accounts`: Chrome の接続番号（ほかの作業の Chrome と重ならない番号）・プロファイルのフォルダ・アカウントの呼び名（呼び名は記録用で、図には出しません）
   - `measure.account_type`・`branch_method`・`model_expected`: 3 の手順の表のとおり
   - `measure.chrome_path`: Chrome が既定の場所に無いときだけ書く
   - `question_writer.max_calls_per_entry`: 1入口で `claude -p` を呼ぶ回数の上限（8〜10回が目安）
   - `leak_check.banned_words`: 人に渡す図に出してはいけない語（担当者名・社内の呼び名など）
2. `入口一覧.tsv`: 列は `順・No・目的・年代・入口の文・悩みの言葉・人と場面・除外`。作り方は `reference/入口の決め方.md`。
3. README: なぜこの調査をするか（契機）・目的・期日。

```bash
cd ~/調査/<案件名>
$PY $S/config.py survey_config.yml check     # {"status": "ok", ...} と、使い方・枝の作り方が出ればよい
```

## 5. Chrome を起動して、ChatGPT にログインし、設定を控えてオフにする

画面なしの Chrome を調査専用のプロファイルで使います。ログインありの使い方では、最初のログインだけ画面ありで起動します（画面ありの Chrome は前面に出て操作を奪うので、ログインが済んだらすぐ閉じます）。ログインなしは画面ありの手順を飛ばします。

```bash
CHROME_HEADED=1 $PY $S/chrome.py --config survey_config.yml --headed   # 最初の1回だけ。開いた Chrome で chatgpt.com にログインして、Chrome を終了する
$PY $S/chrome.py --config survey_config.yml                            # 以後は画面なし
```

Windows の PowerShell では、1行目を `$env:CHROME_HEADED="1"; & $PY $S\chrome.py --config survey_config.yml --headed` と書き、済んだら `Remove-Item Env:CHROME_HEADED` で消します。

同じ接続番号を別のプロファイルの Chrome が使っていると、終了させずに止まります（終了コード5）。その Chrome は別の作業のものなので、設定の接続番号を変えます。

状態を確かめます。`準備完了` と、`"logged_in": true`（ログインなしは false でよい）が出ればよいです。画像でモデル名（例「Instant」）と一時チャットの表示を見ます。

```bash
$PY $S/chatgpt_turn.py --config survey_config.yml --tab ENTRY1 --status --shot status.png
```

ログインありの使い方では、測る間だけメモリと履歴の参照を切ります（一時チャットでもメモリを参照できるため）。控えのファイルは、終わったときに元へ戻すのに使います。ログインなしでは、台本が何もせずに終わります。

```bash
$PY $S/chatgpt_settings.py --config survey_config.yml save _work/personalization_before.json
$PY $S/chatgpt_settings.py --config survey_config.yml off
$PY $S/chatgpt_settings.py --config survey_config.yml read    # メモリと履歴の参照が false か見る
```

## 6. 最初の1入口は、質問案を見てから進める

```bash
$PY $S/run_entry.py survey_config.yml 1 --tab ENTRY1 --review
```

1往復目を送り、Sonnet が2往復目の質問案を書いた時点で止まります（終了コード20）。質問案は `_work/raw/01_<入口>/b00_T1.txt.questions.json` にあり、画面にも出ます。見るところ:

- 回答が聞き返している（「どれが一番近いですか？」など）とき、全部の質問の前に `persona.facts` の1文が付いているか
- 質問文に、聞かれていないペルソナの事実が入っていないか
- 回答に出た見出し・勧められたものを、回答に出た順に拾っているか

作り直すときは、その JSON をゴミ箱へ移してから同じコマンドをもう一度実行します。質問案は検査（足場の言葉が回答にあるか・字数・返答・事実の混入）を通ったものだけが保存されます。

## 7. 残りを自動で送る

```bash
$PY $S/run_entry.py survey_config.yml 1 --tab ENTRY1
```

各枝を3往復目まで送ってから次の枝へ移ります。編集の方式では同じ一時チャットの中で質問を編集して枝を作るので、終わるまで `ENTRY1` のタブを閉じないでください（有料版で1入口41回の送信が約20分でした）。試しに回数を絞るときは `--max-sends <回数>`（送り直しも数える。達したら終了コード21で止まる）と `--max-t3 <本数>` を付けます。

途中で止まったら、原因を直して同じコマンドを実行すると、記録済みの回答を飛ばして続きから再開します。

| 止まり方 | 原因 | すること |
|---|---|---|
| 終了コード7 | 上限の表示、または短すぎる回答 | 待ってから、`_work/raw/_上限中.flag` の該当行を消して再開（有料版は約3時間、ログインなしは約15分が過去の例） |
| 終了コード8 | sent.tsv に記録の無い回答ファイルが残っている | 中身を確かめて `_失敗/` へ移し、再開 |
| 終了コード10 | 一時チャットではない回答 | 回答ファイルを `_失敗/` へ移し、`--status` で一時チャットか確かめて再開 |
| 終了コード11 | 入口を始めたのと別のアカウント | 同じアカウント（接続番号）で再開 |
| 終了コード12 | モデルが設定と違う（回答は記録済み） | 上限の前触れのことが多い。時間を置いて再開 |
| 終了コード13 | 編集の方式で、一時チャットのタブが消えた | その入口のフォルダを `_中断_<日時>/` へ移し、1往復目からやり直す |
| 終了コード14 | 質問作成の回数の上限 | 上限を見直して再開 |
| 終了コード15 | `branch_method: edit` で編集のボタンが無い | 設定を `auto` か `resend` にして再開 |
| 終了コード16 | ログインが切れた（何も送っていない） | 5 の手順の画面ありで入り直し、画面なしに戻して再開 |
| 終了コード21 | `--max-sends` の回数に達した | 試しなら終わり。続けるなら `--max-sends` を外して再開 |

## 8. 回答一覧・図・ワードクラウドを作る

```bash
$PY $S/build_entry_map.py survey_config.yml --all
$PY $S/build_index.py survey_config.yml
$PY $S/build_wordcloud.py survey_config.yml --tokenizer janome --out-dir _work/ワードクラウド/形態素解析
$PY $S/build_wordcloud.py survey_config.yml --tokenizer regex  --out-dir _work/ワードクラウド/漢字片仮名
```

| できるもの | 場所 |
|---|---|
| 入口ごとのノード図（箱を押すと回答の全文。送り直した回は箱の右の欄で読める） | `ノード図_<入口>.html`（設定ファイルと同じフォルダ） |
| 入口の一覧 | `ノード図_一覧.html`、`_work/入口一覧_統合.md` |
| 回答一覧（1行＝回答1件。送り直した回も入る） | `_work/データ/回答一覧_<入口>.csv` |
| 入口ごとの集計（数える語が出た回答の数など） | `_work/raw/入口_集計.tsv` |
| ワードクラウドと語の集計（送り直した回は既定で数えない） | `_work/ワードクラウド/<方式>/ワードクラウド_試し.html`・`語の集計.tsv` |
| 送った文と回答の原本 | `_work/raw/<入口>/`（`sent.tsv`・回答・出典・質問案） |

`build_entry_map.py` の出力の `check` で、`回答ファイル`・`sent行`・`箱＋送り直し` が同じ数かを見ます。

## 9. 後片付け（必ず行う）

```bash
$PY $S/chatgpt_settings.py --config survey_config.yml restore _work/personalization_before.json
$PY $S/chatgpt_settings.py --config survey_config.yml read     # 控えと同じに戻ったか見る
$PY $S/chatgpt_turn.py --config survey_config.yml --tab ENTRY1 --close-tab
```

`--close-tab` は、`--tab` の名前で開いたタブだけを閉じます。ほかのタブには触りません。

## 10. 人に渡すとき

このスキルでは公開しません。図は手元のブラウザで開いて見ます。人に渡す前に、漏えい検査を通します。

```bash
$PY $S/leak_check.py --config survey_config.yml ノード図_*.html ノード図_一覧.html
```

- 設定の `leak_check.banned_words` と、測定環境を表す語（プラン名・一時チャットなど）が見つかると止まります。
- 渡すのは HTML と画像だけにします（回答一覧CSV・回答の原本・設定ファイルは渡さない）。
- ノード図は表示に Google Fonts（Noto Sans JP）を読み込みます。開いた人の接続先が Google に渡ります。

## 注意

- ChatGPT の選択肢ボタンは押しません。聞き返しには文で答えます。
- 質問を書く `claude -p` は、空のフォルダで、道具なし・利用者の設定を読まない形で起動します（1回あたり約4千トークン）。恋愛・性・健康の相談で回答を断られた枝は、送らずに `_質問を作れなかった枝.tsv` に記録されます。
- 同じ Chrome を別の自動作業と共用するときは、`measure.pause_while_running` にその作業のプロセス名を書くと、動いている間は送信を待ちます。
- `survey_config.yml` の `question_writer.command` と `measure.chrome_path` は、そのままプログラムとして実行されます。他人から受け取った設定ファイルは中身を確かめてから使います。
- 設定の `index.header_description`・`index.summary_template` は、一覧の HTML にそのまま入ります（HTML のタグを書ける）。回答の文は必ずエスケープしてから HTML に入ります。
- 詳しい注意点は `reference/工程別の落とし穴.md` にあります。
