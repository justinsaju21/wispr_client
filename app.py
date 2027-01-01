"""
Echo Client - Local offline voice dictation with a clean dark-mode UI.

- Hold Caps Lock (or your chosen hotkey) anywhere to speak.
- Release to transcribe locally with faster-whisper and paste into the active box.
- Settings persist automatically in config.json (including Start with Windows).
- Pass --minimized to start silently in the system tray.
"""

from __future__ import annotations

import ctypes
from ctypes import wintypes
from datetime import datetime
import gc
import os
import queue
import site
import sys
import threading
import time
from pathlib import Path
from typing import Any, Optional

# ---------------------------------------------------------------------------
# Make pip-installed NVIDIA CUDA DLLs visible to CTranslate2 on Windows
# ---------------------------------------------------------------------------
def _register_nvidia_dlls() -> None:
    if os.name != "nt":
        return
    roots = list(site.getsitepackages())
    venv_sp = Path(sys.prefix) / "Lib" / "site-packages"
    if venv_sp.exists() and str(venv_sp) not in roots:
        roots.insert(0, str(venv_sp))

    dll_dirs: list[str] = []
    for root in roots:
        nvidia_dir = Path(root) / "nvidia"
        if not nvidia_dir.is_dir():
            continue
        for sub in nvidia_dir.iterdir():
            bin_dir = sub / "bin"
            if bin_dir.is_dir():
                p = str(bin_dir)
                dll_dirs.append(p)
                try:
                    os.add_dll_directory(p)
                except OSError:
                    pass
    if dll_dirs:
        os.environ["PATH"] = ";".join(dll_dirs) + ";" + os.environ.get("PATH", "")


_register_nvidia_dlls()

import numpy as np
import pyperclip
import pystray
import sounddevice as sd
from faster_whisper import WhisperModel
from PIL import Image, ImageDraw

from config import (
    APP_DIR,
    HOTKEY_MAP,
    default_stats,
    load_config,
    load_history,
    load_stats,
    record_dictation_stat,
    save_config,
    save_history,
    save_stats,
    set_startup_enabled,
)

LOGO_PNG = APP_DIR / "assets" / "logo.png"
from assistant import (
    RISKY_TOOLS,
    VoiceAssistant,
    extract_one_off_command,
    is_disable_command,
    is_enable_command,
)
from manglish import COMMON_MANGLISH_WORDS, MANGLISH_PROMPT, transliterate_malayalam
from media import MediaDucker
from sounds import play_end, play_start
from ui import AMBER, BLUE, GREEN, RED, FlowUI

_MANGLISH_SET = {w.lower() for w in COMMON_MANGLISH_WORDS}

_FRIENDLY_APP_NAMES = {
    "chrome.exe": "Chrome",
    "brave.exe": "Brave",
    "msedge.exe": "Edge",
    "firefox.exe": "Firefox",
    "code.exe": "VS Code",
    "antigravity ide.exe": "Antigravity",
    "cursor.exe": "Cursor",
    "windowsterminal.exe": "Terminal",
    "powershell.exe": "PowerShell",
    "whatsapp.root.exe": "WhatsApp",
    "discord.exe": "Discord",
    "slack.exe": "Slack",
    "telegram.exe": "Telegram",
    "notion.exe": "Notion",
    "notepad.exe": "Notepad",
    "winword.exe": "Word",
    "excel.exe": "Excel",
    "outlook.exe": "Outlook",
    "explorer.exe": "Explorer",
}


_NO_PASTE_CLASSES = {
    "Progman",
    "WorkerW",
    "Shell_TrayWnd",
    "Shell_SecondaryTrayWnd",
    "NotifyIconOverflowWindow",
    "SysListView32",
    "DirectUIHWND",
}


class _GUITHREADINFO(ctypes.Structure):
    _fields_ = [
        ("cbSize", wintypes.DWORD),
        ("flags", wintypes.DWORD),
        ("hwndActive", wintypes.HWND),
        ("hwndFocus", wintypes.HWND),
        ("hwndCapture", wintypes.HWND),
        ("hwndMenuOwner", wintypes.HWND),
        ("hwndMoveSize", wintypes.HWND),
        ("hwndCaret", wintypes.HWND),
        ("rcCaret", wintypes.RECT),
    ]


def _window_class(hwnd: int) -> str:
    buf = ctypes.create_unicode_buffer(256)
    n = user32.GetClassNameW(hwnd, buf, 256)
    return buf.value if n > 0 else ""


_NON_TEXT_UIA_TYPES = {
    50000,  # Button
    50002,  # CheckBox
    50005,  # Hyperlink
    50006,  # Image
    50007,  # ListItem
    50011,  # MenuItem
    50013,  # RadioButton
    50014,  # ScrollBar
    50019,  # TabItem
    50021,  # ToolBar
    50024,  # TreeItem
    50037,  # TitleBar
}

_CHAT_AND_EDITOR_APPS = {
    "WhatsApp",
    "Discord",
    "Slack",
    "Telegram",
    "VS Code",
    "Antigravity",
    "Cursor",
    "Notion",
    "Notepad",
    "Word",
    "Terminal",
    "PowerShell",
}


def _has_pasteable_target() -> bool:
    """Best-effort check whether a text input / editable area is currently focused."""
    try:
        hwnd = user32.GetForegroundWindow()
        if not hwnd:
            return False

        fg_cls = _window_class(hwnd)
        if fg_cls in _NO_PASTE_CLASSES:
            return False

        tid = user32.GetWindowThreadProcessId(hwnd, None)
        gui = _GUITHREADINFO()
        gui.cbSize = ctypes.sizeof(_GUITHREADINFO)
        if tid and user32.GetGUIThreadInfo(tid, ctypes.byref(gui)):
            focus_hwnd = gui.hwndFocus or hwnd
            focus_cls = _window_class(focus_hwnd)
            if focus_cls in _NO_PASTE_CLASSES:
                return False
            if gui.hwndCaret or (gui.rcCaret.bottom - gui.rcCaret.top) > 0:
                return True
            if any(k in focus_cls for k in ("Edit", "RichEdit", "Scintilla", "ConsoleWindowClass", "CASCADIA_HOSTING_WINDOW_CLASS")):
                return True
        else:
            focus_cls = fg_cls

        active_app = _get_active_app_name()

        # UI Automation check for Chrome / WebView2 / Electron / modern XAML apps
        try:
            import comtypes
            import comtypes.client

            comtypes.CoInitialize()
            try:
                uia = comtypes.client.CreateObject(
                    "{ff48dba4-60ef-4201-aa87-54103eef594e}",
                    interface=comtypes.client.GetModule("UIAutomationCore.dll").IUIAutomation,
                )
                el = uia.GetFocusedElement()
                if el:
                    ct = el.CurrentControlType
                    # Edit=50004, ComboBox=50003
                    if ct in (50004, 50003):
                        return True
                    # Definitely non-text UI element (Button, Image, ListItem, etc.)
                    if ct in _NON_TEXT_UIA_TYPES:
                        return False
                    if ct == 50030:  # Document
                        # WebView2/Electron chat & editor apps (e.g. WhatsApp) often omit ValuePattern
                        if active_app in _CHAT_AND_EDITOR_APPS:
                            return True
                        try:
                            vp = el.GetCurrentPattern(10002)  # UIA_ValuePatternId
                            if vp:
                                return True
                        except Exception:
                            pass
                        try:
                            is_ro = el.GetCurrentPropertyValue(30093)  # UIA_ValueIsReadOnlyPropertyId
                            if is_ro is False:
                                return True
                        except Exception:
                            pass
                        return False
                    # WhatsApp/WebView2 contenteditable often surfaces as Group(50026)/Pane(50033)/Custom(50025)/Text(50020)
                    if active_app in _CHAT_AND_EDITOR_APPS and ct in (50020, 50025, 50026, 50032, 50033):
                        return True
                    return False
            finally:
                comtypes.CoUninitialize()
        except Exception:
            pass

        return fg_cls not in _NO_PASTE_CLASSES
    except Exception:
        return True


def _get_active_app_name() -> str:
    """Return a friendly name for the currently focused Windows app."""
    try:
        hwnd = user32.GetForegroundWindow()
        if not hwnd:
            return "Unknown"
        pid = wintypes.DWORD(0)
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        if not pid.value:
            return "Unknown"
        PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
        hproc = kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, pid.value)
        if not hproc:
            return "Unknown"
        try:
            buf = ctypes.create_unicode_buffer(512)
            size = wintypes.DWORD(512)
            if kernel32.QueryFullProcessImageNameW(hproc, 0, buf, ctypes.byref(size)):
                exe = Path(buf.value).name.lower()
                if exe in _FRIENDLY_APP_NAMES:
                    return _FRIENDLY_APP_NAMES[exe]
                return Path(buf.value).stem.replace("_", " ").title()
        finally:
            kernel32.CloseHandle(hproc)
    except Exception:
        pass
    return "Unknown"

# ---------------------------------------------------------------------------
# Audio & transcription constants
# ---------------------------------------------------------------------------
SAMPLE_RATE = 16000
CHANNELS = 1
MIN_DURATION_SEC = 0.25
TAIL_RECORD_SEC = 0.12
MIN_RMS = 0.003

BASE_PUNCT_PROMPT = (
    "Hello, how are you? This is a clear, properly capitalized and punctuated sentence. "
    "Yes, let's get that done right away!"
)

HALLUCINATION_PHRASES = {
    "thank you.",
    "thank you",
    "thank you for watching.",
    "thanks for watching.",
    "please subscribe.",
    "bye.",
    "you",
}

# ---------------------------------------------------------------------------
# Win32 constants & structs
# ---------------------------------------------------------------------------
user32 = ctypes.WinDLL("user32", use_last_error=True)
kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)

WH_KEYBOARD_LL = 13
WM_KEYDOWN = 0x0100
WM_KEYUP = 0x0101
WM_SYSKEYDOWN = 0x0104
WM_SYSKEYUP = 0x0105
WM_QUIT = 0x0012
LLKHF_INJECTED = 0x10

VK_CAPITAL = 0x14
VK_CONTROL = 0x11
VK_SHIFT = 0x10
VK_MENU = 0x12
VK_LMENU = 0xA4
VK_RMENU = 0xA5
VK_V = 0x56
VK_MENU_MASK = 0xE8  # Unassigned key used to suppress Alt menu-bar / Chrome ⋮ focus

INPUT_KEYBOARD = 1
KEYEVENTF_KEYUP = 0x0002
ULONG_PTR = ctypes.c_size_t


class KBDLLHOOKSTRUCT(ctypes.Structure):
    _fields_ = [
        ("vkCode", wintypes.DWORD),
        ("scanCode", wintypes.DWORD),
        ("flags", wintypes.DWORD),
        ("time", wintypes.DWORD),
        ("dwExtraInfo", ULONG_PTR),
    ]


class KEYBDINPUT(ctypes.Structure):
    _fields_ = [
        ("wVk", wintypes.WORD),
        ("wScan", wintypes.WORD),
        ("dwFlags", wintypes.DWORD),
        ("time", wintypes.DWORD),
        ("dwExtraInfo", ULONG_PTR),
    ]


class MOUSEINPUT(ctypes.Structure):
    _fields_ = [
        ("dx", wintypes.LONG),
        ("dy", wintypes.LONG),
        ("mouseData", wintypes.DWORD),
        ("dwFlags", wintypes.DWORD),
        ("time", wintypes.DWORD),
        ("dwExtraInfo", ULONG_PTR),
    ]


class HARDWAREINPUT(ctypes.Structure):
    _fields_ = [
        ("uMsg", wintypes.DWORD),
        ("wParamL", wintypes.WORD),
        ("wParamH", wintypes.WORD),
    ]


class _INPUT_UNION(ctypes.Union):
    _fields_ = [
        ("ki", KEYBDINPUT),
        ("mi", MOUSEINPUT),
        ("hi", HARDWAREINPUT),
    ]


class INPUT(ctypes.Structure):
    _fields_ = [
        ("type", wintypes.DWORD),
        ("u", _INPUT_UNION),
    ]


HOOKPROC = ctypes.WINFUNCTYPE(ctypes.c_ssize_t, ctypes.c_int, wintypes.WPARAM, wintypes.LPARAM)

user32.SetWindowsHookExW.argtypes = [ctypes.c_int, HOOKPROC, wintypes.HINSTANCE, wintypes.DWORD]
user32.SetWindowsHookExW.restype = wintypes.HANDLE
user32.CallNextHookEx.argtypes = [wintypes.HANDLE, ctypes.c_int, wintypes.WPARAM, wintypes.LPARAM]
user32.CallNextHookEx.restype = ctypes.c_ssize_t
user32.UnhookWindowsHookEx.argtypes = [wintypes.HANDLE]
user32.UnhookWindowsHookEx.restype = wintypes.BOOL
user32.GetMessageW.argtypes = [ctypes.POINTER(wintypes.MSG), wintypes.HWND, wintypes.UINT, wintypes.UINT]
user32.GetMessageW.restype = wintypes.BOOL
user32.PostThreadMessageW.argtypes = [wintypes.DWORD, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
user32.PostThreadMessageW.restype = wintypes.BOOL
user32.SendInput.argtypes = [wintypes.UINT, ctypes.POINTER(INPUT), ctypes.c_int]
user32.SendInput.restype = wintypes.UINT
user32.GetAsyncKeyState.argtypes = [ctypes.c_int]
user32.GetAsyncKeyState.restype = ctypes.c_short
kernel32.GetCurrentThreadId.restype = wintypes.DWORD
kernel32.GetModuleHandleW.argtypes = [wintypes.LPCWSTR]
kernel32.GetModuleHandleW.restype = wintypes.HMODULE
kernel32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
kernel32.OpenProcess.restype = wintypes.HANDLE
kernel32.QueryFullProcessImageNameW.argtypes = [wintypes.HANDLE, wintypes.DWORD, wintypes.LPWSTR, ctypes.POINTER(wintypes.DWORD)]
kernel32.QueryFullProcessImageNameW.restype = wintypes.BOOL
kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
kernel32.CloseHandle.restype = wintypes.BOOL
user32.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
user32.GetWindowThreadProcessId.restype = wintypes.DWORD
user32.GetGUIThreadInfo.argtypes = [wintypes.DWORD, ctypes.POINTER(_GUITHREADINFO)]
user32.GetGUIThreadInfo.restype = wintypes.BOOL
user32.GetClassNameW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
user32.GetClassNameW.restype = ctypes.c_int


def _is_modifier_held() -> bool:
    for vk in (VK_SHIFT, VK_CONTROL, VK_MENU):
        if user32.GetAsyncKeyState(vk) & 0x8000:
            return True
    return False


def _is_alt_held() -> bool:
    return bool(user32.GetAsyncKeyState(VK_MENU) & 0x8000)


def _mask_alt_menu() -> None:
    """Send an unassigned key tap so releasing Alt won't focus Chrome's ⋮ menu."""
    events = (INPUT * 2)(
        INPUT(type=INPUT_KEYBOARD, u=_INPUT_UNION(ki=KEYBDINPUT(wVk=VK_MENU_MASK, wScan=0, dwFlags=0, time=0, dwExtraInfo=0))),
        INPUT(type=INPUT_KEYBOARD, u=_INPUT_UNION(ki=KEYBDINPUT(wVk=VK_MENU_MASK, wScan=0, dwFlags=KEYEVENTF_KEYUP, time=0, dwExtraInfo=0))),
    )
    user32.SendInput(2, events, ctypes.sizeof(INPUT))


def _send_ctrl_v() -> None:
    def key_input(vk: int, flags: int = 0) -> INPUT:
        inp = INPUT()
        inp.type = INPUT_KEYBOARD
        inp.u.ki = KEYBDINPUT(wVk=vk, wScan=0, dwFlags=flags, time=0, dwExtraInfo=0)
        return inp

    # Ensure Alt / Shift aren't stuck down from a combo hotkey (e.g. Alt + Caps Lock)
    release_events: list[INPUT] = []
    for vk in (VK_LMENU, VK_RMENU, VK_MENU, VK_SHIFT):
        if user32.GetAsyncKeyState(vk) & 0x8000:
            release_events.append(key_input(vk, KEYEVENTF_KEYUP))
    if release_events:
        arr = (INPUT * len(release_events))(*release_events)
        user32.SendInput(len(release_events), arr, ctypes.sizeof(INPUT))
        time.sleep(0.03)

    events = (INPUT * 4)(
        key_input(VK_CONTROL, 0),
        key_input(VK_V, 0),
        key_input(VK_V, KEYEVENTF_KEYUP),
        key_input(VK_CONTROL, KEYEVENTF_KEYUP),
    )
    user32.SendInput(4, events, ctypes.sizeof(INPUT))


def _paste_text(text: str, restore_clipboard: bool = True) -> None:
    prev_clipboard: Optional[str] = None
    if restore_clipboard:
        try:
            prev_clipboard = pyperclip.paste()
        except Exception:
            prev_clipboard = None

    pyperclip.copy(text)
    time.sleep(0.03)
    _send_ctrl_v()

    if restore_clipboard and prev_clipboard is not None:
        def _restore() -> None:
            time.sleep(0.25)
            try:
                if pyperclip.paste() == text:
                    pyperclip.copy(prev_clipboard)
            except Exception:
                pass

        threading.Thread(target=_restore, daemon=True).start()


def _list_microphones() -> tuple[list[str], dict[str, int]]:
    names = ["Default"]
    name_to_index: dict[str, int] = {}
    seen: set[str] = set()
    try:
        for idx, dev in enumerate(sd.query_devices()):
            if dev.get("max_input_channels", 0) > 0:
                name = str(dev.get("name", "")).strip()
                if name and name not in seen:
                    seen.add(name)
                    # Keep dropdown labels tidy
                    display = name[:38] + "…" if len(name) > 39 else name
                    names.append(display)
                    name_to_index[display] = idx
    except Exception:
        pass
    return names, name_to_index


def _make_tray_icon(color: str) -> Image.Image:
    size = 64
    if LOGO_PNG.exists():
        try:
            base = Image.open(LOGO_PNG).convert("RGBA").resize((size, size), Image.Resampling.LANCZOS)
            draw = ImageDraw.Draw(base)
            # Crisp live status dot in bottom-right corner with dark halo
            draw.ellipse((40, 40, 62, 62), fill="#0A0A0D")
            draw.ellipse((43, 43, 59, 59), fill=color)
            return base
        except Exception:
            pass
    img = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)
    draw.ellipse((4, 4, size - 4, size - 4), fill="#16161C", outline="#2E2E3A", width=3)
    draw.ellipse((18, 18, size - 18, size - 18), fill=color)
    return img


# ---------------------------------------------------------------------------
# Main application
# ---------------------------------------------------------------------------
class EchoClientApp:
    def __init__(self, start_minimized: bool = False) -> None:
        self.config: dict[str, Any] = load_config()
        self.history: list[dict[str, str]] = load_history()
        self.stats: dict[str, Any] = load_stats()
        self._mic_options, self._mic_index_map = _list_microphones()

        self.model: Optional[WhisperModel] = None
        self._tinyasr: Any = None
        self._engine_loaded = "none"
        self._model_lock = threading.Lock()
        self._transcribe_lock = threading.Lock()
        self.ducker = MediaDucker(duck_factor=0.18)
        self.assistant = VoiceAssistant(model=str(self.config.get("assistant_model", "llama3.2:3b")))
        self.config["assistant_mode"] = False  # Always start unloaded (0 GB VRAM) until activated
        self._current_app_name = "Unknown"
        self.device_label = "loading..."
        self.last_transcript = self.history[0]["text"] if self.history else ""

        self._target_vk = HOTKEY_MAP.get(self.config.get("hotkey", "Alt + Caps Lock"), VK_CAPITAL)
        self._recording = False
        self._key_held = False
        self._alt_down = False
        self._press_time = 0.0
        self._toggle_latched = False
        self._busy = False
        self._delay_timer: Optional[threading.Timer] = None
        self._delay_lock = threading.Lock()
        self._cmd_queue: queue.Queue[str] = queue.Queue()
        self._stream: Optional[sd.InputStream] = None
        self._audio_chunks: list[np.ndarray] = []
        self._audio_lock = threading.Lock()

        self._stop_event = threading.Event()
        self._hook_thread_id: Optional[int] = None
        self._hook_handle = None
        self._hook_proc_ref = None

        self.tray: Optional[pystray.Icon] = None
        self.ui = FlowUI(
            config=self.config,
            mic_options=self._mic_options,
            history=self.history,
            stats=self.stats,
            on_config_change=self._on_config_change,
            on_clear_history=self._on_clear_history,
            on_reset_stats=self._on_reset_stats,
            on_quit=self.quit,
            start_minimized=start_minimized,
        )

    # ---------------- Config & History ----------------
    def _on_config_change(self, new_cfg: dict[str, Any], reload_model: bool) -> None:
        prev_startup = self.config.get("start_with_windows", False)
        prev_assistant = bool(self.config.get("assistant_mode", False))
        self.config = dict(new_cfg)
        self._target_vk = HOTKEY_MAP.get(self.config.get("hotkey", "Caps Lock"), VK_CAPITAL)
        save_config(self.config)

        if self.config["start_with_windows"] != prev_startup:
            set_startup_enabled(bool(self.config["start_with_windows"]))

        if bool(self.config.get("assistant_mode", False)) != prev_assistant:
            if self.config["assistant_mode"]:
                threading.Thread(target=self._activate_assistant, daemon=True).start()
            else:
                threading.Thread(target=self._deactivate_assistant, daemon=True).start()

        if not self.config["show_pill"]:
            self.ui.hide_pill()

        if reload_model:
            threading.Thread(target=self._load_model, daemon=True).start()

    def _activate_assistant(self) -> None:
        self.config["assistant_mode"] = True
        self.ui.set_assistant_active(True)
        self.ui.show_action_toast("Voice Assistant", f"Loading {self.assistant.model}…")
        ok, msg = self.assistant.load_model()
        if ok:
            self.ui.show_action_toast("Voice Assistant ON", f"{self.assistant.model} ready · say 'turn off voice assistant' to unload")
        else:
            self.config["assistant_mode"] = False
            self.ui.set_assistant_active(False)
            self.ui.show_action_toast("Assistant Error", msg)

    def _deactivate_assistant(self) -> None:
        self.config["assistant_mode"] = False
        self.ui.set_assistant_active(False)
        self.assistant.unload_model()
        self.ui.show_action_toast("Voice Assistant OFF", "Model unloaded · GPU VRAM freed")

    def _handle_assistant_actions(self, actions: list[dict[str, Any]]) -> None:
        def _run_one(act: dict[str, Any]) -> None:
            try:
                title, detail, copy_text = self.assistant.execute_action(
                    act,
                    on_timer_done=lambda lbl: (
                        play_end(),
                        self.ui.show_action_toast("Timer Finished!", lbl),
                    ),
                )
                if copy_text:
                    pyperclip.copy(copy_text)
                self.ui.show_action_toast(title, detail, copy_text=copy_text)
            except Exception as exc:
                self.ui.show_action_toast("Action failed", str(exc))

        for act in actions:
            tool = str(act.get("tool", "")).lower()
            args = act.get("args") or {}
            needs_confirm = tool in RISKY_TOOLS or (tool == "wifi" and str(args.get("action", "")).lower() == "off")
            if needs_confirm:
                prompt = self.assistant.describe_action(act)
                self.ui.show_action_toast(
                    "Confirm Action",
                    prompt,
                    confirm_cb=lambda a=act: threading.Thread(target=_run_one, args=(a,), daemon=True).start(),
                )
            else:
                _run_one(act)

    def _on_clear_history(self) -> None:
        self.history = []
        save_history(self.history)
        self.ui.push_history(self.history)

    def _on_reset_stats(self) -> None:
        self.stats = default_stats()
        save_stats(self.stats)
        self.ui.push_stats(self.stats)

    def _append_history(self, text: str) -> None:
        entry = {
            "time": datetime.now().strftime("%I:%M %p · %b %d"),
            "text": text,
        }
        self.history.insert(0, entry)
        self.history = self.history[:15]
        save_history(self.history)
        self.ui.push_history(self.history)

    def _build_initial_prompt(self) -> Optional[str]:
        parts: list[str] = []
        if self.config.get("smart_punctuation", True):
            parts.append(BASE_PUNCT_PROMPT)
        if self.config.get("manglish_mode", True):
            parts.append(MANGLISH_PROMPT)
        custom = str(self.config.get("custom_words", "")).strip()
        if custom:
            parts.append(f"Vocabulary: {custom}.")
        return " ".join(parts) if parts else None

    # ---------------- Status sync ----------------
    def _set_state(self, state: str, device_label: Optional[str] = None) -> None:
        if device_label is not None:
            self.device_label = device_label
        self.ui.set_status(state, device_label=self.device_label)
        if self.tray:
            colors = {
                "loading": AMBER,
                "ready": GREEN,
                "recording": RED,
                "transcribing": BLUE,
                "error": RED,
            }
            hk = self.config.get("hotkey", "Caps Lock")
            titles = {
                "loading": "Echo Client (Loading model...)",
                "ready": f"Echo Client ({self.device_label}) - Hold {hk}",
                "recording": "Echo Client - Listening...",
                "transcribing": "Echo Client - Transcribing...",
                "error": "Echo Client - Error",
            }
            self.tray.icon = _make_tray_icon(colors.get(state, GREEN))
            self.tray.title = titles.get(state, "Echo Client")

    def _pill_show(self, text: str, color: str) -> None:
        if self.config.get("show_pill", True):
            self.ui.show_pill(text, color)

    # ---------------- Speech engine (Whisper / TinyASR) ----------------
    def _is_engine_ready(self) -> bool:
        return (self.model is not None) if self._engine_loaded == "whisper" else (self._tinyasr is not None)

    def _load_model(self) -> None:
        if not self._model_lock.acquire(blocking=False):
            return
        try:
            engine = self.config.get("engine", "whisper")
            if engine == "tinyasr":
                self._set_state("loading", "TinyASR · loading")
                self._pill_show("Loading TinyASR...", AMBER)
                print("[INFO] Loading Telegram TinyASR on CPU (~34 MB/pack)...")
                # Free Whisper GPU VRAM immediately when switching to TinyASR
                self.model = None
                gc.collect()
                try:
                    from tinyasr_kit import Transcriber
                    lang_cfg = self.config.get("language", "en")
                    if lang_cfg in ("", "auto", None):
                        langs = ["en", "ml"] if self.config.get("manglish_mode", True) else ["en"]
                    else:
                        langs = [lang_cfg]
                    self._tinyasr = Transcriber(languages=langs, paragraphs=False)
                    self._engine_loaded = "tinyasr"
                    label = f"TinyASR · {'+'.join(langs)} · CPU"
                    self._set_state("ready", label)
                    self.ui.hide_pill()
                    print(f"[READY] Loaded {label}.")
                    return
                except Exception as exc:
                    print(f"[WARN] TinyASR load failed ({exc}). Falling back to Whisper...")
                    self._tinyasr = None
                    engine = "whisper"

            # Default: faster-whisper (GPU with CPU fallback)
            self._tinyasr = None
            model_name = self.config.get("model", "large-v3-turbo")
            device = self.config.get("device", "cuda")
            self._set_state("loading", f"{model_name} · loading")
            self._pill_show(f"Loading {model_name}...", AMBER)
            print(f"[INFO] Loading '{model_name}' on {device.upper()}...")

            try:
                compute_type = "float16" if device == "cuda" else "int8"
                loaded = WhisperModel(model_name, device=device, compute_type=compute_type)
                label = f"{model_name} · {'GPU' if device == 'cuda' else 'CPU'}"
            except Exception as exc:
                print(f"[WARN] {device.upper()} load failed ({exc}). Falling back to CPU 'small' (int8)...")
                loaded = WhisperModel("small", device="cpu", compute_type="int8")
                label = "small · CPU"

            self.model = loaded
            self._engine_loaded = "whisper"
            self._set_state("ready", label)
            self.ui.hide_pill()
            print(f"[READY] Loaded {label}.")
        finally:
            self._model_lock.release()

    def _run_transcribe(self, audio: np.ndarray, lang: Optional[str], vad_ms: int = 350) -> str:
        if self._engine_loaded == "tinyasr" and self._tinyasr is not None:
            ta_lang = None if lang in ("", "auto", None) else lang
            # Force English pack when Assistant Mode is ON or Manglish mode is OFF
            # so tinylid never misclassifies short English commands as Malayalam.
            if ta_lang is None and (self.config.get("assistant_mode", False) or not self.config.get("manglish_mode", True)):
                ta_lang = "en"
            res = self._tinyasr.transcribe(audio, language=ta_lang)
            return str(getattr(res, "text", "") or "").strip()

        if self.model is None:
            return ""
        segments, _ = self.model.transcribe(
            audio,
            language=lang,
            beam_size=1,
            vad_filter=True,
            vad_parameters={"min_silence_duration_ms": vad_ms},
            condition_on_previous_text=False,
            initial_prompt=self._build_initial_prompt(),
        )
        return " ".join(seg.text.strip() for seg in segments).strip()

    # ---------------- Audio recording ----------------
    def _audio_callback(self, indata: np.ndarray, frames: int, time_info, status) -> None:
        with self._audio_lock:
            if self._recording:
                chunk = indata[:, 0].copy()
                self._audio_chunks.append(chunk)
                rms = float(np.sqrt(np.mean(np.square(chunk))))
                self.ui.set_audio_level(min(1.0, rms * 14.0))

    def _start_recording(self) -> None:
        if self._recording or self._busy or not self._is_engine_ready():
            return
        with self._audio_lock:
            self._audio_chunks = []
            self._recording = True
        self._current_app_name = _get_active_app_name()

        mic_name = self.config.get("microphone", "Default")
        device_idx = self._mic_index_map.get(mic_name) if mic_name != "Default" else None

        try:
            self._stream = sd.InputStream(
                samplerate=SAMPLE_RATE,
                channels=CHANNELS,
                dtype="float32",
                blocksize=1024,
                device=device_idx,
                callback=self._audio_callback,
            )
            self._stream.start()
        except Exception as exc:
            print(f"[ERROR] Microphone error: {exc}")
            with self._audio_lock:
                self._recording = False
            self._set_state("error")
            self._pill_show("Mic error", RED)
            threading.Timer(1.2, self.ui.hide_pill).start()
            threading.Timer(1.5, lambda: self._set_state("ready")).start()
            return

        if self.config.get("auto_duck_media", True):
            self.ducker.duck()
        self._set_state("recording")
        self.ui.set_pill_preview("")
        self._pill_show("Listening...", RED)
        if self.config.get("sound_effects", True):
            play_start()
        if self.config.get("live_preview", True):
            threading.Thread(target=self._live_preview_loop, daemon=True).start()

    def _live_preview_loop(self) -> None:
        """Periodically transcribe latest speech for a live preview above the pill."""
        last_sent = ""
        while not self._stop_event.is_set():
            time.sleep(0.95)
            with self._audio_lock:
                if not self._recording or not self._audio_chunks:
                    return
                if not self.config.get("live_preview", True):
                    return
                # Snapshot latest ~4.5 seconds
                chunks_copy = list(self._audio_chunks)
            audio = np.concatenate(chunks_copy, axis=0)
            if len(audio) < int(SAMPLE_RATE * 0.65):
                continue
            if len(audio) > int(SAMPLE_RATE * 4.5):
                audio = audio[-int(SAMPLE_RATE * 4.5):]
            if float(np.sqrt(np.mean(np.square(audio)))) < MIN_RMS:
                continue
            if not self._transcribe_lock.acquire(blocking=False):
                continue
            try:
                if not self._recording or not self._is_engine_ready():
                    return
                lang_cfg = self.config.get("language", "en")
                lang = None if lang_cfg in ("", "auto", None) else lang_cfg
                partial = self._run_transcribe(audio, lang, vad_ms=300)
                if self.config.get("manglish_mode", True) and partial:
                    partial = transliterate_malayalam(partial)
                if partial and partial != last_sent and self._recording:
                    last_sent = partial
                    self.ui.set_pill_preview(partial)
            except Exception:
                pass
            finally:
                self._transcribe_lock.release()

    def _stop_recording_and_transcribe(self) -> None:
        if not self._recording:
            return
        if self.config.get("sound_effects", True):
            play_end()
        self._busy = True
        threading.Thread(target=self._finalize_and_transcribe, daemon=True).start()

    def _cancel_delay_timer(self) -> None:
        with self._delay_lock:
            if self._delay_timer is not None:
                self._delay_timer.cancel()
                self._delay_timer = None

    def _schedule_start(self) -> None:
        self._cancel_delay_timer()
        delay_sec = max(0.0, int(self.config.get("hold_delay_ms", 180)) / 1000.0)
        if delay_sec <= 0:
            if self._key_held and not self._recording and not self._busy and self.model is not None:
                self._start_recording()
            return

        def _fire() -> None:
            with self._delay_lock:
                self._delay_timer = None
            if self._key_held and not self._recording and not self._busy and self._is_engine_ready():
                self._start_recording()

        with self._delay_lock:
            t = threading.Timer(delay_sec, _fire)
            t.daemon = True
            self._delay_timer = t
            t.start()

    def _audio_worker(self) -> None:
        while not self._stop_event.is_set():
            try:
                cmd = self._cmd_queue.get(timeout=0.1)
            except queue.Empty:
                continue
            if cmd == "start":
                # If already latched in tap-to-toggle mode, this tap stops & transcribes!
                if self._toggle_latched and self._recording:
                    self._toggle_latched = False
                    self._cancel_delay_timer()
                    self._stop_recording_and_transcribe()
                    continue
                self._press_time = time.monotonic()
                if self.config.get("tap_to_toggle", True):
                    # Start immediately so 16ms 2.4GHz mouse macro taps always register
                    self._cancel_delay_timer()
                    if not self._recording and not self._busy and self._is_engine_ready():
                        self._start_recording()
                else:
                    self._schedule_start()
            elif cmd == "stop":
                self._cancel_delay_timer()
                if not self._recording:
                    continue
                held_ms = (time.monotonic() - self._press_time) * 1000.0
                if self.config.get("tap_to_toggle", True) and not self._toggle_latched and held_ms < 250.0:
                    # Quick tap (<250ms, e.g. 2.4GHz dongle 16ms DPI macro) -> latch ON until next tap!
                    self._toggle_latched = True
                    continue
                # Normal hold-release -> stop & transcribe
                self._toggle_latched = False
                self._stop_recording_and_transcribe()

    def _finalize_and_transcribe(self) -> None:
        try:
            time.sleep(TAIL_RECORD_SEC)
            with self._audio_lock:
                self._recording = False
                chunks = self._audio_chunks
                self._audio_chunks = []

            stream = self._stream
            self._stream = None
            if stream is not None:
                try:
                    stream.stop()
                    stream.close()
                except Exception:
                    pass

            if not chunks:
                self.ui.hide_pill()
                self._set_state("ready")
                return

            audio = np.concatenate(chunks, axis=0)
            duration = len(audio) / SAMPLE_RATE
            rms = float(np.sqrt(np.mean(np.square(audio))))

            if duration < MIN_DURATION_SEC or rms < MIN_RMS:
                self.ui.hide_pill()
                self._set_state("ready")
                return

            self._set_state("transcribing")
            self._pill_show("Transcribing...", BLUE)

            lang_cfg = self.config.get("language", "en")
            lang = None if lang_cfg in ("", "auto", None) else lang_cfg

            t0 = time.monotonic()
            with self._transcribe_lock:
                text = self._run_transcribe(audio, lang, vad_ms=350)
            if self.config.get("manglish_mode", True) and text:
                text = transliterate_malayalam(text)
            elapsed_ms = int((time.monotonic() - t0) * 1000)

            if not text or (duration < 1.0 and text.lower() in HALLUCINATION_PHRASES):
                self.ui.set_pill_preview("")
                self.ui.hide_pill()
                self._set_state("ready")
                return

            self.last_transcript = text
            can_paste = _has_pasteable_target()

            # 1. Explicit voice assistant ON/OFF toggle
            if is_enable_command(text):
                self.ui.set_pill_preview("")
                self.ui.hide_pill()
                threading.Thread(target=self._activate_assistant, daemon=True).start()
                self._set_state("ready")
                return
            if is_disable_command(text):
                self.ui.set_pill_preview("")
                self.ui.hide_pill()
                threading.Thread(target=self._deactivate_assistant, daemon=True).start()
                self._set_state("ready")
                return

            # 2. One-off trigger prefix ("echo, ..." / "hey echo open ...") works even in Dictation Mode
            one_off = extract_one_off_command(text)
            if one_off is not None:
                self.ui.set_pill_preview("")
                self.ui.hide_pill()
                decision = self.assistant.route(one_off, has_textbox=can_paste, force_command=True)
                if decision.get("type") == "action":
                    self._handle_assistant_actions(decision["actions"])
                    self._set_state("ready")
                    return
                text = decision.get("text", one_off)

            # 3. Smart Intent Gate when explicit Assistant Mode is ON
            elif self.config.get("assistant_mode", False):
                decision = self.assistant.route(text, has_textbox=can_paste, force_command=False)
                if decision.get("type") == "action":
                    self.ui.set_pill_preview("")
                    self.ui.hide_pill()
                    self._handle_assistant_actions(decision["actions"])
                    self._set_state("ready")
                    return

            self._append_history(text)
            self.stats = record_dictation_stat(
                self.stats,
                text,
                duration,
                elapsed_ms,
                app_name=self._current_app_name,
                manglish_words=_MANGLISH_SET,
            )
            self.ui.push_stats(self.stats)

            if can_paste:
                print(f"[PASTED] ({self._current_app_name} | {duration:.1f}s -> {elapsed_ms}ms) {text}")
                _paste_text(text, restore_clipboard=bool(self.config.get("restore_clipboard", True)))
                self.ui.set_pill_preview("")
                self.ui.hide_pill()
            else:
                print(f"[NO_TARGET] ({self._current_app_name} | {duration:.1f}s -> {elapsed_ms}ms) {text}")
                self.ui.set_pill_preview("")
                self.ui.hide_pill()
                self.ui.show_copy_toast(text)

            self._set_state("ready")
        except Exception as exc:
            print(f"[ERROR] Transcription failed: {exc}")
            self._pill_show("Error", RED)
            time.sleep(1.0)
            self.ui.set_pill_preview("")
            self.ui.hide_pill()
            self._set_state("ready")
        finally:
            self.ducker.restore()
            self._busy = False

    # ---------------- Low-level keyboard hook ----------------
    def _hook_proc(self, n_code: int, w_param: int, l_param: int) -> int:
        if n_code >= 0:
            kb = ctypes.cast(l_param, ctypes.POINTER(KBDLLHOOKSTRUCT)).contents
            if not (kb.flags & LLKHF_INJECTED):
                hotkey_name = self.config.get("hotkey", "Alt + Caps Lock")
                is_down = w_param in (WM_KEYDOWN, WM_SYSKEYDOWN)
                is_up = w_param in (WM_KEYUP, WM_SYSKEYUP)

                if hotkey_name == "Alt + Caps Lock":
                    # Track Alt state directly inside the hook so simultaneous 2.4GHz HID packets never race
                    if kb.vkCode in (VK_MENU, VK_LMENU, VK_RMENU):
                        if is_down:
                            self._alt_down = True
                        elif is_up:
                            self._alt_down = False
                            if self._key_held:
                                self._key_held = False
                                self._cmd_queue.put_nowait("stop")
                        return user32.CallNextHookEx(self._hook_handle, n_code, w_param, l_param)

                    # Stop recording if Caps Lock is released
                    if self._key_held and is_up and kb.vkCode == VK_CAPITAL:
                        self._key_held = False
                        self._cmd_queue.put_nowait("stop")
                        return 1

                    # Intercept Caps Lock when Alt is down (via hook tracking OR async state)
                    if kb.vkCode == VK_CAPITAL and (self._alt_down or _is_alt_held()):
                        if is_down:
                            if not self._key_held:
                                self._key_held = True
                                _mask_alt_menu()
                                self._cmd_queue.put_nowait("start")
                            return 1
                        if is_up:
                            return 1
                    return user32.CallNextHookEx(self._hook_handle, n_code, w_param, l_param)

                if kb.vkCode == self._target_vk:
                    # Allow Shift/Ctrl/Alt + Caps Lock to toggle normal Caps Lock
                    if self._target_vk == VK_CAPITAL and _is_modifier_held() and not self._key_held:
                        return user32.CallNextHookEx(self._hook_handle, n_code, w_param, l_param)

                    if is_down:
                        if not self._key_held:
                            self._key_held = True
                            self._cmd_queue.put_nowait("start")
                        return 1
                    if is_up:
                        if self._key_held:
                            self._key_held = False
                            self._cmd_queue.put_nowait("stop")
                        return 1
        return user32.CallNextHookEx(self._hook_handle, n_code, w_param, l_param)

    def _run_hook_loop(self) -> None:
        self._hook_thread_id = kernel32.GetCurrentThreadId()
        self._hook_proc_ref = HOOKPROC(self._hook_proc)
        hmod = kernel32.GetModuleHandleW(None)
        self._hook_handle = user32.SetWindowsHookExW(WH_KEYBOARD_LL, self._hook_proc_ref, hmod, 0)
        if not self._hook_handle:
            err = ctypes.get_last_error()
            print(f"[ERROR] Failed to install keyboard hook (error={err}).")
            return
        print("[INFO] Global hotkey hook active.")

        msg = wintypes.MSG()
        while not self._stop_event.is_set():
            ret = user32.GetMessageW(ctypes.byref(msg), None, 0, 0)
            if ret <= 0:
                break

        if self._hook_handle:
            user32.UnhookWindowsHookEx(self._hook_handle)
            self._hook_handle = None

    # ---------------- System tray & lifecycle ----------------
    def _open_settings(self, icon=None, item=None) -> None:
        self.ui.show_window()

    def _copy_last(self, icon=None, item=None) -> None:
        if self.last_transcript:
            pyperclip.copy(self.last_transcript)

    def quit(self, icon=None, item=None) -> None:
        self._stop_event.set()
        if self._hook_thread_id:
            user32.PostThreadMessageW(self._hook_thread_id, WM_QUIT, 0, 0)
        if self.tray:
            try:
                self.tray.stop()
            except Exception:
                pass
        self.ui.shutdown()

    def run(self) -> None:
        menu = pystray.Menu(
            pystray.MenuItem("Open Settings", self._open_settings, default=True),
            pystray.MenuItem("Copy last transcript", self._copy_last),
            pystray.Menu.SEPARATOR,
            pystray.MenuItem("Quit", self.quit),
        )
        self.tray = pystray.Icon("echo_client", _make_tray_icon(AMBER), "Echo Client (Loading...)", menu)

        threading.Thread(target=self.tray.run, daemon=True).start()
        threading.Thread(target=self._audio_worker, daemon=True).start()
        threading.Thread(target=self._run_hook_loop, daemon=True).start()
        threading.Thread(target=self._load_model, daemon=True).start()

        try:
            self.ui.run()
        except KeyboardInterrupt:
            self.quit()


def _acquire_single_instance() -> Optional[int]:
    """Ensure only one Echo Client instance runs; if already running, bring it to front."""
    ERROR_ALREADY_EXISTS = 183
    SW_RESTORE = 9
    kernel32.CreateMutexW.argtypes = [ctypes.c_void_p, wintypes.BOOL, wintypes.LPCWSTR]
    kernel32.CreateMutexW.restype = wintypes.HANDLE
    user32.FindWindowW.argtypes = [wintypes.LPCWSTR, wintypes.LPCWSTR]
    user32.FindWindowW.restype = wintypes.HWND
    user32.ShowWindow.argtypes = [wintypes.HWND, ctypes.c_int]
    user32.ShowWindow.restype = wintypes.BOOL
    user32.SetForegroundWindow.argtypes = [wintypes.HWND]
    user32.SetForegroundWindow.restype = wintypes.BOOL

    handle = kernel32.CreateMutexW(None, False, "Local\\EchoClient_SingleInstance")
    if ctypes.get_last_error() == ERROR_ALREADY_EXISTS:
        hwnd = user32.FindWindowW(None, "Echo Client")
        if hwnd:
            user32.ShowWindow(hwnd, SW_RESTORE)
            user32.SetForegroundWindow(hwnd)
        return None
    return handle


if __name__ == "__main__":
    try:
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("EchoClient.Local")
    except Exception:
        pass
    _mutex = _acquire_single_instance()
    if _mutex is None:
        sys.exit(0)
    minimized = "--minimized" in sys.argv
    app = EchoClientApp(start_minimized=minimized)
    app.run()
