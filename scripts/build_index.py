#!/usr/bin/env python3
"""原版と同じ入口横断HTMLと確認用Markdownを設定値から作る。"""
import csv, html, os, sys

from config import ConfigError, load_config
from osutil import utf8_stdio

utf8_stdio()


def tsv(path):
    return list(csv.DictReader(open(path, encoding="utf-8"), delimiter="\t")) if path and os.path.exists(path) else []


def n(row, key):
    value = (row.get(key) or "0").strip()
    return int(value) if value.isdigit() else 0


def measurement(cfg, mode):
    return next((item for item in cfg.measurements() if item.get("mode", "number") == mode), None)


def summary_path(item):
    """build_entry_map.py と同じ規則で、入口1行の集計TSVの場所を返す"""
    return item.get("summary_tsv") or os.path.join(item["raw_dir"], "入口_集計.tsv")


def default_metrics(cfg):
    """index.metrics が無いときの列: 回答・主要語・関連語・その他の語・Web検索"""
    main = cfg.main_words
    items = [{"label": "回答", "column": "送信数"},
             {"label": "・".join(main), "column": "/".join(main) + "が出た回答"}]
    items += [{"label": word, "column": word + "が出た回答"} for word in cfg.sub_words[:1] + cfg.other_words[:1]]
    items.append({"label": "Web検索", "column": "Web検索あり"})
    return items


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    if len(argv) != 1:
        print("使い方: build_index.py <設定.yml>", file=sys.stderr)
        return 2
    try:
        cfg = load_config(argv[0])
        base = cfg.paths["issue_dir"]
        age_measure = measurement(cfg, "age")
        number_measure = measurement(cfg, "number")
        if number_measure is None:
            raise ValueError("mode: number の測定フォルダがありません")
        exclude = {int(value) for value in cfg.get("index.exclude_numbers", [])}
        age_no = {str(key): int(value) for key, value in cfg.get("index.age_no", {}).items()}
        age_by_no = {int(key): value for key, value in cfg.get("index.age_by_no", {}).items()}
        age_order = cfg.get("index.age_order", {})
        keys = [(item["label"], item["column"]) for item in cfg.get("index.metrics") or default_metrics(cfg)]
        work = number_measure.get("work_dir", os.path.dirname(number_measure["raw_dir"]))

        def answers_in(folder):
            path = os.path.join(number_measure["raw_dir"], folder)
            return sum(1 for name in os.listdir(path) if name.endswith(".txt")) if os.path.isdir(path) else 0

        rows = []
        # 年代別の測定（mode: age）は任意。あるときは index.age_no で入口名を No. に対応させる
        age_summary = summary_path(age_measure) if age_measure else None
        for item in tsv(age_summary):
            rows.append({"no": age_no[item["入口"]], "age": item["年代"], "text": item["入口の文"],
                         "status": "測り終えた", "src": item})
        persona_tsv = cfg.get("index.persona_tsv", age_measure.get("selection_tsv") if age_measure else None)
        persona_column = cfg.get("index.persona_column", "どのような人が・どのような場面で送るか")
        persona_age = {row["年代"] + row["入口の文"]: row[persona_column] for row in tsv(persona_tsv)}
        done = {int(item["No"]): item for item in tsv(summary_path(number_measure))}
        folders = {int(name[:2]): name for name in os.listdir(number_measure["raw_dir"])
                   if name[:2].isdigit() and os.path.isdir(os.path.join(number_measure["raw_dir"], name))}
        for entry in tsv(number_measure["entries_tsv"]):
            number = int(entry["No"])
            if number in exclude or number in age_no.values() or (entry.get("除外") or "").strip():
                continue
            if number in done:
                status, source = "測り終えた", done[number]
            elif number in folders and answers_in(folders[number]):
                status, source = "途中（回答{0}件）".format(answers_in(folders[number])), None
            else:
                status, source = "未測定", None
            # 年代は index.age_by_no → 入口一覧の「年代」列 → 集計の「年代」列の順に使う
            age = age_by_no.get(number) or (entry.get("年代") or "").strip() or (source or {}).get("年代", "")
            rows.append({"no": number, "age": age, "text": entry["入口の文"],
                         "status": status, "src": source,
                         "persona": entry[number_measure.get("persona_column", "人と場面")]})
        for row in rows:
            if "persona" not in row:
                row["persona"] = persona_age.get(row["age"] + row["text"], "")
        rows.sort(key=lambda row: (row["no"], age_order.get(row["age"], 9)))

        def val(row, key):
            return n(row["src"], key) if row["src"] else None

        def fig(row):
            filename = (row["src"] or {}).get("ノード図", "")
            return filename if filename and os.path.exists(os.path.join(base, filename)) else ""

        counts = {status: sum(1 for row in rows if row["status"].startswith(status))
                  for status in ("測り終えた", "途中", "未測定")}
        totals = {label: sum(val(row, key) or 0 for row in rows) for label, key in keys}
        template = cfg.get("index.summary_template")
        if template:
            summary = template.format(rows=len(rows), done=counts["測り終えた"], partial=counts["途中"],
                                      unmeasured=counts["未測定"], **totals)
        else:
            summary = ("{0}行（測り終えた {1}・途中 {2}・未測定 {3}）／".format(
                len(rows), counts["測り終えた"], counts["途中"], counts["未測定"]) +
                " ／ ".join("{0} {1}".format(label, totals[label]) for label, _ in keys))
        note = str(cfg.get("index.note", ""))

        escape = html.escape
        table_rows = []
        hit_metric = cfg.get("index.hit_metric", keys[1][0] if len(keys) > 1 else "")
        for row in rows:
            filename = fig(row)
            text = f'<a href="{escape(filename)}">{escape(row["text"])}</a>' if filename else escape(row["text"])
            cells = "".join(f'<td class="{"hit" if label == hit_metric and (val(row, key) or 0) > 0 else ""}">{"" if val(row, key) is None else val(row, key)}</td>'
                            for label, key in keys)
            css_class = "" if row["status"] == "測り終えた" else ' class="todo"'
            table_rows.append(f'<tr{css_class}><td>No.{row["no"]}</td><td>{escape(row["age"])}</td><td class="t">{text}</td><td class="p">{escape(row["persona"])}</td><td class="st">{escape(row["status"])}</td>{cells}</tr>')
        head = "".join(f"<th>{label}</th>" for label, _ in keys)
        extra_links = cfg.get("index.extra_links", [])
        links = ("<p class=\"links\">" + "　".join(f'<a href="{escape(item["href"])}">{escape(item["label"])}</a>' for item in extra_links) + "</p>") if extra_links else ""
        title = cfg.get("index.title", "AIペルソナ対話調査・ノード図の一覧")
        description = cfg.get("index.header_description", "")
        doc = f"""<!doctype html><html lang="ja"><head><meta charset="utf-8"><title>{escape(title)}</title>
<style>body{{font-family:"Noto Sans JP",sans-serif;margin:0;color:#1b1b1b;line-height:1.6}}header{{background:#1F3A5F;color:#fff;padding:18px 28px}}header h1{{margin:0;font-size:20px}}header p{{margin:4px 0 0;font-size:13px;opacity:.9}}
main{{padding:16px 28px;max-width:1400px}}.links{{font-size:14px;font-weight:bold;margin:0 0 8px}}.sum{{font-size:13px;margin:0 0 6px}}.note{{font-size:12px;color:#555;margin:6px 0 0}}
table{{border-collapse:collapse;width:100%;font-size:13px}}th,td{{border:1px solid #9AA5B1;padding:4px 8px;text-align:right;vertical-align:top}}th{{background:#E7EDF6;color:#1F3A5F;text-align:center;position:sticky;top:0}}
td:nth-child(1),td:nth-child(2),td.st{{text-align:center;white-space:nowrap}}td.t{{text-align:left;min-width:220px}}td.p{{text-align:left;font-size:12px;color:#444;min-width:260px}}
td.hit{{background:#E7EDF6;font-weight:bold}}tr.todo td{{color:#9AA5B1}}tr.todo td.t,tr.todo td.p{{color:#777}}a{{color:#1F3A5F}}</style></head><body>
<header><h1>{escape(title)}</h1><p>{description}</p></header>
<main>{links}<p class="sum">{summary}</p><table><tr><th>No.</th><th>年代</th><th>入口の文（押すとノード図）</th><th>どんな悩みを抱えた人か（人と場面）</th><th>測定</th>{head}</tr>{"".join(table_rows)}</table><p class="note">{escape(note)}</p></main></body></html>"""
        out_path = os.path.join(base, cfg.get("index.output_name", "ノード図_一覧.html"))
        open(out_path, "w", encoding="utf-8").write(doc)

        md = [cfg.get("index.md_title", "# AIペルソナ対話調査・入口の一覧"), "",
              cfg.get("index.md_rebuild_instruction", ""), "", f"- {summary}", f"- {note}"]
        md.extend(cfg.get("index.md_extra_lines", []))
        md.extend(["", "| No. | 年代 | 入口の文 | どんな悩みを抱えた人か（人と場面） | 測定 | " + " | ".join(label for label, _ in keys) + " | ノード図 |",
                   "|---|---|---|---|---|" + "---|" * len(keys) + "---|"])
        for row in rows:
            filename = fig(row)
            md.append(f'| No.{row["no"]} | {row["age"]} | {row["text"]} | {row["persona"]} | {row["status"]} | ' +
                      " | ".join("—" if val(row, key) is None else str(val(row, key)) for _, key in keys) +
                      f' | {f"[図](../{filename})" if filename else ""} |')
        md_path = cfg.get("index.md_output", os.path.join(work, "入口一覧_統合.md"))
        open(md_path, "w", encoding="utf-8").write("\n".join(md) + "\n")
        print(len(rows), "行", counts, totals)
        return 0
    except (ConfigError, OSError, ValueError, KeyError, StopIteration) as exc:
        print("一覧を作成できません: {0}".format(exc), file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
