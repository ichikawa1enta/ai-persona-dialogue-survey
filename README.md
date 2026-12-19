# AIペルソナ対話調査：導入と1入口の回し方

ペルソナ（想定する相談者）が ChatGPT に短い悩みを送り、回答に沿って自分で質問を重ねたときに、どの言葉・勧められたもの（物・方法・サービス）に行き着くかを測る道具です。1入口あたり、1往復目1回・2往復目（回答の見出しと勧められたものから最大8本）・3往復目（各枝最大5本）を送り、回答一覧CSV・ノード図・ワードクラウドを作ります。

この README は、このフォルダを受け取った人が自分の Mac で1入口を回せるように書いています。Claude Code に任せるときは、このフォルダを `~/.claude/skills/ai-persona-dialogue-survey/` に置き、「AIペルソナ対話調査をして」と頼むと SKILL.md の手順で進みます。

## 1. 必要なもの

| もの | 用途 | 必須か |
|---|---|---|
| macOS | 台本は macOS 標準の bash 3.2 と `/usr/bin/python3`（3.9）で動作確認済み | 必須 |
| Google Chrome | ChatGPT を画面なしで操作する | 必須 |
| `/usr/bin/python3` の playwright・PyYAML | Chrome の操作・設定ファイルの読み込み | 必須 |
| Claude Code（`claude` コマンドにログイン済み） | 2往復目・3往復目の質問を Sonnet に書かせる（`claude -p`） | 必須 |
| 有料版 ChatGPT のアカウント | 測定。一時チャットとモデル選択を使う | 必須 |
| janome | ワードクラウドの形態素解析の方式 | 任意（無ければ漢字・片仮名の連なりの方式を使う） |
| wrangler | Cloudflare Pages への公開 | 任意（使わなければ HTML を手元で開く） |

```bash
/usr/bin/python3 -m pip install --user playwright pyyaml janome
```

Playwright は、起動済みの Google Chrome に接続して操作します（`playwright install` でのブラウザのダウンロードは不要）。

### アカウントと契約

- **ChatGPT**: 有料版のアカウントが1つあれば回せます。測る間だけ、そのアカウントの「メモリ」と「履歴の参照」を切り（手順4）、終わったら控えから元に戻します（手順8）。1アカウントで約30分のうちに約160回送ると、約3時間送れなくなります。1入口の送信は最大49回（1往復目1・2往復目8・3往復目40。過去の試しでは41回）なので、1アカウントで続けて回すなら3入口が目安です。
- **Claude Code**: `claude -p --model sonnet` を呼べる契約とログインが要ります。1入口で最大9回呼びます（1往復目の回答に1回・2往復目の回答ごとに1回。検査に落ちて聞き直すと増えます。1回あたり入力 約4千トークン）。

### 要らないもの

この道具だけで完結します。次のものは無くても回せます。

- Google Workspace のコマンド（gws）・Google ドライブ・スプレッドシート
- SEO ハーネスの案件フォルダの決まった形（`00_運用基盤/` など）。どこに作ったフォルダでも動きます
- PM モード・フック・`~/.claude/` の規則や補助台本（`chrome.sh`・`publish.sh` は、補助台本が無いときは自分で処理するか、手順を表示して止まります）
- Cloudflare のアカウント（公開しないなら不要。図は手元のブラウザで開けます）
- 検索ボリュームの取得の仕組み: 入口一覧の「悩みの言葉」の列に、自分で調べた数値を書けば足ります（社内のツールは任意）

## 2. 案件のフォルダを作る

案件ごとにフォルダ（例: `~/調査/<案件名>/`）を作り、次の3つを置きます。

1. `survey_config.yml`: `reference/survey_config.example.yml` を写して編集します。項目ごとの説明は例のファイルのコメントにあります。特に次を決めます。
   - `target_words`: 回答の中で数える語（`main` は図で赤い実線、`sub` は赤い点線）
   - `persona`: 聞き返されたときに答えてよい文（`facts`）。ここに無いことは「特にないです」「わからないです」と答えます。個人が特定される情報は書きません
   - `branching.item_kind_label`: 2つ目のテーマの種類（既定「勧められたもの」）
   - `measure.accounts`: Chrome の接続番号・プロファイルのフォルダ・アカウントの呼び名（呼び名は記録用で、公開物には出しません）
   - `measure.model_expected`: 回答のモデル名。画面の表記が揺れるので複数書けます（例 `[Instant, 6 Instant]`）
   - `question_writer.max_calls_per_entry`: 1入口で `claude -p` を呼ぶ回数の上限（1入口で8〜10回が目安）
2. `入口一覧.tsv`: 列は `順・No・目的・年代・入口の文・悩みの言葉・人と場面・除外`。作り方は `reference/入口の決め方.md`。
3. README: なぜこの調査をするか（契機）・目的・期日。

設定を検査します。

```bash
S=~/.claude/skills/ai-persona-dialogue-survey/scripts
cd ~/調査/<案件名>
/usr/bin/python3 $S/config.py survey_config.yml check     # {"status": "ok"} が出ればよい
```

## 3. Chrome を起動して ChatGPT にログインする（最初の1回だけ）

画面なしの Chrome を調査専用のプロファイルで使います。最初のログインだけは画面ありで起動します（画面ありの Chrome は前面に出て操作を奪うので、ログインが済んだらすぐ閉じます）。

```bash
CHROME_HEADED=1 bash $S/chrome.sh --profile ~/調査/chrome-profile --port 9301 --headed  # front-ok: 初回ログイン
# 開いた Chrome で chatgpt.com にログインしたら、その Chrome を終了する
bash $S/chrome.sh --profile ~/調査/chrome-profile --port 9301                         # 以後は画面なし
```

ログインできているかを確かめます。`準備完了` と、一時チャットの URL が出ればよいです。画像でモデル名（例「Instant」）を見て、`measure.model_expected` に合わせます。

```bash
CHATGPT_TAB=ENTRY1 CDP_PORT=9301 /usr/bin/python3 $S/chatgpt_turn.py --config survey_config.yml --port 9301 --status --shot status.png
```

## 4. ChatGPT の設定を控えてオフにする

一時チャットでもメモリを参照できるため、測る間はメモリと履歴の参照を切ります。控えのファイルは、終わったときに元へ戻すのに使います。

```bash
/usr/bin/python3 $S/chatgpt_settings.py --config survey_config.yml --port 9301 save _work/personalization_before.json
/usr/bin/python3 $S/chatgpt_settings.py --config survey_config.yml --port 9301 off
/usr/bin/python3 $S/chatgpt_settings.py --config survey_config.yml --port 9301 read    # メモリと履歴の参照が False か見る
```

## 5. 最初の1入口は、質問案を見てから進める

```bash
/usr/bin/python3 $S/run_entry.py survey_config.yml 1 --port 9301 --tab ENTRY1 --review
```

1往復目を送り、Sonnet が2往復目の質問案を書いた時点で止まります（終了コード20）。質問案は `_work/raw/01_<入口>/b00_T1.txt.questions.json` にあり、画面にも出ます。見るところ:

- 回答が聞き返している（「どれが一番近いですか？」など）とき、全部の質問の前に `persona.facts` の1文が付いているか
- 質問文に、聞かれていないペルソナの事実が入っていないか
- 回答に出た見出し・勧められたものを、回答に出た順に拾っているか

作り直すときは、その JSON をゴミ箱へ移してから同じコマンドをもう一度実行します。質問案は検査（足場の言葉が回答にあるか・字数・返答・事実の混入）を通ったものだけが保存されます。

## 6. 残りを自動で送る

```bash
/usr/bin/python3 $S/run_entry.py survey_config.yml 1 --port 9301 --tab ENTRY1
```

各枝を3往復目まで送ってから次の枝へ移ります。2本目以降の枝は、同じ一時チャットの中で質問を編集して作るので、終わるまで `ENTRY1` のタブを閉じないでください（1入口41回の送信で約20分でした）。

途中で止まったら、原因を直して同じコマンドを実行すると、記録済みの回答を飛ばして続きから再開します。

| 止まり方 | 原因 | すること |
|---|---|---|
| 終了コード7 | 上限の表示、または短すぎる回答 | 上限はアカウントごとに約3時間で戻る。`_work/raw/_上限中.flag` の該当行を消してから再開 |
| 終了コード12 | モデルが設定と違う | 上限の前触れのことが多い。時間を置いて再開 |
| 終了コード13 | 一時チャットのタブが消えた | その入口のフォルダを `_中断_<日時>/` へ移し、1往復目からやり直す |
| 終了コード14 | 質問作成の回数の上限 | 上限を見直して再開 |
| `準備完了` にならない | ログインが切れた | 3 の手順で画面ありで入り直す |

## 7. 回答一覧・図・ワードクラウドを作る

```bash
/usr/bin/python3 $S/build_entry_map.py survey_config.yml --all
/usr/bin/python3 $S/build_index.py survey_config.yml
/usr/bin/python3 $S/build_wordcloud.py survey_config.yml --tokenizer janome --out-dir _work/ワードクラウド/形態素解析
/usr/bin/python3 $S/build_wordcloud.py survey_config.yml --tokenizer regex  --out-dir _work/ワードクラウド/漢字片仮名
```

| できるもの | 場所 |
|---|---|
| 入口ごとのノード図（箱を押すと回答の全文） | `ノード図_<入口>.html`（設定ファイルと同じフォルダ） |
| 入口の一覧 | `ノード図_一覧.html`、`_work/入口一覧_統合.md` |
| 回答一覧（1行＝回答1件） | `_work/データ/回答一覧_<入口>.csv` |
| 入口ごとの集計（数える語が出た回答の数など） | `_work/raw/入口_集計.tsv` |
| ワードクラウドと語の集計 | `_work/ワードクラウド/<方式>/ワードクラウド_試し.html`・`語の集計.tsv` |
| 送った文と回答の原本 | `_work/raw/<入口>/`（`sent.tsv`・回答・出典・質問案） |

`build_entry_map.py` の出力の `check` で、`回答ファイル`・`sent行`・`回答の箱` が同じ数かを見ます。

## 8. 後片付け（必ず行う）

```bash
/usr/bin/python3 $S/chatgpt_settings.py --config survey_config.yml --port 9301 restore _work/personalization_before.json
/usr/bin/python3 $S/chatgpt_settings.py --config survey_config.yml --port 9301 read     # 控えと同じに戻ったか見る
CHATGPT_TAB=ENTRY1 CDP_PORT=9301 /usr/bin/python3 $S/chatgpt_turn.py --config survey_config.yml --port 9301 --close-tab
```

`--close-tab` は、`CHATGPT_TAB` の名前で開いたタブだけを閉じます。ほかのタブには触りません。

## 9. 公開（任意）

公開は案件の責任者の承認を取ってから行います。公開フォルダには HTML と画像だけを入れます（回答一覧CSV・回答の原本・設定ファイルは入れない）。

```bash
mkdir 公開用 && cp ノード図_*.html 公開用/
bash $S/publish.sh 公開用 <プロジェクト名> --auth     # Basic 認証付き（先方・社外に見せるときはこちら）
bash $S/publish.sh 公開用 <プロジェクト名> --public   # 認証なし。誰でも読める（責任者の承認があるときだけ）
```

- `publish.sh` は最初に漏えい検査（`leak_check.py`）をかけます。設定の `publish.banned_words` と測定環境を表す語が見つかるか、公開フォルダに HTML・画像以外（CSV・JSON・テキストなど）があると止まります。
- `--auth` か `--public` のどちらかを必ず書きます。書かないと止まります。
- 認証付き公開の補助台本が無い環境では、手順を表示して止まります（終了コード3）。wrangler が無いときも同じです。
- ノード図は表示に Google Fonts（Noto Sans JP）を読み込みます。公開したページを開いた人の接続先が Google に渡ります。

## 10. 動作確認

送信せずに、同梱の架空データ（入口1本・回答3件）から図・一覧・ワードクラウドを作ります。

```bash
bash ~/.claude/skills/ai-persona-dialogue-survey/tests/run_smoke.sh
```

## 注意

- ChatGPT の選択肢ボタンは押しません。聞き返しには文で答えます。
- 質問を書く `claude -p` は、空のフォルダで、道具なし・利用者の設定を読まない形で起動します（1回あたり約4千トークン）。恋愛・性・健康の相談で回答を断られた枝は、送らずに `_質問を作れなかった枝.tsv` に記録されます。
- 同じ Chrome を別の自動作業と共用するときは、`measure.pause_while_running` にその作業のプロセス名を書くと、動いている間は送信を待ちます。
- `survey_config.yml` の `question_writer.command` は、そのままコマンドとして実行されます。他人から受け取った設定ファイルは中身を確かめてから使います。
- 設定の `index.header_description`・`index.summary_template` は、一覧の HTML にそのまま入ります（HTML のタグを書ける）。回答の文は必ずエスケープしてから HTML に入ります。
- 詳しい注意点は `reference/工程別の落とし穴.md` にあります。
