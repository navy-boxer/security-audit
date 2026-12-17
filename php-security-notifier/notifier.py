#!/usr/bin/env python3
"""
php.net と Amazon Linux Security Center (ALAS) のフィードを確認し、
新しいお知らせを Discord の Webhook に投稿するスクリプト。

- Python 3.8 以上、標準ライブラリだけで動きます（追加インストール不要）
- 監視するフィードは feeds.json で設定します
- 既に通知した記事は state.json に記録し、二重に通知しません
- Discord の Webhook URL は環境変数 DISCORD_WEBHOOK_URL で渡します
  （スクリプトや設定ファイルに直接書かないでください）

使い方:
  python3 notifier.py            # 通常実行（新しい記事があれば通知）
  python3 notifier.py --test     # Discord にテスト投稿を1件送るだけ
  python3 notifier.py --dry-run  # Discord に送らず、送る予定の内容を表示
"""

import argparse
import json
import os
import re
import sys
import time
import urllib.error
import urllib.request
import xml.etree.ElementTree as ET
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent
FEEDS_FILE = BASE_DIR / "feeds.json"
STATE_FILE = BASE_DIR / "state.json"

USER_AGENT = "php-security-notifier/1.0 (+https://github.com/)"
HTTP_TIMEOUT = 30            # 秒
MAX_POSTS_PER_FEED = 10      # 1回の実行で1フィードから投稿する最大件数
MAX_AGE_DAYS = 3             # これより古い日付の記事は、新着扱いでも通知しない
FAIL_ALERT_THRESHOLD = 6     # 連続で取得に失敗したら Discord に警告する回数

ATOM_NS = "{http://www.w3.org/2005/Atom}"


# ---------------------------------------------------------------------------
# 設定・状態の読み書き
# ---------------------------------------------------------------------------
def load_json(path, default):
    if not path.exists():
        return default
    with path.open(encoding="utf-8") as f:
        return json.load(f)


def save_json(path, data):
    tmp = path.with_suffix(path.suffix + ".tmp")
    with tmp.open("w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2, sort_keys=True)
        f.write("\n")
    tmp.replace(path)


# ---------------------------------------------------------------------------
# フィードの取得と解析
# ---------------------------------------------------------------------------
def fetch(url):
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(req, timeout=HTTP_TIMEOUT) as res:
        return res.read()


def _text(el):
    return (el.text or "").strip() if el is not None else ""


def parse_feed(xml_bytes):
    """RSS 2.0 と Atom の両方に対応。記事のリストを新しい順に返す。"""
    root = ET.fromstring(xml_bytes)
    items = []

    if root.tag == ATOM_NS + "feed":
        for entry in root.findall(ATOM_NS + "entry"):
            link = ""
            for l in entry.findall(ATOM_NS + "link"):
                if l.get("rel", "alternate") == "alternate":
                    link = l.get("href", "")
                    break
            items.append({
                "id": _text(entry.find(ATOM_NS + "id")) or link,
                "title": _text(entry.find(ATOM_NS + "title")),
                "link": link,
                "date": _text(entry.find(ATOM_NS + "published"))
                        or _text(entry.find(ATOM_NS + "updated")),
                "summary": _text(entry.find(ATOM_NS + "summary")),
            })
    else:
        channel = root.find("channel")
        if channel is None:
            raise ValueError("RSS/Atom として解析できませんでした")
        for item in channel.findall("item"):
            link = _text(item.find("link"))
            items.append({
                "id": _text(item.find("guid")) or link or _text(item.find("title")),
                "title": _text(item.find("title")),
                "link": link,
                "date": _text(item.find("pubDate")),
                "summary": _text(item.find("description")),
            })
    return items


def parse_date(text):
    """RSS(RFC 822) と Atom(ISO 8601) の日付を解釈。解釈できなければ None。"""
    if not text:
        return None
    try:
        dt = parsedate_to_datetime(text)
    except (TypeError, ValueError, IndexError):
        try:
            dt = datetime.fromisoformat(text.replace("Z", "+00:00"))
        except ValueError:
            return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt


def is_recent(item, now):
    dt = parse_date(item["date"])
    return dt is None or dt >= now - timedelta(days=MAX_AGE_DAYS)


def matches(item, include_patterns):
    """include_patterns が空なら全件通す。どれか1つでもタイトルに一致すれば通す。"""
    if not include_patterns:
        return True
    title = item["title"]
    return any(re.search(p, title, re.IGNORECASE) for p in include_patterns)


# ---------------------------------------------------------------------------
# Discord への投稿
# ---------------------------------------------------------------------------
def clean(text, limit):
    # フィードの文字列は外部データなので、メンション(@everyone 等)にならないよう無害化
    text = re.sub(r"<[^>]+>", "", text or "")        # HTMLタグ除去
    text = text.replace("@", "@\u200b")
    text = re.sub(r"\s+", " ", text).strip()
    return text if len(text) <= limit else text[: limit - 1] + "…"


def post_discord(webhook_url, content=None, embed=None, dry_run=False):
    payload = {"allowed_mentions": {"parse": []}}   # メンション通知は一切行わない
    if content:
        payload["content"] = content
    if embed:
        payload["embeds"] = [embed]

    if dry_run:
        print("[dry-run] Discord に送る内容:", json.dumps(payload, ensure_ascii=False))
        return

    data = json.dumps(payload).encode("utf-8")
    for attempt in range(5):
        req = urllib.request.Request(
            webhook_url, data=data, method="POST",
            headers={"Content-Type": "application/json", "User-Agent": USER_AGENT},
        )
        try:
            with urllib.request.urlopen(req, timeout=HTTP_TIMEOUT):
                time.sleep(1)  # 連続投稿で制限にかからないよう少し待つ
                return
        except urllib.error.HTTPError as e:
            if e.code == 429:  # 投稿しすぎ。指定された秒数待って再送
                try:
                    wait = float(json.loads(e.read().decode()).get("retry_after", 2))
                except Exception:
                    wait = 2
                time.sleep(min(wait, 30) + 0.5)
                continue
            raise
    raise RuntimeError("Discord への投稿が繰り返し制限されました")


def build_embed(feed, item):
    color = int(feed.get("color", "5865F2").lstrip("#"), 16)
    embed = {
        "title": clean(item["title"], 250) or "(タイトルなし)",
        "color": color,
        "footer": {"text": clean(feed["name"], 100)},
    }
    if item["link"].startswith(("https://", "http://")):
        embed["url"] = item["link"]
    desc = clean(item["summary"], 300)
    if desc:
        embed["description"] = desc
    if item["date"]:
        embed["fields"] = [{"name": "公開日時", "value": clean(item["date"], 100), "inline": True}]
    return embed


# ---------------------------------------------------------------------------
# メイン処理
# ---------------------------------------------------------------------------
def run(webhook_url, dry_run=False):
    feeds = load_json(FEEDS_FILE, None)
    if not feeds:
        print("feeds.json が見つからないか空です", file=sys.stderr)
        return 1

    state = load_json(STATE_FILE, {})
    changed = False
    now_dt = datetime.now(timezone.utc)
    now = now_dt.strftime("%Y-%m-%dT%H:%M:%SZ")

    for feed in feeds:
        if not feed.get("enabled", True):
            continue
        key = feed["name"]
        fstate = state.setdefault(key, {"seen": [], "initialized": False, "failures": 0})
        try:
            items = parse_feed(fetch(feed["url"]))
        except Exception as e:  # 取得失敗は次回また試す
            fstate["failures"] = fstate.get("failures", 0) + 1
            changed = True
            print(f"[warn] {key}: 取得に失敗しました ({e}) 連続{fstate['failures']}回目", file=sys.stderr)
            if fstate["failures"] == FAIL_ALERT_THRESHOLD:
                post_discord(webhook_url, content=(
                    f"⚠️ 「{clean(key, 100)}」のフィードを{FAIL_ALERT_THRESHOLD}回続けて取得できませんでした。"
                    "URLやサイトの状態を確認してください。"), dry_run=dry_run)
            continue

        if fstate.get("failures"):
            fstate["failures"] = 0
            changed = True

        seen = set(fstate["seen"])
        new_items = [it for it in items if it["id"] and it["id"] not in seen]
        # 「通知済み」の記録は、今フィードに載っている全記事のIDにする（件数で切り捨てない）
        current_ids = sorted({it["id"] for it in items if it["id"]})

        if not fstate.get("initialized"):
            # 初回は既存の記事を「通知済み」として記録するだけ（過去記事を大量に流さない）
            fstate["seen"] = current_ids
            fstate["initialized"] = True
            fstate["initialized_at"] = now
            changed = True
            print(f"[init] {key}: {len(items)} 件を既読として記録しました")
            post_discord(webhook_url, content=(
                f"✅ 「{clean(key, 100)}」の監視を開始しました。次回以降、新しいお知らせを通知します。"),
                dry_run=dry_run)
            continue

        targets = [it for it in new_items
                   if matches(it, feed.get("include_title_patterns", [])) and is_recent(it, now_dt)]
        skipped_old = sum(1 for it in new_items
                          if matches(it, feed.get("include_title_patterns", [])) and not is_recent(it, now_dt))
        if skipped_old:
            print(f"[info] {key}: {MAX_AGE_DAYS}日より古い記事 {skipped_old} 件は通知せず既読にしました")
        # 日付の古い順に投稿
        targets.sort(key=lambda it: parse_date(it["date"]) or now_dt)
        targets = targets[-MAX_POSTS_PER_FEED:] if len(targets) > MAX_POSTS_PER_FEED else targets
        for it in targets:
            post_discord(webhook_url, embed=build_embed(feed, it), dry_run=dry_run)
            print(f"[post] {key}: {it['title']}")
        if new_items or fstate["seen"] != current_ids:
            # フィルタで除外した記事も含め、今フィードにある全記事を「既読」にする
            fstate["seen"] = current_ids
            changed = True
        if new_items:
            print(f"[info] {key}: 新着 {len(new_items)} 件 / うち通知 {len(targets)} 件")
        else:
            print(f"[info] {key}: 新着なし")

    if changed and not dry_run:
        save_json(STATE_FILE, state)
    return 0


def main():
    parser = argparse.ArgumentParser(description="php.net / ALAS の新着を Discord に通知します")
    parser.add_argument("--test", action="store_true", help="Discord にテスト投稿を1件送る")
    parser.add_argument("--dry-run", action="store_true", help="Discord に送らず内容を表示する")
    args = parser.parse_args()

    webhook_url = os.environ.get("DISCORD_WEBHOOK_URL", "").strip()
    if not webhook_url and not args.dry_run:
        print("環境変数 DISCORD_WEBHOOK_URL が設定されていません", file=sys.stderr)
        return 1
    if webhook_url and not webhook_url.startswith("https://"):
        print("DISCORD_WEBHOOK_URL は https:// で始まる必要があります", file=sys.stderr)
        return 1

    if args.test:
        post_discord(webhook_url, content="🔔 テスト投稿です。php-security-notifier から Discord に届いています。",
                     dry_run=args.dry_run)
        print("テスト投稿を送りました")
        return 0

    return run(webhook_url, dry_run=args.dry_run)


if __name__ == "__main__":
    sys.exit(main())
