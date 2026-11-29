"""Bot de Telegram con long polling (solo librería estándar).

    export TELEGRAM_BOT_TOKEN=123:ABC
    python -m bot.telegram_bot --snapshot out/snapshot_PTS.json
"""
from __future__ import annotations

import argparse
import json
import os
import time
import urllib.parse
import urllib.request

from bot.messages import handle_text

API = "https://api.telegram.org/bot{token}/{method}"


def call(token: str, method: str, params: dict, timeout: int = 35) -> dict:
    data = urllib.parse.urlencode(params).encode()
    req = urllib.request.Request(API.format(token=token, method=method), data=data)
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read().decode())


def load_snapshot(path: str) -> dict | None:
    if not os.path.exists(path):
        return None
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def run(token: str, snapshot_path: str) -> None:
    snapshot = load_snapshot(snapshot_path)
    offset = 0
    print("Bot activo. Ctrl+C para salir.")
    while True:
        try:
            upd = call(token, "getUpdates", {"timeout": 30, "offset": offset})
            for u in upd.get("result", []):
                offset = u["update_id"] + 1
                msg = u.get("message") or {}
                text = msg.get("text")
                if not text:
                    continue
                if text.startswith("/recargar"):
                    snapshot = load_snapshot(snapshot_path)
                    reply = "Snapshot recargado." if snapshot else "No encontré el snapshot."
                else:
                    reply = handle_text(text, snapshot)
                call(token, "sendMessage", {"chat_id": msg["chat"]["id"], "text": reply,
                                            "parse_mode": "Markdown"})
        except KeyboardInterrupt:
            break
        except Exception as exc:  # red caída, timeout, etc.
            print("Error:", exc)
            time.sleep(5)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--snapshot", default="out/snapshot_PTS.json")
    a = ap.parse_args()
    token = os.environ.get("TELEGRAM_BOT_TOKEN")
    if not token:
        raise SystemExit("Define TELEGRAM_BOT_TOKEN (créalo con @BotFather)")
    run(token, a.snapshot)


if __name__ == "__main__":
    main()
