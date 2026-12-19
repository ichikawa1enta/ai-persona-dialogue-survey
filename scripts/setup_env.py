#!/usr/bin/env python3
"""スキルのフォルダの中に .venv（このスキル専用の Python の置き場）を作り、requirements.txt の部品を入れる。

使い方（スキルのフォルダで）:
  Mac:     python3 scripts/setup_env.py
  Windows: py -3 scripts\\setup_env.py   （または python scripts\\setup_env.py）
  作り直す: --recreate を付ける／入っているかだけ見る: --check

入れたあとは、台本を .venv の Python で動かす:
  Mac: .venv/bin/python scripts/doctor.py     Windows: .venv\\Scripts\\python.exe scripts\\doctor.py
Chrome は手元にインストール済みのものを使うため、playwright のブラウザのダウンロード（playwright install）はしない。
"""

import argparse
import os
import shutil
import subprocess
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from osutil import utf8_stdio, venv_python  # noqa: E402

SKILL_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
VENV_DIR = os.path.join(SKILL_DIR, ".venv")
REQUIREMENTS = os.path.join(SKILL_DIR, "requirements.txt")
CHECK_CODE = ("import importlib.metadata as m, sys\n"
              "names = {'playwright': 'playwright', 'PyYAML': 'yaml', 'janome': 'janome'}\n"
              "bad = []\n"
              "for dist, module in names.items():\n"
              "    try:\n"
              "        __import__(module)\n"
              "        print('OK', dist, m.version(dist))\n"
              "    except Exception as exc:\n"
              "        bad.append(dist)\n"
              "        print('NG', dist, type(exc).__name__)\n"
              "sys.exit(1 if bad else 0)\n")


def run(command):
    print("実行: " + " ".join('"{0}"'.format(part) if " " in part else part for part in command), flush=True)
    return subprocess.run(command).returncode


def check(python):
    if not os.path.exists(python):
        print(".venv がありません: {0}".format(python))
        return 1
    return subprocess.run([python, "-c", CHECK_CODE]).returncode


def main(argv=None):
    utf8_stdio()
    parser = argparse.ArgumentParser(description="スキル専用の .venv を作り、必要な部品を入れます")
    parser.add_argument("--recreate", action="store_true", help=".venv を消して作り直す")
    parser.add_argument("--check", action="store_true", help="入れずに、入っているかだけ確かめる")
    args = parser.parse_args(argv)
    if sys.version_info < (3, 9):
        print("Python 3.9 以上が必要です（今は {0}）。python.org から入れてください".format(sys.version.split()[0]))
        return 2
    python = venv_python(SKILL_DIR)
    if args.check:
        return check(python)
    if args.recreate and os.path.isdir(VENV_DIR):
        print("作り直すため、古い .venv を消します: {0}".format(VENV_DIR))
        shutil.rmtree(VENV_DIR)
    if not os.path.exists(python):
        code = run([sys.executable, "-m", "venv", VENV_DIR])
        if code != 0 or not os.path.exists(python):
            print(".venv を作れませんでした。Windows は python.org の Python を入れ直し、Mac は `xcode-select --install` を試してください")
            return 3
    if run([python, "-m", "pip", "install", "--upgrade", "pip"]) != 0:
        print("pip の更新に失敗しました（ネットワークを確かめてください）。続けて部品を入れます")
    if run([python, "-m", "pip", "install", "-r", REQUIREMENTS]) != 0:
        print("部品を入れられませんでした。ネットワークと、社内のプロキシ設定を確かめてください")
        return 4
    code = check(python)
    if code == 0:
        print("準備ができました。次に、点検の台本で Chrome・claude・設定を確かめます:")
        print("  " + python + " " + os.path.join("scripts", "doctor.py"))
    return code


if __name__ == "__main__":
    sys.exit(main())
