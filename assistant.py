"""
Offline Voice Assistant for Echo Client powered by local Ollama (llama3.2:3b).

Features:
  - Lazy load on demand (keep_alive="10m") and instant VRAM unload (keep_alive=0).
  - Explicit mode toggle phrases ("echo client turn on/off voice assistant").
  - One-off trigger prefix ("echo, ...", "hey echo, ...") even in Dictation Mode.
  - Smart intent gate: routes commands to safe tools vs normal dictation.
  - Safety guardrail: risky actions (close_app, lock_pc) require explicit confirmation.
"""

from __future__ import annotations

import ast
import ctypes
from datetime import datetime
import json
import math
import operator
import os
from pathlib import Path
import re
import subprocess
import threading
import time
from typing import Any, Callable, Optional
import urllib.error
import urllib.parse
import urllib.request
import webbrowser

OLLAMA_URL = "http://127.0.0.1:11434"
DEFAULT_MODEL = "llama3.2:3b"
NOTES_PATH = Path(__file__).resolve().parent / "notes.md"

RISKY_TOOLS = {"close_app", "lock_pc"}

# Known Windows apps mapped to launch command & process names (for close confirmation)
APP_ALIASES: dict[str, tuple[str, list[str]]] = {
    "chrome": ('start "" chrome', ["chrome.exe"]),
    "google chrome": ('start "" chrome', ["chrome.exe"]),
    "browser": ('start "" chrome', ["chrome.exe"]),
    "brave": ('start "" brave', ["brave.exe"]),
    "edge": ('start "" msedge', ["msedge.exe"]),
    "calculator": ('start "" calc', ["CalculatorApp.exe", "calc.exe"]),
    "calc": ('start "" calc', ["CalculatorApp.exe", "calc.exe"]),
    "notepad": ('start "" notepad', ["notepad.exe"]),
    "vs code": ('start "" code', ["Code.exe"]),
    "vscode": ('start "" code', ["Code.exe"]),
    "code": ('start "" code', ["Code.exe"]),
    "explorer": ('start "" explorer', ["explorer.exe"]),
    "file explorer": ('start "" explorer', ["explorer.exe"]),
    "files": ('start "" explorer', ["explorer.exe"]),
    "terminal": ('start "" wt', ["WindowsTerminal.exe"]),
    "cmd": ('start "" cmd', ["cmd.exe"]),
    "powershell": ('start "" powershell', ["powershell.exe"]),
    "task manager": ('start "" taskmgr', ["Taskmgr.exe"]),
    "settings": ('start "" ms-settings:', ["SystemSettings.exe"]),
    "paint": ('start "" mspaint', ["mspaint.exe"]),
    "spotify": ('start "" spotify:', ["Spotify.exe"]),
    "whatsapp": ('start "" whatsapp:', ["WhatsApp.Root.exe"]),
    "discord": ('start "" discord:', ["Discord.exe"]),
    "word": ('start "" winword', ["WINWORD.EXE"]),
    "excel": ('start "" excel', ["EXCEL.EXE"]),
    "snipping tool": ('start "" snippingtool', ["SnippingTool.exe"]),
}

SITE_URLS: dict[str, str] = {
    "youtube": "https://www.youtube.com",
    "github": "https://github.com",
    "gmail": "https://mail.google.com",
    "chatgpt": "https://chatgpt.com",
    "google": "https://www.google.com",
    "reddit": "https://www.reddit.com",
    "linkedin": "https://www.linkedin.com",
    "whatsapp web": "https://web.whatsapp.com",
}

_SYSTEM_PROMPT = """You are an offline Windows voice assistant router.
Given the user's spoken sentence and whether a text box is currently focused (has_textbox), output ONLY a strict JSON object with NO extra text.

Two possible outputs:
1. Execute one or more PC actions:
   {"type":"action","actions":[{"tool":"<tool_name>","args":{...}}]}
2. Paste the text normally into a text box (dictation):
   {"type":"dictate","text":"<original sentence>"}

Available tools:
- open_app: {"name":"chrome|calculator|notepad|vscode|explorer|terminal|settings|task manager|spotify|whatsapp|discord|brave|edge|paint|word|excel"}
- close_app: {"name":"<same app name>"}
- calculate: {"expression":"<valid Python math expr, e.g. 0.18 * 4500 or 24 * 37>"}
- search_web: {"query":"<search terms>","site":"google|youtube|github"}
- open_url: {"site":"youtube|github|gmail|chatgpt|google|reddit|linkedin"}
- volume: {"action":"up|down|mute|unmute|set","level":0-100}
- media: {"action":"play_pause|next|prev"}
- set_timer: {"seconds":<int>,"label":"<short label>"}
- quick_note: {"text":"<note content>"}
- screenshot: {}
- lock_pc: {}
- mouse_rgb: {"color":"red|green|blue|purple|yellow|cyan|white|off"}
- wifi: {"action":"on|off"}
- bluetooth: {"action":"on|off"}
- brightness: {"action":"up|down|set","level":0-100}
- theme: {"mode":"dark|light"}

Rules:
- If the sentence is a normal message, email, reply, or statement NOT asking the computer to do a task -> return {"type":"dictate"}.
- If has_textbox is true and intent is ambiguous -> ALWAYS return {"type":"dictate"}.
- Only return {"type":"action"} when the user clearly intends to execute a command.
- Convert word math like "18 percent of 4500" -> "0.18 * 4500", "25 times 4" -> "25 * 4", "square root of 144" -> "sqrt(144)".
- Support multiple actions if the user asks for two things (e.g. "mute and open calculator").
- Fix obvious speech-to-text typos (e.g. "meat my laptop" / "moot my laptop" -> volume mute, "calc" -> calculator).
"""

# ---------------------------------------------------------------------------
# Trigger detection helpers
# ---------------------------------------------------------------------------
# Phonetic variants STT models commonly emit for "Echo"
_WAKE = r"(?:echo|eco|ekko|ecko|eko|ecco|ekho|aiko)"
_POLITE = r"(?:(?:can\s+you|could\s+you|would\s+you|please)\s+)*"

_ON_RE = re.compile(
    rf"^(?:hey\s+|ok(?:ay)?\s+)?(?:{_WAKE}(?:\s+client)?\s*[,:\-]?\s*)?(?:turn\s+on|enable|start|activate)\s+(?:the\s+)?voice\s+assistant[.!?]*$",
    re.IGNORECASE,
)
_OFF_RE = re.compile(
    rf"^(?:hey\s+|ok(?:ay)?\s+)?(?:{_WAKE}(?:\s+client)?\s*[,:\-]?\s*)?(?:turn\s+off|disable|stop|deactivate|exit|close)\s+(?:the\s+)?voice\s+assistant[.!?]*$",
    re.IGNORECASE,
)
_PREFIX_RE = re.compile(
    rf"^(?:hey\s+|ok(?:ay)?\s+)?{_WAKE}(?:\s+client)?\s*[,:\-]\s*(.+)$",
    re.IGNORECASE,
)
_PREFIX_LOOSE_RE = re.compile(
    rf"^(?:hey\s+|ok(?:ay)?\s+)?{_WAKE}(?:\s+client)?\s+(?:(?:can\s+you|could\s+you|would\s+you|please)\s+(.+)|{_POLITE}(open|close|launch|start|calculate|calc|compute|what\s+is|what's|search|google|youtube|mute|meat|unmute|volume|turn\s+up|turn\s+down|lower|raise|pause|play|resume|next|previous|skip|timer|set\s+a?\s*timer|note|take\s+a?\s*note|screenshot|lock|mouse|rgb)\b(.*))$",
    re.IGNORECASE,
)


def is_enable_command(text: str) -> bool:
    return bool(_ON_RE.match(text.strip()))


def is_disable_command(text: str) -> bool:
    return bool(_OFF_RE.match(text.strip()))


def extract_one_off_command(text: str) -> Optional[str]:
    """Return the stripped command if text starts with 'echo, ...' or 'hey echo open ...'."""
    s = text.strip()
    m = _PREFIX_RE.match(s)
    if m and m.group(1).strip():
        return m.group(1).strip()
    m2 = _PREFIX_LOOSE_RE.match(s)
    if m2:
        if m2.group(1):
            return m2.group(1).strip()
        return (m2.group(2) + m2.group(3)).strip()
    return None


# ---------------------------------------------------------------------------
# Safe AST Math Evaluator
# ---------------------------------------------------------------------------
_OPS = {
    ast.Add: operator.add,
    ast.Sub: operator.sub,
    ast.Mult: operator.mul,
    ast.Div: operator.truediv,
    ast.FloorDiv: operator.floordiv,
    ast.Mod: operator.mod,
    ast.Pow: operator.pow,
    ast.USub: operator.neg,
    ast.UAdd: operator.pos,
}
_FUNCS = {
    "sqrt": math.sqrt,
    "abs": abs,
    "round": round,
    "sin": math.sin,
    "cos": math.cos,
    "tan": math.tan,
    "log": math.log,
    "pi": math.pi,
}


def safe_eval_math(expr: str) -> str:
    clean = expr.strip().replace("^", "**").replace("×", "*").replace("÷", "/")
    # Handle "X% of Y"
    m = re.match(r"^\s*([\d.]+)\s*%\s*of\s*([\d.,]+)\s*$", clean, re.IGNORECASE)
    if m:
        clean = f"({m.group(1)}/100)*({m.group(2).replace(',', '')})"
    clean = clean.replace(",", "")

    tree = ast.parse(clean, mode="eval")

    def _eval(node: ast.AST) -> Any:
        if isinstance(node, ast.Expression):
            return _eval(node.body)
        if isinstance(node, ast.Constant) and isinstance(node.value, (int, float)):
            return node.value
        if isinstance(node, ast.BinOp) and type(node.op) in _OPS:
            return _OPS[type(node.op)](_eval(node.left), _eval(node.right))
        if isinstance(node, ast.UnaryOp) and type(node.op) in _OPS:
            return _OPS[type(node.op)](_eval(node.operand))
        if isinstance(node, ast.Name) and node.id in _FUNCS and isinstance(_FUNCS[node.id], float):
            return _FUNCS[node.id]
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id in _FUNCS:
            fn = _FUNCS[node.func.id]
            if callable(fn):
                return fn(*[_eval(a) for a in node.args])
        raise ValueError(f"Unsupported math expression: {expr}")

    val = _eval(tree)
    if isinstance(val, float) and val.is_integer():
        return f"{int(val):,}"
    if isinstance(val, float):
        return f"{round(val, 4):,}"
    return f"{val:,}"


# ---------------------------------------------------------------------------
# Fast local rule shortcut (0 ms for obvious commands)
# ---------------------------------------------------------------------------
def _try_fast_rule(command: str) -> Optional[list[dict[str, Any]]]:
    s = command.strip().rstrip(".!?")
    low = s.lower()

    # Open app
    m = re.match(r"^(?:open|launch|start)\s+(?:the\s+)?(.+)$", low)
    if m:
        target = m.group(1).strip()
        if target in APP_ALIASES:
            return [{"tool": "open_app", "args": {"name": target}}]
        if target in SITE_URLS:
            return [{"tool": "open_url", "args": {"site": target}}]

    # Close app
    m = re.match(r"^(?:close|quit|kill)\s+(?:the\s+)?(.+)$", low)
    if m and m.group(1).strip() in APP_ALIASES:
        return [{"tool": "close_app", "args": {"name": m.group(1).strip()}}]

    # Direct media/volume
    if re.match(r"^mute(?:\s+(?:the\s+|my\s+)?(?:volume|sound|audio|laptop|pc|computer|system|speakers?))?$", low):
        return [{"tool": "volume", "args": {"action": "mute"}}]
    if re.match(r"^unmute(?:\s+(?:the\s+|my\s+)?(?:volume|sound|audio|laptop|pc|computer|system|speakers?))?$", low):
        return [{"tool": "volume", "args": {"action": "unmute"}}]
    if low in ("volume up", "louder", "increase volume", "turn up volume", "turn up the volume"):
        return [{"tool": "volume", "args": {"action": "up"}}]
    if low in ("volume down", "quieter", "lower volume", "decrease volume", "turn down volume", "turn down the volume"):
        return [{"tool": "volume", "args": {"action": "down"}}]
    if low in ("pause", "pause music", "play", "resume", "play pause", "resume music"):
        return [{"tool": "media", "args": {"action": "play_pause"}}]
    if low in ("next song", "next track", "skip song", "skip"):
        return [{"tool": "media", "args": {"action": "next"}}]
    if low in ("previous song", "previous track", "prev song"):
        return [{"tool": "media", "args": {"action": "prev"}}]
    if low in ("take a screenshot", "screenshot", "capture screen"):
        return [{"tool": "screenshot", "args": {}}]
    if low in ("lock pc", "lock screen", "lock computer", "lock windows"):
        return [{"tool": "lock_pc", "args": {}}]

    # Quick note
    m = re.match(r"^(?:take a )?note[:\s]+(.+)$", s, re.IGNORECASE)
    if m:
        return [{"tool": "quick_note", "args": {"text": m.group(1).strip()}}]

    # Compound: "open chrome and search (for) X (on google/youtube/github)"
    m = re.match(
        r"^(?:open|launch)\s+(?:chrome|google chrome|browser)\s+(?:and\s+)?(?:search|look\s+up|google)(?:\s+for)?\s+(.+?)(?:\s+(?:on|in)\s+(youtube|google|github))?$",
        s,
        re.IGNORECASE,
    )
    if m:
        site = (m.group(2) or "google").lower()
        return [{"tool": "search_web", "args": {"site": site, "query": m.group(1).strip()}}]

    # Search: "search for X on youtube", "search X on google", "google X", "search X"
    m = re.match(
        r"^(?:search|look\s+up)\s+(?:for\s+)?(.+?)\s+(?:on|in)\s+(youtube|google|github)$",
        s,
        re.IGNORECASE,
    )
    if m:
        return [{"tool": "search_web", "args": {"site": m.group(2).lower(), "query": m.group(1).strip()}}]

    m = re.match(r"^(?:search\s+)?(youtube|google|github)\s+(?:for\s+)?(.+)$", s, re.IGNORECASE)
    if m:
        return [{"tool": "search_web", "args": {"site": m.group(1).lower(), "query": m.group(2).strip()}}]

    m = re.match(r"^(?:search(?:\s+for)?|look\s+up)\s+(.+)$", s, re.IGNORECASE)
    if m:
        return [{"tool": "search_web", "args": {"site": "google", "query": m.group(1).strip()}}]

    # Mouse RGB
    m = re.match(r"^(?:mouse|rgb)\s+(red|green|blue|purple|yellow|cyan|white|off)$", low)
    if m:
        return [{"tool": "mouse_rgb", "args": {"color": m.group(1)}}]

    # Wi-Fi / Bluetooth
    m = re.match(r"^(turn\s+on|enable|on)\s+wi[\s-]?fi$|^wi[\s-]?fi\s+on$", low)
    if m:
        return [{"tool": "wifi", "args": {"action": "on"}}]
    m = re.match(r"^(turn\s+off|disable|off)\s+wi[\s-]?fi$|^wi[\s-]?fi\s+off$", low)
    if m:
        return [{"tool": "wifi", "args": {"action": "off"}}]
    m = re.match(r"^(turn\s+on|enable|on)\s+bluetooth$|^bluetooth\s+on$", low)
    if m:
        return [{"tool": "bluetooth", "args": {"action": "on"}}]
    m = re.match(r"^(turn\s+off|disable|off)\s+bluetooth$|^bluetooth\s+off$", low)
    if m:
        return [{"tool": "bluetooth", "args": {"action": "off"}}]

    # Screen brightness
    m = re.match(r"^(?:set\s+)?brightness(?:\s+to)?\s+(\d{1,3})\s*%?$", low)
    if m:
        return [{"tool": "brightness", "args": {"action": "set", "level": int(m.group(1))}}]
    if low in ("brightness up", "increase brightness", "brighter"):
        return [{"tool": "brightness", "args": {"action": "up"}}]
    if low in ("brightness down", "decrease brightness", "dimmer", "lower brightness"):
        return [{"tool": "brightness", "args": {"action": "down"}}]

    # Dark / Light mode
    if low in ("dark mode", "switch to dark mode", "turn on dark mode", "enable dark mode"):
        return [{"tool": "theme", "args": {"mode": "dark"}}]
    if low in ("light mode", "switch to light mode", "turn on light mode", "enable light mode"):
        return [{"tool": "theme", "args": {"mode": "light"}}]

    return None


# ---------------------------------------------------------------------------
# Win32 Media / Volume helpers
# ---------------------------------------------------------------------------
_VK_MEDIA_NEXT = 0xB0
_VK_MEDIA_PREV = 0xB1
_VK_MEDIA_PLAY_PAUSE = 0xB3
_VK_VOLUME_MUTE = 0xAD
_VK_VOLUME_DOWN = 0xAE
_VK_VOLUME_UP = 0xAF
_KEYEVENTF_KEYUP = 0x0002


def _tap_vk(vk: int, times: int = 1) -> None:
    user32 = ctypes.windll.user32
    for _ in range(times):
        user32.keybd_event(vk, 0, 0, 0)
        user32.keybd_event(vk, 0, _KEYEVENTF_KEYUP, 0)
        time.sleep(0.015)


def _set_master_volume(level: int) -> None:
    import comtypes
    from pycaw.pycaw import AudioUtilities, IAudioEndpointVolume

    level = max(0, min(100, int(level)))
    comtypes.CoInitialize()
    try:
        devices = AudioUtilities.GetSpeakers()
        vol = devices.EndpointVolume.QueryInterface(IAudioEndpointVolume)
        vol.SetMasterVolumeLevelScalar(level / 100.0, None)
    finally:
        comtypes.CoUninitialize()


def _set_master_mute(mute: bool) -> None:
    import comtypes
    from pycaw.pycaw import AudioUtilities, IAudioEndpointVolume

    comtypes.CoInitialize()
    try:
        devices = AudioUtilities.GetSpeakers()
        vol = devices.EndpointVolume.QueryInterface(IAudioEndpointVolume)
        vol.SetMute(1 if mute else 0, None)
    finally:
        comtypes.CoUninitialize()


def _set_karnage_mouse_rgb(color_name: str) -> bool:
    """Optional integration with Karnage Templar mouse (VID 0x32C2) if hidapi is present."""
    try:
        import hid
        cmap = {"red": 0, "green": 1, "blue": 2, "purple": 3, "yellow": 4, "cyan": 5, "white": 6}
        mode = 1 if color_name == "off" else 3
        color = cmap.get(color_name, 3)
        for d in hid.enumerate(0x32C2):
            if d["usage_page"] == 0xFF0F and d["interface_number"] == 2:
                pid = d["product_id"]
                cmd = 0x20 if pid == 0x0024 else 0x60
                length = 32 if pid == 0x0024 else 16
                pkt = [0] * length
                pkt[0] = 0x0E
                pkt[1] = cmd
                pkt[8] = (mode & 0x1F) | 0xC0
                pkt[10] = (4 & 0x07) | 0x88
                pkt[11] = (color & 0x07) | 0x08
                dev = hid.device()
                dev.open_path(d["path"])
                dev.write(pkt)
                dev.close()
                return True
    except Exception:
        pass
    return False


# ---------------------------------------------------------------------------
# VoiceAssistant (Ollama client + action executor)
# ---------------------------------------------------------------------------
class VoiceAssistant:
    def __init__(self, model: str = DEFAULT_MODEL) -> None:
        self.model = model
        self.loaded = False
        self._lock = threading.Lock()

    def _post_json(self, path: str, payload: dict[str, Any], timeout: float = 15.0) -> dict[str, Any]:
        req = urllib.request.Request(
            f"{OLLAMA_URL}{path}",
            data=json.dumps(payload).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return json.loads(resp.read().decode("utf-8"))

    def _is_ollama_up(self) -> bool:
        try:
            with urllib.request.urlopen(f"{OLLAMA_URL}/api/tags", timeout=1.5):
                return True
        except Exception:
            return False

    def _ensure_ollama_running(self) -> bool:
        if self._is_ollama_up():
            return True
        # Auto-start Ollama silently in the background if installed
        try:
            creation_flags = getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000)
            subprocess.Popen(
                ["ollama", "serve"],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                creationflags=creation_flags,
            )
            for _ in range(20):
                time.sleep(0.4)
                if self._is_ollama_up():
                    return True
        except Exception:
            pass
        return False

    def load_model(self) -> tuple[bool, str]:
        with self._lock:
            if not self._ensure_ollama_running():
                self.loaded = False
                return False, "Could not start Ollama (is it installed?)"
            try:
                self._post_json(
                    "/api/generate",
                    {"model": self.model, "prompt": "", "keep_alive": "15m"},
                    timeout=35.0,
                )
                self.loaded = True
                return True, f"Voice assistant ready ({self.model})"
            except Exception as exc:
                self.loaded = False
                return False, f"Ollama unavailable: {exc}"

    def unload_model(self) -> None:
        with self._lock:
            self.loaded = False
            try:
                self._post_json(
                    "/api/generate",
                    {"model": self.model, "prompt": "", "keep_alive": 0},
                    timeout=5.0,
                )
            except Exception:
                pass

    def route(self, text: str, has_textbox: bool, force_command: bool = False) -> dict[str, Any]:
        """Return {'type': 'action', 'actions': [...]} or {'type': 'dictate', 'text': text}."""
        # 1. Instant local rules (0 ms!)
        fast = _try_fast_rule(text)
        if fast is not None:
            return {"type": "action", "actions": fast}

        # 2. Local Ollama NLP intent gate + tool calling
        user_msg = f"has_textbox={str(has_textbox and not force_command).lower()}\nutterance={text}"
        try:
            data = self._post_json(
                "/api/chat",
                {
                    "model": self.model,
                    "messages": [
                        {"role": "system", "content": _SYSTEM_PROMPT},
                        {"role": "user", "content": user_msg},
                    ],
                    "format": "json",
                    "stream": False,
                    "keep_alive": "15m",
                    "options": {"temperature": 0.0, "num_predict": 160},
                },
                timeout=12.0,
            )
            self.loaded = True
            raw = str((data.get("message") or {}).get("content", "")).strip()
            parsed = json.loads(raw)
            if isinstance(parsed, dict) and parsed.get("type") == "action" and isinstance(parsed.get("actions"), list):
                actions = [a for a in parsed["actions"] if isinstance(a, dict) and a.get("tool")]
                if actions:
                    return {"type": "action", "actions": actions}
        except Exception as exc:
            print(f"[ASSISTANT] Route error: {exc}")

        return {"type": "dictate", "text": text}

    def describe_action(self, action: dict[str, Any]) -> str:
        tool = action.get("tool", "")
        args = action.get("args") or {}
        if tool == "close_app":
            return f"Close {str(args.get('name', 'app')).title()}?"
        if tool == "lock_pc":
            return "Lock your PC?"
        if tool == "wifi" and str(args.get("action", "")).lower() == "off":
            return "Turn off Wi-Fi?"
        return f"Run {tool}?"

    def execute_action(
        self,
        action: dict[str, Any],
        on_timer_done: Optional[Callable[[str], None]] = None,
    ) -> tuple[str, str, Optional[str]]:
        """Execute a single safe action. Returns (title, detail, copy_text)."""
        tool = str(action.get("tool", "")).lower()
        args = action.get("args") or {}

        if tool == "open_app":
            name = str(args.get("name", "")).strip().lower()
            entry = APP_ALIASES.get(name)
            cmd = entry[0] if entry else f'start "" "{name}"'
            subprocess.Popen(cmd, shell=True, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000))
            return "Opened app", name.title(), None

        if tool == "close_app":
            name = str(args.get("name", "")).strip().lower()
            entry = APP_ALIASES.get(name)
            procs = entry[1] if entry else [f"{name}.exe"]
            for p in procs:
                subprocess.Popen(f'taskkill /IM "{p}" /F', shell=True)
            return "Closed app", name.title(), None

        if tool == "calculate":
            expr = str(args.get("expression", "")).strip()
            result = safe_eval_math(expr)
            return f"{expr} =", result, result

        if tool == "search_web":
            query = str(args.get("query", "")).strip()
            site = str(args.get("site", "google")).lower()
            q = urllib.parse.quote_plus(query)
            if site == "youtube":
                url = f"https://www.youtube.com/results?search_query={q}"
            elif site == "github":
                url = f"https://github.com/search?q={q}"
            else:
                url = f"https://www.google.com/search?q={q}"
            webbrowser.open(url)
            return f"Searching {site.title()}", query, None

        if tool == "open_url":
            site = str(args.get("site", "google")).strip().lower()
            url = SITE_URLS.get(site, site if site.startswith("http") else f"https://{site}.com")
            webbrowser.open(url)
            return "Opened site", site.title(), None

        if tool == "volume":
            act = str(args.get("action", "")).lower()
            if act == "mute":
                try:
                    _set_master_mute(True)
                except Exception:
                    _tap_vk(_VK_VOLUME_MUTE)
                return "Volume", "Muted", None
            if act == "unmute":
                try:
                    _set_master_mute(False)
                except Exception:
                    _tap_vk(_VK_VOLUME_MUTE)
                return "Volume", "Unmuted", None
            if act == "up":
                _tap_vk(_VK_VOLUME_UP, times=5)
                return "Volume", "Turned up", None
            if act == "down":
                _tap_vk(_VK_VOLUME_DOWN, times=5)
                return "Volume", "Turned down", None
            if act == "set":
                lvl = max(0, min(100, int(args.get("level", 50))))
                _set_master_volume(lvl)
                return "Volume", f"Set to {lvl}%", None

        if tool == "media":
            act = str(args.get("action", "")).lower()
            if act == "play_pause":
                _tap_vk(_VK_MEDIA_PLAY_PAUSE)
                return "Media", "Play / Pause", None
            if act == "next":
                _tap_vk(_VK_MEDIA_NEXT)
                return "Media", "Next track", None
            if act == "prev":
                _tap_vk(_VK_MEDIA_PREV)
                return "Media", "Previous track", None

        if tool == "set_timer":
            secs = max(1, int(args.get("seconds", 60)))
            label = str(args.get("label", "Timer")).strip() or "Timer"

            def _wait() -> None:
                time.sleep(secs)
                if on_timer_done:
                    on_timer_done(label)

            threading.Thread(target=_wait, daemon=True).start()
            nice = f"{secs // 60}m {secs % 60}s" if secs >= 60 else f"{secs}s"
            return f"Timer set ({nice})", label, None

        if tool == "quick_note":
            note = str(args.get("text", "")).strip()
            stamp = datetime.now().strftime("%Y-%m-%d %H:%M")
            with NOTES_PATH.open("a", encoding="utf-8") as fh:
                fh.write(f"- [{stamp}] {note}\n")
            return "Saved note", note, None

        if tool == "screenshot":
            # Win+Shift+S opens Snipping Tool overlay cleanly
            os.system('powershell -NoProfile -Command "$ws = New-Object -ComObject WScript.Shell; Start-Process ms-screenclip:"')
            return "Screenshot", "Snipping Tool opened", None

        if tool == "lock_pc":
            ctypes.windll.user32.LockWorkStation()
            return "PC Locked", "Session locked", None

        if tool == "mouse_rgb":
            col = str(args.get("color", "purple")).lower()
            ok = _set_karnage_mouse_rgb(col)
            return "Mouse RGB", f"Set to {col.title()}" if ok else "Mouse not found", None

        if tool in ("wifi", "bluetooth"):
            act = "On" if str(args.get("action", "on")).lower() == "on" else "Off"
            kind = "WiFi" if tool == "wifi" else "Bluetooth"
            label = "Wi-Fi" if tool == "wifi" else "Bluetooth"
            ps = (
                "Add-Type -AssemblyName System.Runtime.WindowsRuntime; "
                "$asTask = ([System.WindowsRuntimeSystemExtensions].GetMethods() | Where-Object { $_.Name -eq 'AsTask' -and $_.GetParameters().Count -eq 1 -and $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncOperation`1' })[0]; "
                "Function Await($t,$r){ $net=$asTask.MakeGenericMethod($r).Invoke($null,@($t)); $net.Wait(-1)|Out-Null; $net.Result }; "
                "[Windows.Devices.Radios.Radio,Windows.System.Devices,ContentType=WindowsRuntime]|Out-Null; "
                "[Windows.Devices.Radios.RadioAccessStatus,Windows.System.Devices,ContentType=WindowsRuntime]|Out-Null; "
                "Await ([Windows.Devices.Radios.Radio]::RequestAccessAsync()) ([Windows.Devices.Radios.RadioAccessStatus]) | Out-Null; "
                "$radios = Await ([Windows.Devices.Radios.Radio]::GetRadiosAsync()) ([System.Collections.Generic.IReadOnlyList[Windows.Devices.Radios.Radio]]); "
                f"$r = $radios | Where-Object {{ $_.Kind -eq '{kind}' }}; "
                f"if ($r) {{ Await ($r.SetStateAsync([Windows.Devices.Radios.RadioState]::{act})) ([Windows.Devices.Radios.RadioAccessStatus]) | Out-Null }}"
            )
            creation_flags = getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000)
            subprocess.Popen(["powershell", "-NoProfile", "-Command", ps], creationflags=creation_flags)
            return label, f"Turned {act.upper()}", None

        if tool == "brightness":
            act = str(args.get("action", "set")).lower()
            if act == "set":
                lvl = max(0, min(100, int(args.get("level", 60))))
                ps = f"(Get-WmiObject -Namespace root/WMI -Class WmiMonitorBrightnessMethods).WmiSetBrightness(1, {lvl})"
                msg = f"Set to {lvl}%"
            elif act == "up":
                ps = "$c=(Get-WmiObject -Namespace root/WMI -Class WmiMonitorBrightness).CurrentBrightness; (Get-WmiObject -Namespace root/WMI -Class WmiMonitorBrightnessMethods).WmiSetBrightness(1, [Math]::Min(100,$c+15))"
                msg = "Turned up"
            else:
                ps = "$c=(Get-WmiObject -Namespace root/WMI -Class WmiMonitorBrightness).CurrentBrightness; (Get-WmiObject -Namespace root/WMI -Class WmiMonitorBrightnessMethods).WmiSetBrightness(1, [Math]::Max(5,$c-15))"
                msg = "Turned down"
            creation_flags = getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000)
            subprocess.Popen(["powershell", "-NoProfile", "-Command", ps], creationflags=creation_flags)
            return "Brightness", msg, None

        if tool == "theme":
            is_light = 1 if str(args.get("mode", "dark")).lower() == "light" else 0
            ps = (
                f"Set-ItemProperty -Path 'HKCU:\\Software\\Microsoft\\Windows\\CurrentVersion\\Themes\\Personalize' -Name AppsUseLightTheme -Value {is_light}; "
                f"Set-ItemProperty -Path 'HKCU:\\Software\\Microsoft\\Windows\\CurrentVersion\\Themes\\Personalize' -Name SystemUsesLightTheme -Value {is_light}"
            )
            creation_flags = getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000)
            subprocess.Popen(["powershell", "-NoProfile", "-Command", ps], creationflags=creation_flags)
            return "Windows Theme", "Light Mode" if is_light else "Dark Mode", None

        raise ValueError(f"Unknown tool: {tool}")
