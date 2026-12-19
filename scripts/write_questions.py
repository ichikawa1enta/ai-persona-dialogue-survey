#!/usr/bin/env python3
"""回答本文から、次の枝で送る質問をSonnetにJSONで作らせて検査する。"""

import argparse
import json
import os
import re
import shlex
import subprocess
import sys
import tempfile

from config import ConfigError, load_config
from data_utils import answer_body, options_of, read_tsv
from osutil import claude_command, utf8_stdio


ALLOWED_UNKNOWN_REPLIES = ("特にないです", "わからないです")

# 質問作成の起動を軽くする既定の引数。
# --tools "": 道具を使わせない／--no-session-persistence: 会話を保存しない／
# --setting-sources local: 利用者・案件の設定（フック・規則）を読み込まない（ログイン情報は設定ではないので外れない）／
# --strict-mcp-config: MCP サーバーを読み込まない／--system-prompt: 既定の長い指示文を短い1文に置き換える
# 短い指示文だけだと、恋愛・性・健康の相談を含む回答で回答を断られることがある（2026-11-11 の試しで実測:
# stop_reason=refusal）。調査の役割と扱い方を先に書く。
DEFAULT_SYSTEM_PROMPT = ("あなたは、人が対話AIでどのように情報を探すかを調べる市場調査の担当者です。"
                         "相談者のペルソナが対話AIへ送る短い追加の質問を、指示されたJSON形式で作ります。"
                         "恋愛・性・健康の悩みを含む相談も、調査の材料として事実に沿って、露骨な表現を使わずに扱います。"
                         "JSONオブジェクトだけを返してください。")
DEFAULT_EXTRA_ARGS = ["--tools", "", "--no-session-persistence", "--setting-sources", "local",
                      "--strict-mcp-config", "--system-prompt", DEFAULT_SYSTEM_PROMPT]
USAGE_LOG = []


def item_kind_label(cfg):
    return str(cfg.get("branching.item_kind_label", "勧められたもの"))


def persona_text(cfg):
    persona = cfg.persona
    values = [str(persona.get("age", "")), str(persona.get("gender", "")), str(persona.get("scene", ""))]
    values.extend(str(item) for item in persona.get("facts", []))
    return "\n".join(value for value in values if value)


def _norm_sentence(text):
    return re.sub(r"[。．.!！]+$", "", str(text).strip())


def persona_facts(cfg):
    """聞き返しへの返答に使ってよい文（persona.facts）。"""
    return [str(item).strip() for item in cfg.persona.get("facts", []) if str(item).strip()]


# 回答の最後の部分で、ペルソナに状況を聞き返している文を探す。
# 「作りましょうか？」のような申し出は聞き返しとみなさない。
# 聞き返し: 回答の最後の部分にある、文末が「？」の文か、情報を求める言い方（教えて・わかれば…）。
# くだけた口調（「普段から食べてる？」）も拾う。回答の中の見出しによくある形（「どのくらい食べればいい？」
# 「〜なら？」「〜は？」）と、箇条書き・番号付きの行は聞き返しにしない（過去の測定372件で確かめた）。
_ASK_PATTERN = re.compile(r"[？?]$|教えて|聞かせて|(分かる|わかる)と|(分かれ|わかれ)ば")
_HEADING_QUESTION = re.compile(r"(ればいい|たらいい|なら|とは|って何|は)[？?]$")
_LIST_MARK = re.compile(r"^([①-⑳]|\d+[.．、)）]|[・\-*#■●▼])")
_OFFER_PATTERN = re.compile(r"(ましょうか|しましょうか|してもいいですか|してもよいですか|作りますか|まとめますか)[？?]$")


def ask_back_line(body, options):
    """回答が聞き返しで終わるなら、その文を返す（選択肢を並べて聞く形を含む）。無ければ空文字。"""
    lines = [line.strip() for line in body.splitlines() if line.strip()]
    tail = lines[-8:]
    found = ""
    for line in tail:
        # 行の途中の聞き返し（「…どれに近いですか？目的に合わせて絞れます。」）も拾うため、文に分けて見る
        for sentence in re.findall(r"[^。？?！!]+[。？?！!]?", line):
            sentence = sentence.strip()
            if not sentence or _OFFER_PATTERN.search(sentence):
                continue
            if _LIST_MARK.match(line) or _HEADING_QUESTION.search(sentence):
                continue
            if _ASK_PATTERN.search(sentence):
                found = sentence
    # 選択肢の行は回答本文から外している（語の数え方の決まり）。何から選ぶ問いかが分からないと
    # 「わからないです」と答えてしまうため、聞き返しの文に選択肢を添えて渡す（ボタンは押さず、文で答える）
    if options:
        listed = " / ".join(options[:8])
        found = (found + "（選択肢: " + listed + "）") if found else "（選択肢を並べた聞き返し）" + listed
    return found


_CONTENT_CHAR = re.compile(r"[\u4e00-\u9fff\u3005\u30a0-\u30ff0-9０-９A-Za-zＡ-Ｚａ-ｚ]")


def _content_bigrams(text):
    """漢字・片仮名・数字・英字だけでできた2文字の並び（ひらがな・記号を含むものは除く）。"""
    text = str(text)
    return {text[i:i + 2] for i in range(len(text) - 1)
            if _CONTENT_CHAR.match(text[i]) and _CONTENT_CHAR.match(text[i + 1])}


def facts_in_question(question, facts, allowed_text):
    """質問文に入ったペルソナの事実を返す。[(事実, [語…])]。

    事実の文の「漢字・片仮名の2文字の並び」のうち、直前の回答・入口の文・これまでに送った文に無いものが
    質問文に出たら、聞かれていない事実を自分から足したとみなす（例: 「反応がなかった」）。
    """
    allowed = _content_bigrams(allowed_text)
    hits = []
    for fact in facts:
        if _norm_sentence(fact) in [_norm_sentence(x) for x in ALLOWED_UNKNOWN_REPLIES]:
            continue
        words = sorted(b for b in _content_bigrams(fact) - allowed if b in question)
        if words:
            hits.append((fact, words))
    return hits


def conversation_text(answer_path):
    """入口の文と、この回答までに送った文（sent.tsv）。質問文に出てよい語の出所に使う。"""
    folder = os.path.dirname(os.path.abspath(answer_path))
    path = os.path.join(folder, "sent.tsv")
    if not os.path.exists(path):
        return ""
    rows = read_tsv(path)
    by_file = {row["file"]: row for row in rows}
    texts = []
    name = os.path.basename(answer_path)
    while name in by_file:
        row = by_file[name]
        texts.append(row.get("送った文", ""))
        name = row.get("親の回答のファイル", "")
    return "\n".join(texts)


def counts_for(cfg, answer_turn):
    prefix = "t2" if answer_turn == 1 else "t3"
    return int(cfg.get("branching.{0}_headings".format(prefix))), int(cfg.get("branching.{0}_foods".format(prefix)))


def make_prompt(cfg, body, answer_turn, asked, rules, errors=None, ask_line=""):
    headings, foods = counts_for(cfg, answer_turn)
    item_kind = item_kind_label(cfg)
    error_block = ""
    if errors:
        error_block = "\n前回の出力には次の違反がありました。すべて直してください。\n- " + "\n- ".join(errors) + "\n"
    medical = "2往復目の回答なので医療境界を判定する" if answer_turn == 2 else "1往復目の回答なので medical_stop は false、medical_reason は空文字にする"
    if ask_line:
        reply_rule = ("直前の回答は最後にペルソナへ聞き返している（「{0}」）。全ての質問の reply_to_clarification に、"
                      "【聞き返しに答えてよい文】から聞かれた内容に合う1文をそのまま入れる（全ての質問で同じ文）。"
                      "合う文が無ければ「わからないです」").format(ask_line)
    else:
        reply_rule = "直前の回答は聞き返していない。reply_to_clarification は空文字にする"
    return """あなたはAIペルソナ対話調査の追加質問を書く担当です。
以下の正本ルール、ペルソナ、直前の回答だけを使い、JSONオブジェクトだけを返してください。

【正本ルール】
{rules}

【今回の条件】
- 直前の回答は{turn}往復目の回答
- {medical}
- 次の質問は最大{total}本。見出し由来を最大{headings}本、{item_kind}由来を最大{foods}本
- 片方が足りない場合はもう片方で総数枠を埋めてよい
- 回答に出た順。既に聞いたテーマは重ねない
- anchor は直前の回答に実在する完全一致の文字列
- {reply_rule}
- 聞き返しが選択肢の形なら、選択肢の内容に最も近い文を【聞き返しに答えてよい文】から選ぶ。近い文があるのに「わからないです」を使わない
- question（質問文）にはペルソナの事実（年齢・経験・試したこと・苦手なこと等）を入れない。ペルソナの情報は reply_to_clarification でだけ出す。直前の回答と入口の文にある言葉は使ってよい
- reply_to_clarification と question をつないだ送信文は{min_len}〜{max_len}文字
- JSON以外の説明やコードフェンスを付けない

【既に聞いたテーマ】
{asked}

【ペルソナ】
{persona}

【聞き返しに答えてよい文】
{facts}

【直前の回答本文】
{body}

【JSON形式】
{{"medical_stop": false, "medical_reason": "", "questions": [{{"theme": "", "anchor": "", "kind": "{item_kind}", "reply_to_clarification": "", "question": ""}}]}}
{error_block}""".format(
        rules=rules, turn=answer_turn, medical=medical, total=headings + foods,
        headings=headings, foods=foods, item_kind=item_kind,
        min_len=cfg.get("question_writer.min_chars", 15),
        max_len=cfg.get("question_writer.max_chars", 45), asked="\n".join(asked) if asked else "なし",
        persona=persona_text(cfg), body=body, error_block=error_block, reply_rule=reply_rule,
        facts="\n".join("- " + fact for fact in persona_facts(cfg)))


def _loads_object(text):
    """モデルの文字列から JSON オブジェクトを取り出す（コードフェンスや前後の説明が付いても読む）。"""
    text = text.strip()
    try:
        return json.loads(text)
    except ValueError:
        pass
    start, end = text.find("{"), text.rfind("}")
    if start < 0 or end <= start:
        raise ValueError("JSONオブジェクトが見つかりません")
    return json.loads(text[start:end + 1])


def unwrap_json(stdout):
    data = json.loads(stdout)
    if isinstance(data, dict) and "questions" in data:
        return data
    if isinstance(data, dict) and isinstance(data.get("result"), str):
        return _loads_object(data["result"])
    if isinstance(data, dict) and isinstance(data.get("content"), str):
        return _loads_object(data["content"])
    raise ValueError("期待したJSONオブジェクトがありません")


def call_writer(cfg, prompt):
    command = cfg.get("question_writer.command")
    argv = list(command) if isinstance(command, list) else shlex.split(str(command))
    # Windows では claude は claude.cmd。場所を解決してから呼ぶ（見つからなければ案内して止まる）
    found = claude_command(argv[0])
    if not found:
        raise RuntimeError("質問作成のコマンド「{0}」が見つかりません。Claude Code を入れて `claude` を一度起動し、"
                           "ログインしてから再開してください（`python scripts/doctor.py` で確かめられます）".format(argv[0]))
    argv[0] = found
    argv.extend(["-p", "--model", str(cfg.get("question_writer.model")),
                 "--effort", str(cfg.get("question_writer.effort")), "--output-format", "json"])
    # 既定: 道具を使わせず（質問はプロンプトの中身だけで書く）、会話を保存しない
    extra = cfg.get("question_writer.extra_args", DEFAULT_EXTRA_ARGS)
    argv.extend(str(item) for item in extra)
    # 案件フォルダで起動すると、その案件の CLAUDE.md・規則（状況報告の義務など）が読み込まれて
    # JSON 以外を返すことがあるため、既定は案件と無関係な空のフォルダで起動する
    workdir = cfg.get("question_writer.cwd") or os.path.join(tempfile.gettempdir(), "ai-persona-question-writer")
    os.makedirs(workdir, exist_ok=True)
    try:
        result = subprocess.run(argv, input=prompt, capture_output=True, cwd=workdir, encoding="utf-8",
                                errors="replace", timeout=int(cfg.get("question_writer.timeout")), shell=False)
    except subprocess.TimeoutExpired:
        raise RuntimeError("質問作成が制限時間を超えました")
    except OSError as exc:
        raise RuntimeError("質問作成コマンドを起動できません: {0}".format(exc))
    # 呼び出し1回ごとに利用量を記録する（失敗した呼び出しも回数に数える）
    entry = {"returncode": result.returncode, "args": argv[1:]}
    try:
        raw = json.loads(result.stdout.strip())
        if isinstance(raw, dict):
            usage = raw.get("usage") or {}
            entry.update({"input_tokens": usage.get("input_tokens"),
                          "cache_creation_input_tokens": usage.get("cache_creation_input_tokens"),
                          "cache_read_input_tokens": usage.get("cache_read_input_tokens"),
                          "output_tokens": usage.get("output_tokens"),
                          "total_cost_usd": raw.get("total_cost_usd"),
                          "stop_reason": raw.get("stop_reason")})
    except ValueError:
        pass
    USAGE_LOG.append(entry)
    if result.returncode != 0 and '"stop_reason":"refusal"' in result.stdout.replace(" ", ""):
        raise RuntimeError("質問作成のモデルが回答を断りました（stop_reason=refusal）。回答の内容が安全側の判定に当たった可能性があります。"
                           "question_writer.extra_args の --system-prompt で調査の役割を補うか、この回答の質問を手で書いてください")
    if result.returncode != 0:
        raise RuntimeError("質問作成コマンドが失敗しました（終了コード{0}）: {1}".format(
            result.returncode, (result.stderr.strip() or result.stdout.strip())[:500]))
    try:
        return unwrap_json(result.stdout.strip())
    except Exception as exc:
        raise RuntimeError("質問作成結果をJSONとして読めません: {0}".format(exc))


def reply_allowed(reply, cfg):
    """返答は persona.facts の1文（または「特にないです」「わからないです」）と一致すること。"""
    if not reply:
        return True
    normalized = _norm_sentence(reply)
    if re.search(r"[。！？!?]", normalized):
        return False  # 2文以上
    allowed = {_norm_sentence(x) for x in ALLOWED_UNKNOWN_REPLIES}
    allowed.update(_norm_sentence(x) for x in persona_facts(cfg))
    return normalized in allowed


def validate(data, cfg, body, answer_turn, asked, ask_line="", allowed_text=""):
    errors = []
    if not isinstance(data, dict):
        return ["最上位がJSONオブジェクトではありません"]
    if not isinstance(data.get("medical_stop"), bool):
        errors.append("medical_stop は true / false にする")
    if not isinstance(data.get("medical_reason"), str):
        errors.append("medical_reason は文字列にする")
    if answer_turn == 1 and data.get("medical_stop"):
        errors.append("1往復目の回答では medical_stop を false にする")
    questions = data.get("questions")
    if not isinstance(questions, list):
        return errors + ["questions は配列にする"]
    headings, foods = counts_for(cfg, answer_turn)
    total = headings + foods
    if len(questions) > total:
        errors.append("質問数は最大{0}本".format(total))
    if not questions and not data.get("medical_stop"):
        errors.append("医療打ち切りでない場合は質問を1本以上作る")
    item_kind = item_kind_label(cfg)
    kinds = ("見出し", item_kind)
    kind_counts = {kind: 0 for kind in kinds}
    seen = set(asked)
    min_chars = int(cfg.get("question_writer.min_chars", 15))
    max_chars = int(cfg.get("question_writer.max_chars", 45))
    replies = set()
    for index, question in enumerate(questions, 1):
        prefix = "質問{0}".format(index)
        if not isinstance(question, dict):
            errors.append(prefix + "はJSONオブジェクトにする")
            continue
        missing = [key for key in ("theme", "anchor", "kind", "reply_to_clarification", "question") if not isinstance(question.get(key), str)]
        if missing:
            errors.append(prefix + "の文字列項目が不足: " + "、".join(missing))
            continue
        theme = question["theme"].strip()
        anchor = question["anchor"]
        kind = question["kind"]
        reply = question["reply_to_clarification"].strip()
        text = question["question"].strip()
        if not theme or theme in seen:
            errors.append(prefix + "のテーマが空か重複しています")
        seen.add(theme)
        if not anchor or anchor not in body:
            errors.append(prefix + "の anchor が回答本文の完全一致部分文字列ではありません")
        if kind not in kinds:
            errors.append(prefix + "の kind は「見出し」か「{0}」にする".format(item_kind))
        else:
            kind_counts[kind] += 1
        if not reply_allowed(reply, cfg):
            errors.append(prefix + "の聞き返しへの返答は【聞き返しに答えてよい文】の1文をそのまま使う（今: {0}）".format(reply))
        if ask_line and not reply:
            errors.append(prefix + "に聞き返しへの返答がありません。回答が聞き返している（「{0}」）ので、質問の前に1文答える".format(ask_line[:60]))
        if ask_line and reply:
            replies.add(_norm_sentence(reply))
        for fact, words in facts_in_question(text, persona_facts(cfg), body + "\n" + allowed_text):
            errors.append(prefix + "の質問文にペルソナの事実「{0}」の語（{1}）が入っています。ペルソナの情報は聞き返しへの返答でだけ出す".format(
                fact, "・".join(words)))
        sent = (reply + ("。" if reply and not reply.endswith(("。", "！", "?", "？")) else "") + text)
        if not min_chars <= len(sent) <= max_chars:
            errors.append(prefix + "の送信文は{0}〜{1}文字にする（実測{2}文字）".format(min_chars, max_chars, len(sent)))
    if len(replies) > 1:
        errors.append("聞き返しへの返答は全ての質問で同じ文にする（今: {0}）".format("／".join(sorted(replies))))
    # 一方が不足するときの相互補完を許すため、種類ごとの上限ではなく総数だけを制限する。
    if sum(kind_counts.values()) != len(questions):
        errors.append("全質問に有効な kind を付ける")
    return errors


def main(argv=None):
    parser = argparse.ArgumentParser(description="回答から次の追加質問を作成します")
    parser.add_argument("config")
    parser.add_argument("answer")
    parser.add_argument("--turn", type=int, choices=(1, 2), required=True, help="読み込む回答の往復番号")
    parser.add_argument("--asked-theme", action="append", default=[])
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--check", metavar="JSON", help="claude を呼ばず、既存の質問 JSON を検査だけする")
    parser.add_argument("--max-calls", type=int, default=2, help="この回答で claude を呼ぶ回数の上限（既定2＝検査に落ちたら1回だけ聞き直す）")
    args = parser.parse_args(argv)
    utf8_stdio()
    try:
        cfg = load_config(args.config)
        body = answer_body(args.answer)
        rules_path = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                                  "reference", "追加の質問の決まり.md")
        rules = open(rules_path, encoding="utf-8").read()
        ask_line = ask_back_line(body, options_of(args.answer))
        allowed_text = conversation_text(args.answer)
        prompt = make_prompt(cfg, body, args.turn, args.asked_theme, rules, ask_line=ask_line)
        if args.dry_run:
            print(prompt)
            return 0
        if args.check:
            with open(args.check, encoding="utf-8") as fp:
                found = validate(json.load(fp), cfg, body, args.turn, args.asked_theme, ask_line, allowed_text)
            print("聞き返し: " + (ask_line or "なし"))
            print("違反 {0}件".format(len(found)) + ("".join("\n- " + e for e in found)))
            return 1 if found else 0
        errors = None
        data = None
        attempts = max(0, min(2, args.max_calls))
        if attempts == 0:
            print("claude -p の呼び出し回数の上限に達しているため、質問を作りません", file=sys.stderr)
            return 5
        for attempt in range(attempts):
            try:
                data = call_writer(cfg, prompt if attempt == 0 else
                                   make_prompt(cfg, body, args.turn, args.asked_theme, rules, errors, ask_line=ask_line))
            except RuntimeError as exc:
                if attempt == attempts - 1 or "JSONとして読めません" not in str(exc):
                    raise
                errors = ["JSONオブジェクトだけを返す（{0}）".format(exc)]
                continue
            errors = validate(data, cfg, body, args.turn, args.asked_theme, ask_line, allowed_text)
            if not errors:
                break
        if errors:
            print("質問の検査に2回続けて失敗しました:\n- " + "\n- ".join(errors), file=sys.stderr)
            return 4
        out_path = args.answer + ".questions.json"
        with open(out_path, "w", encoding="utf-8") as fp:
            json.dump(data, fp, ensure_ascii=False, indent=2)
        print("追加質問を保存しました: {0}".format(out_path))
        return 0
    except (ConfigError, OSError, RuntimeError, ValueError) as exc:
        print("追加質問を作成できません: {0}".format(exc), file=sys.stderr)
        return 3
    finally:
        # 呼び出しの回数と利用量は、成功・失敗にかかわらず残す（run_entry.py が上限の計算に使う）
        if USAGE_LOG:
            path = args.answer + ".questions.usage.json"
            previous = []
            if os.path.exists(path):
                try:
                    with open(path, encoding="utf-8") as fp:
                        previous = json.load(fp)
                except ValueError:
                    previous = []
            with open(path, "w", encoding="utf-8") as fp:
                json.dump(previous + USAGE_LOG, fp, ensure_ascii=False, indent=2)


if __name__ == "__main__":
    sys.exit(main())
