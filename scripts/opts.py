#!/usr/bin/env python3
"""最新回答にある選択肢フォームの文言だけを表示する。"""

import argparse
import os
import sys

from playwright.sync_api import sync_playwright

import chatgpt_turn
from config import load_config
from osutil import utf8_stdio

utf8_stdio()


def main(argv=None):
    parser = argparse.ArgumentParser(description="最新回答の選択肢を取得します")
    parser.add_argument("--config", required=True)
    parser.add_argument("--port", type=int)
    args = parser.parse_args(argv)
    cfg = load_config(args.config)
    port = args.port or int(os.environ.get("CDP_PORT", cfg.get("measure.accounts")[0]["port"]))
    cfg.account_for_port(port)
    chatgpt_turn.configure(port, cfg.get("measure.tab_state_dir"), cfg.temporary_chat)
    with sync_playwright() as playwright:
        browser = playwright.chromium.connect_over_cdp("http://127.0.0.1:{0}".format(port))
        page = chatgpt_turn.page_of(browser)
        message = page.locator(chatgpt_turn.ASSIST).last
        choices = message.locator('[data-d-component=radio],[data-d-component=checkbox]').evaluate_all(
            """els=>els.map(e=>((e.innerText||'').trim()||
            (e.closest('label')||e.parentElement).innerText||'').trim())""")
        print(" | ".join(choices) if choices else "フォームなし")
    return 0


if __name__ == "__main__":
    sys.exit(main())
