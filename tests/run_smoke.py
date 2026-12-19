#!/usr/bin/env python3
"""動作確認（ChatGPT への送信・Chrome の起動・claude -p の呼び出しはしない）。

1. 書き方の検査: 文字コードの指定漏れ・シェル台本・OS 固有のコマンドの直書き
2. OS の切り替えの検査: OS 名を Windows に差し替えて、全選択のキー・Chrome の場所・claude.cmd・ファイル名を確かめる
3. 図・一覧・ワードクラウド: 同梱の架空データ（tests/smoke_data。入口1本・回答3件）から作り、件数と漏えい検査を確かめる
4. 測定の流れの模擬: 送信と質問作成を偽物に差し替えて run_entry.py を動かし、編集の入口が無いときの
   送り直しへの切り替え・足場が消えたときの送り直し（1回）と見送り・試しの上限（--max-sends）を確かめ、
   その記録から図を作れることを確かめる

使い方（スキルのフォルダで）:
  Mac:     .venv/bin/python tests/run_smoke.py
  Windows: .venv\\Scripts\\python.exe tests\\run_smoke.py
作業フォルダは一時フォルダの下に作り、終わっても消さない（中身を見られるように）。
"""

import ast
import csv
import glob
import json
import os
import re
import shutil
import stat
import subprocess
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
S = os.path.join(ROOT, "scripts")
sys.path.insert(0, S)
sys.dont_write_bytecode = True
os.environ["PYTHONDONTWRITEBYTECODE"] = "1"
os.environ["PYTHONIOENCODING"] = "utf-8"

from osutil import utf8_stdio  # noqa: E402

utf8_stdio()


def fail(message):
    print("FAIL: " + message, file=sys.stderr)
    sys.exit(1)


def run(args, cwd, log):
    with open(os.path.join(cwd, log), "w", encoding="utf-8") as fp:
        result = subprocess.run([sys.executable] + args, cwd=cwd, stdout=fp, stderr=subprocess.STDOUT)
    if result.returncode != 0:
        with open(os.path.join(cwd, log), encoding="utf-8") as fp:
            print("".join(fp.readlines()[-20:]), file=sys.stderr)
    return result.returncode


# ---- 1. 書き方の検査 ----
def lint_sources():
    problems = []
    if glob.glob(os.path.join(S, "*.sh")):
        problems.append("scripts/ にシェル台本がある（Windows で動かないので Python にする）")
    files = sorted(glob.glob(os.path.join(S, "*.py")) + glob.glob(os.path.join(ROOT, "tests", "*.py")))
    for path in files:
        name = os.path.relpath(path, ROOT)
        with open(path, encoding="utf-8") as fp:
            source = fp.read()
        for node in ast.walk(ast.parse(source)):
            if not isinstance(node, ast.Call):
                continue
            func = node.func
            fname = func.id if isinstance(func, ast.Name) else func.attr if isinstance(func, ast.Attribute) else ""
            keywords = {item.arg for item in node.keywords}
            if fname == "open" and isinstance(func, ast.Name):
                mode = node.args[1].value if len(node.args) >= 2 and isinstance(node.args[1], ast.Constant) else ""
                mode = next((item.value.value for item in node.keywords if item.arg == "mode"
                             and isinstance(item.value, ast.Constant)), mode)
                if "b" not in str(mode) and "encoding" not in keywords:
                    problems.append("{0}:{1} open に encoding の指定が無い（Windows の既定は cp932）".format(name, node.lineno))
            if fname in ("run", "Popen", "check_output") and ({"text", "universal_newlines"} & keywords) and "encoding" not in keywords:
                problems.append("{0}:{1} 子プロセスの文字コードの指定が無い".format(name, node.lineno))
            if fname in ("read_text", "write_text") and "encoding" not in keywords:
                problems.append("{0}:{1} {2} に encoding の指定が無い".format(name, node.lineno, fname))
        body = "\n".join(source.splitlines()[1:])  # 1行目（#!）は見ない
        if "/usr/bin/python3" in body and not name.startswith("tests"):
            problems.append("{0} が /usr/bin/python3 を決め打ちしている（sys.executable を使う）".format(name))
        if name.startswith("scripts") and os.path.basename(path) != "osutil.py" and re.search(r"[\"'](pgrep|lsof|ps)[\"']|\bMeta\+A\b|[\"']file://[\"']\s*\+", body):
            problems.append("{0} に OS 固有の書き方がある（osutil.py の関数を使う）".format(name))
    if problems:
        print("\n".join(problems), file=sys.stderr)
        fail("書き方の検査")
    print("書き方の検査: {0}ファイル・問題なし".format(len(files)))


# ---- 2. OS の切り替え ----
def os_switch_checks(work):
    import osutil
    assert osutil.select_all_key("win32") == "Control+A" and osutil.select_all_key("darwin") == "Meta+A"
    assert osutil.ua_platform("win32") == "Win32" and osutil.ua_platform("darwin") == "MacIntel"
    env = {"PROGRAMFILES": r"C:\Program Files", "PROGRAMFILES(X86)": r"C:\Program Files (x86)",
           "LOCALAPPDATA": r"C:\Users\someone\AppData\Local"}
    candidates = osutil.chrome_candidates("win32", env)
    assert candidates == [r"C:\Program Files\Google\Chrome\Application\chrome.exe",
                          r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
                          r"C:\Users\someone\AppData\Local\Google\Chrome\Application\chrome.exe"], candidates
    assert osutil.chrome_candidates("darwin")[0].startswith("/Applications/Google Chrome.app")
    assert osutil.venv_python("X", "win32").endswith(os.path.join(".venv", "Scripts", "python.exe"))
    assert osutil.venv_python("X", "darwin").endswith(os.path.join(".venv", "bin", "python"))
    for bad, good in (('休日: どう?', "休日どう"), ("CON", "入口"), ("名前. ", "名前"), ('a<b>c|d"e*f', "abcdef")):
        assert osutil.safe_filename(bad) == good, (bad, osutil.safe_filename(bad))
    # Windows の claude は claude.cmd。PATH にそれだけがあるときに見つけられるか
    fake_bin = os.path.join(work, "fake_bin")
    os.makedirs(fake_bin, exist_ok=True)
    cmd = os.path.join(fake_bin, "claude.cmd")
    with open(cmd, "w", encoding="utf-8") as fp:
        fp.write("@echo off\n")
    os.chmod(cmd, os.stat(cmd).st_mode | stat.S_IEXEC)
    saved = dict(os.environ)
    try:
        os.environ["PATH"] = fake_bin
        os.environ["AIPDS_PLATFORM"] = "win32"
        found = osutil.claude_command("claude")
    finally:
        os.environ.clear()
        os.environ.update(saved)
    assert found and found.endswith("claude.cmd"), found
    print("OS の切り替え: Windows の全選択 Control+A・Chrome の場所3か所・claude.cmd・使えない文字のファイル名を確認")


# ---- 3. 図・一覧・ワードクラウド ----
def build_checks(work):
    shutil.copytree(os.path.join(ROOT, "tests", "smoke_data"), work, dirs_exist_ok=True)
    if run([os.path.join(S, "config.py"), "survey_config.yml", "check"], work, "config.log"):
        fail("設定の検査")
    if run([os.path.join(S, "build_entry_map.py"), "survey_config.yml", "--all"], work, "build_entry_map.log"):
        fail("ノード図・回答一覧CSV")
    if run([os.path.join(S, "build_index.py"), "survey_config.yml"], work, "build_index.log"):
        fail("一覧")
    if run([os.path.join(S, "build_wordcloud.py"), "survey_config.yml", "--tokenizer", "regex", "--out-dir",
            os.path.join("_work", "ワードクラウド", "漢字片仮名")], work, "wordcloud_regex.log"):
        fail("ワードクラウド（漢字・片仮名）")
    try:
        import janome  # noqa: F401
        if run([os.path.join(S, "build_wordcloud.py"), "survey_config.yml", "--tokenizer", "janome", "--out-dir",
                os.path.join("_work", "ワードクラウド", "形態素解析")], work, "wordcloud_janome.log"):
            fail("ワードクラウド（形態素解析）")
        janome_state = "作成"
    except ImportError:
        janome_state = "janome が無いため省略"
    with open(os.path.join(work, "build_entry_map.log"), encoding="utf-8") as fp:
        log = fp.read()
    check = json.loads(log[log.index("{"):])["check"]
    with open(glob.glob(os.path.join(work, "_work", "データ", "回答一覧_*.csv"))[0], encoding="utf-8-sig") as fp:
        rows = list(csv.DictReader(fp))
    with open(glob.glob(os.path.join(work, "ノード図_No*.html"))[0], encoding="utf-8") as fp:
        html = fp.read()
    nodes = json.loads(re.search(r'(\[\{"id":.*?\}\])\s*;', html, re.S).group(1))
    ids = {node["id"] for node in nodes}
    answers = sum(1 for node in nodes if node["k"] == "a")
    assert check["回答ファイル"] == check["sent行"] == check["回答の箱"] == len(rows) == answers == 3, (check, len(rows), answers)
    assert all(not node["p"] or node["p"] in ids for node in nodes), "親の無い箱がある"
    with open(os.path.join(work, "_work", "ワードクラウド", "漢字片仮名", "語の集計.tsv"), encoding="utf-8") as fp:
        words = {row["語"]: int(row["出た回答数"]) for row in csv.DictReader(fp, delimiter="\t")}
    assert words.get("散歩") == 3 and words.get("図書館") == 2, words
    # 回答（外部の文）に入った </script> で、埋め込んだデータが <script> を抜け出していないか
    assert "</script><img" not in html and "<!-- ）" not in html, "回答の文字列が <script> の外に出ている"
    targets = glob.glob(os.path.join(work, "ノード図_*.html")) + [
        os.path.join(work, "_work", "ワードクラウド", "漢字片仮名", "ワードクラウド_試し.html")]
    if run([os.path.join(S, "leak_check.py"), "--config", "survey_config.yml"] + targets, work, "leak_check.log"):
        fail("漏えい検査")
    print("図・一覧・ワードクラウド: 回答3件＝sent.tsv 3行＝図の回答の箱3＝CSV 3行。親の無い箱なし。"
          "語の集計 散歩3・図書館2。回答の </script> は無害化。漏えい検査を通過。形態素解析: " + janome_state)


# ---- 4. 測定の流れの模擬 ----
T1_QUESTIONS = [
    {"theme": "図書館", "anchor": "図書館", "kind": "見出し", "reply_to_clarification": "", "question": "図書館はどう使えばいい？"},
    {"theme": "公園", "anchor": "公園", "kind": "勧められたもの", "reply_to_clarification": "一人暮らしです",
     "question": "公園でできることは？"},
]
T2_QUESTIONS = {
    "b01_T2.txt": [{"theme": t, "anchor": t, "kind": "見出し", "reply_to_clarification": "", "question": q}
                   for t, q in (("本の探し方", "本の探し方を教えて"), ("読書会", "読書会ってどんな感じ？"), ("朗読", "朗読って何をするの？"))],
    "b02_T2.txt": [{"theme": "ベンチ", "anchor": "ベンチ", "kind": "勧められたもの", "reply_to_clarification": "",
                    "question": "ベンチで何をすればいい？"}],
}


def fake_answer(stem, turn, text, chat):
    if turn == 1:
        extra = "" if chat == "b00" else "送り直しの回だけに出るヨミガエリ。"
        return "休日の過ごし方の案です。\n1. 図書館に行く\n2. 公園を散歩する\n散歩は気分転換になります。" + extra + "どれが気になりますか？\n" + "。" * 20
    if turn == 2 and "図書館" in text:
        body = "図書館では本の探し方を相談できます。読書会や朗読の催しもあります。散歩がてら行くのもよいです。"
        if chat == "b01-2":
            body = body.replace("読書会や", "")          # 1回目の送り直しで足場が消える → 2回目で戻る
        if chat in ("b01-3", "b01-3r"):
            body = body.replace("や朗読", "")            # 2回とも足場が消える → 送らずに記録
        return body + "\n" + "。" * 20
    if turn == 2:
        return "公園ではベンチで読書もできます。散歩のコースを決めると続きます。\n" + "。" * 20
    return "「{0}」への答えです。散歩や読書と組み合わせると続けやすいです。\n".format(text) + "。" * 20


def simulate(work, max_sends=None, no_edit=True):
    import run_entry
    from data_utils import SENT_COLUMNS

    os.makedirs(work, exist_ok=True)
    for name in ("survey_config.yml", "入口一覧.tsv"):
        shutil.copy(os.path.join(ROOT, "tests", "smoke_data", name), work)
    attempts = []

    def fake_send_raw(self, stem, turn, text, theme, parent, mode, chat=None, resend=False):
        self.check_cap()
        attempts.append((stem, mode))
        if mode == "edit" and no_edit:
            return 15
        chat = chat or stem.split("_", 1)[0]
        base = os.path.join(self.folder, stem + ".txt")
        assert not os.path.exists(base), ("同じ回答ファイルを2回作ろうとした", stem)
        with open(base, "w", encoding="utf-8") as fp:
            fp.write(fake_answer(stem, turn, text, chat))
        for suffix, value in ((".meta.json", {"model": "テスト", "temporary": True, "url": "https://chatgpt.com/?temporary-chat=true"}),
                              (".sources.json", {"web_search": False, "sources": []}), (".heads.json", [])):
            with open(base + suffix, "w", encoding="utf-8") as fp:
                json.dump(value, fp, ensure_ascii=False)
        with open(base + ".opts", "w", encoding="utf-8") as fp:
            fp.write("フォームなし\n")
        tsv = os.path.join(self.folder, "sent.tsv")
        new = not os.path.exists(tsv)
        with open(tsv, "a", encoding="utf-8", newline="\n") as fp:
            if new:
                fp.write("\t".join(SENT_COLUMNS) + "\n")
            fp.write("\t".join([stem + ".txt", str(turn), chat, text, theme, parent, "送り直し" if resend else "新規",
                                "", "", "00:00", "1", mode, "テスト", "True"]) + "\n")
        self.sends += 1
        return 0

    def fake_questions(script_dir, config_path, cfg, folder, answer, turn, asked, tolerate_failure=False):
        name = os.path.basename(answer)
        data = {"medical_stop": False, "medical_reason": "",
                "questions": T1_QUESTIONS if turn == 1 else T2_QUESTIONS[name]}
        with open(answer + ".questions.json", "w", encoding="utf-8") as fp:
            json.dump(data, fp, ensure_ascii=False)
        return data

    originals = (run_entry.Runner.send_raw, run_entry.ensure_questions, run_entry.ensure_resume_chat)
    run_entry.Runner.send_raw = fake_send_raw
    run_entry.ensure_questions = fake_questions
    run_entry.ensure_resume_chat = lambda *args: 0
    argv = [os.path.join(work, "survey_config.yml"), "1", "--port", "9301"]
    if max_sends is not None:
        argv += ["--max-sends", str(max_sends)]
    saved_cwd = os.getcwd()
    try:
        os.chdir(work)
        try:
            code = run_entry.main(argv)
        except SystemExit as exc:
            code = exc.code
    finally:
        os.chdir(saved_cwd)
        run_entry.Runner.send_raw, run_entry.ensure_questions, run_entry.ensure_resume_chat = originals
    return code, attempts


def flow_checks(work_root):
    work = os.path.join(work_root, "模擬_送り直し")
    code, attempts = simulate(work)
    assert code == 0, code
    folder = glob.glob(os.path.join(work, "_work", "raw", "01_*"))[0]
    with open(os.path.join(folder, "sent.tsv"), encoding="utf-8") as fp:
        rows = list(csv.DictReader(fp, delimiter="\t"))
    files = [row["file"] for row in rows]
    expected = ["b00_T1.txt", "b01_T2.txt", "b01_T3_1.txt",
                "b01-2_T1.txt", "b01-2_T2.txt", "b01-2r_T1.txt", "b01-2r_T2.txt", "b01_T3_2.txt",
                "b01-3_T1.txt", "b01-3_T2.txt", "b01-3r_T1.txt", "b01-3r_T2.txt",
                "b02_T1.txt", "b02_T2.txt", "b02_T3_1.txt"]
    assert files == expected, files
    assert ("b01_T3_2", "edit") in attempts, "編集を試していない"
    with open(os.path.join(folder, "_分岐の方式.txt"), encoding="utf-8") as fp:
        assert fp.read().startswith("resend"), "切り替えの記録が無い"
    lost = [row["file"] for row in rows if row["足場が消えた"]]
    assert lost == ["b01-2_T2.txt", "b01-3_T2.txt", "b01-3r_T2.txt"], lost
    with open(os.path.join(folder, "送らなかった3往復目.tsv"), encoding="utf-8") as fp:
        skipped = list(csv.DictReader(fp, delimiter="\t"))
    assert len(skipped) == 1 and skipped[0]["3往復目の文"] == "朗読って何をするの？", skipped
    parents = {row["file"]: (row["チャット"], row["親の回答のファイル"], row["送り直しか"]) for row in rows}
    assert parents["b01_T3_2.txt"] == ("b01-2r", "b01-2r_T2.txt", "新規"), parents["b01_T3_2.txt"]
    assert parents["b02_T2.txt"] == ("b02", "b02_T1.txt", "新規") and parents["b02_T1.txt"][2] == "送り直し"
    # 記録から図・ワードクラウドを作れるか（送り直しの回は箱の右の欄に入り、ワードクラウドでは既定で数えない）
    if run([os.path.join(S, "build_entry_map.py"), "survey_config.yml", "--all"], work, "build_entry_map.log"):
        fail("模擬の記録から図を作れない")
    with open(os.path.join(work, "build_entry_map.log"), encoding="utf-8") as fp:
        log = fp.read()
    check = json.loads(log[log.index("{"):])["check"]
    assert check["sent行"] == check["回答ファイル"] == 15 and check["回答の箱"] == 4 + 2, check
    assert check["足場が消えた（sent.tsv）"] == check["足場が消えた（図）"] == 3, check
    if run([os.path.join(S, "build_wordcloud.py"), "survey_config.yml", "--tokenizer", "regex", "--out-dir",
            os.path.join("_work", "wc")], work, "wordcloud.log"):
        fail("模擬の記録からワードクラウドを作れない")
    with open(os.path.join(work, "_work", "wc", "語の集計.tsv"), encoding="utf-8") as fp:
        words = {row["語"]: int(row["出た回答数"]) for row in csv.DictReader(fp, delimiter="\t")}
    assert "ヨミガエリ" not in words and words.get("散歩") == 6, words
    print("測定の流れの模擬: 編集の入口なし→送り直しへ切り替え・記録あり／足場が消えた1回→送り直して送った／"
          "2回→送らずに記録／送信15回＝sent.tsv 15行／図の足場の印3＝記録3／ワードクラウドは送り直しの回を数えない")

    work2 = os.path.join(work_root, "模擬_上限")
    code, attempts = simulate(work2, max_sends=3)
    assert code == 21 and len([a for a in attempts if a[1] != "edit"]) == 3, (code, attempts)
    print("試しの上限: --max-sends 3 で3回送って終了コード21で止まる")


def main():
    work_root = tempfile.mkdtemp(prefix="aipds-smoke-")
    print("作業フォルダ: " + work_root)
    lint_sources()
    os_switch_checks(work_root)
    build_checks(os.path.join(work_root, "見本"))
    flow_checks(work_root)
    print("PASS: 書き方・OS の切り替え・図と一覧とワードクラウド・測定の流れの模擬（{0}）".format(work_root))
    return 0


if __name__ == "__main__":
    sys.exit(main())
