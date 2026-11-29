import json
import os
import re
import urllib.error
import urllib.request
from pathlib import Path

BASE_DIR = Path(__file__).parent
VERSE_FILE = BASE_DIR / "verse.txt"
SETTINGS_FILE = BASE_DIR / "settings.json"

ACCENT_COLOR = 11576575
FOOTER_TEXT = "-# Posted By Mint.lol"

DEFAULT_SETTINGS = {
    "webhook_url": "",
    "codes_webhook_url": "",
    "spawns_webhook_url": "",
    "auto_send": False,
    "verse_url": "",
}


def load_settings() -> dict:
    if not SETTINGS_FILE.exists():
        save_settings(DEFAULT_SETTINGS)
        return dict(DEFAULT_SETTINGS)
    try:
        data = json.loads(SETTINGS_FILE.read_text(encoding="utf-8"))
        if not isinstance(data, dict):
            data = {}
    except Exception:
        data = {}

    merged = dict(DEFAULT_SETTINGS)
    for key in ("webhook_url", "codes_webhook_url", "spawns_webhook_url", "verse_url"):
        if isinstance(data.get(key), str):
            merged[key] = data[key].strip()
    if isinstance(data.get("auto_send"), bool):
        merged["auto_send"] = data["auto_send"]
    return merged


def save_settings(settings: dict) -> None:
    SETTINGS_FILE.write_text(
        json.dumps(settings, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )


def download_verse(url: str) -> str:
    request = urllib.request.Request(
        url,
        headers={"User-Agent": "SpawnParser/1.0"},
    )
    with urllib.request.urlopen(request, timeout=30) as response:
        return response.read().decode("utf-8-sig", errors="replace")


settings = load_settings()
if settings.get("verse_url"):
    try:
        text = download_verse(settings["verse_url"])
        print("Verse: URLから最新データを取得しました")
    except Exception as exc:
        print(f"Verse URL取得失敗: {exc} / ローカルverse.txtを使用します")
        text = VERSE_FILE.read_text(encoding="utf-8-sig", errors="replace")
else:
    text = VERSE_FILE.read_text(encoding="utf-8-sig", errors="replace")


def parse_id_module(module_name: str) -> dict[int, str]:
    pattern = rf"{re.escape(module_name)}<concrete> := module:(.*?)(?=\n# |\Z)"
    m = re.search(pattern, text, re.DOTALL)
    if not m:
        return {}
    block = m.group(1)
    result = {}
    for name, val in re.findall(r"(\w+):int\s*=\s*(\d+)", block):
        result[int(val)] = name
    return result


CHAR_IDS = parse_id_module("CharacterIDs")
TYPE_IDS = parse_id_module("CharacterTypeIDs")


def format_character_name(name: str) -> str:
    if not name or name == "?" or name.startswith("[func]"):
        return name
    parts = [p for p in re.split(r"[_\s]+", name.strip()) if p]
    if not parts:
        return name
    return " ".join(word[0].upper() + word[1:].lower() for word in parts)


def resolve_character(char_field: str) -> str:
    m = re.search(r"CharacterId\s*:=\s*CharacterIDs\.(\w+)", char_field)
    if m:
        return format_character_name(m.group(1))
    m = re.search(r"GetFunc\s*:=\s*(\w+)", char_field)
    if m:
        return f"[func] {m.group(1)}"
    return format_character_name(char_field.strip())


def resolve_type(type_field: str) -> str:
    m = re.search(r"Type\s*:=\s*(\d+)", type_field)
    if m:
        type_id = int(m.group(1))
        type_name = TYPE_IDS.get(type_id, str(type_id))
        return f"{type_name} (id={type_id})"
    m = re.search(r"GetFunc\s*:=\s*(\w+)", type_field)
    if m:
        return f"[func] {m.group(1)}"
    return type_field.strip()


def parse_weekly_time(swt: str) -> str:
    h_m = re.search(
        r"([\d.]+)\s*\*\s*_Root\.OneHour\s*\+\s*([\d.]+)\s*\*\s*_Root\.OneMinute\s*\+\s*([\d.]+)\s*-\s*([\d.]+)\s*\*\s*_Root\.OneHour",
        swt,
    )
    if h_m:
        h = float(h_m.group(1))
        m = float(h_m.group(2))
        s = float(h_m.group(3))
        off = float(h_m.group(4))
        sign = "-" if off >= 0 else "+"
        return f"{int(h):02d}:{int(m):02d}:{int(s):02d} (UTC{sign}{int(abs(off))})"
    return swt.strip()


def find_matching_brace(s: str, start: int) -> int:
    depth = 0
    i = start
    while i < len(s):
        if s[i] == "{":
            depth += 1
        elif s[i] == "}":
            depth -= 1
            if depth == 0:
                return i
        i += 1
    return -1


main_line_match = re.search(r"MainScript\s*:=\s*array\{(.+)", text)
if not main_line_match:
    raise SystemExit("MainScriptが見つかりません")

main_content = main_line_match.group(1)
spawns = []
pattern_conditional = re.compile(
    r"if\s*\(GetRandomFloat\(0\.0,\s*1\.0\)\s*<=\s*([\d.]+)\)\s*then\s*event_action_spawn_character\{"
)

processed_spans = []

for m in pattern_conditional.finditer(main_content):
    prob = float(m.group(1))
    brace_start = m.end() - 1
    brace_end = find_matching_brace(main_content, brace_start)
    if brace_end == -1:
        continue
    block = main_content[brace_start + 1 : brace_end]
    processed_spans.append((m.start(), brace_end + 1))
    look_back = main_content[max(0, m.start() - 600) : m.start()]
    spawn_count_m = None
    for hit in re.finditer(r"SpawningAround(\d+)Level\d+", look_back):
        spawn_count_m = hit
    spawn_count = int(spawn_count_m.group(1)) if spawn_count_m else None
    swt_m = re.search(r"StartWeeklyTime\s*:=\s*([^,]+)", block)
    weekly_time = parse_weekly_time(swt_m.group(1)) if swt_m else "?"
    char_m = re.search(r"Character\s*:=\s*(spawn_character_[^,}]+)", block)
    character = resolve_character(char_m.group(1)) if char_m else "?"
    type_m = re.search(r"Type\s*:=\s*(spawn_type_[^,}]+)", block)
    spawn_type = resolve_type(type_m.group(1)) if type_m else "?"
    level_m = re.search(r"Level\s*:=\s*(\d+)", block)
    level = int(level_m.group(1)) if level_m else "?"
    amount_m = re.search(r"Amount\s*:=\s*(\d+)", block)
    amount = int(amount_m.group(1)) if amount_m else 1
    conveyor_m = re.search(r"OnLuckConveyor\s*:=\s*option\{(\d+)\}", block)
    conveyor = int(conveyor_m.group(1)) if conveyor_m else None

    spawns.append({
        "character": character,
        "level": level,
        "probability": prob,
        "spawn_type": spawn_type,
        "amount": amount,
        "conveyor": conveyor,
        "weekly_time": weekly_time,
        "conditional": True,
        "spawn_count": spawn_count,
    })

pattern_direct = re.compile(r"event_action_spawn_character\{")
for m in pattern_direct.finditer(main_content):
    if any(s <= m.start() < e for s, e in processed_spans):
        continue

    brace_start = m.end() - 1
    brace_end = find_matching_brace(main_content, brace_start)
    if brace_end == -1:
        continue
    block = main_content[brace_start + 1 : brace_end]

    swt_m = re.search(r"StartWeeklyTime\s*:=\s*([^,]+)", block)
    weekly_time = parse_weekly_time(swt_m.group(1)) if swt_m else "?"

    char_m = re.search(r"Character\s*:=\s*(spawn_character_[^,}]+)", block)
    character = resolve_character(char_m.group(1)) if char_m else "?"

    type_m = re.search(r"Type\s*:=\s*(spawn_type_[^,}]+)", block)
    spawn_type = resolve_type(type_m.group(1)) if type_m else "?"

    level_m = re.search(r"Level\s*:=\s*(\d+)", block)
    level = int(level_m.group(1)) if level_m else "?"

    amount_m = re.search(r"Amount\s*:=\s*(\d+)", block)
    amount = int(amount_m.group(1)) if amount_m else 1

    conveyor_m = re.search(r"OnLuckConveyor\s*:=\s*option\{(\d+)\}", block)
    conveyor = int(conveyor_m.group(1)) if conveyor_m else None

    spawns.append({
        "character": character,
        "level": level,
        "probability": None,
        "spawn_type": spawn_type,
        "amount": amount,
        "conveyor": conveyor,
        "weekly_time": weekly_time,
        "conditional": False,
    })

code_pattern = re.compile(
    r'([A-Za-z_]\w*):message\s*=\s*Verse\.MakeMessageLiteral\(tuple\(\[\]char,\[\]char\)\{\s*"[^"]*/EventScriptMessages\d+/[^"/]+",\s*"([^"\\]*?)\s*[-:]\s*(\d{6})"\s*\}\)',
    re.IGNORECASE,
)
codes = [(code, message.strip(), name) for name, message, code in code_pattern.findall(text)]

distribution_pattern = re.compile(
    r"NamedMessage\s*:=\s*option\s*\{\s*"
    r"(?:[\w.]+\.)?SpawningAround(\d+)Level(\d+)\s*"
    r"\}\s*,\s*CharacterName\s*:=\s*\"([^\"\\]+)\"",
    re.IGNORECASE,
)


def parse_distribution(source_text: str) -> list[dict]:
    found = []
    seen = set()
    for match in distribution_pattern.finditer(source_text):
        count = int(match.group(1))
        level = int(match.group(2))
        character = match.group(3).strip()
        key = (count, level, character.casefold())
        if key in seen:
            continue
        seen.add(key)
        found.append({
            "count": count,
            "level": level,
            "character": character,
            "code": f"SpawningAround{count}Level{level}",
        })
    return found


distribution_items = parse_distribution(text)

if codes:
    print("=== Codes ===")
    for code, message, message_name in codes:
        print(f"{code}  {message}")
else:
    print("=== Codes ===\nNot Found")

conditional = [s for s in spawns if s["conditional"]]
conditional.sort(key=lambda s: s["probability"] if s["probability"] is not None else 0, reverse=True)

print("\n=== Spawns ===")
print(f"{'#':<4} {'Character':<35} {'Level':<8} {'Chance':<10} {'Count'}")
print("-" * 72)
for i, s in enumerate(conditional, 1):
    char_name = format_character_name(str(s["character"]))
    prob_str = f"{s['probability']*100:.1f}%"
    count_str = f"{s['spawn_count']:,}" if s.get("spawn_count") is not None else "?"
    print(f"{i:<4} {char_name:<35} {s['level']:<8} {prob_str:<10} {count_str}")


def build_codes_payload(code_entries: list[tuple[str, str, str]]) -> dict:
    if code_entries:
        lines = [
            f"{message.strip()} - `{code.strip()}`\n"
            for code, message, _ in code_entries
            if message.strip() or code.strip()
        ]
        codes_body = "\n".join(lines) if lines else "No codes found"
    else:
        codes_body = "No codes found"

    return {
        "flags": 32768,
        "components": [
            {
                "type": 17,
                "accent_color": ACCENT_COLOR,
                "components": [
                    {"type": 10, "content": "### Codes"},
                    {"type": 14, "divider": True, "spacing": 1},
                    {"type": 10, "content": codes_body},
                    {"type": 14, "divider": True, "spacing": 1},
                    {"type": 10, "content": FOOTER_TEXT},
                ],
            }
        ],
    }


def build_spawns_payload(rare_spawns: list[dict], distribution_entries: list[dict]) -> dict | None:
    chances_by_level = {
        s["level"]: s.get("probability")
        for s in rare_spawns
    }

    if not distribution_entries:
        return None

    entry_blocks = []
    for item in distribution_entries:
        prob = chances_by_level.get(item["level"])
        chance_text = f"・{prob * 100:g}% chance" if prob is not None else ""
        entry_blocks.append(
            f'**{item["character"]}** | Level {item["level"]}\n'
            f'Around {item["count"]:,}{chance_text}'
        )
    group_body = "\n\n".join(entry_blocks) if entry_blocks else "No distribution entries found"
    if len(group_body) > 3500:
        group_body = group_body[:3450] + "\n…（続きはVerseデータを確認）"

    return {
        "flags": 32768,
        "components": [
            {
                "type": 17,
                "accent_color": ACCENT_COLOR,
                "components": [
                    {"type": 10, "content": "### Rare Spawn"},
                    {"type": 14, "divider": True, "spacing": 1},
                    {"type": 10, "content": group_body},
                    {"type": 14, "divider": True, "spacing": 1},
                    {"type": 10, "content": FOOTER_TEXT},
                ],
            }
        ],
    }


def send_to_discord(webhook_url: str, payload: dict) -> None:
    sep = "&" if "?" in webhook_url else "?"
    url = (
        webhook_url
        if "with_components=true" in webhook_url
        else f"{webhook_url}{sep}with_components=true"
    )

    data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    req = urllib.request.Request(
        url,
        data=data,
        headers={
            "Content-Type": "application/json",
            "User-Agent": "Mozilla/5.0",
        },
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=15) as resp:
        if resp.status not in (200, 204):
            raise RuntimeError(f"Discord API returned status {resp.status}")


fallback_webhook_url = settings["webhook_url"] or os.environ.get("DISCORD_WEBHOOK_URL", "").strip()
codes_webhook_url = (
    settings["codes_webhook_url"]
    or os.environ.get("DISCORD_CODES_WEBHOOK_URL", "").strip()
    or fallback_webhook_url
)
spawns_webhook_url = (
    settings["spawns_webhook_url"]
    or os.environ.get("DISCORD_SPAWNS_WEBHOOK_URL", "").strip()
    or fallback_webhook_url
)

auto_send = settings["auto_send"]
non_interactive = os.environ.get("STB_PARSE_NO_PROMPT") == "1"

if auto_send:
    should_send = True
    print("\nSending")
elif non_interactive:
    should_send = False
else:
    choice = input("\nSend to Discord (y/N): ").strip().lower()
    should_send = choice in ("y", "yes")

if should_send:
    if not non_interactive:
        if not codes_webhook_url:
            entered = input("Codes WebhookURL (空ならスキップ): ").strip()
            if entered:
                codes_webhook_url = entered
                settings["codes_webhook_url"] = entered
        if not spawns_webhook_url:
            entered = input("Spawns WebhookURL (空ならスキップ): ").strip()
            if entered:
                spawns_webhook_url = entered
                settings["spawns_webhook_url"] = entered
        if settings != load_settings():
            save_settings(settings)

    targets = []
    if codes_webhook_url:
        targets.append(("Codes", codes_webhook_url, build_codes_payload(codes)))

    spawns_payload = build_spawns_payload(conditional, distribution_items)
    if spawns_webhook_url and spawns_payload is not None:
        targets.append(("Spawns", spawns_webhook_url, spawns_payload))

    if not targets:
        print("No webhook URL or payload available; cancelled")
    else:
        for label, target_url, payload in targets:
            try:
                send_to_discord(target_url, payload)
                print(f"{label}: Sent")
            except urllib.error.HTTPError as e:
                err_body = e.read().decode("utf-8", errors="replace")
                print(f"{label}: Sending failed (HTTP {e.code}): {err_body}")
            except Exception as e:
                print(f"{label}: Sending failed: {e}")
else:
    print("Skip")
