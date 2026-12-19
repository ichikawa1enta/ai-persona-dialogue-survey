#!/usr/bin/env python3
"""CDPで接続したChatGPTへ1往復送り、回答・出典・見出し・状態を保存する。

元の案件で安定していたDOM探索、質問編集による分岐、出典収集、完了判定を移植した。
標準出力は機械判定用のJSON 1行だけとし、回答本文は ``--out`` に保存する。
"""

import argparse
import json
import os
import re
import sys
import tempfile
import time
from urllib.parse import parse_qsl, urlencode, unquote, urlsplit, urlunsplit

from playwright.sync_api import sync_playwright

from config import ConfigError, load_config
from osutil import select_all_key, ua_platform, utf8_stdio


ASSIST = ('[data-message-role="assistant"], [data-message-author-role="assistant"], '
          'div:has(> h4[data-conversation-role="assistant"])')
USER = ('[data-message-author-role="user"], [data-message-role="user"], '
        'div:has(> h4[data-conversation-role="user"])')  # [data-message-role] はログインなしの画面（li 要素）
COMPOSER = 'div[contenteditable="true"], #prompt-textarea, textarea'
BLOCK_WORDS = [
    "メッセージの上限に達しました", "上限に達しました。後でもう一度お試しください",
    "Verify you are human", "人間であることを確認", "captcha", "Just a moment",
    "unusual activity", "不審なアクティビティ",
]
DISMISS = ["ログアウトしたままにする", "Stay logged out", "すべて受け入れる", "Accept all", "OK"]
# 送った質問の「編集」ボタンと、編集欄の「送信」ボタン（画面の言語で表記が変わる）
EDIT_BUTTON = 'button[aria-label="メッセージを編集"], button[aria-label="Edit message"]'
EDIT_SEND_NAMES = ("送信する", "送信", "Send")
# ログインしていない画面にだけ出るボタン
LOGIN_BUTTON = '[data-testid="login-button"], [data-testid="mobile-login-button"]'

INTERNAL = ("chatgpt.com", "openai.com", "oaistatic.com", "oaiusercontent.com")
POP = '[data-d-component=popover-content][data-state=open], [role=dialog][data-state=open]'
HOOK_OPEN = """()=>{window.__opened=[];if(!window.__origOpen)window.__origOpen=window.open;
window.open=function(u){window.__opened.push(String(u));return null}}"""
UNHOOK_OPEN = "()=>{if(window.__origOpen){window.open=window.__origOpen;delete window.__origOpen}}"

PORT = None
STATE_DIR = None
TEMPORARY = True  # 新しく開くタブを一時チャットにするか（設定 measure.temporary_chat）


class LostTemporaryTab(RuntimeError):
    pass


def configure(port, state_dir=None, temporary=True):
    global PORT, STATE_DIR, TEMPORARY
    PORT = int(port)
    STATE_DIR = state_dir or os.path.join(tempfile.gettempdir(), "ai-persona-dialogue-survey-tabs")
    TEMPORARY = bool(temporary)


def chat_url(temporary=None):
    temporary = TEMPORARY if temporary is None else temporary
    return "https://chatgpt.com/?temporary-chat=true" if temporary else "https://chatgpt.com/"


def target_id(page):
    session = page.context.new_cdp_session(page)
    try:
        return session.send("Target.getTargetInfo")["targetInfo"]["targetId"]
    finally:
        session.detach()


# 上書きは CDP の接続（セッション）ごとに効き、セッションを切ると Chrome が元に戻すため、
# このプロセスが終わるまで切らずに持っておく（ページを閉じるかプロセスが終われば自然に外れる）。
_UA_SESSIONS = []


def override_headless_user_agent(page):
    """ChatGPTへ移動する前に、CDPでHeadless表記だけを外す。"""
    try:
        user_agent = page.evaluate("navigator.userAgent")
    except Exception:
        return
    if "HeadlessChrome" not in user_agent:
        return
    session = page.context.new_cdp_session(page)
    session.send("Network.setUserAgentOverride", {
        "userAgent": user_agent.replace("Headless", ""),
        "acceptLanguage": "ja-JP,ja",
        "platform": ua_platform(),
    })
    _UA_SESSIONS.append(session)


def page_of(browser, existing_only=False):
    """担当タブだけを選び、出典リンクで開いた別タブだけを閉じる。"""
    if PORT is None:
        configure(os.environ.get("CDP_PORT", "0"))
    context = browser.contexts[0]
    for page in list(context.pages):
        if "utm_source=chatgpt.com" in page.url:
            try:
                page.close()
            except Exception:
                pass
    tab_name = os.environ.get("CHATGPT_TAB")
    if tab_name:
        os.makedirs(STATE_DIR, exist_ok=True)
        path = os.path.join(STATE_DIR, "{0}_{1}".format(PORT, tab_name))
        wanted = open(path, encoding="utf-8").read().strip() if os.path.exists(path) else None
        for page in context.pages:
            if wanted and target_id(page) == wanted:
                override_headless_user_agent(page)
                return page
        if existing_only:
            raise LostTemporaryTab("担当していた一時チャットのタブが見つかりません")
        page = context.new_page()
        override_headless_user_agent(page)
        with open(path, "w", encoding="utf-8") as fp:
            fp.write(target_id(page))
        page.goto(chat_url(), wait_until="domcontentloaded")
        time.sleep(3)
        return page
    for page in context.pages:
        if page.url.startswith("https://chatgpt.com"):
            override_headless_user_agent(page)
            return page
    if existing_only:
        raise LostTemporaryTab("一時チャットのタブが見つかりません")
    # 既存のタブ（同じ Chrome を共用する別の作業のタブ）は動かさず、必ず新しいタブを開く
    page = context.new_page()
    override_headless_user_agent(page)
    page.goto("https://chatgpt.com/", wait_until="domcontentloaded")
    return page


def dismiss(page):
    """回答を覆う画像・ログイン促し・同意ダイアログだけを閉じる。"""
    try:
        for _ in range(3):
            if not page.locator('dialog[data-assistant-image-lightbox][open]').count():
                break
            page.keyboard.press("Escape")
            time.sleep(0.6)
    except Exception:
        pass
    try:
        dialog = page.locator("#mobile-auth-dialog[open]")
        if dialog.count():
            dialog.get_by_role("button", name="閉じる").first.click(timeout=3000)
            time.sleep(0.8)
    except Exception as exc:
        print(json.dumps({"event": "認証案内を閉じられない", "error": str(exc)[:200]}, ensure_ascii=False), file=sys.stderr)
    for word in DISMISS:
        button = page.get_by_role("button", name=word, exact=True)
        try:
            if button.count() and button.first.is_visible():
                button.first.click(timeout=2000)
                time.sleep(0.5)
        except Exception:
            pass


def _clean_url(url):
    split = urlsplit(url)
    query = [(k, v) for k, v in parse_qsl(split.query, keep_blank_values=True)
             if not k.lower().startswith("utm_")]
    domain = split.netloc.lower()
    domain = domain[4:] if domain.startswith("www.") else domain
    return urlunsplit((split.scheme, split.netloc, split.path, urlencode(query), split.fragment)), domain


def _fav_domain(src):
    match = re.search(r"[?&]domain=([^&]+)", src or "")
    if not match:
        return ""
    value = unquote(match.group(1))
    return _clean_url(value if "://" in value else "https://" + value)[1]


def collect_sources(page):
    """最後の回答の出典印を開き、別タブを出さずURLを収集する。"""
    message = page.locator(ASSIST).last
    result, seen = [], set()

    def add(href, label, title, where, domain_hint=""):
        url, domain = _clean_url(href) if href and href.startswith("http") else ("", domain_hint)
        if domain and any(domain == item or domain.endswith("." + item) for item in INTERNAL):
            return
        key = url or (domain + "|" + title)
        if not domain or key in seen:
            return
        seen.add(key)
        result.append({"url": url, "domain": domain, "label": label, "title": title, "where": where})

    chips = message.evaluate("""e=>[...e.querySelectorAll('[data-d-component=badge]')].map(c=>({
      t:(c.innerText||'').trim(),fav:[...c.querySelectorAll('img')].map(i=>i.src)}))""")
    chips = [chip for chip in chips if chip["fav"] and any("favicons" in item for item in chip["fav"])]
    plus_marks = sum(1 for chip in chips if re.search(r"\+\d+\s*$", chip["t"]))
    page.evaluate(HOOK_OPEN)
    try:
        badges = message.locator('[data-d-component=badge]:has(img[src*="favicons"])')
        for index in range(badges.count()):
            chip = chips[index] if index < len(chips) else {"t": "", "fav": []}
            chip_label = re.sub(r"\s*\+\d+\s*$", "", chip["t"].split("\n")[0]).strip()
            got = 0
            for retry in range(2):
                try:
                    page.keyboard.press("Escape")
                    page.mouse.move(5, 5)
                    badges.nth(index).hover(timeout=4000)
                    time.sleep(0.9)
                    items = page.locator(POP + " [data-d-component=pressable]")
                    infos = items.evaluate_all("""els=>els.map(x=>({
                      t:(x.innerText||'').split('\\n').map(s=>s.trim()).filter(Boolean),
                      fav:[...x.querySelectorAll('img')].map(i=>i.src)}))""")
                    for item_index, info in enumerate(infos):
                        before = len(page.evaluate("()=>window.__opened"))
                        if item_index and not page.locator(POP).count():
                            badges.nth(index).hover(timeout=4000)
                            time.sleep(0.8)
                        items.nth(item_index).click(timeout=3000)
                        time.sleep(0.4)
                        opened = page.evaluate("()=>window.__opened")[before:]
                        labels = info["t"]
                        add(opened[0] if opened else "", labels[0] if labels else chip_label,
                            labels[1] if len(labels) > 1 else "", "chip",
                            _fav_domain(info["fav"][0]) if info["fav"] else "")
                        got += 1
                except Exception as exc:
                    print(json.dumps({"event": "出典印の読取失敗", "index": index, "retry": retry,
                                      "error": str(exc)[:160]}, ensure_ascii=False), file=sys.stderr)
                if got:
                    break
            if not got:
                add("", chip_label, "", "chip", _fav_domain(chip["fav"][0]) if chip["fav"] else "")
        page.keyboard.press("Escape")
        for link in message.evaluate("e=>[...e.querySelectorAll('a[href]')].map(a=>({href:a.href,text:(a.innerText||'').trim()}))"):
            add(link["href"], link["text"], "", "link")
    finally:
        page.evaluate(UNHOOK_OPEN)
        for other in list(page.context.pages):
            if "utm_source=chatgpt.com" in other.url:
                other.close()
    images = message.evaluate("""e=>[...e.querySelectorAll('button[aria-label^="Open "]')]
      .filter(b=>!b.closest('[popover],[role=dialog]')).map(b=>b.getAttribute('aria-label').slice(5))""")
    return {"web_search": bool(chips) or any(item["where"] == "link" for item in result),
            "plus_marks": plus_marks, "chips": len(chips), "sources": result, "images": images}


def save_sources(page, out_path):
    try:
        data = collect_sources(page)
    except Exception as exc:
        data = {"web_search": None, "error": str(exc)[:200], "sources": []}
    with open(out_path + ".sources.json", "w", encoding="utf-8") as fp:
        json.dump(data, fp, ensure_ascii=False, indent=1)
    return data


def msg_complete(message):
    try:
        if message.get_attribute("data-message-complete") is not None:
            return True
        return message.evaluate("""e=>{const t=e.closest('[data-talvt-turn-state]');
          return !!t&&t.getAttribute('data-talvt-turn-state')==='complete'}""")
    except Exception:
        return False


def msg_id(message):
    try:
        return message.evaluate("e=>e.getAttribute('data-chatgpt-search-message-ids')||e.getAttribute('data-message-id')||''")
    except Exception:
        return ""


def answer_text(message):
    return re.sub(r"^\s*ChatGPT の発言:\s*", "", message.inner_text(timeout=3000))


def model_of_last(page):
    """再生成メニューを開くだけに留め、最後の回答のモデル名を読む。"""
    try:
        turn = page.locator(ASSIST).last.locator("xpath=ancestor::*[@data-talvt-turn-state][1]")
        turn.hover()
        time.sleep(0.4)
        button = turn.locator('button[aria-label="回答を再生成"], button[aria-label="Regenerate"]').last
        if button.count():
            button.click(timeout=3000)
            time.sleep(0.8)
            items = page.locator("[role=menu] [role=menuitem]").all_inner_texts()
        else:
            more = turn.locator('button[aria-label="その他のアクション"]').last
            if not more.count():
                return ""
            more.click(timeout=3000)
            time.sleep(0.8)
            page.locator("[role=menu] [role=menuitem]", has_text="回答を再生成").first.hover(timeout=3000)
            time.sleep(1.0)
            items = [line for menu in page.locator("[role=menu]").all_inner_texts() for line in menu.split("\n")]
        page.keyboard.press("Escape")
        for text in items:
            if "もう一度試す" in text or "Try again" in text:
                return re.split(r"[•·]", text, 1)[-1].strip() if re.search(r"[•·]", text) else ""
    except Exception as exc:
        print(json.dumps({"event": "モデル名の読取失敗", "error": str(exc)[:160]}, ensure_ascii=False), file=sys.stderr)
        try:
            page.keyboard.press("Escape")
        except Exception:
            pass
    for selector in ('button[data-testid="model-switcher-dropdown-button"]',
                     'button[aria-label*="モデル"]', 'button[aria-label*="model" i]'):
        try:
            locator = page.locator(selector).first
            if locator.count():
                text = (locator.inner_text() or locator.get_attribute("aria-label") or "").strip()
                if text:
                    return text
        except Exception:
            pass
    return ""


def logged_in(page):
    """ログインしていない画面に出るボタンが見えなければ True。"""
    try:
        login = page.locator(LOGIN_BUTTON)
        if login.count() and login.first.is_visible():
            return False
        for name in ("ログイン", "Log in"):
            button = page.get_by_role("button", name=name, exact=True)
            if button.count() and button.first.is_visible():
                return False
    except Exception:
        pass
    return True


def blocked(page):
    try:
        body = page.inner_text("body", timeout=5000)
    except Exception:
        return "画面本文を読めません"
    for word in BLOCK_WORDS:
        if word.lower() in body.lower():
            return word
    return None


def parse_args(argv=None):
    parser = argparse.ArgumentParser(description="ChatGPTへ1往復送り、回答を保存します")
    parser.add_argument("--config", required=True)
    parser.add_argument("--port", type=int)
    parser.add_argument("--tab", help="担当のタブの名前（環境変数 CHATGPT_TAB と同じ。OS を問わず同じ書き方で渡せる）")
    parser.add_argument("--prompt")
    parser.add_argument("--out")
    parser.add_argument("--new-chat", action="store_true")
    parser.add_argument("--shot")
    parser.add_argument("--status", action="store_true")
    parser.add_argument("--existing-tab-only", action="store_true", help="担当タブが消えていたら新規作成せず終了13")
    parser.add_argument("--sources-only", action="store_true", help="送らず最後の回答の出典だけを保存")
    parser.add_argument("--timeout", type=int, default=180)
    parser.add_argument("--temp", action="store_true", help="新しい一時チャットを開く")
    parser.add_argument("--edit-user", type=int, help="N番目の質問を編集して枝を作る")
    parser.add_argument("--capture-only", action="store_true", help="送らず最後の回答を保存し直す")
    parser.add_argument("--branch-note", default="")
    parser.add_argument("--allow-logged-out", action="store_true",
                        help="ログインしていない画面でも送る（設定 measure.account_type が logged_out のとき run_entry が付ける）")
    parser.add_argument("--close-tab", action="store_true",
                        help="環境変数 CHATGPT_TAB の名前で開いた担当のタブだけを閉じる（ほかのタブには触らない）")
    return parser.parse_args(argv)


def close_named_tab(browser):
    """CHATGPT_TAB の名前で記録したタブ（CDP の識別子で特定）だけを閉じ、記録を消す。"""
    tab_name = os.environ.get("CHATGPT_TAB")
    if not tab_name:
        return {"status": "設定エラー", "reason": "閉じるタブの名前を CHATGPT_TAB で指定してください"}, 2
    path = os.path.join(STATE_DIR, "{0}_{1}".format(PORT, tab_name))
    if not os.path.exists(path):
        return {"status": "タブの記録なし", "tab": tab_name}, 0
    wanted = open(path, encoding="utf-8").read().strip()
    closed = []
    for page in list(browser.contexts[0].pages):
        if target_id(page) == wanted:
            closed.append(page.url)
            page.close()
    os.remove(path)
    return {"status": "閉じた" if closed else "タブはもう無い", "tab": tab_name, "url": closed[0] if closed else ""}, 0


def main(argv=None):
    utf8_stdio()
    args = parse_args(argv)
    if args.tab:
        os.environ["CHATGPT_TAB"] = args.tab
    try:
        cfg = load_config(args.config)
        port = args.port or int(os.environ.get("CDP_PORT", cfg.get("measure.accounts")[0]["port"]))
        cfg.account_for_port(port)
    except ConfigError as exc:
        print(json.dumps({"status": "設定エラー", "reason": str(exc)}, ensure_ascii=False))
        return 2
    configure(port, cfg.get("measure.tab_state_dir"), cfg.temporary_chat)
    allow_logged_out = args.allow_logged_out or not cfg.logged_in
    started = time.time()
    with sync_playwright() as playwright:
        browser = playwright.chromium.connect_over_cdp("http://127.0.0.1:{0}".format(port))
        if args.close_tab:
            result, code = close_named_tab(browser)
            print(json.dumps(result, ensure_ascii=False))
            return code
        try:
            page = page_of(browser, existing_only=args.existing_tab_only)
        except LostTemporaryTab as exc:
            print(json.dumps({"status": "一時チャット消失", "reason": str(exc)}, ensure_ascii=False))
            return 13
        page.set_default_timeout(10000)
        if args.new_chat:
            page.goto(chat_url(bool(args.temp)), wait_until="domcontentloaded")
            time.sleep(3)
        page.keyboard.press("Escape")
        dismiss(page)
        if args.sources_only:
            sources = save_sources(page, args.out)
            print(json.dumps({"status": "出典のみ", "web_search": sources.get("web_search"),
                              "n_sources": len(sources.get("sources", []))}, ensure_ascii=False))
            return 0
        block_word = blocked(page)
        if args.edit_user and block_word and "後で" in block_word:
            block_word = None
        has_composer = page.locator(COMPOSER).count() > 0
        is_logged_in = logged_in(page)
        login_lost = not is_logged_in and not allow_logged_out
        if args.status or block_word or not has_composer or login_lost:
            status = ("上限または認証待ち" if block_word else "入力欄なし" if not has_composer
                      else "ログイン切れ" if login_lost else "準備完了")
            # n_user: 今見えている枝のユーザー発言の数（再開時に、失敗した質問が会話に残っているかを見る）
            print(json.dumps({"status": status, "block_word": block_word, "url": page.url,
                              "logged_in": is_logged_in, "n_user": page.locator(USER).count(),
                              "sec": round(time.time() - started, 1)}, ensure_ascii=False))
            if args.shot:
                page.screenshot(path=args.shot)
            if login_lost and not args.status:
                return 16
            return 0 if args.status and not block_word and has_composer and not login_lost else 2
        before = page.locator(ASSIST).count()
        old_id = None
        if args.capture_only:
            args.prompt = None
            before = max(0, before - 1)
        if args.edit_user:
            users = page.locator(USER)
            if users.count() < args.edit_user:
                print(json.dumps({"status": "編集対象なし", "n_user": users.count()}, ensure_ascii=False))
                return 6
            old_id = msg_id(page.locator(ASSIST).nth(args.edit_user - 1)) if before >= args.edit_user else None
            turn = users.nth(args.edit_user - 1).locator("xpath=ancestor::*[@data-talvt-turn-state][1]")
            if not turn.count():
                turn = users.nth(args.edit_user - 1)
            turn.hover()
            time.sleep(0.5)
            edit_button = turn.locator(EDIT_BUTTON)
            if not edit_button.count():
                # 何も送っていない。run_entry.py は branch_method が auto なら送り直しの方式へ切り替える
                print(json.dumps({"status": "編集の入口なし", "n_user": users.count(), "url": page.url},
                                 ensure_ascii=False))
                return 15
            edit_button.first.click()
            time.sleep(1)
            editor = turn.locator('[contenteditable="true"], textarea').first
            editor.click()
            page.keyboard.press(select_all_key())
            page.keyboard.press("Backspace")
            page.keyboard.insert_text(args.prompt)
            send_in_edit = None
            for name in EDIT_SEND_NAMES:
                candidate = turn.get_by_role("button", name=name, exact=True)
                if candidate.count():
                    send_in_edit = candidate
                    break
            if send_in_edit is None:
                page.keyboard.press("Escape")
                print(json.dumps({"status": "編集の入口なし", "reason": "編集欄の送信ボタンがありません",
                                  "url": page.url}, ensure_ascii=False))
                return 15
            send_in_edit.first.click()
            args.prompt = None
            before = args.edit_user - 1
        box = next((page.locator(selector).last for selector in
                    ('#prompt-textarea', 'form div[contenteditable="true"]', 'div[contenteditable="true"]')
                    if page.locator(selector).count()), page.locator(COMPOSER).last)
        if args.prompt:
            box.click()
            page.keyboard.press(select_all_key())
            page.keyboard.press("Backspace")
            page.keyboard.insert_text(args.prompt)
            time.sleep(0.5)
            send_button = page.locator('button[data-testid="send-button"]')
            send_button.first.click() if send_button.count() else page.keyboard.press("Enter")
        deadline = time.time() + args.timeout
        while time.time() < deadline and (page.locator(ASSIST).count() <= before or
                                           (old_id and msg_id(page.locator(ASSIST).last) == old_id)):
            time.sleep(1)
        last_length, stable, text = -1, 0, ""
        while time.time() < deadline:
            streaming = (page.locator('button[data-testid="stop-button"]').count() > 0 or
                         not msg_complete(page.locator(ASSIST).last))
            try:
                text = answer_text(page.locator(ASSIST).last)
            except Exception:
                text = ""
            if not streaming and len(text) == last_length and len(text.strip()) >= 60:
                stable += 1
                if stable >= 3:
                    break
            else:
                stable = 0
            last_length = len(text)
            time.sleep(1)
        block_word = blocked(page)
        ok = page.locator(ASSIST).count() > before
        sources, model = {}, ""
        if ok and args.out:
            with open(args.out, "w", encoding="utf-8") as fp:
                fp.write(text)
            sources = save_sources(page, args.out)
            heads = page.locator(ASSIST).last.evaluate("""e=>[...e.querySelectorAll('h1,h2,h3,h4,h5,strong,ol>li,ul>li')]
              .filter(x=>!x.closest('[data-d-component=radio]'))
              .map(x=>({tag:x.tagName,text:(x.innerText||'').trim().split('\\n')[0].slice(0,80)}))
              .filter(x=>x.text&&!/の発言:$/.test(x.text))""")
            with open(args.out + ".heads.json", "w", encoding="utf-8") as fp:
                json.dump(heads, fp, ensure_ascii=False)
            model = model_of_last(page)
            for _ in range(2):
                if model:
                    break
                time.sleep(1.5)
                model = model_of_last(page)
            meta = {"model": model, "url": page.url, "temporary": "temporary-chat=true" in page.url,
                    "parent": args.branch_note, "at": time.strftime("%Y-%m-%d %H:%M:%S")}
            with open(args.out + ".meta.json", "w", encoding="utf-8") as fp:
                json.dump(meta, fp, ensure_ascii=False, indent=1)
        if args.shot:
            page.screenshot(path=args.shot, full_page=False)
        print(json.dumps({"status": "ok" if ok else "回答なし", "block_word": block_word,
                          "chars": len(text) if ok else 0, "assistant_msgs": page.locator(ASSIST).count(),
                          "url": page.url, "web_search": sources.get("web_search") if sources else None,
                          "model": model or None, "n_sources": len(sources.get("sources", [])) if sources else None,
                          "sec": round(time.time() - started, 1)}, ensure_ascii=False))
        return 0 if ok else 3


if __name__ == "__main__":
    sys.exit(main())
