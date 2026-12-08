```python
import datetime
import json
import math
import os
import random
import time
import urllib.error
import urllib.parse
import urllib.request
from zoneinfo import ZoneInfo

TIMEZONE_NAME = os.environ.get("POLL_TIMEZONE", "America/Los_Angeles")
DISCORD_API_VERSION = "v10"
DISCORD_MAX_QUESTION_CHARS = 300
DISCORD_MAX_ANSWER_CHARS = 55
DISCORD_MAX_DURATION_HOURS = 720
FALLBACK_BANTER = "Board Game Club check-in!"

# Short, minimal title formats (date is injected dynamically as M/D)
TITLE_TEMPLATES = [
    "Wednesday {date} - Who's In?",
    "Game Night {date} — Can you join?",
    "Wednesday {date} — Board Game Night?",
    "Table Check {date} — Who's playing?",
    "Wednesday {date} — In for games?",
    "Wednesday {date} — Roll call!",
    "Game Night {date} — Who's at the table?",
    "Wednesday {date} — Ready to roll?",
    "Board Games {date} — Can you make it?",
    "Wednesday {date} — Seat check!",
    "Game Night {date} — Who's joining?",
    "Wednesday {date} — Down for games?",
    "Tabletop Night {date} — Who's in?",
    "Wednesday {date} — Meeple check!",
    "Game Night {date} — Are you in?",
    "Wednesday {date} — Let's play! Who's in?",
    "Board Game Club {date} — RSVP!",
    "Wednesday {date} — Who's showing up?",
]

# Strictly affirmative pairs (never negative)
YES_OPTIONS = [
    ("🫡", "I'm in!"),
    ("🤩", "Count me in!"),
    ("🎲", "Yes, rolling in!"),
    ("🙌", "Yes!"),
    ("🔥", "Ready to play!"),
    ("✅", "I'll be there!"),
    ("🎉", "Save me a seat!"),
    ("🃏", "Deal me in!"),
    ("♟️", "I'm down!"),
    ("⚔️", "Reporting for duty!"),
    ("🏆", "Yes — let's go!"),
    ("🥳", "Wouldn't miss it!"),
    ("👍", "Yep, see you there!"),
    ("✨", "Locked in!"),
    ("🧙", "My meeple is ready!"),
]

# Strictly negative pairs (never affirmative)
NO_OPTIONS = [
    ("🙂‍↔️", "Not this week"),
    ("😢", "Can't make it"),
    ("❌", "Out this week"),
    ("🛋️", "Sitting this one out"),
    ("🙅", "No, sorry!"),
    ("💤", "Skipping this week"),
    ("🫠", "Swamped this week"),
    ("😬", "No can do"),
    ("🚫", "Count me out"),
    ("🗓️", "Busy this Wednesday"),
    ("👋", "Maybe next week!"),
    ("😭", "Sadly out"),
    ("☔", "Taking a rain check"),
    ("🥲", "Missing this one"),
    ("⏭️", "Pass for this week"),
]

# Tier 1: High-signal gaming, tabletop, fantasy, sci-fi & comics
TIER_1_TERMS = [
    "game", "chess", "dice", "card", "board", "deck", "poker",
    "monopoly", "puzzle", "bingo", "trivia", "arcade", "tetris", "mario",
    "wizard", "knight", "queen", "dragon", "magic", "spell", "potion",
    "sword", "shield", "castle", "pirate", "ninja", "monster", "ghost",
    "skeleton", "vampire", "zombie", "goblin", "giant", "unicorn",
    "space", "alien", "robot", "rocket", "astronaut", "planet", "galaxy",
    "universe", "laser", "ufo", "hero", "villain", "batman", "superman",
    "jedi", "yoda", "vader", "nerd", "geek",
]

# Tier 2: Tech, math & science fallback
TIER_2_TERMS = [
    "computer", "keyboard", "code", "program", "software", "wifi",
    "internet", "hacker", "pixel", "console", "math", "number",
    "algebra", "geometry", "infinity", "atom", "science", "physics",
    "chemistry", "gravity", "element", "electron", "neutron", "proton",
    "quantum", "dinosaur", "history",
]


def clamp_text(text: str, max_len: int) -> str:
    cleaned = " ".join((text or "").split()).strip()
    if len(cleaned) <= max_len:
        return cleaned
    if max_len <= 1:
        return cleaned[:max_len]
    return cleaned[: max_len - 1].rstrip() + "…"


def get_target_wednesday(now_local: datetime.datetime) -> datetime.date:
    # Monday = 0, Tuesday = 1, Wednesday = 2, ..., Sunday = 6
    today = now_local.date()
    weekday = today.weekday()
    if weekday <= 2:
        days_ahead = 2 - weekday
        candidate = today + datetime.timedelta(days=days_ahead)
        close_dt = datetime.datetime.combine(
            candidate, datetime.time(22, 0), tzinfo=now_local.tzinfo
        )
        # If triggered manually on Wednesday at/after 10:00 PM, target next Wednesday
        if now_local >= close_dt:
            candidate = candidate + datetime.timedelta(days=7)
        return candidate
    days_ahead = (2 - weekday) % 7
    return today + datetime.timedelta(days=days_ahead)


def compute_duration_hours(now_local: datetime.datetime, target_wed: datetime.date) -> int:
    close_dt = datetime.datetime.combine(
        target_wed, datetime.time(22, 0), tzinfo=now_local.tzinfo
    )
    remaining_seconds = (close_dt - now_local).total_seconds()
    hours = math.ceil(remaining_seconds / 3600.0)
    return max(1, min(DISCORD_MAX_DURATION_HOURS, int(hours)))


def _search_icanhazdadjoke_term(term: str, headers: dict[str, str], timeout: int = 8) -> list[str]:
    query = urllib.parse.urlencode({"term": term, "limit": 30, "page": 1})
    url = f"https://icanhazdadjoke.com/search?{query}"
    req = urllib.request.Request(url, headers=headers, method="GET")
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        data = json.loads(resp.read().decode("utf-8", errors="replace"))

    total_pages = int(data.get("total_pages") or 0)
    results = data.get("results") or []

    if total_pages > 1:
        page = random.randint(1, total_pages)
        query = urllib.parse.urlencode({"term": term, "limit": 30, "page": page})
        url = f"https://icanhazdadjoke.com/search?{query}"
        req = urllib.request.Request(url, headers=headers, method="GET")
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            page_data = json.loads(resp.read().decode("utf-8", errors="replace"))
            results = page_data.get("results") or results

    return [
        (item.get("joke") or "").strip()
        for item in results
        if (item.get("joke") or "").strip()
    ]


def fetch_fresh_banter() -> str:
    headers = {
        "Accept": "application/json",
        "User-Agent": "BoardGameClubBot (https://github.com/board-game-club-poll-bot)",
    }
    search_plan = (
        random.sample(TIER_1_TERMS, k=min(6, len(TIER_1_TERMS)))
        + random.sample(TIER_2_TERMS, k=min(4, len(TIER_2_TERMS)))
    )

    for term in search_plan:
        try:
            jokes = [j for j in _search_icanhazdadjoke_term(term, headers) if j]
            if jokes:
                return clamp_text(random.choice(jokes), 280)
        except (urllib.error.URLError, urllib.error.HTTPError, TimeoutError, ValueError, json.JSONDecodeError):
            time.sleep(0.25)
            continue

    # Final fallback: single random joke endpoint, then non-stored text if blank/failed
    try:
        req = urllib.request.Request("https://icanhazdadjoke.com/", headers=headers, method="GET")
        with urllib.request.urlopen(req, timeout=8) as resp:
            data = json.loads(resp.read().decode("utf-8", errors="replace"))
            joke_text = (data.get("joke") or "").strip()
            if joke_text:
                return clamp_text(joke_text, 280)
    except (urllib.error.URLError, urllib.error.HTTPError, TimeoutError, ValueError, json.JSONDecodeError):
        pass

    return FALLBACK_BANTER


def build_poll_payload(now_local: datetime.datetime) -> dict:
    target_wed = get_target_wednesday(now_local)
    short_date = f"{target_wed.month}/{target_wed.day}"
    duration_hours = compute_duration_hours(now_local, target_wed)

    title_template = random.choice(TITLE_TEMPLATES)
    question_text = clamp_text(
        title_template.format(date=short_date),
        DISCORD_MAX_QUESTION_CHARS,
    )

    yes_emoji, yes_label = random.choice(YES_OPTIONS)
    no_emoji, no_label = random.choice(NO_OPTIONS)

    return {
        "poll": {
            "question": {"text": question_text},
            "answers": [
                {
                    "poll_media": {
                        "text": clamp_text(yes_label, DISCORD_MAX_ANSWER_CHARS),
                        "emoji": {"name": yes_emoji},
                    }
                },
                {
                    "poll_media": {
                        "text": clamp_text(no_label, DISCORD_MAX_ANSWER_CHARS),
                        "emoji": {"name": no_emoji},
                    }
                },
            ],
            "duration": duration_hours,
            "allow_multiselect": False,
        }
    }


def post_channel_message(token: str, channel_id: str, payload: dict) -> None:
    url = f"https://discord.com/api/{DISCORD_API_VERSION}/channels/{channel_id}/messages"
    body = json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(
        url,
        data=body,
        headers={
            "Authorization": f"Bot {token}",
            "Content-Type": "application/json",
            "User-Agent": "BoardGameClubPollBot (https://github.com, 1.0)",
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=15) as resp:
            status = resp.getcode()
            resp_body = resp.read().decode("utf-8", errors="replace")
            if status not in (200, 201):
                raise RuntimeError(f"Unexpected Discord HTTP status {status}: {resp_body}")
    except urllib.error.HTTPError as exc:
        err_body = exc.read().decode("utf-8", errors="replace")
        raise RuntimeError(f"Discord API error HTTP {exc.code}: {err_body}") from exc


def main() -> None:
    token = os.environ.get("DISCORD_BOT_TOKEN", "").strip()
    channel_id = os.environ.get("DISCORD_CHANNEL_ID", "").strip()
    if not token:
        raise RuntimeError("Missing DISCORD_BOT_TOKEN environment variable.")
    if not channel_id:
        raise RuntimeError("Missing DISCORD_CHANNEL_ID environment variable.")

    tz = ZoneInfo(TIMEZONE_NAME)
    now_local = datetime.datetime.now(tz)

    # 1. Post the clean, minimal native poll first
    poll_payload = build_poll_payload(now_local)
    post_channel_message(token, channel_id, poll_payload)
    print("Successfully posted minimal native Discord poll.")

    # 2. Fetch fresh runtime banter and post it right AFTER the poll
    banter = fetch_fresh_banter()
    post_channel_message(token, channel_id, {"content": f"🎲 {banter}"})
    print("Successfully posted follow-up banter message.")


if __name__ == "__main__":
    main()

```
