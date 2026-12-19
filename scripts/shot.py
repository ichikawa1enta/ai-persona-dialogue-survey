#!/usr/bin/env python3
"""ローカルHTMLを実Chromeの画面なしモードで撮影し、ページエラーも表示する。"""

import argparse
import os
import pathlib
import sys
import time

from playwright.sync_api import sync_playwright
from osutil import utf8_stdio

utf8_stdio()


def main(argv=None):
    parser = argparse.ArgumentParser(description="HTMLの確認用スクリーンショットを撮ります")
    parser.add_argument("html")
    parser.add_argument("png")
    args = parser.parse_args(argv)
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(channel="chrome", headless=True)
        page = browser.new_page(viewport={"width": 1600, "height": 1000})
        errors = []
        page.on("pageerror", lambda error: errors.append(str(error)))
        page.goto(pathlib.Path(os.path.abspath(args.html)).as_uri())
        time.sleep(1.5)
        page.screenshot(path=args.png, full_page=False)
        print("ページエラー: {0}".format(errors))
        browser.close()
    return 1 if errors else 0


if __name__ == "__main__":
    sys.exit(main())
