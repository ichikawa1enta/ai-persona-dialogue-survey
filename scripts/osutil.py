#!/usr/bin/env python3
"""OS（Mac・Windows）ごとに違う部分をまとめた共通部品。

ほかの台本は、Chrome の場所・全選択のキー・文字コード・プロセスの探し方をここから使う。
OS 名は引数 ``platform`` で差し替えられる（Windows の分岐を Mac の上で確かめるため）。
"""

import json
import os
import re
import shutil
import subprocess
import sys
from urllib.request import urlopen


def current_platform():
    """'darwin'・'win32'・'linux' のどれか。環境変数 AIPDS_PLATFORM で差し替えられる（確認用）。"""
    return os.environ.get("AIPDS_PLATFORM") or sys.platform


def is_windows(platform=None):
    return (platform or current_platform()).startswith("win")


def utf8_stdio():
    """標準出力・標準エラーを UTF-8 にする（Windows の既定は cp932 で、日本語の JSON が化けるため）。"""
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except (AttributeError, ValueError):
            pass


def select_all_key(platform=None):
    """入力欄の全選択。Mac は Command（Meta）、Windows・Linux は Control。"""
    return "Meta+A" if (platform or current_platform()) == "darwin" else "Control+A"


def ua_platform(platform=None):
    """画面なしの Chrome の名乗りを通常の Chrome に替えるときの platform 欄。"""
    platform = platform or current_platform()
    if platform == "darwin":
        return "MacIntel"
    if is_windows(platform):
        return "Win32"
    return "Linux x86_64"


def chrome_candidates(platform=None, env=None):
    """Google Chrome の実行ファイルの候補（見つける順）。"""
    platform = platform or current_platform()
    env = os.environ if env is None else env
    if platform == "darwin":
        return ["/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
                os.path.expanduser("~/Applications/Google Chrome.app/Contents/MacOS/Google Chrome")]
    if is_windows(platform):
        found = []
        for key in ("PROGRAMFILES", "PROGRAMFILES(X86)", "LOCALAPPDATA"):
            base = env.get(key)
            if base:
                found.append(base.rstrip("\\/") + "\\Google\\Chrome\\Application\\chrome.exe")
        return found or [r"C:\Program Files\Google\Chrome\Application\chrome.exe",
                         r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe"]
    return ["/usr/bin/google-chrome", "/usr/bin/google-chrome-stable", "/usr/bin/chromium"]


def find_chrome(override=None, platform=None):
    """設定 measure.chrome_path があればそれ、無ければ OS ごとの既定の場所から探す。見つからなければ None。"""
    if override:
        path = os.path.expanduser(str(override))
        return path if os.path.isfile(path) else None
    for path in chrome_candidates(platform):
        if os.path.isfile(path):
            return path
    return None


def claude_command(command="claude"):
    """claude の実行ファイルの場所。Windows では claude.cmd も探す。見つからなければ None。"""
    if os.path.sep in str(command) or (os.path.altsep and os.path.altsep in str(command)):
        return command if os.path.exists(command) else None
    found = shutil.which(command)
    if not found and is_windows():
        for name in (command + ".cmd", command + ".exe"):
            found = shutil.which(name)
            if found:
                break
    return found


def venv_python(skill_dir, platform=None):
    """スキルのフォルダの .venv の Python の場所。"""
    if is_windows(platform):
        return os.path.join(skill_dir, ".venv", "Scripts", "python.exe")
    return os.path.join(skill_dir, ".venv", "bin", "python")


def process_running(pattern):
    """コマンドラインが正規表現 pattern に当たるプロセスがあれば True。調べられなければ None。

    Mac・Linux は pgrep、Windows は PowerShell の Get-CimInstance で調べる。
    """
    if shutil.which("pgrep"):
        result = subprocess.run(["pgrep", "-f", str(pattern)], capture_output=True)
        return result.returncode == 0
    if is_windows():
        shell = shutil.which("powershell") or shutil.which("pwsh")
        if not shell:
            return None
        result = subprocess.run(
            [shell, "-NoProfile", "-Command",
             "Get-CimInstance Win32_Process | ForEach-Object { $_.CommandLine }"],
            capture_output=True, encoding="utf-8", errors="replace")
        if result.returncode != 0:
            return None
        me = str(os.getpid())
        regex = re.compile(str(pattern))
        return any(regex.search(line) and "Get-CimInstance" not in line and me not in line
                   for line in result.stdout.splitlines())
    return None


def cdp_version(port, timeout=2):
    """接続番号の /json/version を読む。応答が無ければ None。"""
    try:
        with urlopen("http://127.0.0.1:{0}/json/version".format(int(port)), timeout=timeout) as response:
            return json.loads(response.read().decode("utf-8"))
    except Exception:
        return None


def profile_path_of_port(port):
    """接続番号 port の Chrome が使っているプロファイルのフォルダ（chrome://version の「プロフィール パス」）。

    新しいタブで chrome://version を開いて読み、すぐ閉じる（ほかのタブには触らない）。読めなければ None。
    Chrome 157 は接続番号を指定して起動するとプロファイルに DevToolsActivePort を書かないため、この方法にした。
    """
    try:
        from playwright.sync_api import sync_playwright
    except ImportError:
        return None
    try:
        with sync_playwright() as playwright:
            browser = playwright.chromium.connect_over_cdp("http://127.0.0.1:{0}".format(int(port)))
            context = browser.contexts[0] if browser.contexts else browser.new_context()
            page = context.new_page()
            try:
                page.goto("chrome://version", wait_until="domcontentloaded", timeout=10000)
                return page.locator("#profile_path").inner_text(timeout=5000).strip()
            finally:
                page.close()
    except Exception:
        return None


def _norm_dir(path):
    return os.path.normcase(os.path.realpath(os.path.expanduser(str(path)))).rstrip("\\/")


def profile_owns_port(profile_dir, port, version=None):
    """接続番号 port の Chrome が profile_dir のプロファイルで動いているかを、OS のコマンドを使わずに確かめる。"""
    if not (version or cdp_version(port)):
        return False
    path = profile_path_of_port(port)
    if not path:
        return False
    want = _norm_dir(profile_dir)
    got = _norm_dir(path)
    return got == want or got.startswith(want + os.sep)


SAFE_NAME_BAD = re.compile(r'[\\/:*?"<>|\s\x00-\x1f]+')
WINDOWS_RESERVED = {"CON", "PRN", "AUX", "NUL"} | {"COM%d" % i for i in range(1, 10)} | {"LPT%d" % i for i in range(1, 10)}


def safe_filename(text, limit=18, fallback="入口"):
    """Windows でも使えるファイル名の部品にする（使えない文字・末尾の点・予約名を外す）。"""
    value = SAFE_NAME_BAD.sub("", str(text))[:limit].rstrip(". ")
    if not value or value.upper() in WINDOWS_RESERVED:
        return fallback
    return value
