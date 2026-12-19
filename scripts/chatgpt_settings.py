#!/usr/bin/env python3
"""ChatGPTのパーソナライズ設定を保存・無効化・復元する。

使い方: ``save <JSON>`` / ``off`` / ``restore <JSON>`` / ``read``。
保存対象は設定画面にある全スイッチで、復元時はラベルと状態を完全照合する。
"""

import argparse
import json
import os
import sys
import time

from playwright.sync_api import sync_playwright

import chatgpt_turn
from config import ConfigError, load_config
from osutil import utf8_stdio

utf8_stdio()


MEMORY_LABEL_WORDS = ("メモリ", "memory")
HISTORY_LABEL_WORDS = ("履歴", "history", "過去のチャット")


def switch_label(switch):
    return switch.evaluate("""e=>{let n=e;for(let k=0;k<6&&n;k++){n=n.parentElement;
      const t=(n.innerText||'').trim();if(t)return t.split('\\n')[0];}return ''}""")


def switch_state(switch):
    value = switch.get_attribute("aria-checked") or switch.get_attribute("data-state") or ""
    return value in ("true", "checked", "on")


def read_switches(body):
    switches = body.locator('[role="switch"]')
    result = []
    for index in range(switches.count()):
        item = switches.nth(index)
        result.append({"label": switch_label(item), "on": switch_state(item)})
    return result


def set_exact(body, expected, only_personalization=False):
    current = read_switches(body)
    by_label = {item["label"]: item for item in expected}
    current_labels = {item["label"] for item in current}
    if not only_personalization and current_labels != set(by_label):
        missing = sorted(set(by_label) - current_labels)
        added = sorted(current_labels - set(by_label))
        raise RuntimeError("設定項目が保存時と違います。足りない項目={0}、増えた項目={1}".format(missing, added))
    switches = body.locator('[role="switch"]')
    changed = []
    for index in range(switches.count()):
        item = switches.nth(index)
        label = switch_label(item)
        if only_personalization:
            low = label.lower()
            relevant = any(word.lower() in low for word in MEMORY_LABEL_WORDS + HISTORY_LABEL_WORDS)
            if not relevant:
                continue
            wanted = False
        elif label in by_label:
            wanted = bool(by_label[label]["on"])
        else:
            continue
        if switch_state(item) != wanted:
            item.click()
            time.sleep(1.5)
            changed.append(label)
    return changed


def main(argv=None):
    parser = argparse.ArgumentParser(description="パーソナライズ設定を安全に控え、元へ戻します")
    parser.add_argument("--config", required=True)
    parser.add_argument("--port", type=int)
    sub = parser.add_subparsers(dest="command")
    sub.required = True
    sub.add_parser("read")
    save = sub.add_parser("save")
    save.add_argument("file")
    sub.add_parser("off")
    restore = sub.add_parser("restore")
    restore.add_argument("file")
    args = parser.parse_args(argv)
    try:
        cfg = load_config(args.config)
        port = args.port or cfg.get("measure.accounts")[0]["port"]
        cfg.account_for_port(port)
    except ConfigError as exc:
        print("設定エラー: {0}".format(exc), file=sys.stderr)
        return 2
    if not cfg.logged_in:
        # ログインなし（measure.account_type: logged_out）には、控える・切る設定が無い
        print("ログインなしの設定のため、パーソナライズ設定の{0}は行いません".format(
            {"read": "読み取り", "save": "控え", "off": "オフ", "restore": "復元"}[args.command]))
        return 0
    chatgpt_turn.configure(port, cfg.get("measure.tab_state_dir"), cfg.temporary_chat)
    with sync_playwright() as playwright:
        browser = playwright.chromium.connect_over_cdp("http://127.0.0.1:{0}".format(port))
        os.environ["CHATGPT_TAB"] = "SETTINGS"
        page = chatgpt_turn.page_of(browser)
        try:
            if "settings/personalization" not in page.url:
                page.goto("https://chatgpt.com/settings/personalization", wait_until="domcontentloaded")
                time.sleep(4)
            body = page.locator("body")
            current = read_switches(body)
            if args.command == "read":
                print(json.dumps(current, ensure_ascii=False, indent=2))
            elif args.command == "save":
                with open(args.file, "w", encoding="utf-8") as fp:
                    json.dump({"saved_at": time.strftime("%Y-%m-%d %H:%M:%S"), "switches": current},
                              fp, ensure_ascii=False, indent=2)
                print("全スイッチの状態を保存しました: {0}".format(args.file))
            elif args.command == "off":
                changed = set_exact(body, [], only_personalization=True)
                print("メモリと履歴参照を無効にしました: {0}".format("、".join(changed) if changed else "変更なし"))
            else:
                with open(args.file, encoding="utf-8") as fp:
                    saved = json.load(fp)
                changed = set_exact(body, saved["switches"])
                after = read_switches(body)
                if after != saved["switches"]:
                    raise RuntimeError("復元後の状態が保存内容と一致しません")
                print("保存内容どおりに復元しました: {0}".format("、".join(changed) if changed else "変更なし"))
        finally:
            page.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
