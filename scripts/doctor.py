#!/usr/bin/env python3
"""足りないものを調べて、直し方を日本語で出す（Python の版・部品・Chrome の場所・claude・接続番号）。

使い方（スキルのフォルダで）:
  Mac:     .venv/bin/python scripts/doctor.py [--config <案件の survey_config.yml>]
  Windows: .venv\\Scripts\\python.exe scripts\\doctor.py [--config <案件の survey_config.yml>]
終了コード: 0=必須の項目がそろっている／1=直すものがある
"""

import argparse
import locale
import os
import subprocess
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from osutil import (cdp_version, claude_command, current_platform, find_chrome,  # noqa: E402
                    profile_owns_port, utf8_stdio, venv_python)

SKILL_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RESULTS = []


def report(level, item, detail, fix=""):
    """level: OK／要対応（必須が足りない）／任意（無くても動く）／注意"""
    RESULTS.append(level)
    print("[{0}] {1}: {2}".format(level, item, detail))
    if fix and level != "OK":
        print("    直し方: " + fix)


def check_python():
    version = sys.version.split()[0]
    if sys.version_info < (3, 9):
        report("要対応", "Python", version, "Python 3.9 以上を入れてください（Windows は python.org の配布物。インストール時に「Add python.exe to PATH」に印を付ける）")
    else:
        report("OK", "Python", version)
    venv = venv_python(SKILL_DIR)
    inside = os.path.normcase(os.path.realpath(sys.executable)) == os.path.normcase(os.path.realpath(venv)) or \
        os.path.normcase(os.path.realpath(sys.prefix)) == os.path.normcase(os.path.realpath(os.path.join(SKILL_DIR, ".venv")))
    if inside:
        report("OK", ".venv", "スキル専用の Python で動いています")
    elif os.path.exists(venv):
        report("注意", ".venv", "ありますが、今はほかの Python で動いています（{0}）".format(sys.executable),
               "台本は {0} で動かしてください".format(venv))
    else:
        report("要対応", ".venv", "まだありません", "スキルのフォルダで `python scripts/setup_env.py`（Mac は python3）を実行してください")


def check_modules():
    for module, dist, required in (("playwright", "playwright", True), ("yaml", "PyYAML", True), ("janome", "janome", False)):
        try:
            __import__(module)
            report("OK", "部品 " + dist, "入っています")
        except ImportError:
            report("要対応" if required else "任意", "部品 " + dist,
                   "入っていません" + ("" if required else "（ワードクラウドの形態素解析だけに使う。無ければ漢字・片仮名の方式で作れる）"),
                   "`python scripts/setup_env.py` を実行し、.venv の Python で動かしてください")


def check_chrome(cfg):
    override = cfg.get("measure.chrome_path") if cfg else None
    path = find_chrome(override)
    if path:
        report("OK", "Google Chrome", path)
    else:
        report("要対応", "Google Chrome", "見つかりません" + ("（設定 measure.chrome_path: {0}）".format(override) if override else ""),
               "Chrome を入れるか、設定 measure.chrome_path に chrome の実行ファイルの場所を書いてください")


def check_claude(cfg):
    command = "claude"
    if cfg:
        value = cfg.get("question_writer.command", "claude")
        command = value[0] if isinstance(value, list) else str(value).split()[0]
    path = claude_command(command)
    if not path:
        report("要対応", "Claude Code（claude）", "見つかりません",
               "Claude Code を入れ、ターミナルで `claude` を一度起動してログインしてください（質問の作成に `claude -p` を使う）")
        return
    try:
        result = subprocess.run([path, "--version"], capture_output=True, encoding="utf-8", errors="replace", timeout=30)
        version = (result.stdout or result.stderr).strip().splitlines()[0] if (result.stdout or result.stderr) else "版を読めず"
        report("OK", "Claude Code（claude）", "{0}（{1}）".format(path, version))
    except Exception as exc:
        report("注意", "Claude Code（claude）", "{0} はあるが起動を確かめられません: {1}".format(path, exc))


def check_ports(cfg):
    for account in cfg.get("measure.accounts"):
        port = int(account["port"])
        profile = str(account["profile_dir"])
        if not os.path.isabs(os.path.expanduser(profile)):
            profile = os.path.join(cfg.base_dir, profile)
        version = cdp_version(port)
        if not version:
            report("注意", "接続番号 {0}".format(port), "Chrome が動いていません",
                   "`python scripts/chrome.py --config <設定> --port {0}` で起動してください".format(port))
            continue
        if profile_owns_port(profile, port, version):
            mode = "画面なし" if "Headless" in str(version.get("User-Agent", "")) else "画面あり"
            report("OK", "接続番号 {0}".format(port), "このプロファイルの Chrome（{0}）".format(mode))
        else:
            report("要対応", "接続番号 {0}".format(port), "別のプロファイルか別のプログラムが使っています",
                   "設定 measure.accounts の port を空いている番号に変えてください（その Chrome は終了させない）")


def main(argv=None):
    utf8_stdio()
    parser = argparse.ArgumentParser(description="足りないものを調べて直し方を出します")
    parser.add_argument("--config", help="案件の survey_config.yml（あれば Chrome の場所・claude・接続番号も見る）")
    args = parser.parse_args(argv)
    print("OS: {0}／文字コードの既定: {1}（台本は UTF-8 で読み書きする）".format(current_platform(), locale.getpreferredencoding(False)))
    check_python()
    check_modules()
    cfg = None
    if args.config:
        try:
            from config import ConfigError, load_config
            cfg = load_config(args.config)
            report("OK", "設定", "{0}（使い方 {1}・枝の作り方 {2}・一時チャット {3}）".format(
                cfg.path, cfg.account_type, cfg.branch_method, "使う" if cfg.temporary_chat else "使わない"))
        except Exception as exc:
            report("要対応", "設定", str(exc), "README の「設定を作る」を見て直してください")
            cfg = None
    check_chrome(cfg)
    check_claude(cfg)
    if cfg:
        check_ports(cfg)
    need = RESULTS.count("要対応")
    print("結果: " + ("必須の項目はそろっています" if need == 0 else "直すものが {0} 件あります".format(need)))
    return 1 if need else 0


if __name__ == "__main__":
    sys.exit(main())
