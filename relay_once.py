"""GitHub Actions用: 1回実行するたびに新着メッセージを処理して終了する版"""
import json
import os
import re
import time

import requests

TOKEN = os.environ["DISCORD_TOKEN"]
SOURCE_CHANNEL_ID = os.environ["SOURCE_CHANNEL_ID"]
CODE_CHANNEL_ID = os.environ["CODE_CHANNEL_ID"]
SPAWN_CHANNEL_ID = os.environ["SPAWN_CHANNEL_ID"]

STATE_FILE = "state.json"
API = "https://discord.com/api/v10"
HEADERS = {
    "Authorization": f"Bot {TOKEN}",
    "User-Agent": "DiscordBot (code-relay, 1.0)",
}

# 6桁の数字(カンマや小数点、$に挟まれた数字は除外)。バッククォートの有無は問わない
CODE_RE = re.compile(r"(?<![\d,.$])(\d{6})(?![\d,.])")
# 「名前 ... Level 数字」の次の行(空行を挟んでもOK)が「xx% chance per server」
SPAWN_RE = re.compile(
    r"^(?P<name>.*\bLevel\s*\d+)[ \t]*\n\s*(?P<chance>.*chance per server.*)$",
    re.MULTILINE | re.IGNORECASE,
)


def api(method: str, path: str, **kwargs):
    for _ in range(5):
        r = requests.request(method, API + path, headers=HEADERS, timeout=30, **kwargs)
        if r.status_code == 429:  # レート制限
            time.sleep(r.json().get("retry_after", 1) + 0.5)
            continue
        r.raise_for_status()
        return r.json()
    raise RuntimeError("rate limited too many times")


def clean(text: str) -> str:
    """装飾・区切り記号を取り除く"""
    text = text.replace("**", "").replace("`", "")
    return text.strip(" \t•-–—:*#>")


def extract_codes(text: str) -> list[tuple[str, str]]:
    """(ラベル, コード) のリストを返す。
    対応形式:
      `648027` の前の行がラベル / `736284` Machine Skip / MACHINE SKIP — 530471"""
    results = []
    lines = text.splitlines()
    for i, line in enumerate(lines):
        m = CODE_RE.search(line)
        if not m:
            continue
        label = clean(line[: m.start()]) or clean(line[m.end():])
        if not label:  # 同じ行になければ、直前の空でない行をラベルにする
            for j in range(i - 1, -1, -1):
                if lines[j].strip():
                    label = clean(lines[j])
                    break
        results.append((label, m.group(1)))
    return results


def extract_spawns(text: str) -> list[str]:
    return [
        f"{m.group('name').replace('**', '').strip()}\n{m.group('chance').strip()}"
        for m in SPAWN_RE.finditer(text)
    ]


def full_text(msg: dict) -> str:
    text = msg.get("content", "")
    for emb in msg.get("embeds", []):
        text += "\n" + (emb.get("description") or "")
        for f in emb.get("fields", []):
            text += f"\n{f['name']}\n{f['value']}"
    return text


def send(channel_id: str, content: str) -> None:
    api("POST", f"/channels/{channel_id}/messages", json={"content": content[:2000]})


def load_state() -> dict:
    try:
        with open(STATE_FILE, encoding="utf-8") as f:
            return json.load(f)
    except (FileNotFoundError, json.JSONDecodeError):
        return {"last_id": None, "seen_codes": []}


def save_state(state: dict) -> None:
    state["seen_codes"] = state["seen_codes"][-500:]
    with open(STATE_FILE, "w", encoding="utf-8") as f:
        json.dump(state, f, ensure_ascii=False, indent=2)


def main() -> None:
    state = load_state()

    # 初回は過去の投稿を一気に送らないよう、最新メッセージのIDを記録するだけ
    if state["last_id"] is None:
        latest = api("GET", f"/channels/{SOURCE_CHANNEL_ID}/messages", params={"limit": 1})
        if latest:
            state["last_id"] = latest[0]["id"]
        save_state(state)
        print("初期化しました。次回から新着を処理します。")
        return

    msgs = api(
        "GET",
        f"/channels/{SOURCE_CHANNEL_ID}/messages",
        params={"after": state["last_id"], "limit": 100},
    )
    msgs.sort(key=lambda m: int(m["id"]))  # 古い順に処理
    print(f"新着: {len(msgs)}件")

    try:
        for msg in msgs:
            text = full_text(msg)

            new_codes = [(l, c) for l, c in extract_codes(text) if c not in state["seen_codes"]]
            if new_codes:
                send(CODE_CHANNEL_ID, "\n".join(f"{l}: `{c}`" for l, c in new_codes))
                state["seen_codes"].extend(c for _, c in new_codes)

            spawns = extract_spawns(text)
            if spawns:
                send(SPAWN_CHANNEL_ID, "💀 **RARE SPAWNS**\n\n" + "\n\n".join(spawns))

            state["last_id"] = msg["id"]  # 処理できた所まで進める
    finally:
        save_state(state)


if __name__ == "__main__":
    main()
