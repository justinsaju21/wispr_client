"""Persistent configuration and Windows startup helper for Echo Client."""

from __future__ import annotations

import csv
import json
import re
import sys
import winreg
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

APP_DIR = Path(__file__).resolve().parent
CONFIG_PATH = APP_DIR / "config.json"
HISTORY_PATH = APP_DIR / "history.json"
STATS_PATH = APP_DIR / "stats.json"
RUN_KEY_PATH = r"Software\Microsoft\Windows\CurrentVersion\Run"
RUN_VALUE_NAME = "EchoClient"

HOTKEY_MAP: dict[str, int] = {
    "Alt + Caps Lock": 0x14,  # Alt + VK_CAPITAL (plain Caps Lock stays normal)
    "Caps Lock": 0x14,        # VK_CAPITAL
    "Right Ctrl": 0xA3,       # VK_RCONTROL
    "Right Alt": 0xA5,        # VK_RMENU
    "F8": 0x77,               # VK_F8
    "F9": 0x78,               # VK_F9
}

HOLD_DELAY_OPTIONS = ["0", "100", "180", "250", "350", "500"]

MODEL_OPTIONS = [
    "large-v3-turbo",
    "medium",
    "small",
    "base",
]

DEVICE_OPTIONS = [
    "cuda",
    "cpu",
]

LANGUAGE_OPTIONS = [
    "en",
    "auto",
    "hi",
    "es",
    "fr",
    "de",
    "ja",
    "zh",
    "ta",
    "ml",
]

DEFAULT_CONFIG: dict[str, Any] = {
    "hotkey": "Alt + Caps Lock",
    "hold_delay_ms": 180,
    "engine": "whisper",
    "model": "large-v3-turbo",
    "device": "cuda",
    "language": "en",
    "microphone": "Default",
    "smart_punctuation": True,
    "manglish_mode": True,
    "tap_to_toggle": True,
    "assistant_mode": False,
    "assistant_model": "llama3.2:3b",
    "restore_clipboard": True,
    "show_pill": True,
    "live_preview": True,
    "auto_duck_media": True,
    "sound_effects": True,
    "start_with_windows": False,
    "custom_words": "",
}


def load_config() -> dict[str, Any]:
    cfg = dict(DEFAULT_CONFIG)
    if CONFIG_PATH.exists():
        try:
            data = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
            if isinstance(data, dict):
                for key in DEFAULT_CONFIG:
                    if key in data:
                        cfg[key] = data[key]
        except Exception:
            pass
    # Keep startup toggle synced with actual registry state
    cfg["start_with_windows"] = is_startup_enabled()
    return cfg


def save_config(cfg: dict[str, Any]) -> None:
    clean = {k: cfg.get(k, DEFAULT_CONFIG[k]) for k in DEFAULT_CONFIG}
    CONFIG_PATH.write_text(json.dumps(clean, indent=2), encoding="utf-8")


def load_history(limit: int = 15) -> list[dict[str, str]]:
    if HISTORY_PATH.exists():
        try:
            data = json.loads(HISTORY_PATH.read_text(encoding="utf-8"))
            if isinstance(data, list):
                return data[:limit]
        except Exception:
            pass
    return []


def save_history(items: list[dict[str, str]], limit: int = 15) -> None:
    HISTORY_PATH.write_text(json.dumps(items[:limit], indent=2), encoding="utf-8")


_STOPWORDS = {
    "the", "and", "for", "are", "but", "not", "you", "all", "can", "had", "her",
    "was", "one", "our", "out", "day", "get", "has", "him", "his", "how", "man",
    "new", "now", "old", "see", "two", "way", "who", "did", "its", "let", "put",
    "say", "she", "too", "use", "that", "with", "have", "this", "will", "your",
    "from", "they", "know", "want", "been", "good", "much", "some", "time", "very",
    "when", "come", "here", "just", "like", "long", "make", "many", "more", "only",
    "over", "such", "take", "than", "them", "well", "were", "what", "into", "could",
    "also", "about", "there", "their", "which", "would", "these", "other", "going",
    "yeah", "okay", "right", "then", "still", "even", "really", "actually", "thing",
    "dont", "cant", "wont", "didnt", "isnt", "wasnt", "thats", "youre", "ive", "its",
}


def default_stats() -> dict[str, Any]:
    return {
        "total_words": 0,
        "total_chars": 0,
        "total_dictations": 0,
        "total_audio_sec": 0.0,
        "total_transcribe_ms": 0,
        "daily_words": {},
        "app_words": {},
        "hourly_words": {},
        "top_words": {},
        "manglish_dictations": 0,
        "longest_dictation_words": 0,
        "fastest_wpm": 0,
        "best_streak": 0,
    }


def load_stats() -> dict[str, Any]:
    stats = default_stats()
    if STATS_PATH.exists():
        try:
            data = json.loads(STATS_PATH.read_text(encoding="utf-8"))
            if isinstance(data, dict):
                for k in stats:
                    if k in data:
                        stats[k] = data[k]
                for dk in ("daily_words", "app_words", "hourly_words", "top_words"):
                    if not isinstance(stats[dk], dict):
                        stats[dk] = {}
                return stats
        except Exception:
            pass

    history = load_history(limit=50)
    if history:
        today = datetime.now().strftime("%Y-%m-%d")
        words = sum(len(item.get("text", "").split()) for item in history)
        chars = sum(len(item.get("text", "")) for item in history)
        stats["total_words"] = words
        stats["total_chars"] = chars
        stats["total_dictations"] = len(history)
        stats["daily_words"] = {today: words} if words else {}
        stats["longest_dictation_words"] = max((len(i.get("text", "").split()) for i in history), default=0)
        stats["best_streak"] = 1 if words else 0
        save_stats(stats)
    return stats


def save_stats(stats: dict[str, Any]) -> None:
    STATS_PATH.write_text(json.dumps(stats, indent=2), encoding="utf-8")


def record_dictation_stat(
    stats: dict[str, Any],
    text: str,
    audio_sec: float,
    transcribe_ms: int,
    app_name: str = "Unknown",
    manglish_words: Optional[set[str]] = None,
) -> dict[str, Any]:
    tokens = re.findall(r"[A-Za-z0-9']+", text.lower())
    words = len(text.split())
    now = datetime.now()
    today = now.strftime("%Y-%m-%d")
    hour_key = str(now.hour)

    stats["total_words"] = int(stats.get("total_words", 0)) + words
    stats["total_chars"] = int(stats.get("total_chars", 0)) + len(text)
    stats["total_dictations"] = int(stats.get("total_dictations", 0)) + 1
    stats["total_audio_sec"] = round(float(stats.get("total_audio_sec", 0.0)) + max(0.0, audio_sec), 2)
    stats["total_transcribe_ms"] = int(stats.get("total_transcribe_ms", 0)) + max(0, int(transcribe_ms))

    # Daily & hourly buckets
    daily = stats.setdefault("daily_words", {})
    daily[today] = int(daily.get(today, 0)) + words

    hourly = stats.setdefault("hourly_words", {})
    hourly[hour_key] = int(hourly.get(hour_key, 0)) + words

    # Per-app word counts
    clean_app = (app_name or "Unknown").strip()
    apps = stats.setdefault("app_words", {})
    apps[clean_app] = int(apps.get(clean_app, 0)) + words

    # Top non-stopword frequencies (keep bounded to top 150)
    top_w = stats.setdefault("top_words", {})
    used_manglish = False
    for tok in tokens:
        if len(tok) < 3 or tok.isdigit():
            continue
        if manglish_words and tok in manglish_words:
            used_manglish = True
        if tok in _STOPWORDS:
            continue
        top_w[tok] = int(top_w.get(tok, 0)) + 1
    if len(top_w) > 180:
        trimmed = sorted(top_w.items(), key=lambda kv: kv[1], reverse=True)[:150]
        stats["top_words"] = dict(trimmed)

    if used_manglish:
        stats["manglish_dictations"] = int(stats.get("manglish_dictations", 0)) + 1

    # Personal records
    if words > int(stats.get("longest_dictation_words", 0)):
        stats["longest_dictation_words"] = words
    if audio_sec >= 1.5 and words >= 4:
        wpm = int(round((words / audio_sec) * 60.0))
        if wpm > int(stats.get("fastest_wpm", 0)):
            stats["fastest_wpm"] = min(wpm, 350)

    streak = compute_streak(daily)
    if streak > int(stats.get("best_streak", 0)):
        stats["best_streak"] = streak

    save_stats(stats)
    return stats


def export_stats_csv(stats: dict[str, Any], out_path: Path) -> None:
    """Export daily word counts, top apps, and top words to a clean CSV file."""
    with out_path.open("w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        w.writerow(["Section", "Key", "Value"])
        w.writerow(["Overview", "Total Words", stats.get("total_words", 0)])
        w.writerow(["Overview", "Total Characters", stats.get("total_chars", 0)])
        w.writerow(["Overview", "Total Dictations", stats.get("total_dictations", 0)])
        w.writerow(["Overview", "Total Audio Seconds", stats.get("total_audio_sec", 0.0)])
        w.writerow(["Overview", "Manglish Dictations", stats.get("manglish_dictations", 0)])
        w.writerow(["Records", "Longest Dictation (words)", stats.get("longest_dictation_words", 0)])
        w.writerow(["Records", "Fastest Burst (WPM)", stats.get("fastest_wpm", 0)])
        w.writerow(["Records", "Best Streak (days)", stats.get("best_streak", 0)])
        for day, cnt in sorted((stats.get("daily_words") or {}).items()):
            w.writerow(["Daily Words", day, cnt])
        for app, cnt in sorted((stats.get("app_words") or {}).items(), key=lambda kv: kv[1], reverse=True):
            w.writerow(["Top Apps", app, cnt])
        for word, cnt in sorted((stats.get("top_words") or {}).items(), key=lambda kv: kv[1], reverse=True)[:50]:
            w.writerow(["Top Words", word, cnt])


def compute_streak(daily_words: dict[str, int]) -> int:
    streak = 0
    day = datetime.now().date()
    while True:
        key = day.strftime("%Y-%m-%d")
        if int(daily_words.get(key, 0)) > 0:
            streak += 1
            day -= timedelta(days=1)
        elif streak == 0:
            # Allow yesterday to keep streak alive if user hasn't dictated yet today
            y_key = (day - timedelta(days=1)).strftime("%Y-%m-%d")
            if int(daily_words.get(y_key, 0)) > 0:
                streak += 1
                day -= timedelta(days=2)
            else:
                break
        else:
            break
    return streak


def _startup_command() -> str:
    pythonw = Path(sys.prefix) / "Scripts" / "pythonw.exe"
    if not pythonw.exists():
        # Fall back to pythonw next to base python if inside venv
        alt = Path(sys.executable).with_name("pythonw.exe")
        pythonw = alt if alt.exists() else Path(sys.executable)
    app_py = APP_DIR / "app.py"
    return f'"{pythonw}" "{app_py}" --minimized'


def is_startup_enabled() -> bool:
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY_PATH, 0, winreg.KEY_READ) as key:
            winreg.QueryValueEx(key, RUN_VALUE_NAME)
            return True
    except OSError:
        return False


def set_startup_enabled(enabled: bool) -> None:
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY_PATH, 0, winreg.KEY_SET_VALUE) as key:
            if enabled:
                winreg.SetValueEx(key, RUN_VALUE_NAME, 0, winreg.REG_SZ, _startup_command())
            else:
                try:
                    winreg.DeleteValue(key, RUN_VALUE_NAME)
                except FileNotFoundError:
                    pass
    except OSError as exc:
        print(f"[WARN] Could not update Windows startup setting: {exc}")
