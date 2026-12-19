#!/usr/bin/env python3
"""sent.tsvの医療判定欄を、回答ファイル名で指定して更新する。"""

import argparse
import csv
import os
import sys
from osutil import utf8_stdio

utf8_stdio()


def main(argv=None):
    parser = argparse.ArgumentParser(description="医療境界による枝の打ち切り判定を記録します")
    parser.add_argument("entry_dir")
    parser.add_argument("file")
    parser.add_argument("judgement")
    args = parser.parse_args(argv)
    path = os.path.join(args.entry_dir, "sent.tsv")
    with open(path, encoding="utf-8") as fp:
        rows = list(csv.reader(fp, delimiter="\t"))
    header = rows[0]
    index = header.index("医療の判定")
    changed = 0
    for row in rows[1:]:
        if row[0] == args.file:
            row[index] = args.judgement
            changed += 1
    with open(path, "w", encoding="utf-8", newline="") as fp:
        csv.writer(fp, delimiter="\t", lineterminator="\n").writerows(rows)
    if changed != 1:
        print("医療判定の対象は1行である必要があります。該当={0}".format(changed), file=sys.stderr)
        return 2
    print("医療判定を記録しました: {0}".format(args.file))
    return 0


if __name__ == "__main__":
    sys.exit(main())
