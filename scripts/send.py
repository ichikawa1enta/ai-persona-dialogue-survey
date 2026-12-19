#!/usr/bin/env python3
"""1往復の送信・回答の保存・sent.tsv への記録と、上限・一時チャット・モデル・アカウントの検査をまとめる。

使い方:
  send.py <設定.yml> <担当タブ> <入口フォルダ> <保存名> <往復> <送信文> <テーマ> <親回答> <new|send|edit>
          [--chat <チャットの名前>] [--resend] [--port <接続番号>]

終了コード: 0=記録した／7=上限・認証待ち・短すぎる回答／8=記録の無い回答ファイルが既にある／
  10=一時チャットではない／11=別のアカウント／12=モデルが違う（回答は記録済み）／
  15=編集の入口が無い（何も送っていない）／16=ログインが切れている（何も送っていない）／9=引数・設定の誤り
"""

import argparse
import glob
import json
import os
import re
import shutil
import subprocess
import sys
import time

from config import ConfigError, load_config
from data_utils import SENT_COLUMNS, read_tsv
from osutil import utf8_stdio


SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))


def parse_args(argv=None):
    parser = argparse.ArgumentParser(description="ChatGPTへ1往復送り、記録と検査を行います")
    for name in ("config", "tab", "entry", "stem", "turn", "sent", "theme", "parent", "mode"):
        parser.add_argument(name)
    parser.add_argument("--chat", help="sent.tsv の「チャット」欄。省略すると保存名の「_」より前")
    parser.add_argument("--resend", action="store_true", help="同じ質問を新しいチャットで送り直した回として記録する")
    parser.add_argument("--port", type=int)
    return parser.parse_args(argv)


def one_line(text):
    """TSV の1欄に入れるため、タブと改行を空白にする。"""
    return re.sub(r"[\t\r\n]+", " ", str(text))


def normalize(value):
    return re.sub(r"\s+", " ", str(value)).strip()


def flag_blocks(flag_path, account):
    """_上限中.flag に、このアカウントの行（またはアカウント名の無い古い形式の行）があるか。"""
    if not os.path.exists(flag_path):
        return False
    with open(flag_path, encoding="utf-8") as fp:
        for line in fp:
            if "アカウント=" + account in line:
                return True
            if re.match(r"^\d{2}/\d{2} ", line) and "アカウント=" not in line:
                return True
    return False


def run_python(script, args, **kwargs):
    return subprocess.run([sys.executable, os.path.join(SCRIPT_DIR, script)] + list(args),
                          encoding="utf-8", errors="replace", **kwargs)


def reference_model(tsv_path):
    """期待するモデル名が空のとき比べる相手: この入口の1往復目（最初の回答）のモデル名。"""
    if not os.path.exists(tsv_path):
        return ""
    for row in read_tsv(tsv_path):
        if row.get("往復") == "1":
            return row.get("モデル", "")
    return ""


def main(argv=None):
    utf8_stdio()
    args = parse_args(argv)
    if args.mode not in ("new", "send", "edit"):
        print("操作は new / send / edit のいずれかです: {0}".format(args.mode), file=sys.stderr)
        return 9
    try:
        cfg = load_config(args.config)
        port = args.port or int(os.environ.get("CDP_PORT") or cfg.get("measure.accounts")[0]["port"])
        account = str(cfg.account_for_port(port)["label"])
    except (ConfigError, ValueError) as exc:
        print("設定エラー: {0}".format(exc), file=sys.stderr)
        return 9

    entry = args.entry
    os.makedirs(entry, exist_ok=True)
    account_file = os.path.join(entry, "_アカウント.txt")
    if not os.path.exists(account_file):
        with open(account_file, "w", encoding="utf-8", newline="\n") as fp:
            fp.write(account + "\n")
    with open(account_file, encoding="utf-8") as fp:
        recorded = fp.read().strip()
    if recorded != account:
        print("この入口は別のアカウントで始めています。記録={0}、現在={1}".format(recorded, account), file=sys.stderr)
        return 11

    flag = os.path.join(os.path.dirname(os.path.abspath(entry)), "_上限中.flag")
    if flag_blocks(flag, account):
        print("このアカウントは上限中です。解除を確認してから同じコマンドで再開してください", file=sys.stderr)
        return 7

    out_file = os.path.join(entry, args.stem + ".txt")
    if os.path.exists(out_file):
        print("既に回答があります: {0}".format(out_file), file=sys.stderr)
        return 8
    tsv = os.path.join(entry, "sent.tsv")
    if not os.path.exists(tsv):
        with open(tsv, "w", encoding="utf-8", newline="\n") as fp:
            fp.write("\t".join(SENT_COLUMNS) + "\n")

    if args.mode == "new":
        mode_args = ["--new-chat"] + (["--temp"] if cfg.temporary_chat else [])
    elif args.mode == "send":
        mode_args = []
    else:
        mode_args = ["--edit-user", str(args.turn)]

    started = time.time()
    env = os.environ.copy()
    env["CHATGPT_TAB"] = args.tab
    env["CDP_PORT"] = str(port)
    env["PYTHONIOENCODING"] = "utf-8"
    with open(os.path.join(entry, "stderr.log"), "a", encoding="utf-8") as err:
        result = run_python("chatgpt_turn.py",
                            ["--config", args.config, "--port", str(port), "--out", out_file] + mode_args +
                            ["--prompt", args.sent, "--branch-note", args.parent],
                            env=env, stdout=subprocess.PIPE, stderr=err)
    turn_out = result.stdout or ""
    print(turn_out, end="" if turn_out.endswith("\n") else "\n")
    try:
        last = json.loads(turn_out.strip().splitlines()[-1])
    except (IndexError, ValueError):
        last = {}
    block_word = last.get("block_word") or ""
    if block_word:
        with open(flag, "a", encoding="utf-8", newline="\n") as fp:
            fp.write("{0} {1} {2} アカウント={3}\n".format(time.strftime("%m/%d %H:%M"), args.tab, args.stem, account))
        print("上限または認証待ちの表示を検出しました: {0}".format(block_word), file=sys.stderr)
        return 7
    if result.returncode == 15:
        print("編集の入口がありません（何も送っていません）", file=sys.stderr)
        return 15
    if result.returncode == 16:
        print("ログインが切れています（何も送っていません）。画面ありの Chrome でログインし直してから再開してください", file=sys.stderr)
        return 16
    if result.returncode != 0:
        print("送信処理が止まりました: rc={0}".format(result.returncode), file=sys.stderr)
        return result.returncode

    text = ""
    if os.path.exists(out_file):
        with open(out_file, encoding="utf-8") as fp:
            text = fp.read()
    if len(text) < 60:
        failed = os.path.join(entry, "_失敗")
        os.makedirs(failed, exist_ok=True)
        for path in [out_file] + glob.glob(glob.escape(out_file) + ".*"):
            if os.path.exists(path):
                shutil.move(path, os.path.join(failed, os.path.basename(path)))
        print("回答が60字未満のため記録せず、_失敗へ移しました", file=sys.stderr)
        return 7

    with open(out_file + ".meta.json", encoding="utf-8") as fp:
        meta = json.load(fp)
    model = str(meta.get("model") or "")
    is_temp = bool(meta.get("temporary"))
    if cfg.temporary_chat and not is_temp:
        print("一時チャットではないため停止します", file=sys.stderr)
        return 10

    chat = args.chat or args.stem.split("_", 1)[0]
    row = [os.path.basename(out_file), str(args.turn), chat, args.sent, args.theme, args.parent,
           "送り直し" if args.resend else "新規", "", "", time.strftime("%H:%M"),
           str(int(time.time() - started)), args.mode, model or "不明", str(is_temp)]
    with open(tsv, "a", encoding="utf-8", newline="\n") as fp:
        fp.write("\t".join(one_line(value) for value in row) + "\n")

    opts = run_python("opts.py", ["--config", args.config, "--port", str(port)], env=env,
                      stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
    with open(out_file + ".opts", "w", encoding="utf-8", newline="\n") as fp:
        fp.write(opts.stdout if opts.returncode == 0 and opts.stdout else "フォームなし\n")
    run_python("show.py", [args.config, out_file])

    # モデルの検査は sent.tsv に記録した後に行う（元の s11.sh → chain12m.sh と同じ順）。
    # 先に止めると回答ファイルだけ残り、sent.tsv に無い回答ができるため。
    if model:
        expected = cfg.model_expected
        if expected:
            ok = normalize(model) in {normalize(value) for value in expected}
            want = "・".join(expected)
        else:
            first = reference_model(tsv)
            ok = not first or first == "不明" or normalize(first) == normalize(model)
            want = "1往復目と同じ（{0}）".format(first)
        if not ok:
            print("モデルが設定値と違います。期待={0}、実測={1}".format(want, model), file=sys.stderr)
            return 12
    return 0


if __name__ == "__main__":
    sys.exit(main())
