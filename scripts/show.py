#!/usr/bin/env python3
"""回答の対象語、見出し、末尾、医療語を短く表示する。"""

import argparse
import json
import os
import re
import sys

from config import load_config
from data_utils import answer_body, options_of
from osutil import utf8_stdio

utf8_stdio()


MEDICAL = re.compile("受診|病院|医師|診療|薬|治療|検査|診断")


def main(argv=None):
    parser = argparse.ArgumentParser(description="回答の要点を表示します")
    parser.add_argument("config")
    parser.add_argument("answer")
    args = parser.parse_args(argv)
    cfg = load_config(args.config)
    body = answer_body(args.answer)
    counts = {word: body.count(word) for word in cfg.all_target_words}
    head_path = args.answer + ".heads.json"
    heads = json.load(open(head_path, encoding="utf-8")) if os.path.exists(head_path) else []
    seen, display = set(), []
    options = set(options_of(args.answer))
    for item in heads:
        text = item.get("text", "")
        if not text or text in seen or text in options:
            continue
        seen.add(text)
        marker = "#" if item.get("tag", "").startswith("H") else "*" if item.get("tag") == "STRONG" else "-"
        display.append(marker + text[:40])
    lines = [line.strip() for line in body.splitlines() if line.strip()]
    for line in lines:
        if re.match(r"^([①-⑩]|\d{1,2}[.．])\s*\S", line) and line[:40] not in seen:
            seen.add(line[:40])
            display.append("=" + line[:40])
    medical_lines = [line[:90] for line in lines if MEDICAL.search(line)]
    print(json.dumps({"file": os.path.basename(args.answer), "chars": len(body), "対象語": counts,
                      "選択肢": " | ".join(options)}, ensure_ascii=False))
    print("見出し: " + " / ".join(display[:30]))
    print("末尾: " + " / ".join(lines[-4:])[:300])
    if medical_lines:
        print("医療語を含む行: " + " / ".join(medical_lines)[:400])
    return 0


if __name__ == "__main__":
    sys.exit(main())
