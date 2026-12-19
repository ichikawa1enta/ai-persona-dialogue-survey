#!/usr/bin/python3
"""AIペルソナ対話調査の案件設定を読み、検証済みの値を返す共通部品。"""

import argparse
import json
import os
import sys

try:
    import yaml
except ImportError:
    yaml = None


class ConfigError(ValueError):
    """設定の不足・型違いを、利用者向けの文言で表す。"""


REQUIRED = (
    "case.name",
    "case.label",
    "paths.issue_dir",
    "paths.raw_dir",
    "paths.entries_tsv",
    "paths.wordcloud_out_dir",
    "target_words.main",
    "target_words.sub",
    "food_words",
    "persona.age",
    "persona.gender",
    "persona.scene",
    "persona.facts",
    "entries.group_labels",
    "branching.t2_headings",
    "branching.t2_foods",
    "branching.t3_headings",
    "branching.t3_foods",
    "branching.max_turn",
    "measure.accounts",
    "measure.model_expected",
    "measure.temporary_chat",
    "measure.sleep_sec",
    "question_writer.command",
    "question_writer.model",
    "question_writer.effort",
    "question_writer.timeout",
    "publish.project_prefix",
    "publish.banned_words",
    "publish.auth_keychain_service",
    "wordcloud.extra_stop",
    "wordcloud.top_n",
    "wordcloud.tokenizer",
)

PATH_KEYS = (
    "issue_dir",
    "raw_dir",
    "entries_tsv",
    "wordcloud_out_dir",
)


def _dig(data, dotted):
    cur = data
    for part in dotted.split("."):
        if not isinstance(cur, dict) or part not in cur:
            raise ConfigError("必須設定がありません: {0}".format(dotted))
        cur = cur[part]
    return cur


def _resolve(base, value):
    value = os.path.expanduser(str(value))
    return os.path.normpath(value if os.path.isabs(value) else os.path.join(base, value))


def _require_list(data, dotted):
    value = _dig(data, dotted)
    if not isinstance(value, list):
        raise ConfigError("配列で指定してください: {0}".format(dotted))
    return value


class SurveyConfig(object):
    """設定値と、頻繁に使う派生値をまとめる。"""

    def __init__(self, path, data):
        self.path = os.path.abspath(path)
        self.base_dir = os.path.dirname(self.path)
        self.data = data
        self._validate()
        self._resolve_paths()

    def _validate(self):
        for key in REQUIRED:
            _dig(self.data, key)
        _require_list(self.data, "target_words.main")
        _require_list(self.data, "target_words.sub")
        _require_list(self.data, "food_words")
        _require_list(self.data, "persona.facts")
        expected = _dig(self.data, "measure.model_expected")
        if not isinstance(expected, (str, list)) or isinstance(expected, list) and not expected:
            raise ConfigError("measure.model_expected は文字列または1件以上の配列にしてください")
        if isinstance(expected, list) and not all(isinstance(item, str) and item.strip() for item in expected):
            raise ConfigError("measure.model_expected の配列は空でない文字列にしてください")
        accounts = _require_list(self.data, "measure.accounts")
        if not accounts:
            raise ConfigError("measure.accounts は1件以上必要です")
        seen = set()
        for i, account in enumerate(accounts):
            if not isinstance(account, dict):
                raise ConfigError("measure.accounts[{0}] は連想配列で指定してください".format(i))
            for key in ("port", "profile_dir", "label"):
                if key not in account:
                    raise ConfigError("measure.accounts[{0}].{1} がありません".format(i, key))
            port = int(account["port"])
            if port in seen:
                raise ConfigError("接続番号が重複しています: {0}".format(port))
            seen.add(port)
        if int(_dig(self.data, "branching.max_turn")) != 3:
            raise ConfigError("branching.max_turn は3にしてください")
        if not isinstance(_dig(self.data, "measure.temporary_chat"), bool):
            raise ConfigError("measure.temporary_chat は true / false で指定してください")

    def _resolve_paths(self):
        paths = self.data["paths"]
        for key in PATH_KEYS:
            if key in paths:
                paths[key] = _resolve(self.base_dir, paths[key])
        for account in self.data["measure"]["accounts"]:
            account["profile_dir"] = _resolve(self.base_dir, account["profile_dir"])
        if self.data["measure"].get("tab_state_dir"):
            self.data["measure"]["tab_state_dir"] = _resolve(
                self.base_dir, self.data["measure"]["tab_state_dir"])
        for measure in self.data.get("measurement_folders", []):
            for key in ("raw_dir", "entries_tsv", "summary_tsv", "selection_tsv", "work_dir"):
                if key in measure:
                    measure[key] = _resolve(self.base_dir, measure[key])
        index = self.data.get("index", {})
        for key in ("persona_tsv", "md_output"):
            if index.get(key):
                index[key] = _resolve(self.base_dir, index[key])

    def get(self, dotted, default=None):
        cur = self.data
        for part in dotted.split("."):
            if not isinstance(cur, dict) or part not in cur:
                return default
            cur = cur[part]
        return cur

    @property
    def paths(self):
        return self.data["paths"]

    @property
    def persona(self):
        return self.data["persona"]

    @property
    def main_words(self):
        return list(self.data["target_words"]["main"])

    @property
    def sub_words(self):
        return list(self.data["target_words"]["sub"])

    @property
    def other_words(self):
        return list(self.data.get("target_words", {}).get("other", []))

    @property
    def all_target_words(self):
        return self.main_words + self.sub_words + self.other_words

    @property
    def food_pattern(self):
        words = self.data.get("food_words", [])
        return "|".join("(?:{0})".format(x) for x in words)

    def account_for_port(self, port):
        port = int(port)
        for account in self.data["measure"]["accounts"]:
            if int(account["port"]) == port:
                return account
        raise ConfigError("設定にない接続番号です: {0}".format(port))

    def measurements(self):
        items = self.data.get("measurement_folders")
        if items:
            return items
        return [{
            "name": "通常測定",
            "mode": "number",
            "raw_dir": self.paths["raw_dir"],
            "entries_tsv": self.paths["entries_tsv"],
        }]


def load_config(path):
    if yaml is None:
        raise ConfigError("PyYAML がありません。`/usr/bin/python3 -m pip install --user pyyaml` を実行してください")
    path = os.path.abspath(os.path.expanduser(path))
    if not os.path.isfile(path):
        raise ConfigError("設定ファイルが見つかりません: {0}".format(path))
    with open(path, encoding="utf-8") as fp:
        data = yaml.safe_load(fp)
    if not isinstance(data, dict):
        raise ConfigError("設定ファイルの先頭は連想配列にしてください")
    return SurveyConfig(path, data)


def main(argv=None):
    parser = argparse.ArgumentParser(description="調査設定を検証し、必要な値を表示します")
    parser.add_argument("config")
    sub = parser.add_subparsers(dest="command")
    sub.required = True
    sub.add_parser("check")
    p_get = sub.add_parser("get")
    p_get.add_argument("key")
    p_account = sub.add_parser("account")
    p_account.add_argument("port", type=int)
    args = parser.parse_args(argv)
    try:
        cfg = load_config(args.config)
        if args.command == "check":
            print(json.dumps({"status": "ok", "config": cfg.path}, ensure_ascii=False))
        elif args.command == "get":
            value = cfg.get(args.key)
            if value is None:
                raise ConfigError("設定がありません: {0}".format(args.key))
            print(json.dumps(value, ensure_ascii=False) if isinstance(value, (dict, list, bool)) else value)
        else:
            print(json.dumps(cfg.account_for_port(args.port), ensure_ascii=False))
        return 0
    except ConfigError as exc:
        print("設定エラー: {0}".format(exc), file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
