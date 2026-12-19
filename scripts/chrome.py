#!/usr/bin/env python3
"""調査専用の Chrome を、原則として画面なしで起動する（Mac・Windows）。

使い方:
  chrome.py --profile <プロファイルのフォルダ> --port <接続番号> [--chrome <chrome の場所>] [--headed]
  chrome.py --config survey_config.yml [--port <接続番号>] [--headed]   # 設定の measure.accounts から読む

- 同じ接続番号を別のプロファイル（別の作業の Chrome）が使っていれば、終了させずに止まる（終了コード5）。
  持ち主は、Chrome がプロファイルのフォルダに書く DevToolsActivePort と /json/version の識別子で確かめる。
- 画面ありは、利用者の承認後に環境変数 CHROME_HEADED=1 を付けたときだけ（ログインやロボット確認のため）。
終了コード: 0=使える／2=引数の誤り／4=画面ありの承認が無い／5=接続番号が別のプロファイル・画面ありで使用中／
  6=Chrome が見つからない・応答しない
"""

import argparse
import os
import subprocess
import sys
import time

from osutil import cdp_version, find_chrome, is_windows, profile_owns_port, utf8_stdio


def resolve(args):
    profile, port, chrome = args.profile, args.port, args.chrome
    if args.config:
        from config import ConfigError, load_config
        try:
            cfg = load_config(args.config)
            account = cfg.account_for_port(port) if port else cfg.get("measure.accounts")[0]
        except ConfigError as exc:
            print("設定エラー: {0}".format(exc), file=sys.stderr)
            raise SystemExit(2)
        port = port or int(account["port"])
        profile = profile or account["profile_dir"]
        if not os.path.isabs(os.path.expanduser(str(profile))):
            profile = os.path.join(cfg.base_dir, str(profile))
        chrome = chrome or cfg.get("measure.chrome_path")
    if not profile or not port:
        print("--profile と --port（または --config）を指定してください", file=sys.stderr)
        raise SystemExit(2)
    return os.path.abspath(os.path.expanduser(str(profile))), int(port), chrome


def main(argv=None):
    utf8_stdio()
    parser = argparse.ArgumentParser(description="調査専用の Chrome を画面なしで起動します")
    parser.add_argument("--config")
    parser.add_argument("--profile")
    parser.add_argument("--port", type=int)
    parser.add_argument("--chrome", help="Chrome の実行ファイル（省略すると OS ごとの既定の場所を探す）")
    parser.add_argument("--headed", action="store_true")
    args = parser.parse_args(argv)
    profile, port, chrome_override = resolve(args)

    if args.headed and os.environ.get("CHROME_HEADED") != "1":
        print("--headed は、利用者の承認後に CHROME_HEADED=1 を付けたときだけ使えます", file=sys.stderr)
        return 4
    if args.headed:
        print("警告: 画面ありの Chrome は前面に出て、キーボードやマウスの操作を奪うことがあります。"
              "ログインが済んだら Chrome を終了し、画面なしで起動し直してください。", file=sys.stderr)

    version = cdp_version(port)
    if version:
        if not profile_owns_port(profile, port, version):
            print("接続番号 {0} は別のプロファイルか別のプログラムが使っています。終了はさせません。"
                  "別の接続番号を設定してください".format(port), file=sys.stderr)
            return 5
        headless = "Headless" in str(version.get("User-Agent", ""))
        if not args.headed and not headless:
            print("同じプロファイルの画面ありの Chrome が接続番号 {0} を使っています。"
                  "その Chrome を終了してから、もう一度実行してください".format(port), file=sys.stderr)
            return 5
        if args.headed and headless:
            print("同じプロファイルの画面なしの Chrome が接続番号 {0} を使っています。"
                  "画面ありで開くには、先にその Chrome を終了してください".format(port), file=sys.stderr)
            return 5
        print("既存の調査用 Chrome を使います（接続番号 {0}）".format(port))
        return 0

    chrome = find_chrome(chrome_override)
    if not chrome:
        print("Google Chrome が見つかりません。インストールするか、設定 measure.chrome_path か --chrome で場所を指定してください",
              file=sys.stderr)
        return 6
    os.makedirs(profile, exist_ok=True)
    command = [chrome, "--user-data-dir=" + profile, "--remote-debugging-port={0}".format(port),
               "--remote-debugging-address=127.0.0.1", "--no-first-run", "--no-default-browser-check"]
    if not args.headed:
        command.insert(1, "--headless=new")
    command.append("about:blank")
    kwargs = {"stdout": subprocess.DEVNULL, "stderr": subprocess.DEVNULL, "stdin": subprocess.DEVNULL}
    if is_windows():
        kwargs["creationflags"] = getattr(subprocess, "DETACHED_PROCESS", 0) | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
    else:
        kwargs["start_new_session"] = True
    subprocess.Popen(command, **kwargs)
    for _ in range(20):
        time.sleep(1)
        if cdp_version(port) and profile_owns_port(profile, port):
            print("調査用 Chrome の準備ができました（接続番号 {0}・{1}）".format(port, "画面あり" if args.headed else "画面なし"))
            return 0
    print("Chrome の応答（接続番号 {0}）を確認できません".format(port), file=sys.stderr)
    return 6


if __name__ == "__main__":
    sys.exit(main())
