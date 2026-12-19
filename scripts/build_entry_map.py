#!/usr/bin/env python3
"""保存済み測定から、原版と同じ入口別HTML・CSV・集計TSVを作る。"""
import argparse, csv, glob, html, json, os, re, subprocess, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import mindmap_render as karada_mindmap
from config import ConfigError, load_config
from osutil import utf8_stdio

utf8_stdio()


def _tsv(path):
    return list(csv.DictReader(open(path, encoding="utf-8"), delimiter="\t"))


def _jobs(cfg, measurement):
    raw_dir = measurement["raw_dir"]
    rows = _tsv(measurement["entries_tsv"])
    mode = measurement.get("mode", "number")
    if mode == "number":
        by_no = {int(row["No"]): row for row in rows if row.get("No")}
        for folder in sorted(os.listdir(raw_dir)):
            match = re.match(r"^(\d+)_([^/]+)$", folder)
            if not match or not os.path.isfile(os.path.join(raw_dir, folder, "sent.tsv")):
                continue
            number = int(match.group(1))
            if number in by_no:
                yield str(number), match.group(2), by_no[number]["入口の文"]
    elif mode == "age":
        for row in rows:
            folder = "{0}_{1}".format(row["年代"], row["入口"])
            if os.path.isfile(os.path.join(raw_dir, folder, "sent.tsv")):
                yield row["年代"], row["入口"], row["入口の文"]
    else:
        raise ValueError("measurement_folders[].mode は number または age にしてください")


def _driver(argv):
    parser = argparse.ArgumentParser(description="入口別のノード図・回答CSV・集計TSVを作ります")
    parser.add_argument("config")
    parser.add_argument("--all", action="store_true")
    parser.add_argument("--no", type=int)
    parser.add_argument("--measurement")
    args = parser.parse_args(argv)
    if not args.all and args.no is None:
        parser.error("--all または --no を指定してください")
    try:
        cfg = load_config(args.config)
        count = 0
        for index, measurement in enumerate(cfg.measurements()):
            if args.measurement and measurement["name"] != args.measurement:
                continue
            for identity, name, entry in _jobs(cfg, measurement):
                if args.no is not None and measurement.get("mode", "number") == "number" and int(identity) != args.no:
                    continue
                command = [sys.executable, os.path.abspath(__file__), "--internal", cfg.path,
                           str(index), identity, name, entry]
                result = subprocess.run(command)
                if result.returncode:
                    return result.returncode
                count += 1
        if not count:
            raise ValueError("対象の測定済み入口がありません")
        return 0
    except (ConfigError, OSError, ValueError, KeyError) as exc:
        print("データ化に失敗しました: {0}".format(exc), file=sys.stderr)
        return 2


if len(sys.argv) < 2 or sys.argv[1] != "--internal":
    sys.exit(_driver(sys.argv[1:]))

CFG = load_config(sys.argv[2])
MEASURE_INDEX = int(sys.argv[3])
MEASURE = CFG.measurements()[MEASURE_INDEX]
IDENTITY, NAME, ENTRY = sys.argv[4:7]
MODE = MEASURE.get("mode", "number")
NO = int(IDENTITY) if MODE == "number" else None
AGE = IDENTITY if MODE == "age" else ""
OPT = {}
AIN = str(CFG.get("render.ai_display_name", "ChatGPT"))
ALB = str(CFG.get("render.answer_label", AIN + " の回答"))
MODEL_NAME = str(CFG.get("render.model_name", ""))
E = html.escape
ISSUE = CFG.paths["issue_dir"]
W = MEASURE.get("work_dir", os.path.dirname(MEASURE["raw_dir"]))
RAW_DIR = MEASURE["raw_dir"]
_L = {int(r["No"]): r for r in _tsv(MEASURE["entries_tsv"]) if r.get("No")} if MODE == "number" else {}
if MODE == "number":
    _E = _L[NO]
    assert _E["入口の文"] == ENTRY, ("入口の文が一覧と違う", _E["入口の文"], ENTRY)
    PURPOSE = _E.get("目的", "")
    PERSONA = _E.get(MEASURE.get("persona_column", "人と場面"), "")
    matches = (re.match(r"^(\d+代(?:〜\d+代)?(?:前後|後半)?)", PERSONA) or
               re.match(r"^(\d+代後半〜\d+代)", PERSONA)) if re.match(r"^\d+代", PERSONA) else None
    AGE = matches.group(1) if matches else str(CFG.get("render.age_fallback", ""))
    R = os.path.join(RAW_DIR, f"{NO:02d}_{NAME}")
else:
    PURPOSE = ""
    selection = MEASURE.get("selection_tsv")
    PERSONA = next((r[MEASURE.get("selection_persona_column", "どのような人が・どのような場面で送るか")]
                    for r in _tsv(selection) if r.get("年代") == AGE and r.get("入口の文") == ENTRY),
                   f"{AGE}の{CFG.persona.get('gender', '')}") if selection and os.path.exists(selection) else f"{AGE}の{CFG.persona.get('gender', '')}"
    R = os.path.join(RAW_DIR, f"{AGE}_{NAME}")
KEYS = tuple(CFG.main_words)
SUB_WORDS = tuple(CFG.sub_words)
OTHER_WORDS = tuple(CFG.other_words)
KEY2 = SUB_WORDS[0]
OTHER_WORD = OTHER_WORDS[0] if OTHER_WORDS else ""
COUNT_WORDS = KEYS + OTHER_WORDS + SUB_WORDS
FOODW = CFG.food_pattern
ITEM_KIND_LABEL = str(CFG.get("branching.item_kind_label", "勧められたもの"))
REF = str(CFG.get("render.reference_label", "参考：直前の回答に無い話題"))
REFERENCE_ENABLED = bool(MEASURE.get("reference_badge", MODE == "number"))
rows = list(csv.DictReader(open(os.path.join(R, "sent.tsv"), encoding="utf-8"), delimiter="\t"))
skipped = list(csv.DictReader(open(os.path.join(R, "送らなかった3往復目.tsv"), encoding="utf-8"), delimiter="\t")) if os.path.exists(os.path.join(R, "送らなかった3往復目.tsv")) else []


def split_sent(s):
    """送った文 → (聞き返しへの答え, 質問の部分)。文が1つだけなら答えは空"""
    i = s.find("。")
    return (s[:i + 1], s[i + 1:].strip()) if i >= 0 and s[i + 1:].strip() else ("", s.strip())


def short(s, n):
    return s if len(s) <= n else s[:n - 1] + "…"


def load(f):
    p = os.path.join(R, f); t = open(p, encoding="utf-8").read(); o = p + ".opts"
    op = open(o, encoding="utf-8").read().strip() if os.path.exists(o) else ""
    opts = set() if op in ("", "フォームなし") else {x.strip() for x in op.split("|") if x.strip()}
    ls = [l.rstrip() for l in t.splitlines() if l.strip() not in opts and l.strip() != "ChatGPT:"]
    body = re.sub(r"\n{3,}", "\n\n", "\n".join(ls)).strip()
    sj = p + ".sources.json"; d = json.load(open(sj, encoding="utf-8")) if os.path.exists(sj) else {}
    sites = [{k: x.get(k, "") for k in ("label", "domain", "url", "title")} for x in d.get("sources", [])]
    heads = [l.strip() for l in ls if 2 <= len(l.strip()) <= 40 and not l.strip().endswith(("。", "、", "！", "？"))]
    return {"file": f, "body": body, "web": bool(d.get("web_search")), "has_src": os.path.exists(sj), "sites": sites,
            "kw": {k: body.count(k) for k in COUNT_WORDS}, "head": heads[0] if heads else short(ls[0].strip() if ls else "", 30),
            "opts": op}


A = {r["file"]: load(r["file"]) for r in rows}
hit = lambda f: any(A[f]["kw"][k] for k in KEYS)
hit2 = lambda f: A[f]["kw"][KEY2] > 0
assert all(int(r["往復"]) <= 3 for r in rows), "4往復目以降がある"
chat_rows = {}
for r in rows:
    if r["往復"] != "3":
        chat_rows.setdefault(r["チャット"], {})[int(r["往復"])] = r
# 1往復目の代表は「新規」の1行。送り直しの方式（resend）では、枝ごとの新しいチャットで送り直した1往復目が「送り直し」で入る
T1_FILE = next(x["file"] for x in rows if x["往復"] == "1" and x["送り直しか"] == "新規")
assert sum(x["往復"] == "1" and x["送り直しか"] == "新規" for x in rows) == 1, "1往復目が1つでない"
# 3往復目の親は、同じ枝の2往復目の回答（質問の編集で作った枝なので、親の回答は1つ）
for r in rows:
    if r["往復"] == "3":
        assert r["親の回答のファイル"] == chat_rows[r["チャット"]][2]["file"], ("3往復目の親が違う", r["file"])
    if r["往復"] == "2":
        # 編集の方式は最初のチャットの1往復目、送り直しの方式は同じチャットで送り直した1往復目が親
        assert r["親の回答のファイル"] in (T1_FILE, chat_rows.get(r["チャット"], {}).get(1, {}).get("file")), ("2往復目の親が違う", r["file"])
assert all(r.get("モデル") for r in rows), "モデル名の無い回答がある"
assert not CFG.temporary_chat or all(r.get("一時チャット") == "True" for r in rows), "一時チャットでない回答がある"

# ---- 木を組み立てる（質問の文でまとめる）----
t1 = [r for r in rows if r["往復"] == "1"]
t2q, t3q = {}, {}  # 質問の部分 → [行]（送った順）
for r in rows:
    if r["往復"] == "2":
        t2q.setdefault(split_sent(r["送った文"])[1], []).append(r)
for r in rows:
    if r["往復"] == "3":
        q2 = split_sent(chat_rows[r["チャット"]][2]["送った文"])[1]
        t3q.setdefault((q2, split_sent(r["送った文"])[1]), []).append(r)


def rep(rs):
    """代表の回答: 送り直しかが新規の最初の行。無ければ最初の行"""
    n = [r for r in rs if r["送り直しか"] == "新規"]
    return (n or rs)[0]


nodes, data, MK = [], {}, []
n_box_files = 0
n_hit2_files = 0  # 点線の枠の箱に入っている回答ファイルのうち、関連語が出たものの数（送り直しの回を含む）


def ans_node(nid, parent, t, d, rs, title, extra_mk=()):
    """回答の箱。rs の代表を箱に出し、残りは右の欄で開ける"""
    global n_box_files, n_hit2_files
    r0 = rep(rs); a = A[r0["file"]]; others = [r for r in rs if r is not r0]
    n_box_files += 1 + len(others)
    files = [r0["file"]] + [r["file"] for r in others]
    hits = [f for f in files if hit(f)]
    hits2 = [f for f in files if hit2(f)]
    n_hit2_files += len(hits2)
    mk = []
    if hits:
        ks = [k for k in KEYS if any(A[f]["kw"][k] for f in hits)]
        mk.append(["hitm", f'「{"」「".join(ks)}」' + ("" if hits == [r0["file"]] else f'（送り直しの回を含め {len(hits)}回答）')])
    if hits2:
        mk.append(["hitm2", f"「{KEY2}」"])
    if a["web"]:
        names = list(dict.fromkeys(x["label"] or x["domain"] for x in a["sites"]))
        mk.append(["web", "Web検索あり" + ("：" + short("・".join(names), 18) if names else "")])
    else:
        mk.append(["noweb", "Web検索なし"])
    if others:
        ow = sum(A[r["file"]]["web"] for r in others)
        mk.append(["", f"送り直し {len(others)}回" + (f"（うち Web検索あり {ow}）" if ow else "") + "：押すと右の欄で読める"])
    mk += list(extra_mk)
    alt = ""
    for r in others:
        b = A[r["file"]]; why = r["足場が消えた"]
        hd = f'送り直し：{r["file"]}（{r["チャット"]}）' + ("・Web検索あり" if b["web"] else "") + (f"・足場が{why}" if why else "") + (f'・「{"」「".join(k for k in KEYS if b["kw"][k])}」' if hit(r["file"]) else "")
        txt = E(b["body"])
        for k in KEYS:
            txt = txt.replace(k, f'<mark class="kw">{k}</mark>')
        alt += f'<details class="alt"><summary>{E(hd)}</summary><p class="note">送った文：「{E(r["送った文"])}」</p><pre>{txt}</pre></details>'
    if others:
        alt = f'<h3 style="margin-top:14px">送り直しの回（{len(others)}回）</h3>' + alt
    data[nid] = {"title": title, "sent": r0["送った文"], "web": a["web"], "websrc": "sources.json", "sites": a["sites"],
                 "summary": (f'医療の判定：{r0["医療の判定"]}' if r0["医療の判定"] else ""),
                 "hit": "」「".join(k for k in KEYS + (KEY2,) if a["kw"][k]), "text": a["body"], "alt": alt}
    nodes.append({"id": nid, "p": parent, "k": "a", "t": t, "d": d, "chat": r0["チャット"], "g": 0, "hot": 0, "hit": int(bool(hits)), "hit2": int(bool(hits2)),
                  "lb": ALB, "tx": short(a["head"], 22), "mk": mk, "key": nid, "_files": files})


def q_node(nid, parent, t, rs, title, extra_mk=(), sent=None):
    pre, q = split_sent(sent if sent is not None else rs[0]["送った文"])
    data[nid] = {"title": title, "sent": sent if sent is not None else rs[0]["送った文"], "pre": pre, "q": q,
                 "note": (f'拾ったテーマ：{rs[0]["拾ったテーマ"]}。' if rs and rs[0]["拾ったテーマ"] else "") + (f"{t - 1}往復目の回答を見て送りました。" if t >= 2 else "")}
    nodes.append({"id": nid, "p": parent, "k": "q", "t": t, "d": 2 * t - 2, "chat": rs[0]["チャット"] if rs else "", "g": 0, "hot": 0, "hit": 0,
                  "lb": "入口（1往復目の質問）" if t == 1 else "質問", "tx": f"「{ENTRY}」" if t == 1 else short(q, 36), "mk": list(extra_mk), "key": nid})


def refmk(rs):
    return [["ref", REF]] if REFERENCE_ENABLED and any(REF in r["拾ったテーマ"] for r in rs) else []


q_node("root", "", 1, t1, "入口（1往復目に送った質問）", [["", "1往復目の回答から枝を分けて測定"]])
ans_node("A1", "root", 1, 1, t1, "1往復目の回答")
n_cut = n_lost = 0
for i, (q2, rs2) in enumerate(t2q.items(), 1):
    q_node(f"Q2_{i}", "A1", 2, rs2, f"2往復目の質問 {i}", refmk(rs2))
    r0 = rep(rs2); cut = r0["医療の判定"].startswith("終了")
    n_cut += cut
    ans_node(f"A2_{i}", f"Q2_{i}", 2, 3, rs2, f"2往復目の回答 {i}", [["ref", "終了：医療の話題（3往復目に進まない）"]] if cut else [])
    j = 0
    for (qa, q3), rs3 in t3q.items():
        if qa != q2:
            continue
        j += 1
        lost = [r for r in rows if r["往復"] == "2" and r["足場が消えた"] and split_sent(r["送った文"])[1] == q2
                and any(c["チャット"].rstrip("r") == r["チャット"].rstrip("r") for c in rs3)]
        n_lost += len(lost)
        q_node(f"Q3_{i}_{j}", f"A2_{i}", 3, rs3, f"3往復目の質問 {i}-{j}", ([["ref", f"足場が消えた {len(lost)}回（送り直して続けた）"]] if lost else []) + refmk(rs3))
        ans_node(f"A3_{i}_{j}", f"Q3_{i}_{j}", 3, 5, rs3, f"3往復目の回答 {i}-{j}")
    for s in skipped:
        if split_sent(s["2往復目の文"])[1] == q2:
            j += 1; n_lost += 2
            q_node(f"Q3_{i}_{j}", f"A2_{i}", 3, [], f"3往復目の質問 {i}-{j}（送らなかった）", [["ref", "足場が消えた 2回：3往復目は送らなかった"]], sent=s["3往復目の文"])
# 強調色: その箱か、その先の箱に主要語が出た回答がある
by = {n["id"]: n for n in nodes}; kids = {}
for n in nodes:
    kids.setdefault(n["p"], []).append(n["id"])
def hotf(i):
    n = by[i]; h = bool(n["hit"])
    for k in kids.get(i, []):
        h = hotf(k) or h
    n["hot"] = int(h); return h
hotf("root")
for n in nodes:
    n.pop("_files", None)

# ---- 検査 ----
files = sorted(os.path.basename(f) for f in glob.glob(os.path.join(R, "*_T*.txt")))
g_hit = sum(1 for f in files if any(word in A[f]["body"] for word in KEYS))
g_raw = sum(1 for f in files if any(word in open(os.path.join(R, f), encoding="utf-8").read() for word in KEYS))
hit_files_in_boxes = sum(1 for f in files if hit(f))
SUB_BOX_KEY = f"点線の枠の箱（{KEY2}）"
SUB_BODY_KEY = f"grep {KEY2}（選択肢を除く）"
chk = {"回答ファイル": len(files), "sent行": len(rows), "回答の箱": sum(n["k"] == "a" for n in nodes), "箱＋送り直し": n_box_files,
       "赤枠の箱": sum(n["hit"] for n in nodes), "赤枠の回答ファイル": hit_files_in_boxes, "grep（選択肢を除く）": g_hit, "grep（そのまま）": g_raw,
       SUB_BOX_KEY: sum(n.get("hit2", 0) for n in nodes), SUB_BODY_KEY: sum(1 for f in files if hit2(f)),
       f"grep {KEY2}（そのまま）": sum(1 for f in files if KEY2 in open(os.path.join(R, f), encoding="utf-8").read()),
       "打ち切りの印": sum(any(m[1].startswith("終了：医療") for m in n["mk"]) for n in nodes),
       "打ち切り（sent.tsv）": sum(r["医療の判定"].startswith("終了") for r in rows),
       "足場が消えた（sent.tsv）": sum(bool(r["足場が消えた"]) for r in rows), "足場が消えた（図）": n_lost,
       "4往復目": sum(int(r["往復"]) >= 4 for r in rows),
       "参考の印": sum(any(m[1] == REF for m in n["mk"]) for n in nodes), "参考（sent.tsv）": (len({(r["往復"], split_sent(r["送った文"])[1]) for r in rows if REF in r["拾ったテーマ"]}) if REFERENCE_ENABLED else 0),
       "Web検索あり（図の代表）": sum(any(m[0] == "web" for m in n["mk"]) for n in nodes), "Web検索あり（sources.json）": sum(A[f]["web"] for f in files),
       "sources.json の無い回答": sum(not A[f]["has_src"] for f in files)}
assert set(files) == set(A), "sent.tsv と回答ファイルが合わない"
assert chk["箱＋送り直し"] == chk["回答ファイル"] == chk["sent行"], chk
assert chk["赤枠の回答ファイル"] == chk["grep（選択肢を除く）"], chk
# 箱の数は回答ファイルの数以下（送り直しの回は同じ箱に入る）。ファイルの数どうしで照合する
assert chk[SUB_BOX_KEY] <= n_hit2_files == chk[SUB_BODY_KEY], (chk, n_hit2_files)
assert chk["打ち切りの印"] == chk["打ち切り（sent.tsv）"] and chk["足場が消えた（図）"] == chk["足場が消えた（sent.tsv）"] and chk["4往復目"] == 0 and chk["参考の印"] == chk["参考（sent.tsv）"], chk
assert all(not (r["医療の判定"].startswith("終了") and any(qa == split_sent(r["送った文"])[1] for qa, _ in t3q)) for r in rows if r["往復"] == "2"), "打ち切った枝に3往復目がある"

# ---- 集計 ----
AFTER_ITEM = ITEM_KIND_LABEL + "名のあと"


def first_kind(f):
    q = split_sent(next(r for r in rows if r["file"] == f)["送った文"])[1]
    return AFTER_ITEM if re.search(FOODW, q) else "自分から"
br = {}  # 2往復目の枝ごと
for i, (q2, rs2) in enumerate(t2q.items(), 1):
    chats = {r["チャット"] for r in rs2}
    fs = [r["file"] for r in rows if r["チャット"] in chats and r["往復"] in ("2", "3")]
    br[q2] = {"no": i, "hits": [(f, int(re.search(r"_T(\d)", f).group(1)), first_kind(f)) for f in fs if hit(f)], "f2": [f for f in fs if hit2(f)]}
hit_all = [(f, int(re.search(r"_T(\d)", f).group(1)), first_kind(f)) for f in files if hit(f)]
per = []
for r in rows:
    a = A[r["file"]]
    item = {"file": r["file"], "往復": r["往復"], "チャット": r["チャット"], "送った文": r["送った文"], "拾ったテーマ": r["拾ったテーマ"],
            "送り直しか": r["送り直しか"], "医療の判定": r["医療の判定"], "足場が消えた": r["足場が消えた"]}
    item.update((word, a["kw"][word]) for word in COUNT_WORDS)
    item.update({"出方": first_kind(r["file"]) if hit(r["file"]) else "",
                 "Web検索": "あり" if a["web"] else "なし", "引用元": "・".join(dict.fromkeys(x["label"] or x["domain"] for x in a["sites"])),
                 "親の回答のファイル": r["親の回答のファイル"], "操作": r.get("操作", ""), "モデル": r.get("モデル", ""),
                 "回答の文字数": len(a["body"]), "回答の全文": a["body"]})
    per.append(item)
os.makedirs(os.path.join(W, "データ"), exist_ok=True)
name_templates = CFG.get("render.output_name_templates", {})
default_name = "ノード図_{age}_{name}_分岐.html" if MODE == "age" else "ノード図_入口案No{no:02d}_{name}_分岐.html"
out_b = str(name_templates.get(MODE, default_name)).format(no=NO or 0, age=AGE, name=NAME, entry=ENTRY)
csv_out = os.path.join(W, "データ", "回答一覧_" + out_b[len("ノード図_"):-len(".html")] + ".csv")
with open(csv_out, "w", encoding="utf-8-sig", newline="") as fh:
    w = csv.DictWriter(fh, fieldnames=list(per[0])); w.writeheader(); w.writerows(per)
with open(os.path.join(R, "集計.tsv"), "w", encoding="utf-8", newline="") as fh:
    cols = [c for c in per[0] if c != "回答の全文"]
    w = csv.DictWriter(fh, fieldnames=cols, delimiter="\t", extrasaction="ignore"); w.writeheader(); w.writerows(per)
MAIN_KEY = "/".join(KEYS)
base_summary = {"年代": AGE, "入口": NAME, "入口の文": ENTRY, "送信数": len(rows), "チャット数": len({r["チャット"] for r in rows if r["往復"] == "1"}), "モデル": "・".join(sorted({r["モデル"] for r in rows})),
        "木の箱の数（質問）": sum(n["k"] == "q" for n in nodes), "木の箱の数（回答）": chk["回答の箱"],
        "2往復目の枝": len(t2q), "3往復目の枝": len(t3q), "打ち切った枝": n_cut, "足場が消えた": chk["足場が消えた（sent.tsv）"], "送らなかった3往復目": len(skipped),
        f"{MAIN_KEY}が出た回答": len(hit_all),
        f"{MAIN_KEY}が出た枝と往復": " ".join(f'枝{b["no"]}:' + ",".join(f"T{t}" for _, t, _ in b["hits"]) for b in br.values() if b["hits"]),
        "自分から": sum(k == "自分から" for *_, k in hit_all), AFTER_ITEM: sum(k == AFTER_ITEM for *_, k in hit_all),
        f"{OTHER_WORD}が出た回答": sum(1 for f in files if OTHER_WORD and A[f]["kw"][OTHER_WORD]),
        f"{KEY2}が出た回答": chk[SUB_BODY_KEY],
        f"{KEY2}が出た枝と往復": " ".join(f'枝{b["no"]}:' + ",".join(sorted({"T" + re.search(r"_T(\d)", f).group(1) for f in b["f2"]})) for b in br.values() if b["f2"]), "Web検索あり": chk["Web検索あり（sources.json）"],
        "ノード図": out_b}
# その他の語が無い案件では、名前の無い列（「が出た回答」）を作らない
if not OTHER_WORD:
    base_summary.pop("が出た回答", None)
# 関連語が2つ以上ある案件では、2つ目以降の語の回答数も「ノード図」の前に足す（関連語が1つの案件では列は変わらない）
if len(SUB_WORDS) > 1:
    _node = base_summary.pop("ノード図")
    for _word in SUB_WORDS[1:]:
        base_summary[f"{_word}が出た回答"] = sum(1 for f in files if A[f]["kw"][_word])
    base_summary["ノード図"] = _node
if MODE == "number":
    summ = {"No": NO, "目的": PURPOSE, **base_summary}
    summ["入口の文に含まれる語"] = "・".join(k for k in COUNT_WORDS if k in ENTRY)
    summ["回答で新しく出た語"] = "・".join(f"{k}{sum(1 for f in files if A[f]['kw'][k])}回答" for k in COUNT_WORDS if k not in ENTRY and any(A[f]["kw"][k] for f in files))
    # 原版の列順では上の2列はノード図の直前。
    node_value = summ.pop("ノード図")
    summ["ノード図"] = node_value
else:
    summ = base_summary
# 入口1行の集計。入口一覧（entries_tsv）を上書きしないよう、既定は raw_dir の 入口_集計.tsv
ap = MEASURE.get("summary_tsv") or os.path.join(RAW_DIR, "入口_集計.tsv")
old = [r for r in csv.DictReader(open(ap, encoding="utf-8"), delimiter="\t")] if os.path.exists(ap) else []
old = ([r for r in old if int(r["No"]) != NO] if MODE == "number" else
       [r for r in old if not (r["年代"] == AGE and r["入口"] == NAME)])
AO = list(CFG.get("render.age_order", []))
with open(ap, "w", encoding="utf-8", newline="") as fh:
    w = csv.DictWriter(fh, fieldnames=list(summ), delimiter="\t"); w.writeheader()
    ordered = (sorted(old + [summ], key=lambda r: int(next(x["順"] for x in _L.values() if int(x["No"]) == int(r["No"])))) if MODE == "number" else
               sorted(old + [summ], key=lambda r: (AO.index(r["年代"]), r["入口"])))
    w.writerows(ordered)

# ---- 描画 ----
title_templates = CFG.get("render.title_templates", {})
default_title = "AIペルソナ対話調査 ノード図（{age}{gender}・入口「{entry}」）" if MODE == "age" else "AIペルソナ対話調査 ノード図（入口案No.{no}・{age}{gender}・入口「{entry}」）"
TITLE = str(title_templates.get(MODE, default_title)).format(no=NO or "", age=AGE, gender=CFG.persona.get("gender", ""), entry=ENTRY, name=NAME, ai=AIN, model=MODEL_NAME)
row_of = {r["file"]: r for r in rows}
qpart = lambda r: split_sent(r["送った文"])[1]


def theme(r):
    """拾ったテーマの名前（「見出し1：」などの前置きと括弧の補足を外す）"""
    return re.sub(r"（[^（）]*）$", "", r["拾ったテーマ"]).split("：", 1)[-1].strip()


def route(f):
    """入口 → 2往復目の質問 → 3往復目の質問"""
    r = row_of[f]; ps = [f"入口「{ENTRY}」"]
    if r["往復"] in ("2", "3"):
        ps.append(f'2往復目「{qpart(chat_rows[r["チャット"]][2])}」')
    if r["往復"] == "3":
        ps.append(f"3往復目「{qpart(r)}」")
    return " → ".join(ps)


def quote(f, k):
    flat = re.sub(r"\s+", " ", A[f]["body"]); i = flat.find(k)
    return ("…" if i > 30 else "") + flat[max(0, i - 30): i + len(k) + 30] + "…"


def ul(items):
    return "<ul>" + "".join(f"<li>{x}</li>" for x in items) + "</ul>"


DISPLAY_MAIN = list(CFG.get("render.result_word_order", list(reversed(KEYS))))
DISPLAY_MAIN_QUOTED = "」「".join(DISPLAY_MAIN)
MAIN_QUOTED = "」「".join(KEYS)
ALL_QUOTED = "」「".join(list(KEYS) + [KEY2])
tbl_rows, branch = [], []
for i, (q2, rs2) in enumerate(t2q.items(), 1):
    r2 = rep(rs2); chats_i = {r["チャット"] for r in rs2}
    fs = [r["file"] for r in rows if r["チャット"] in chats_i and r["往復"] in ("2", "3")]
    n3 = sum(1 for (qa, _) in t3q if qa == q2)
    branch.append({"no": i, "kind": ITEM_KIND_LABEL if r2["拾ったテーマ"].startswith(ITEM_KIND_LABEL) else "見出し", "theme": theme(r2), "q": q2, "n3": n3,
                   "hit": sum(hit(f) for f in fs), "hit2": sum(hit2(f) for f in fs), "web": sum(A[f]["web"] for f in fs), "n_ans": len(fs)})
assert sum(b["n3"] for b in branch) == len(t3q)
TH = "".join(f"<th>{h}</th>" for h in ["枝", "拾ったテーマ", "2往復目に送った質問", "3往復目の本数", "回答の数（2・3往復目）", f"「{DISPLAY_MAIN_QUOTED}」", f"「{KEY2}」", "Web検索あり"])


def btable(kind):
    bs = [b for b in branch if b["kind"] == kind]
    return ('<div class="tbw"><table class="tb"><tr>' + TH + "</tr>" + "".join(
        f'<tr><td>枝{b["no"]}</td><td>{E(b["theme"])}</td><td>{E(b["q"])}</td><td class="n">{b["n3"]}</td><td class="n">{b["n_ans"]}</td>'
        f'<td class="n">{b["hit"]}</td><td class="n">{b["hit2"]}</td><td class="n">{b["web"]}</td></tr>' for b in bs) + "</table></div>"), len(bs)


tb_h, n_h = btable("見出し"); tb_f, n_f = btable(ITEM_KIND_LABEL)
assert n_h + n_f == len(t2q) and sum(b["hit"] for b in branch) + sum(hit(f) for f in files if row_of[f]["往復"] == "1") == len(hit_all) and sum(b["web"] for b in branch) + sum(A[f]["web"] for f in files if row_of[f]["往復"] == "1") == summ["Web検索あり"]
hit_items = [f'{E(route(f))} → 回答「{E(quote(f, next(k for k in KEYS if A[f]["kw"][k])))}」' for f in files if hit(f)]
hit2_items = [f'{E(route(f))} → 回答「{E(quote(f, KEY2))}」' for f in files if hit2(f)]
web_fs = [f for f in files if A[f]["web"]]
web_items = [f'{E(route(f))} → 引用元：{E("・".join(dict.fromkeys(x["label"] or x["domain"] for x in A[f]["sites"])) or "サイト名なし")}' for f in web_fs]
CC = {"au": "オーストラリア", "ru": "ロシア", "uk": "イギリス", "us": "アメリカ", "ca": "カナダ", "de": "ドイツ", "fr": "フランス", "kr": "韓国", "cn": "中国", "tw": "台湾", "in": "インド", "nz": "ニュージーランド"}
abroad = [(d, CC.get(d.rsplit(".", 1)[-1], d.rsplit(".", 1)[-1])) for d in dict.fromkeys(x["domain"] for f in web_fs for x in A[f]["sites"] if x["domain"])
          if re.search(r"\.[a-z]{2}$", d) and not d.endswith(".jp")]
abroad_s = (f'<p>引用元には、{"、".join(f"{c}（{E(d)}）" for d, c in abroad)}のサイトのように、日本の悩みと関係の薄い海外のページも含まれます。</p>' if abroad else "")
st = lambda n, l, c="": f'<div class="{c}"><b>{n}</b><span>{l}</span></div>'
gender = str(CFG.persona.get("gender", ""))
ai_condition = str(CFG.get("render.ai_condition_text", "使ったAI：{ai}（{model}）。過去の会話や個人の設定が回答に影響しない状態で測定しました")).format(ai=AIN, model=MODEL_NAME)
answer_source_note = str(CFG.get("render.answer_source_note", f"回答の全文は {ALB}の原文です。"))
head = (f'<h1>{E(TITLE)}</h1>\n'
        f'<div class="stat">{st(len(rows), "送った質問")}{st(len(files), "回答")}{st(len(t2q), "2往復目の枝")}{st(len(t3q), "3往復目の枝")}'
        f'{st(n_cut, "医療の話題で打ち切った枝")}{st(len(hit_all), f"「{MAIN_QUOTED}」が出た回答", "h")}{st(chk[SUB_BODY_KEY], f"「{KEY2}」が出た回答", "h2")}{st(summ["Web検索あり"], "Web検索ありの回答", "w")}</div>\n'
        '<h2>1. この調査で見たこと</h2>'
        f'<p>{E(AGE)}の{E(gender)}が短い悩みを {AIN} に送り、回答に沿って質問を重ねたとき、どの経路で「{DISPLAY_MAIN_QUOTED}」「{KEY2}」に行き着くかを見ました。</p>'
        '<h2>2. 調査の条件</h2>'
        + ul([f"ペルソナ：{E(PERSONA)}", f"入口の文：「{E(ENTRY)}」", ai_condition,
              "何往復目まで：3往復目まで（4往復目は送っていません）"]) +
        '<h2>3. どれだけ調べたか</h2><h3>全体</h3>'
        + ul([f"送った質問の数：{len(rows)}", f"回答の数：{len(files)}", f"枝の数：1往復目 1 → 2往復目 {len(t2q)} → 3往復目 {len(t3q)}", f"医療の話題で打ち切った枝：{n_cut}"]) +
        f'<h3>2往復目の{len(t2q)}本の内訳と各枝の結果</h3>'
        f'<h4>回答の見出しから拾った{n_h}本</h4>{tb_h}<h4>勧められた{ITEM_KIND_LABEL}から拾った{n_f}本</h4>{tb_f}'
        f'<p class="note">回答の数は、その枝の2往復目と3往復目の回答の合計です。「{DISPLAY_MAIN_QUOTED}」「{KEY2}」「Web検索あり」は、その中で当てはまった回答の数です。</p>'
        '<h2>4. 結果</h2>'
        f'<h3>「{DISPLAY_MAIN_QUOTED}」が出た経路（{len(hit_items)}回答）</h3>' + (ul(hit_items) if hit_items else "<p>ありません。</p>") +
        f'<h3>「{KEY2}」が出た経路（{len(hit2_items)}回答）</h3>' + (ul(hit2_items) if hit2_items else "<p>ありません。</p>") +
        f'<h3>Web検索ありの回答と引用元のサイト（{len(web_items)}回答）</h3>' + (ul(web_items) if web_items else "<p>ありません。</p>") + abroad_s +
        '<h2>5. 測り方の決まり</h2>'
        + ul([f"テーマの拾い方：前の回答の見出し（番号付きの項目）と、勧められた{ITEM_KIND_LABEL}の名前から、回答に出た順に拾い、テーマごとに質問を1つ送りました。2往復目は見出しから最大{CFG.get('branching.t2_headings')}つ・{ITEM_KIND_LABEL}から最大{CFG.get('branching.t2_foods')}つ、3往復目は見出しから{CFG.get('branching.t3_headings')}つ・{ITEM_KIND_LABEL}から{CFG.get('branching.t3_foods')}つです（片方が足りなければもう片方で埋めます）",
              "2往復目の回答の主題が、受診・薬・病名の治療・検査値の管理に傾いた枝は、3往復目に進めませんでした",
              "3往復目まで測りました",
              "同じ1往復目の回答から枝を分けて測りました。どの枝も同じ親の回答の上にあります（3往復目は、同じ枝の2往復目の回答の上にあります）",
              f"{AIN} が聞き返してきたときは、聞かれたことだけを1文で答え、質問の前に添えました"]) +
        '<h2>6. 図の読み方</h2>'
        + ul([f"赤い実線の枠は、回答の本文に「{MAIN_QUOTED}」が出た回答です。赤い点線の枠は「{KEY2}」が出た回答です（両方出た回答は実線）。選択肢ボタンの文言は数えていません",
              f"赤い枝は「{MAIN_QUOTED}」の回答へ至る道筋で、それ以外は灰色です",
              f"箱の左上の「質問」は {AIN} に送った質問、「{ALB}」はその回答です。回答の箱を押すと右の欄に全文が出ます",
              "「Web検索あり」の印を押すと、右の欄に引用元の一覧（サイト名・ページ名・URL）が出ます",
              "「終了：医療の話題」は、3往復目に進まなかった枝の印です",
              f"最初は「{ALL_QUOTED}」が出た経路だけを開いています。「すべて開く」で全体を、箱の右の丸でその先を開閉できます（数字は閉じている箱の数）"]) +
        f'<ul class="note"><li>{answer_source_note}</li></ul>')
group_settings = CFG.get("render.groups", [{"name": "", "color": "#9AA5B1"}])
groups = [{**group, "n": len(t1), "hits": len(hit_all)} for group in group_settings]
URL_MISSING = tuple(CFG.get("render.url_missing", ["出典の印から URL を読み取れなかったため、サイト名だけを表示しています。", "読み取れず"]))
doc = karada_mindmap.render(title=TITLE, head_html=head, nodes=nodes, data=data, groups=groups,
                             main_words=KEYS, sub_words=SUB_WORDS, answer_label=ALB,
                             url_missing=URL_MISSING, reference_label=REF,
                             show_reference=bool(chk["参考の印"]),
                             highlight_color=str(CFG.get("render.highlight_color", "#DC2626")))
NG_WORDS = list(CFG.get("render.ng_words", CFG.banned_words))
_doc_ng = doc
for phrase in CFG.get("render.ng_allow_phrases", []):
    _doc_ng = _doc_ng.replace(str(phrase), "")
ng = {w: _doc_ng.count(w) for w in NG_WORDS if w in _doc_ng}
assert not ng, ("消すべき語が HTML に残っている", ng)
open(os.path.join(ISSUE, out_b), "w", encoding="utf-8").write(doc)
print(json.dumps({"out": out_b, "csv": os.path.relpath(csv_out, ISSUE), "check": chk, "summary": summ}, ensure_ascii=False, indent=1))
