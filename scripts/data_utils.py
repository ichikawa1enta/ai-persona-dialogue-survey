#!/usr/bin/env python3
"""回答ファイル・送信記録を扱う共通関数。"""

import csv
import json
import os
import re


SENT_COLUMNS = [
    "file", "往復", "チャット", "送った文", "拾ったテーマ", "親の回答のファイル",
    "送り直しか", "医療の判定", "足場が消えた", "時刻", "秒", "操作", "モデル", "一時チャット",
]


def read_tsv(path):
    with open(path, encoding="utf-8") as fp:
        return list(csv.DictReader(fp, delimiter="\t"))


def write_tsv(path, rows, fieldnames=None):
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    names = fieldnames or (list(rows[0]) if rows else [])
    with open(path, "w", encoding="utf-8", newline="") as fp:
        writer = csv.DictWriter(fp, fieldnames=names, delimiter="\t", lineterminator="\n", extrasaction="ignore")
        writer.writeheader()
        writer.writerows(rows)


def mark_sent(folder, filename, column, value):
    """sent.tsv の1行（file 欄が filename の行）の column 欄を value にする。該当が1行でなければ ValueError。"""
    path = os.path.join(folder, "sent.tsv")
    with open(path, encoding="utf-8") as fp:
        rows = list(csv.reader(fp, delimiter="\t"))
    index = rows[0].index(column)
    hits = [row for row in rows[1:] if row and row[0] == filename]
    if len(hits) != 1:
        raise ValueError("sent.tsv で {0} の行が1行ではありません（{1}行）".format(filename, len(hits)))
    hits[0][index] = value
    with open(path, "w", encoding="utf-8", newline="") as fp:
        csv.writer(fp, delimiter="\t", lineterminator="\n").writerows(rows)


def options_of(answer_path):
    path = answer_path + ".opts"
    if not os.path.exists(path):
        return []
    text = open(path, encoding="utf-8").read().strip()
    if text in ("", "フォームなし"):
        return []
    return [part.strip() for part in text.split("|") if part.strip()]


def answer_body(answer_path):
    """選択肢フォームの文言と読み上げ用ラベルを除いた回答本文。"""
    text = open(answer_path, encoding="utf-8").read()
    options = set(options_of(answer_path))
    lines = []
    for line in text.splitlines():
        stripped = line.strip()
        if stripped in options or stripped == "ChatGPT:":
            continue
        lines.append(line.rstrip())
    return re.sub(r"\n{3,}", "\n\n", "\n".join(lines)).strip()


def split_sent(text):
    """送信文を（聞き返しへの返答、質問）に分ける。"""
    pos = text.find("。")
    if pos >= 0 and text[pos + 1:].strip():
        return text[:pos + 1], text[pos + 1:].strip()
    return "", text.strip()


def source_info(answer_path):
    path = answer_path + ".sources.json"
    if not os.path.exists(path):
        return {"web_search": False, "sources": []}
    with open(path, encoding="utf-8") as fp:
        return json.load(fp)


def find_entry_folder(raw_dir, entry, mode):
    """設定された測定方式に応じて入口フォルダを探す。"""
    if mode == "number":
        no = int(entry["No"])
        prefix = "{0:02d}_".format(no)
        matches = [name for name in os.listdir(raw_dir) if name.startswith(prefix) and os.path.isdir(os.path.join(raw_dir, name))]
    elif mode == "age":
        expected = "{0}_{1}".format(entry["年代"], entry["入口"])
        matches = [expected] if os.path.isdir(os.path.join(raw_dir, expected)) else []
    else:
        raise ValueError("未対応の測定方式です: {0}".format(mode))
    if len(matches) > 1:
        raise ValueError("入口フォルダが複数あります: {0}".format(matches))
    return os.path.join(raw_dir, matches[0]) if matches else None


def safe_json(value):
    """HTML内の script 要素へ安全に埋め込めるJSON。"""
    return (json.dumps(value, ensure_ascii=False)
            .replace("<", "\\u003c").replace(">", "\\u003e").replace("&", "\\u0026")
            .replace("\u2028", "\\u2028").replace("\u2029", "\\u2029"))
