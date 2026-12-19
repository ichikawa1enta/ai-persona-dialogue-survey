#!/usr/bin/env python3
"""原版と同じ語の集計TSV・ワードクラウドHTMLを設定値から作る。"""
import argparse, collections, csv, glob, html, json, os, re, sys

from config import ConfigError, load_config
from osutil import utf8_stdio

utf8_stdio()


PAT = re.compile(r"[一-龥々]{2,}|[ァ-ヴー]{2,}")
_JANOME_TOKENIZER = None


def load_stop(skill_dir, extra):
    words = []
    for line in open(os.path.join(skill_dir, "reference", "stopwords_ja.txt"), encoding="utf-8"):
        words.extend(line.split("#", 1)[0].split())
    return set(words) | set(extra)


def regex_words(text, stop, targets):
    return {word for word in PAT.findall(text) if word not in stop}


_WORD_CHAR = re.compile(r"[一-龥々ぁ-んァ-ヶーA-Za-zＡ-Ｚａ-ｚ]")


def janome_words(text, stop, targets):
    global _JANOME_TOKENIZER
    try:
        from janome.tokenizer import Tokenizer
    except ImportError:
        raise RuntimeError("Janome がありません。--tokenizer regex または auto を使ってください")
    if _JANOME_TOKENIZER is None:
        _JANOME_TOKENIZER = Tokenizer()
    words, compound = set(), []

    def flush():
        if compound:
            word = "".join(compound)
            # 1文字の語（「歳」「人」「気」など）は話題を表しにくいので数えない（漢字・片仮名の連なりの方式も2文字以上）
            if len(word) >= 2 and word not in stop:
                words.add(word)
            del compound[:]

    for token in _JANOME_TOKENIZER.tokenize(text):
        parts = token.part_of_speech.split(",")
        # 記号・数字だけの語（「①」「.」など。辞書に無い記号は名詞として返ることがある）は語にしない
        is_text = bool(_WORD_CHAR.search(token.surface))
        is_noun = parts[0] == "名詞" and not any(value in ("数", "非自立", "代名詞") for value in parts[1:])
        # 接尾（「つ」「歳」など）で語を始めない（「一つ」「40歳」の数の部分を外したあとの残り）
        if is_noun and is_text and not (not compound and "接尾" in parts[1:2]):
            compound.append(token.surface)
        else:
            flush()
    flush()
    words.update(word for word in targets if word and word in text and word not in stop)
    return words


def group_for(measurement, folder, purpose_by_no, group_labels=None):
    """入口の種類の名前。measurement の group（fixed / rules / default）→ entries.group_labels の順に決める"""
    group = measurement.get("group", {})
    if group.get("fixed"):
        return group["fixed"]
    match = re.match(r"^(\d+)", folder)
    purpose = purpose_by_no.get(int(match.group(1)), "") if match else ""
    for rule in group.get("rules", []):
        if "equals" in rule and purpose == rule["equals"]:
            return rule["label"]
        if "prefix" in rule and purpose.startswith(rule["prefix"]):
            return rule["label"]
        if "contains" in rule and rule["contains"] in purpose:
            return rule["label"]
    if "default" in group:
        return group["default"]
    return (group_labels or {}).get(purpose, purpose or "未分類")


def answers(cfg):
    excluded = set(cfg.get("wordcloud.exclude_models", []))
    for measurement in cfg.measurements():
        entries = list(csv.DictReader(open(measurement["entries_tsv"], encoding="utf-8"), delimiter="\t"))
        purpose_by_no = {int(row["No"]): row.get("目的", "") for row in entries if row.get("No")}
        for folder in sorted(os.listdir(measurement["raw_dir"])):
            path = os.path.join(measurement["raw_dir"], folder)
            if folder.startswith("_") or not os.path.isdir(path):
                continue
            group = group_for(measurement, folder, purpose_by_no, cfg.get("entries.group_labels", {}))
            # 送り直しの方式で同じ質問を新しいチャットで送り直した回は、既定では数えない
            # （1往復目が枝の数だけ重なって数えられるため）。設定 wordcloud.include_resent: true で数える
            resent = set()
            sent_path = os.path.join(path, "sent.tsv")
            if not cfg.get("wordcloud.include_resent", False) and os.path.exists(sent_path):
                resent = {row["file"] for row in csv.DictReader(open(sent_path, encoding="utf-8"), delimiter="\t")
                          if row.get("送り直しか") not in (None, "", "新規")}
            for filename in glob.glob(os.path.join(path, "*_T*.txt")):
                if filename.endswith("_user.txt") or os.path.basename(filename) in resent:
                    continue
                meta = filename + ".meta.json"
                if os.path.exists(meta) and json.load(open(meta, encoding="utf-8")).get("model") in excluded:
                    continue
                yield group, open(filename, encoding="utf-8").read()


def main(argv=None):
    parser = argparse.ArgumentParser(description="回答に出た語を回答単位で集計します")
    parser.add_argument("config")
    parser.add_argument("--out-dir")
    parser.add_argument("--tokenizer", choices=("regex", "janome", "auto"))
    args = parser.parse_args(argv)
    try:
        cfg = load_config(args.config)
        out = os.path.abspath(args.out_dir or cfg.paths["wordcloud_out_dir"])
        os.makedirs(out, exist_ok=True)
        stop = load_stop(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), cfg.get("wordcloud.extra_stop", []))
        targets = list(cfg.get("wordcloud.highlight_words", cfg.all_target_words))
        tokenizer = args.tokenizer or cfg.get("wordcloud.tokenizer", "regex")
        if tokenizer == "auto":
            try:
                import janome  # noqa: F401
                tokenizer = "janome"
            except ImportError:
                tokenizer = "regex"
        # 同じ回答数の語の並び。既定（count_then_word）は「回答数の多い順 → 語の順」で毎回同じになる。
        # original は元の台本と同じ most_common の並び（集合の反復順に従うので、実行ごとに変わる。
        # 過去の出力と1文字単位で比べる回帰テスト専用。PYTHONHASHSEED を固定して使う）。
        tie_order = str(cfg.get("wordcloud.tie_order", "count_then_word"))
        if tie_order not in ("count_then_word", "original"):
            raise ValueError("wordcloud.tie_order は count_then_word か original にしてください")

        def ranked(counter, n):
            if tie_order == "original":
                return counter.most_common(n)
            return sorted(counter.items(), key=lambda item: (-item[1], item[0]))[:n]

        df, gdf, total, group_total = collections.Counter(), collections.defaultdict(collections.Counter), 0, collections.Counter()
        for group, text in answers(cfg):
            words = janome_words(text, stop, targets) if tokenizer == "janome" else regex_words(text, stop, targets)
            df.update(words); gdf[group].update(words); total += 1; group_total[group] += 1
        if not total or not df:
            raise ValueError("集計できる回答または語がありません")
        aggregate = os.path.join(out, "語の集計.tsv")
        with open(aggregate, "w", encoding="utf-8", newline="") as fp:
            writer = csv.writer(fp, delimiter="\t")
            writer.writerow(["語", "出た回答数", "母数", "割合"] + [f"{group}（{group_total[group]}回答）" for group in group_total])
            for word, count in ranked(df, 300):
                writer.writerow([word, count, total, f"{count/total:.1%}"] + [gdf[group][word] for group in group_total])
        top = ranked(df, int(cfg.get("wordcloud.top_n", 60)))
        maximum, minimum = top[0][1], top[-1][1]

        def size(count):
            return 13 + 37 * ((count ** 0.5 - minimum ** 0.5) / (maximum ** 0.5 - minimum ** 0.5))

        order = []
        for index, item in enumerate(top):
            (order.append if index % 2 else order.insert)(*((item,) if index % 2 else (0, item)))
        highlight = set(targets)
        cloud = "".join(
            f'<span class="w{" t" if word in highlight else ""}" style="font-size:{size(count):.0f}px" title="{html.escape(word)}：{count}回答（{count/total:.1%}）">{html.escape(word)}</span>'
            for word, count in order)
        rows = "".join(
            f'<tr><td class="r">{index}</td><td>{html.escape(word)}</td><td class="r">{count}</td><td><div class="bar" style="width:{count/maximum*100:.1f}%" title="{count}回答"></div></td><td class="r">{count/total:.1%}</td></tr>'
            for index, (word, count) in enumerate(ranked(df, 30), 1))
        groups = "".join(
            f'<div class="g"><h3>{html.escape(group)}（{group_total[group]}回答）</h3><ol>' +
            "".join(f'<li>{html.escape(word)} <span class="m">{count}（{count/group_total[group]:.0%}）</span></li>' for word, count in ranked(gdf[group], 15)) +
            "</ol></div>" for group in group_total)
        display_words = cfg.get("wordcloud.target_display_order", targets)
        target_note = "・".join(f"{word} {df[word]}回答" for word in display_words)
        page_title = cfg.get("wordcloud.page_title", "回答に多く出た語（試し）")
        header_title = cfg.get("wordcloud.header_title", "回答に多く出た語（試し）")
        header_description = str(cfg.get("wordcloud.header_description",
                                         "回答 {answers}件（{groups}種類の入口）。文字の大きさ＝その語が出た回答の数。白抜きは調査で数えている語")
                                 ).format(answers=total, groups=len(group_total))
        default_note = ("語の取り出し方: 形態素解析（Janome）で名詞を取り出し、続けて出る名詞は1語につないだ。調査で数えている語は分割せずに数えた。話題を表さない語は除外（除外語の一覧は reference/stopwords_ja.txt）。"
                        if tokenizer == "janome" else
                        "語の取り出し方: 漢字2文字以上・片仮名2文字以上の連なりを1語とみなした（形態素解析は未使用）。話題を表さない語は除外（除外語の一覧は reference/stopwords_ja.txt）。")
        method_note = cfg.get("wordcloud.method_note", default_note)
        page = f"""<!doctype html><html lang="ja"><meta charset="utf-8"><title>{page_title}</title>
<style>
body{{font-family:"Noto Sans JP","Hiragino Sans",sans-serif;color:#1F2A37;margin:0;background:#fff}}
header{{background:#1F3A5F;color:#fff;padding:18px 28px}} h1{{font-size:20px;margin:0}} header p{{margin:6px 0 0;font-size:13px;opacity:.9}}
main{{padding:20px 28px;max-width:1100px}} h2{{font-size:16px;color:#1F3A5F;border-bottom:2px solid #1F3A5F;padding-bottom:4px}}
.cloud{{display:flex;flex-wrap:wrap;justify-content:center;align-items:center;gap:6px 14px;padding:18px;background:#E7EDF6;border-radius:6px}}
.w{{color:#1F3A5F;line-height:1.1;cursor:default}} .w:hover{{text-decoration:underline}} .w.t{{color:#fff;background:#1F3A5F;padding:0 6px;border-radius:4px}}
table{{border-collapse:collapse;font-size:13px;width:100%}} td{{padding:3px 6px;border-bottom:1px solid #E7EDF6}} .r{{text-align:right;white-space:nowrap}}
.bar{{height:12px;background:#1F3A5F;border-radius:0 4px 4px 0;min-width:2px}} td:nth-child(4){{width:45%}}
.gs{{display:grid;grid-template-columns:repeat(4,1fr);gap:12px}} .g h3{{font-size:13px;margin:0 0 6px;color:#1F3A5F}} .g ol{{font-size:12px;margin:0;padding-left:22px}} .m{{color:#6B7785}}
.note{{font-size:12px;color:#6B7785}}
</style>
<header><h1>{header_title}</h1><p>{header_description}</p></header>
<main>
<div class="cloud">{cloud}</div>
<p class="note">調査で数えている語: {target_note}</p>
<h2>上位30語（その語が出た回答の数）</h2><table>{rows}</table>
<h2>入口の種類ごとの上位15語</h2><div class="gs">{groups}</div>
<p class="note">{method_note}</p>
</main></html>"""
        html_path = os.path.join(out, cfg.get("wordcloud.output_name", "ワードクラウド_試し.html"))
        open(html_path, "w", encoding="utf-8").write(page)
        print(json.dumps({"回答": total, "入口の種類": dict(group_total), "上位20": ranked(df, 20),
                          "調査の語": {word: df[word] for word in highlight}}, ensure_ascii=False))
        return 0
    except (ConfigError, OSError, RuntimeError, ValueError, KeyError) as exc:
        print("ワードクラウドを作成できません: {0}".format(exc), file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
