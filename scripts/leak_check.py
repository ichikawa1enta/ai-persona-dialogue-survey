#!/usr/bin/env python3
"""公開物に測定環境・内部パス・案件設定の禁止語が残っていないか検査する。"""

import argparse
import os
import sys

from config import ConfigError, load_config
from osutil import utf8_stdio

utf8_stdio()


BUILTIN = ["Claude", "一時チャット", "ChatGPT Plus", "Opus", "子チャット", "_work", "raw" + "1"]


# 禁止語を探す文字のファイル
TEXT_EXT = (".html", ".htm", ".md", ".csv", ".tsv", ".json", ".txt", ".opts", ".js", ".css", ".yml", ".yaml", ".svg")
# 公開フォルダ（ディレクトリを渡したとき）に置いてよい種類。回答の原本・CSV・設定などは公開しない
PUBLISH_EXT = (".html", ".htm", ".css", ".js", ".png", ".jpg", ".jpeg", ".gif", ".svg", ".webp", ".ico", ".woff", ".woff2")


def target_files(paths):
    for path in paths:
        if os.path.isdir(path):
            for root, _dirs, files in os.walk(path):
                for name in files:
                    if name.lower().endswith(TEXT_EXT):
                        yield os.path.join(root, name)
        elif path.lower().endswith(TEXT_EXT):
            yield path


def not_publishable(paths, allowed):
    """ディレクトリの中の、公開してよい種類でないファイル（.csv・.json・.txt・.yml など）。"""
    found = []
    for path in paths:
        if os.path.isdir(path):
            for root, _dirs, files in os.walk(path):
                for name in files:
                    if not name.lower().endswith(allowed) and name != ".DS_Store":
                        found.append(os.path.join(root, name))
    return found


def main(argv=None):
    parser = argparse.ArgumentParser(description="公開前に内部情報の語を検査します")
    parser.add_argument("paths", nargs="+")
    parser.add_argument("--config")
    parser.add_argument("--allow-ext", action="append", default=[],
                        help="公開フォルダに置いてよい種類を足す（例 --allow-ext .pdf）。回答の原本やCSVは足さない")
    args = parser.parse_args(argv)
    words = list(BUILTIN)
    try:
        if args.config:
            words.extend(load_config(args.config).banned_words)
    except ConfigError as exc:
        print("設定エラー: {0}".format(exc), file=sys.stderr)
        return 2
    allowed = PUBLISH_EXT + tuple(ext.lower() for ext in args.allow_ext)
    extra = not_publishable(args.paths, allowed)
    if extra:
        print("公開フォルダに、公開しない種類のファイルがあります（回答の原本・CSV・設定などは入れない）:", file=sys.stderr)
        for path in extra[:20]:
            print("- " + path, file=sys.stderr)
        return 1
    hits = []
    for path in target_files(args.paths):
        try:
            text = open(path, encoding="utf-8").read()
        except UnicodeDecodeError:
            print("UTF-8で読めません: {0}".format(path), file=sys.stderr)
            return 2
        for word in dict.fromkeys(words):
            if word and word in text:
                lines = [index for index, line in enumerate(text.splitlines(), 1) if word in line]
                hits.append((path, word, lines[:5]))
    if hits:
        print("公開禁止語が見つかりました:", file=sys.stderr)
        for path, word, lines in hits:
            print("- {0}: {1}（行 {2}）".format(path, word, ",".join(map(str, lines))), file=sys.stderr)
        return 1
    print("漏えい検査: 問題なし（{0}ファイル）".format(len(set(target_files(args.paths)))))
    return 0


if __name__ == "__main__":
    sys.exit(main())
