#!/usr/bin/env python3
"""入口1本を深さ優先で測定し、途中の回答から安全に再開する。

枝の作り方（設定 measure.branch_method）:
- edit: 一時チャットで送った質問を編集して枝を作る（有料版で使ってきた方式）
- resend: 枝ごとに新しいチャットを開き、入口から送り直して枝を作る（編集が使えないとき）
- auto（既定）: edit で始め、編集の入口が無ければ（終了コード15）resend に切り替えて、
  切り替えたことを入口フォルダの `_分岐の方式.txt` に書く。再開しても切り替えた方式のまま続ける
"""

import argparse
import csv
import glob
import json
import os
import re
import subprocess
import sys
import time
from urllib.parse import parse_qsl, urlsplit

from config import ConfigError, load_config
from data_utils import answer_body, mark_sent, read_tsv
from osutil import process_running, safe_filename, utf8_stdio


STOP_CODES = {
    7: "回答上限・認証待ち・短すぎる回答を検出しました",
    10: "一時チャットではありません",
    11: "入口を開始したアカウントと現在のアカウントが違います",
    12: "回答モデルが設定値と違います",
    13: "一時チャットのタブまたは会話が失われました",
    14: "質問作成（claude -p）の呼び出し回数の上限に達しました",
    16: "ChatGPT のログインが切れています（画面ありの Chrome でログインし直してください）",
}

FAILED_TSV = "_質問を作れなかった枝.tsv"
SKIPPED_TSV = "送らなかった3往復目.tsv"
METHOD_FILE = "_分岐の方式.txt"


def find_entry(cfg, number):
    rows = read_tsv(cfg.paths["entries_tsv"])
    matches = [row for row in rows if int(row["No"]) == number]
    if len(matches) != 1:
        raise ValueError("入口一覧で No.{0} を1行に特定できません（該当{1}行）".format(number, len(matches)))
    return matches[0]


def safe_name(text):
    """入口フォルダ名の部品。Windows で使えない文字・末尾の点・予約名を作らない。"""
    return safe_filename(text)


def entry_dir(cfg, entry):
    prefix = "{0:02d}_".format(int(entry["No"]))
    if os.path.isdir(cfg.paths["raw_dir"]):
        matches = [name for name in os.listdir(cfg.paths["raw_dir"])
                   if name.startswith(prefix) and os.path.isdir(os.path.join(cfg.paths["raw_dir"], name))]
        if len(matches) > 1:
            raise ValueError("同じ入口番号のフォルダが複数あります: {0}".format(matches))
        if matches:
            return os.path.join(cfg.paths["raw_dir"], matches[0])
    return os.path.join(cfg.paths["raw_dir"], prefix + safe_name(entry["入口の文"]))


def sent_files(folder):
    path = os.path.join(folder, "sent.tsv")
    if not os.path.exists(path):
        return set()
    return {row["file"] for row in read_tsv(path)}


def chat_identity(url):
    """会話IDを優先し、ルートURLでは一時チャット指定まで比較する。"""
    split = urlsplit(url or "")
    path = split.path.rstrip("/") or "/"
    if path != "/":
        return split.netloc.lower() + path
    query = "&".join("{0}={1}".format(key, value) for key, value in sorted(parse_qsl(split.query))
                     if key == "temporary-chat")
    return split.netloc.lower() + path + ("?" + query if query else "")


def latest_saved_url(folder):
    sent_path = os.path.join(folder, "sent.tsv")
    for row in reversed(read_tsv(sent_path)):
        meta_path = os.path.join(folder, row["file"] + ".meta.json")
        if os.path.exists(meta_path):
            with open(meta_path, encoding="utf-8") as fp:
                return json.load(fp).get("url", "")
    return ""


def stop_lost_chat(reason):
    print("一時チャットを失いました（{0}）。この入口は新しいフォルダでT1からやり直してください。古いフォルダは `_中断_<日時>/` へ移動し、削除しないでください。".format(reason), file=sys.stderr)
    raise SystemExit(13)


def ensure_resume_chat(script_dir, cfg_path, tab, port, folder):
    saved_url = latest_saved_url(folder)
    if not saved_url:
        stop_lost_chat("保存済みURLがありません")
    command = [sys.executable, os.path.join(script_dir, "chatgpt_turn.py"), "--config", cfg_path,
               "--port", str(port), "--status", "--existing-tab-only"]
    env = os.environ.copy()
    env["CHATGPT_TAB"] = tab
    env["CDP_PORT"] = str(port)
    result = subprocess.run(command, env=env, capture_output=True, encoding="utf-8", errors="replace")
    try:
        status = json.loads(result.stdout.strip().splitlines()[-1])
    except (IndexError, json.JSONDecodeError):
        stop_lost_chat("現在のタブURLを確認できません")
    current_url = status.get("url", "")
    if result.returncode == 13 or not current_url:
        stop_lost_chat("担当タブが見つかりません")
    if chat_identity(current_url) != chat_identity(saved_url):
        stop_lost_chat("保存した会話と現在の会話が違います")
    if result.returncode != 0:
        print(result.stderr, file=sys.stderr)
        raise SystemExit(result.returncode)
    return int(status.get("n_user", -1))


def resolve_mode(mode, turn, resume_users):
    """再開直後の1回だけ、会話に残った失敗分の質問を見て send を edit に替える。

    上限・短すぎる回答（終了コード7）で止まったとき、質問そのものは会話に送られていることがある。
    そのまま send すると同じ枝に余分な質問が1つ増えるので、今見えている枝のユーザー発言が
    既に turn 個以上あれば、turn 番目の発言を編集して送り直す。
    """
    if resume_users is None or resume_users < 0:
        return mode
    if mode == "send" and resume_users >= turn:
        print("再開: 会話に{0}往復目の質問が残っているため、送り直しを編集で行います".format(turn))
        return "edit"
    return mode


def numbered_themes(questions):
    """sent.tsv の「拾ったテーマ」を、元の測定と同じ「見出し1：…」「<種類>2：…」の形にする。"""
    counts = {}
    labels = []
    for question in questions:
        kind = question["kind"]
        counts[kind] = counts.get(kind, 0) + 1
        labels.append("{0}{1}：{2}".format(kind, counts[kind], question["theme"]))
    return labels


def run_checked(command, stop_context):
    result = subprocess.run(command)
    if result.returncode in STOP_CODES:
        print("停止: {0}。原因を解消したら同じ run_entry.py コマンドで再開できます。".format(
            STOP_CODES[result.returncode]), file=sys.stderr)
        raise SystemExit(result.returncode)
    if result.returncode != 0:
        print("停止: {0} が失敗しました（終了コード{1}）。同じコマンドで再開できます。".format(
            stop_context, result.returncode), file=sys.stderr)
        raise SystemExit(result.returncode)


def make_sent(question):
    reply = question.get("reply_to_clarification", "").strip()
    body = question["question"].strip()
    if not reply:
        return body
    punctuation = "" if reply.endswith(("。", "！", "?", "？")) else "。"
    return reply + punctuation + body


def load_questions(path):
    with open(path, encoding="utf-8") as fp:
        return json.load(fp)


def writer_calls_used(folder):
    """この入口で claude -p を呼んだ回数（*.questions.usage.json の件数の合計）。"""
    total = 0
    for path in glob.glob(os.path.join(folder, "*.questions.usage.json")):
        try:
            with open(path, encoding="utf-8") as fp:
                total += len(json.load(fp))
        except (OSError, ValueError):
            total += 1
    return total


def failed_answers(folder):
    path = os.path.join(folder, FAILED_TSV)
    return {row["回答のファイル"] for row in read_tsv(path)} if os.path.exists(path) else set()


def record_failed(folder, answer_name, code, reason):
    path = os.path.join(folder, FAILED_TSV)
    new = not os.path.exists(path)
    with open(path, "a", encoding="utf-8", newline="") as fp:
        writer = csv.writer(fp, delimiter="\t", lineterminator="\n")
        if new:
            writer.writerow(["回答のファイル", "終了コード", "理由", "時刻"])
        writer.writerow([answer_name, code, " ".join(reason.split())[:300], time.strftime("%m/%d %H:%M")])


def ensure_questions(script_dir, config_path, cfg, folder, answer, turn, asked, tolerate_failure=False):
    """質問案を用意する。tolerate_failure のときは、作れなかったら記録して None を返す（その枝は送らない）。"""
    path = answer + ".questions.json"
    if os.path.exists(path):
        return load_questions(path)
    name = os.path.basename(answer)
    if tolerate_failure and name in failed_answers(folder):
        print("質問を作れなかった回答のため飛ばします（{0}）: {1}".format(FAILED_TSV, name))
        return None
    cap = cfg.get("question_writer.max_calls_per_entry")
    max_calls = 2
    if cap is not None:
        remaining = int(cap) - writer_calls_used(folder)
        if remaining <= 0:
            print("停止: {0}（上限 {1}回）。上限を上げるなら設定 question_writer.max_calls_per_entry を変えて同じコマンドで再開できます。".format(
                STOP_CODES[14], cap), file=sys.stderr)
            raise SystemExit(14)
        max_calls = min(2, remaining)
    command = [sys.executable, os.path.join(script_dir, "write_questions.py"), config_path,
               answer, "--turn", str(turn), "--max-calls", str(max_calls)]
    for theme in asked:
        command.extend(["--asked-theme", theme])
    result = subprocess.run(command, capture_output=True, encoding="utf-8", errors="replace")
    if result.stdout:
        print(result.stdout, end="")
    if result.stderr:
        print(result.stderr, end="", file=sys.stderr)
    if result.returncode == 0:
        return load_questions(path)
    if tolerate_failure and result.returncode in (3, 4):
        # 3=作成できない（断られた等）／4=検査に2回落ちた。その枝は送らずに記録して次へ進む
        record_failed(folder, name, result.returncode, result.stderr.strip() or "理由不明")
        print("この枝の3往復目は送らずに記録しました（{0}）: {1}".format(FAILED_TSV, name))
        return None
    print("停止: 追加質問の作成が失敗しました（終了コード{0}）。同じコマンドで再開できます。".format(
        result.returncode), file=sys.stderr)
    raise SystemExit(result.returncode)


def wait_for_shared_browser(cfg):
    """同じ Chrome を使う別の作業（設定 measure.pause_while_running の名前のプロセス）が動いている間は送らずに待つ。"""
    patterns = cfg.get("measure.pause_while_running", []) or []
    for pattern in patterns:
        waited = 0
        while True:
            running = process_running(pattern)
            if running is None:
                print("注意: この環境ではプロセスを調べられないため、「{0}」が動いているかを確かめずに送ります".format(pattern))
                break
            if not running:
                break
            if waited == 0:
                print("待機: 同じ Chrome で「{0}」が動いているため、終わるまで送信を待ちます".format(pattern))
            time.sleep(30)
            waited += 30
        if waited:
            print("待機を終えました（{0}秒）".format(waited))


def record_medical(script_dir, folder, filename, reason):
    command = [sys.executable, os.path.join(script_dir, "judge.py"), folder, filename, reason]
    run_checked(command, "医療判定の記録")


def record_skipped(folder, q2_text, q3_text, theme, anchor, reason):
    path = os.path.join(folder, SKIPPED_TSV)
    new = not os.path.exists(path)
    with open(path, "a", encoding="utf-8", newline="") as fp:
        writer = csv.writer(fp, delimiter="\t", lineterminator="\n")
        if new:
            writer.writerow(["2往復目の文", "3往復目の文", "拾ったテーマ", "足場", "理由", "時刻"])
        writer.writerow([q2_text, q3_text, theme, anchor, reason, time.strftime("%m/%d %H:%M")])


def skipped_texts(folder):
    path = os.path.join(folder, SKIPPED_TSV)
    return {(row["2往復目の文"], row["3往復目の文"]) for row in read_tsv(path)} if os.path.exists(path) else set()


CAP_STOP = 21


class Runner:
    """1つの入口の送信を受け持つ。今のタブに見えている会話（このプロセスで送った分）を覚えておき、
    送り直しの方式では、必要な会話の流れと違えば新しいチャットを開いて入口から送り直す。"""

    def __init__(self, script_dir, cfg, folder, entry_text, tab, port, sleep_sec, max_sends=None):
        self.script_dir = script_dir
        self.cfg = cfg
        self.folder = folder
        self.entry_text = entry_text
        self.tab = tab
        self.port = port
        self.sleep_sec = sleep_sec
        self.max_sends = max_sends
        self.sends = 0
        self.live = None  # {"chat": 名前, "texts": [送った文…], "files": [回答ファイル…]}
        self.resume_users = None
        self.method = self.load_method()

    # ---- 方式 ----
    def load_method(self):
        path = os.path.join(self.folder, METHOD_FILE)
        if os.path.exists(path):
            with open(path, encoding="utf-8") as fp:
                words = fp.read().split()
            if words and words[0] in ("edit", "resend"):
                return words[0]
        return self.cfg.branch_method

    def switch_to_resend(self, where):
        with open(os.path.join(self.folder, METHOD_FILE), "w", encoding="utf-8", newline="\n") as fp:
            fp.write("resend\n{0} に切り替え（{1} で編集の入口が無かった）\n".format(time.strftime("%Y-%m-%d %H:%M"), where))
        print("切り替え: 編集の入口が無いため、送り直しの方式（resend）に切り替えます（{0}）。記録: {1}".format(where, METHOD_FILE))
        self.method = "resend"
        self.live = None

    # ---- 上限 ----
    def check_cap(self):
        if self.max_sends is not None and self.sends >= self.max_sends:
            print("試しの上限（--max-sends {0}回）に達したので止めます。上限を外して同じコマンドを実行すると続きから再開します。".format(
                self.max_sends))
            raise SystemExit(CAP_STOP)

    # ---- 送信 ----
    def send_raw(self, stem, turn, text, theme, parent, mode, chat=None, resend=False):
        """send.py を1回呼ぶ。0（記録した）か15（編集の入口なし・何も送っていない）を返す。ほかは止める。"""
        self.check_cap()
        wait_for_shared_browser(self.cfg)
        command = [sys.executable, os.path.join(self.script_dir, "send.py"), self.cfg.path, self.tab, self.folder,
                   stem, str(turn), text, theme, parent, mode, "--port", str(self.port)]
        if chat:
            command += ["--chat", chat]
        if resend:
            command.append("--resend")
        env = os.environ.copy()
        env["CDP_PORT"] = str(self.port)
        env["PYTHONIOENCODING"] = "utf-8"
        result = subprocess.run(command, env=env)
        code = result.returncode
        if code not in (15, 16, 8, 9, 11):
            self.sends += 1
        if code == 15:
            return 15
        if code in STOP_CODES:
            print("停止: {0}。同じ run_entry.py コマンドで、未送信の回答から再開できます。".format(STOP_CODES[code]), file=sys.stderr)
            raise SystemExit(code)
        if code == 8:
            # sent.tsv に記録の無い回答ファイルが残っている（一時チャットの検査などで止まった回答）
            print("停止: {0}/{1}.txt が sent.tsv に記録されないまま残っています。中身を確かめ、`_失敗/` へ移してから同じコマンドで再開してください。".format(
                self.folder, stem), file=sys.stderr)
            raise SystemExit(8)
        if code != 0:
            print("送信を完了できません（終了コード{0}）。同じコマンドで再開できます。".format(code), file=sys.stderr)
            raise SystemExit(code)
        time.sleep(self.sleep_sec)
        return 0

    def used_chats(self):
        path = os.path.join(self.folder, "sent.tsv")
        return {row["チャット"] for row in read_tsv(path)} if os.path.exists(path) else set()

    def new_chat_id(self, base):
        used = self.used_chats()
        chat, number = base, 2
        while chat in used or os.path.exists(os.path.join(self.folder, chat + "_T1.txt")):
            chat = "{0}~{1}".format(base, number)
            number += 1
        return chat

    def open_context(self, base, steps):
        """新しいチャットを開き、steps（[(送る文, テーマ)…]）を「送り直し」として順に送る。チャットの名前を返す。"""
        chat = self.new_chat_id(base)
        parent, files = "", []
        for turn, (text, theme) in enumerate(steps, 1):
            stem = "{0}_T{1}".format(chat, turn)
            self.send_raw(stem, turn, text, theme, parent, "new" if turn == 1 else "send", chat=chat, resend=True)
            parent = stem + ".txt"
            files.append(parent)
        self.live = {"chat": chat, "texts": [text for text, _ in steps], "files": files}
        return chat

    # ---- 1往復目 ----
    def send_t1(self):
        self.send_raw("b00_T1", 1, self.entry_text, "", "", "new")
        self.live = {"chat": "b00", "texts": [self.entry_text], "files": ["b00_T1.txt"]}

    # ---- 2往復目 ----
    def send_t2(self, k, text, label):
        stem = "b{0:02d}_T2".format(k)
        if self.method != "resend":
            mode = resolve_mode("send" if k == 1 else "edit", 2, self.resume_users)
            self.resume_users = None
            code = self.send_raw(stem, 2, text, label, "b00_T1.txt", mode)
            if code == 0:
                self.live = None
                return
            if self.method == "edit":
                print("停止: 編集の入口がありません（2往復目の枝 {0}）。設定 measure.branch_method を auto か resend にしてください。".format(k),
                      file=sys.stderr)
                raise SystemExit(15)
            self.switch_to_resend("2往復目の枝 {0}".format(k))
        if self.live and self.live["texts"] == [self.entry_text]:
            chat = "b{0:02d}".format(k) if self.live["chat"] == "b00" else self.live["chat"]
        else:
            chat = self.open_context("b{0:02d}".format(k), [(self.entry_text, "")])
        parent = self.live["files"][-1]
        self.send_raw(stem, 2, text, label, parent, "send", chat=chat)
        self.live = {"chat": chat, "texts": [self.entry_text, text], "files": self.live["files"] + [stem + ".txt"]}

    # ---- 3往復目 ----
    def send_t3(self, k, j, question3, text, label, q2_text, q2_label):
        stem = "b{0:02d}_T3_{1}".format(k, j)
        canonical_t2 = "b{0:02d}_T2.txt".format(k)
        if self.method != "resend":
            mode = resolve_mode("send" if j == 1 else "edit", 3, self.resume_users)
            self.resume_users = None
            code = self.send_raw(stem, 3, text, label, canonical_t2, mode)
            if code == 0:
                self.live = None
                return
            if self.method == "edit":
                print("停止: 編集の入口がありません（3往復目 {0}-{1}）。設定 measure.branch_method を auto か resend にしてください。".format(k, j),
                      file=sys.stderr)
                raise SystemExit(15)
            self.switch_to_resend("3往復目 {0}-{1}".format(k, j))
        if self.live and self.live["texts"] == [self.entry_text, q2_text] and self.live["files"][-1] == canonical_t2:
            # 質問を書いた2往復目の回答がそのまま見えている（その枝の最初の3往復目）
            self.send_raw(stem, 3, text, label, canonical_t2, "send", chat=self.live["chat"])
            self.live = None
            return
        anchor = question3.get("anchor", "")
        first_chat = None
        for attempt in (1, 2):
            base = "b{0:02d}-{1}".format(k, j) if attempt == 1 else first_chat + "r"
            chat = self.open_context(base, [(self.entry_text, ""), (q2_text, q2_label)])
            first_chat = first_chat or chat
            parent = self.live["files"][-1]
            if anchor and anchor in answer_body(os.path.join(self.folder, parent)):
                self.send_raw(stem, 3, text, label, parent, "send", chat=chat)
                self.live = None
                return
            mark_sent(self.folder, parent, "足場が消えた", "消えた（「{0}」が無い）".format(anchor))
            print("足場が消えた: 送り直した2往復目の回答（{0}）に「{1}」がありません（{2}回目）".format(parent, anchor, attempt))
        record_skipped(self.folder, q2_text, text, label, anchor, "送り直した2往復目の回答に2回とも足場が無い")
        print("この3往復目は送らずに記録しました（{0}）: {1}".format(SKIPPED_TSV, stem))
        self.live = None


def main(argv=None):
    utf8_stdio()
    parser = argparse.ArgumentParser(description="1つの入口を3往復目まで自動測定します")
    parser.add_argument("config")
    parser.add_argument("no", type=int)
    parser.add_argument("--port", type=int)
    parser.add_argument("--tab")
    parser.add_argument("--review", action="store_true", help="1往復目から2往復目の質問を書いた時点で止める")
    parser.add_argument("--max-sends", type=int, help="試し用: この実行で ChatGPT へ送る回数の上限（送り直しも数える）。達したら終了コード21で止まる")
    parser.add_argument("--max-t3", type=int, help="試し用: 2往復目の枝ごとに送る3往復目の数の上限")
    args = parser.parse_args(argv)
    script_dir = os.path.dirname(os.path.abspath(__file__))
    try:
        cfg = load_config(args.config)
        entry = find_entry(cfg, args.no)
        folder = entry_dir(cfg, entry)
        os.makedirs(folder, exist_ok=True)
        port = args.port or int(cfg.get("measure.accounts")[0]["port"])
        cfg.account_for_port(port)
        tab = args.tab or "ENTRY{0}".format(args.no)
        sleep_sec = float(cfg.get("measure.sleep_sec"))
    except (ConfigError, OSError, ValueError) as exc:
        print("入口を開始できません: {0}".format(exc), file=sys.stderr)
        return 2

    runner = Runner(script_dir, cfg, folder, entry["入口の文"], tab, port, sleep_sec, args.max_sends)
    print("枝の作り方: {0}（設定 {1}）".format(runner.method, cfg.branch_method))
    existing = sent_files(folder)
    t1_file = os.path.join(folder, "b00_T1.txt")
    if "b00_T1.txt" not in existing:
        runner.send_t1()
    elif runner.method != "resend":
        wait_for_shared_browser(cfg)
        runner.resume_users = ensure_resume_chat(script_dir, cfg.path, tab, port, folder)
    runner.check_cap()
    t1_questions = ensure_questions(script_dir, cfg.path, cfg, folder, t1_file, 1, [])
    if args.review:
        print(json.dumps(t1_questions, ensure_ascii=False, indent=2))
        print("確認後、--review を外して同じコマンドを実行すると続きから再開します。")
        return 20

    t2_questions = t1_questions.get("questions", [])
    t2_labels = numbered_themes(t2_questions)
    for branch_index, question2 in enumerate(t2_questions, 1):
        file2_name = "b{0:02d}_T2.txt".format(branch_index)
        file2 = os.path.join(folder, file2_name)
        q2_text = make_sent(question2)
        if file2_name not in sent_files(folder):
            runner.send_t2(branch_index, q2_text, t2_labels[branch_index - 1])
        runner.check_cap()
        t3_plan = ensure_questions(script_dir, cfg.path, cfg, folder, file2, 2, [question2["theme"]],
                                   tolerate_failure=True)
        if t3_plan is None:
            continue
        if t3_plan.get("medical_stop"):
            judgement = "終了：医療の話題"
            if t3_plan.get("medical_reason"):
                judgement += "（{0}）".format(t3_plan["medical_reason"])
            # 再開時に同じ判定を重ねても、judge.py は同じ1行を上書きするだけ。
            record_medical(script_dir, folder, file2_name, judgement)
            continue
        t3_questions = t3_plan.get("questions", [])
        if args.max_t3 is not None:
            t3_questions = t3_questions[:args.max_t3]
        t3_labels = numbered_themes(t3_questions)
        for child_index, question3 in enumerate(t3_questions, 1):
            file3_name = "b{0:02d}_T3_{1}.txt".format(branch_index, child_index)
            text3 = make_sent(question3)
            if file3_name in sent_files(folder) or (q2_text, text3) in skipped_texts(folder):
                continue
            runner.send_t3(branch_index, child_index, question3, text3, t3_labels[child_index - 1],
                           q2_text, t2_labels[branch_index - 1])
    print("入口 No.{0} の測定を完了しました（送信 {1}回・枝の作り方 {2}）: {3}".format(
        args.no, runner.sends, runner.method, folder))
    return 0


if __name__ == "__main__":
    sys.exit(main())
