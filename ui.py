"""Minimal, crisp white-theme UI for Echo Client (Linear / Apple Settings inspired)."""

from __future__ import annotations

import ctypes
from ctypes import wintypes
from datetime import datetime, timedelta
import math
from pathlib import Path
import queue
import time
import tkinter as tk
from tkinter import filedialog
from typing import Any, Callable, Optional

import customtkinter as ctk
import pyperclip
from PIL import Image, ImageDraw, ImageFont, ImageTk

from config import (
    APP_DIR,
    HOLD_DELAY_OPTIONS,
    HOTKEY_MAP,
    LANGUAGE_OPTIONS,
    MODEL_OPTIONS,
    compute_streak,
    default_stats,
    export_stats_csv,
)

LOGO_PNG = APP_DIR / "assets" / "logo.png"
LOGO_ICO = APP_DIR / "assets" / "logo.ico"

# ---------------------------------------------------------------------------
# Color Palette (Clean Alabaster / Pure White Cards / Crisp Ink Black)
# ---------------------------------------------------------------------------
BG = "#F6F6F7"
SURFACE = "#FFFFFF"
SURFACE_HOVER = "#F1F1F4"
CONTROL = "#F0F0F3"
CONTROL_HOVER = "#E4E4EA"
BORDER = "#E4E4EA"
BORDER_STRONG = "#D2D2DA"
DIVIDER = "#EFEFF3"
TEXT = "#111114"
TEXT_SOFT = "#3F3F46"
MUTED = "#71717A"
ACCENT = "#111114"
ACCENT_HOVER = "#27272E"
ACCENT_SOFT = "#EDEDEF"

GREEN = "#16A34A"
GREEN_SOFT = "#E7F7ED"
RED = "#DC2626"
RED_SOFT = "#FEECEC"
BLUE = "#2563EB"
BLUE_SOFT = "#EAF1FE"
AMBER = "#CA8A04"
AMBER_SOFT = "#FEF6DA"

FONT_FAMILY = "Segoe UI"

# ---------------------------------------------------------------------------
# Win32 helpers (light title bar, sharp icons, native layered pill)
# ---------------------------------------------------------------------------
GWL_EXSTYLE = -20
WS_EX_LAYERED = 0x00080000
WS_EX_TOOLWINDOW = 0x00000080
WS_EX_TOPMOST = 0x00000008
WS_EX_NOACTIVATE = 0x08000000
WS_POPUP = 0x80000000

DWMWA_USE_IMMUTABLE_DARK_MODE = 20
DWMWA_CAPTION_COLOR = 35
HWND_TOPMOST = wintypes.HWND(-1)
SWP_NOSIZE = 0x0001
SWP_NOACTIVATE = 0x0010
SW_SHOWNOACTIVATE = 4
SW_HIDE = 0
MONITOR_DEFAULTTONEAREST = 0x00000002

STATUS_META: dict[str, tuple[str, str, str]] = {
    "loading": (AMBER, AMBER_SOFT, "Loading Whisper model…"),
    "ready": (GREEN, GREEN_SOFT, "Ready to dictate"),
    "recording": (RED, RED_SOFT, "Listening…"),
    "transcribing": (BLUE, BLUE_SOFT, "Transcribing…"),
    "error": (RED, RED_SOFT, "Check microphone or model"),
}


class _RECT(ctypes.Structure):
    _fields_ = [
        ("left", wintypes.LONG),
        ("top", wintypes.LONG),
        ("right", wintypes.LONG),
        ("bottom", wintypes.LONG),
    ]


class _MONITORINFO(ctypes.Structure):
    _fields_ = [
        ("cbSize", wintypes.DWORD),
        ("rcMonitor", _RECT),
        ("rcWork", _RECT),
        ("dwFlags", wintypes.DWORD),
    ]


class _BITMAPINFOHEADER(ctypes.Structure):
    _fields_ = [
        ("biSize", wintypes.DWORD),
        ("biWidth", wintypes.LONG),
        ("biHeight", wintypes.LONG),
        ("biPlanes", wintypes.WORD),
        ("biBitCount", wintypes.WORD),
        ("biCompression", wintypes.DWORD),
        ("biSizeImage", wintypes.DWORD),
        ("biXPelsPerMeter", wintypes.LONG),
        ("biYPelsPerMeter", wintypes.LONG),
        ("biClrUsed", wintypes.DWORD),
        ("biClrImportant", wintypes.DWORD),
    ]


class _BLENDFUNCTION(ctypes.Structure):
    _fields_ = [
        ("BlendOp", ctypes.c_byte),
        ("BlendFlags", ctypes.c_byte),
        ("SourceConstantAlpha", ctypes.c_byte),
        ("AlphaFormat", ctypes.c_byte),
    ]


class _POINT(ctypes.Structure):
    _fields_ = [("x", wintypes.LONG), ("y", wintypes.LONG)]


class _SIZE(ctypes.Structure):
    _fields_ = [("cx", wintypes.LONG), ("cy", wintypes.LONG)]


AC_SRC_OVER = 0x00
AC_SRC_ALPHA = 0x01
ULW_ALPHA = 0x02
DIB_RGB_COLORS = 0

_u32 = ctypes.windll.user32
_g32 = ctypes.windll.gdi32
_k32 = ctypes.windll.kernel32

_u32.GetDC.argtypes = [wintypes.HWND]
_u32.GetDC.restype = wintypes.HDC
_u32.ReleaseDC.argtypes = [wintypes.HWND, wintypes.HDC]
_u32.ReleaseDC.restype = ctypes.c_int
_u32.ShowWindow.argtypes = [wintypes.HWND, ctypes.c_int]
_u32.ShowWindow.restype = wintypes.BOOL
_u32.SetWindowPos.argtypes = [
    wintypes.HWND, wintypes.HWND, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int, wintypes.UINT
]
_u32.SetWindowPos.restype = wintypes.BOOL
_u32.CreateWindowExW.argtypes = [
    wintypes.DWORD, wintypes.LPCWSTR, wintypes.LPCWSTR, wintypes.DWORD,
    ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int,
    wintypes.HWND, wintypes.HMENU, wintypes.HINSTANCE, wintypes.LPVOID,
]
_u32.CreateWindowExW.restype = wintypes.HWND
_u32.DestroyWindow.argtypes = [wintypes.HWND]
_u32.DestroyWindow.restype = wintypes.BOOL
_u32.UpdateLayeredWindow.argtypes = [
    wintypes.HWND, wintypes.HDC, ctypes.POINTER(_POINT), ctypes.POINTER(_SIZE),
    wintypes.HDC, ctypes.POINTER(_POINT), wintypes.COLORREF, ctypes.POINTER(_BLENDFUNCTION), wintypes.DWORD
]
_u32.UpdateLayeredWindow.restype = wintypes.BOOL
_g32.CreateCompatibleDC.argtypes = [wintypes.HDC]
_g32.CreateCompatibleDC.restype = wintypes.HDC
_g32.DeleteDC.argtypes = [wintypes.HDC]
_g32.DeleteDC.restype = wintypes.BOOL
_g32.CreateDIBSection.argtypes = [
    wintypes.HDC, ctypes.POINTER(_BITMAPINFOHEADER), wintypes.UINT,
    ctypes.POINTER(ctypes.c_void_p), wintypes.HANDLE, wintypes.DWORD
]
_g32.CreateDIBSection.restype = wintypes.HBITMAP
_g32.SelectObject.argtypes = [wintypes.HDC, wintypes.HGDIOBJ]
_g32.SelectObject.restype = wintypes.HGDIOBJ
_g32.DeleteObject.argtypes = [wintypes.HGDIOBJ]
_g32.DeleteObject.restype = wintypes.BOOL
_k32.GetModuleHandleW.argtypes = [wintypes.LPCWSTR]
_k32.GetModuleHandleW.restype = wintypes.HMODULE


def _set_crisp_window_icon(window: tk.Wm, ico_path: Path) -> None:
    """Set sharp native Win32 ICON_BIG (256px) and ICON_SMALL (32px) from .ico."""
    try:
        window.update_idletasks()
        hwnd = _u32.GetParent(window.winfo_id()) or window.winfo_id()
        IMAGE_ICON = 1
        LR_LOADFROMFILE = 0x0010
        WM_SETICON = 0x0080
        ICON_SMALL = 0
        ICON_BIG = 1

        _u32.LoadImageW.argtypes = [
            wintypes.HINSTANCE, wintypes.LPCWSTR, wintypes.UINT,
            ctypes.c_int, ctypes.c_int, wintypes.UINT,
        ]
        _u32.LoadImageW.restype = wintypes.HANDLE
        _u32.SendMessageW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
        _u32.SendMessageW.restype = ctypes.c_ssize_t

        h_big = _u32.LoadImageW(None, str(ico_path), IMAGE_ICON, 256, 256, LR_LOADFROMFILE)
        h_small = _u32.LoadImageW(None, str(ico_path), IMAGE_ICON, 32, 32, LR_LOADFROMFILE)
        if h_big:
            _u32.SendMessageW(hwnd, WM_SETICON, ICON_BIG, h_big)
            if hasattr(_u32, "SetClassLongPtrW"):
                _u32.SetClassLongPtrW.argtypes = [wintypes.HWND, ctypes.c_int, ctypes.c_ssize_t]
                _u32.SetClassLongPtrW.restype = ctypes.c_size_t
                _u32.SetClassLongPtrW(hwnd, -14, h_big)  # GCLP_HICON
        if h_small:
            _u32.SendMessageW(hwnd, WM_SETICON, ICON_SMALL, h_small)
            if hasattr(_u32, "SetClassLongPtrW"):
                _u32.SetClassLongPtrW(hwnd, -34, h_small)  # GCLP_HICONSM
    except Exception:
        pass


def _enable_light_titlebar(window: tk.Wm) -> None:
    """Apply native Windows 11 light titlebar matching our #F6F6F7 canvas."""
    try:
        window.update_idletasks()
        hwnd = _u32.GetParent(window.winfo_id()) or window.winfo_id()
        dark = ctypes.c_int(0)
        ctypes.windll.dwmapi.DwmSetWindowAttribute(
            hwnd, DWMWA_USE_IMMUTABLE_DARK_MODE, ctypes.byref(dark), ctypes.sizeof(dark)
        )
        # COLORREF is 0x00BBGGRR -> #F6F6F7
        caption = ctypes.c_int(0x00F7F6F6)
        ctypes.windll.dwmapi.DwmSetWindowAttribute(
            hwnd, DWMWA_CAPTION_COLOR, ctypes.byref(caption), ctypes.sizeof(caption)
        )
    except Exception:
        pass


def _get_active_work_area() -> tuple[int, int, int, int]:
    """Return (left, top, right, bottom) of the active monitor excluding taskbar."""
    hwnd = _u32.GetForegroundWindow()
    hmon = _u32.MonitorFromWindow(hwnd, MONITOR_DEFAULTTONEAREST)
    info = _MONITORINFO()
    info.cbSize = ctypes.sizeof(_MONITORINFO)
    if _u32.GetMonitorInfoW(hmon, ctypes.byref(info)):
        r = info.rcWork
        return r.left, r.top, r.right, r.bottom
    return 0, 0, _u32.GetSystemMetrics(0), _u32.GetSystemMetrics(1) - 48


def _update_layered_pil(hwnd: int, img: Image.Image, x: int, y: int) -> bool:
    """Blit a premultiplied-alpha PIL RGBA image onto a Win32 WS_EX_LAYERED window."""
    if img.mode != "RGBA":
        img = img.convert("RGBA")
    w, h = img.size

    raw = bytearray(img.tobytes("raw", "BGRA"))
    for i in range(0, len(raw), 4):
        a = raw[i + 3]
        if a < 255:
            raw[i] = (raw[i] * a) // 255
            raw[i + 1] = (raw[i + 1] * a) // 255
            raw[i + 2] = (raw[i + 2] * a) // 255

    hdc_screen = _u32.GetDC(None)
    hdc_mem = _g32.CreateCompatibleDC(hdc_screen)

    bmi = _BITMAPINFOHEADER()
    bmi.biSize = ctypes.sizeof(_BITMAPINFOHEADER)
    bmi.biWidth = w
    bmi.biHeight = -h
    bmi.biPlanes = 1
    bmi.biBitCount = 32
    bmi.biCompression = 0

    bits = ctypes.c_void_p()
    hbmp = _g32.CreateDIBSection(
        hdc_mem, ctypes.byref(bmi), DIB_RGB_COLORS, ctypes.byref(bits), None, 0
    )
    if not hbmp:
        _g32.DeleteDC(hdc_mem)
        _u32.ReleaseDC(None, hdc_screen)
        return False

    ctypes.memmove(bits, bytes(raw), len(raw))
    old_bmp = _g32.SelectObject(hdc_mem, hbmp)

    pt_dst = _POINT(x, y)
    pt_src = _POINT(0, 0)
    size = _SIZE(w, h)
    blend = _BLENDFUNCTION(AC_SRC_OVER, 0, 255, AC_SRC_ALPHA)

    ok = bool(_u32.UpdateLayeredWindow(
        hwnd,
        hdc_screen,
        ctypes.byref(pt_dst),
        ctypes.byref(size),
        hdc_mem,
        ctypes.byref(pt_src),
        0,
        ctypes.byref(blend),
        ULW_ALPHA,
    ))

    _g32.SelectObject(hdc_mem, old_bmp)
    _g32.DeleteObject(hbmp)
    _g32.DeleteDC(hdc_mem)
    _u32.ReleaseDC(None, hdc_screen)
    return ok


def _draw_logo_mark(canvas: tk.Canvas) -> None:
    """Fallback monochrome logo mark if assets/logo.png is missing."""
    w, h = 34, 34
    cx, cy = w / 2, h / 2
    bars = [(-9, 5), (-4.5, 11), (0, 16), (4.5, 10), (9, 5)]
    canvas.create_oval(0, 0, w, h, fill=SURFACE, outline=BORDER_STRONG, width=1)
    for dx, bh in bars:
        x = cx + dx
        canvas.create_line(x, cy - bh / 2, x, cy + bh / 2, fill=TEXT, width=2.4, capstyle="round")


class _CrispToggle(tk.Label):
    """Anti-aliased iOS/macOS-style toggle switch rendered with 4x supersampled Pillow."""

    _cache: dict[tuple[int, int, int], ImageTk.PhotoImage] = {}
    W, H = 40, 22

    def __init__(self, parent: tk.Widget, variable: ctk.BooleanVar, command: Callable[[], None], bg: str = SURFACE) -> None:
        super().__init__(parent, bg=bg, bd=0, highlightthickness=0, cursor="hand2")
        self._var = variable
        self._command = command
        self._pos = 10 if variable.get() else 0  # 0 (off) .. 10 (on)
        self._anim_id: Optional[str] = None
        self._update_image()
        self.bind("<Button-1>", self._toggle)

    @classmethod
    def _get_frame(cls, step: int) -> ImageTk.PhotoImage:
        key = (cls.W, cls.H, step)
        if key in cls._cache:
            return cls._cache[key]

        s = 4
        w, h = cls.W * s, cls.H * s
        t = step / 10.0
        img = Image.new("RGBA", (w, h), (0, 0, 0, 0))
        d = ImageDraw.Draw(img)

        # Interpolate track color: #D4D4DC (off) -> #111114 (on)
        tr = int(212 + (17 - 212) * t)
        tg = int(212 + (17 - 212) * t)
        tb = int(220 + (20 - 220) * t)
        d.rounded_rectangle([0, 0, w - 1, h - 1], radius=h // 2, fill=(tr, tg, tb, 255))

        # Thumb geometry with subtle soft drop shadow
        pad = 2.5 * s
        diam = h - 2 * pad
        x0 = pad + (w - 2 * pad - diam) * t
        y0 = pad
        d.ellipse([x0, y0 + 1.2 * s, x0 + diam, y0 + diam + 1.2 * s], fill=(0, 0, 0, 42))
        d.ellipse([x0, y0, x0 + diam, y0 + diam], fill=(255, 255, 255, 255))

        small = img.resize((cls.W, cls.H), Image.Resampling.LANCZOS)
        photo = ImageTk.PhotoImage(small)
        cls._cache[key] = photo
        return photo

    def _update_image(self) -> None:
        photo = self._get_frame(self._pos)
        self.configure(image=photo)
        self._photo = photo

    def _animate(self, target: int) -> None:
        if self._pos == target:
            self._anim_id = None
            return
        self._pos += 2 if target > self._pos else -2
        self._pos = max(0, min(10, self._pos))
        self._update_image()
        self._anim_id = self.after(14, lambda: self._animate(target))

    def _toggle(self, _event=None) -> None:
        new_val = not self._var.get()
        self._var.set(new_val)
        if self._anim_id:
            self.after_cancel(self._anim_id)
        self._animate(10 if new_val else 0)
        if self._command:
            self._command()


# ---------------------------------------------------------------------------
# Main UI class
# ---------------------------------------------------------------------------
class FlowUI:
    """Single Tk/CTk event loop hosting the crisp white Settings UI and floating pill."""

    def __init__(
        self,
        config: dict[str, Any],
        mic_options: list[str],
        history: list[dict[str, str]],
        stats: dict[str, Any],
        on_config_change: Callable[[dict[str, Any], bool], None],
        on_clear_history: Callable[[], None],
        on_reset_stats: Callable[[], None],
        on_quit: Callable[[], None],
        start_minimized: bool = False,
    ) -> None:
        self._config = dict(config)
        self._mic_options = mic_options
        self._history = list(history)
        self._stats = dict(stats)
        self._on_config_change = on_config_change
        self._on_clear_history = on_clear_history
        self._on_reset_stats = on_reset_stats
        self._on_quit = on_quit

        self._queue: queue.Queue[tuple[str, Any]] = queue.Queue()
        self._save_timer: Optional[str] = None
        self._saved_label_timer: Optional[str] = None
        self._last_state = "loading"
        self._last_device_label = "loading…"
        self._active_tab = "settings"
        self._chart_range = "7D"
        self._pill_visible = False
        self._pill_preview = ""
        self._audio_level = 0.0
        self._pill_level_smooth = 0.0

        ctk.set_appearance_mode("light")
        ctk.set_default_color_theme("blue")

        self.root = ctk.CTk()
        self.root.title("Echo Client")
        self.root.geometry("492x718")
        self.root.minsize(460, 620)
        self.root.configure(fg_color=BG)
        self.root.protocol("WM_DELETE_WINDOW", self.hide_window)

        if LOGO_PNG.exists():
            try:
                base_logo = Image.open(LOGO_PNG).convert("RGBA")
                self._win_icons = [
                    ImageTk.PhotoImage(base_logo.resize((sz, sz), Image.Resampling.LANCZOS))
                    for sz in (16, 24, 32, 48, 64, 128, 256)
                ]
                self.root.iconphoto(True, *self._win_icons)
            except Exception:
                pass
        if LOGO_ICO.exists():
            _set_crisp_window_icon(self.root, LOGO_ICO)
            self.root.after(350, lambda: _set_crisp_window_icon(self.root, LOGO_ICO))
            self.root.after(900, lambda: _set_crisp_window_icon(self.root, LOGO_ICO))

        _enable_light_titlebar(self.root)

        self._build_pill()
        self._build_copy_toast()
        self._build_main_window()

        if start_minimized:
            self.root.withdraw()
        else:
            self._center_window()

        self.root.after(25, self._poll_queue)
        self.root.after(60, self._animate_waveforms)

    # ------------------------------------------------------------------
    # Thread-safe external API
    # ------------------------------------------------------------------
    def set_status(self, state: str, device_label: Optional[str] = None) -> None:
        self._queue.put(("status", (state, device_label)))

    def show_pill(self, text: str, color: str = RED) -> None:
        self._queue.put(("pill_show", (text, color)))

    def hide_pill(self) -> None:
        self._queue.put(("pill_hide", None))

    def set_audio_level(self, level: float) -> None:
        self._audio_level = max(0.0, min(1.0, level))

    def set_pill_preview(self, text: str) -> None:
        self._pill_preview = text.strip()

    def show_copy_toast(self, text: str) -> None:
        """Show a bottom clickable Copy toast when no text box was focused."""
        self._queue.put(("copy_toast", text))

    def show_action_toast(
        self,
        title: str,
        detail: str,
        copy_text: Optional[str] = None,
        confirm_cb: Optional[Callable[[], None]] = None,
    ) -> None:
        """Show a bottom toast for assistant results or risky-action confirmation."""
        self._queue.put(("action_toast", (title, detail, copy_text, confirm_cb)))

    def set_assistant_active(self, active: bool) -> None:
        self._queue.put(("assistant_active", active))

    def show_window(self) -> None:
        self._queue.put(("win_show", None))

    def hide_window(self) -> None:
        self.root.withdraw()

    def push_history(self, items: list[dict[str, str]]) -> None:
        self._queue.put(("history", list(items)))

    def push_stats(self, stats: dict[str, Any]) -> None:
        self._queue.put(("stats", dict(stats)))

    def shutdown(self) -> None:
        self._queue.put(("quit", None))

    def run(self) -> None:
        self.root.mainloop()

    # ------------------------------------------------------------------
    # Queue & animation loop
    # ------------------------------------------------------------------
    def _poll_queue(self) -> None:
        try:
            while True:
                cmd, payload = self._queue.get_nowait()
                if cmd == "status":
                    state, dev_label = payload
                    self._update_status_ui(state, dev_label)
                elif cmd == "pill_show":
                    text, color = payload
                    self._pill_show_ui(text, color)
                elif cmd == "pill_hide":
                    self._pill_visible = False
                    _u32.ShowWindow(self._pill_hwnd, SW_HIDE)
                elif cmd == "win_show":
                    self.root.deiconify()
                    self.root.lift()
                    self.root.focus_force()
                    _enable_light_titlebar(self.root)
                    if LOGO_ICO.exists():
                        _set_crisp_window_icon(self.root, LOGO_ICO)
                elif cmd == "history":
                    self._history = payload
                    self._update_tab_labels()
                    self._render_history()
                elif cmd == "stats":
                    self._stats = payload
                    self._render_insights()
                elif cmd == "copy_toast":
                    self._show_copy_toast_ui(payload)
                elif cmd == "action_toast":
                    self._show_action_toast_ui(*payload)
                elif cmd == "assistant_active":
                    if hasattr(self, "_assistant_var"):
                        self._assistant_var.set(bool(payload))
                        self._config["assistant_mode"] = bool(payload)
                        self._render_hotkey_keycaps()
                elif cmd == "quit":
                    if self._pill_hwnd:
                        _u32.DestroyWindow(self._pill_hwnd)
                        self._pill_hwnd = 0
                    self.root.destroy()
                    return
        except queue.Empty:
            pass
        self.root.after(25, self._poll_queue)

    def _animate_waveforms(self) -> None:
        t = time.monotonic()
        active_color = STATUS_META.get(self._last_state, (GREEN, GREEN_SOFT, ""))[0]

        # Hero card 5-bar waveform
        if self._last_state in ("recording", "transcribing"):
            speed = 8.5 if self._last_state == "recording" else 5.0
            for i, line_id in enumerate(self._hero_bars):
                amp = 3 + 9 * abs(math.sin(t * speed + i * 0.9))
                x = 6 + i * 6
                self._hero_wave.coords(line_id, x, 13 - amp / 2, x, 13 + amp / 2)
                self._hero_wave.itemconfig(line_id, fill=active_color)
        else:
            heights = [4, 7, 11, 7, 4]
            for i, line_id in enumerate(self._hero_bars):
                x = 6 + i * 6
                h = heights[i]
                self._hero_wave.coords(line_id, x, 13 - h / 2, x, 13 + h / 2)
                self._hero_wave.itemconfig(line_id, fill="#D4D4DC")

        # Floating dark capsule pill (pops crisply on both light & dark apps)
        if self._pill_visible:
            is_recording = self._pill_color in (RED, "#EF4444", "#DC2626")
            is_transcribing = self._pill_color in (BLUE, "#3B82F6", "#2563EB")
            is_loading = self._pill_color in (AMBER, "#EAB308", "#CA8A04")

            target_lvl = self._audio_level if is_recording else 0.0
            alpha = 0.55 if target_lvl > self._pill_level_smooth else 0.22
            self._pill_level_smooth += alpha * (target_lvl - self._pill_level_smooth)
            self._render_pill_frame(t, is_recording, is_transcribing, is_loading, self._pill_level_smooth)

        self.root.after(40 if (self._last_state in ("recording", "transcribing") or self._pill_visible) else 250, self._animate_waveforms)

    # ------------------------------------------------------------------
    # Crisp 3x-supersampled horizontal capsule pill (native Win32 HWND)
    # ------------------------------------------------------------------
    def _build_pill(self) -> None:
        self._pill_color = RED
        self._pill_w = 152
        self._pill_h = 48
        self._pill_win_w = 340
        self._pill_win_h = 92
        self._pill_scale = 3
        try:
            self._pill_font = ImageFont.truetype("C:/Windows/Fonts/seguisb.ttf", 12 * self._pill_scale)
        except Exception:
            self._pill_font = ImageFont.load_default()
        hmod = _k32.GetModuleHandleW(None)
        ex_style = WS_EX_LAYERED | WS_EX_NOACTIVATE | WS_EX_TOOLWINDOW | WS_EX_TOPMOST
        self._pill_hwnd = _u32.CreateWindowExW(
            ex_style, "STATIC", "", WS_POPUP, 0, 0, self._pill_win_w, self._pill_win_h, None, None, hmod, None
        )
        _u32.ShowWindow(self._pill_hwnd, SW_HIDE)

    def _pill_coords(self) -> tuple[int, int]:
        left, top, right, bottom = _get_active_work_area()
        x = left + (right - left - self._pill_win_w) // 2
        y = bottom - self._pill_win_h - 22
        return x, y

    def _render_pill_frame(
        self,
        t: float,
        is_recording: bool,
        is_transcribing: bool,
        is_loading: bool,
        lvl: float,
    ) -> None:
        s = self._pill_scale
        cw, ch = self._pill_win_w * s, self._pill_win_h * s
        pw, ph = self._pill_w * s, self._pill_h * s
        img = Image.new("RGBA", (cw, ch), (0, 0, 0, 0))
        draw = ImageDraw.Draw(img)

        # Optional live streaming preview bubble tucked cleanly above the capsule
        preview = self._pill_preview if (is_recording or is_transcribing) else ""
        if preview:
            shown = preview if len(preview) <= 44 else "…" + preview[-43:]
            bbox = draw.textbbox((0, 0), shown, font=self._pill_font)
            tw = bbox[2] - bbox[0]
            th = bbox[3] - bbox[1]
            bw = min(cw - 8 * s, tw + 22 * s)
            bh = th + 14 * s
            bx0 = (cw - bw) / 2.0
            by0 = ch - ph - 8 * s - bh
            draw.rounded_rectangle(
                [bx0, by0, bx0 + bw, by0 + bh],
                radius=bh / 2.0,
                fill=(18, 18, 22, 238),
                outline=(255, 255, 255, 36),
                width=max(1, s),
            )
            tx = bx0 + (bw - tw) / 2.0 - bbox[0]
            ty = by0 + (bh - th) / 2.0 - bbox[1]
            draw.text((tx, ty), shown, fill=(244, 244, 247, 255), font=self._pill_font)

        # Main horizontal capsule pill anchored at the bottom center
        px0 = (cw - pw) / 2.0
        py0 = ch - ph
        pad = 2 * s
        draw.rounded_rectangle(
            [px0 + pad, py0 + pad, px0 + pw - pad, py0 + ph - pad],
            radius=(ph - 2 * pad) // 2,
            fill=(12, 12, 15, 248),
            outline=(255, 255, 255, 42),
            width=max(1, s),
        )

        profile = [0.40, 0.62, 0.85, 1.00, 0.90, 0.74, 0.58, 0.45, 0.34, 0.25]
        cy = py0 + ph / 2.0
        bar_w = max(2, int(2.6 * s))
        bar_gap = 8.4 * s
        start_x = px0 + 24.0 * s
        max_half_h = 12.0 * s

        for i in range(10):
            cx = start_x + i * bar_gap
            if is_recording:
                wave = 0.62 + 0.38 * math.sin(t * 10.5 - i * 0.72)
                energy = 0.34 + 0.66 * min(1.0, lvl * 3.0)
                half_h = max(2.2 * s, max_half_h * profile[i] * wave * energy)
                v = int(175 + 80 * min(1.0, energy * (0.4 + 0.6 * profile[i])))
                color = (v, v, min(255, v + 4), 255)
            else:
                half_h = max(2.2 * s, max_half_h * profile[i] * 0.52)
                color = (96, 96, 108, 215)
            draw.rounded_rectangle(
                [cx - bar_w / 2, cy - half_h, cx + bar_w / 2, cy + half_h],
                radius=bar_w / 2,
                fill=color,
            )

        spin_cx = px0 + (self._pill_w - 24) * s
        spin_cy = cy
        r_in = 3.8 * s
        r_out = 8.6 * s
        spoke_w = max(2, int(2.1 * s))
        spin_phase = int(t * 10.0) % 8 if (is_transcribing or is_loading) else -1

        for i in range(8):
            angle = i * (math.pi / 4.0)
            x0 = spin_cx + math.cos(angle) * r_in
            y0 = spin_cy + math.sin(angle) * r_in
            x1 = spin_cx + math.cos(angle) * r_out
            y1 = spin_cy + math.sin(angle) * r_out
            if spin_phase >= 0:
                dist = (i - spin_phase) % 8
                alpha_val = int(75 + 180 * ((7 - dist) / 7.0))
                sc = (234, 179, 8, alpha_val) if is_loading else (244, 244, 250, alpha_val)
            else:
                sc = (82, 82, 92, 145)
            draw.line([x0, y0, x1, y1], fill=sc, width=spoke_w)
            rr = spoke_w / 2.0
            draw.ellipse([x0 - rr, y0 - rr, x0 + rr, y0 + rr], fill=sc)
            draw.ellipse([x1 - rr, y1 - rr, x1 + rr, y1 + rr], fill=sc)

        final = img.resize((self._pill_win_w, self._pill_win_h), Image.Resampling.LANCZOS)
        px, py = self._pill_coords()
        _update_layered_pil(self._pill_hwnd, final, px, py)

    def _pill_show_ui(self, text: str, color: str) -> None:
        self._pill_color = color
        self._pill_visible = True
        self._render_pill_frame(
            time.monotonic(),
            color in (RED, "#EF4444", "#DC2626"),
            color in (BLUE, "#3B82F6", "#2563EB"),
            color in (AMBER, "#EAB308", "#CA8A04"),
            self._pill_level_smooth,
        )
        _u32.ShowWindow(self._pill_hwnd, SW_SHOWNOACTIVATE)
        px, py = self._pill_coords()
        _u32.SetWindowPos(self._pill_hwnd, HWND_TOPMOST, px, py, 0, 0, SWP_NOSIZE | SWP_NOACTIVATE)

    def _position_pill(self) -> None:
        px, py = self._pill_coords()
        _u32.SetWindowPos(self._pill_hwnd, HWND_TOPMOST, px, py, 0, 0, SWP_NOSIZE | SWP_NOACTIVATE)

    # ------------------------------------------------------------------
    # Clickable Copy Toast (shown when no text area is focused)
    # ------------------------------------------------------------------
    def _build_copy_toast(self) -> None:
        self._toast_hide_timer: Optional[str] = None
        self._toast_text = ""
        self._toast_confirm_cb: Optional[Callable[[], None]] = None

        toast = tk.Toplevel(self.root)
        self._toast = toast
        toast.overrideredirect(True)
        toast.attributes("-topmost", True)
        toast.configure(bg="#0C0C0F")

        outer = tk.Frame(
            toast,
            bg="#0C0C0F",
            padx=12,
            pady=8,
            highlightthickness=1,
            highlightbackground="#2E2E38",
        )
        outer.pack()

        text_col = tk.Frame(outer, bg="#0C0C0F")
        text_col.pack(side=tk.LEFT, padx=(2, 12))

        self._toast_title_lbl = tk.Label(
            text_col,
            text="No text box selected",
            fg="#9E9EA8",
            bg="#0C0C0F",
            font=(FONT_FAMILY, 9),
        )
        self._toast_title_lbl.pack(anchor="w")

        self._toast_snippet = tk.Label(
            text_col,
            text="",
            fg="#F5F5F7",
            bg="#0C0C0F",
            font=(FONT_FAMILY, 10, "bold"),
        )
        self._toast_snippet.pack(anchor="w")

        self._toast_copy_btn = tk.Label(
            outer,
            text="Copy",
            fg="#0C0C0F",
            bg="#F5F5F7",
            font=(FONT_FAMILY, 10, "bold"),
            padx=12,
            pady=5,
            cursor="hand2",
        )
        self._toast_copy_btn.pack(side=tk.LEFT)
        self._toast_copy_btn.bind("<Button-1>", self._on_toast_primary)
        self._toast_copy_btn.bind("<Enter>", lambda _e: self._toast_copy_btn.configure(bg="#DCDCE2"))
        self._toast_copy_btn.bind("<Leave>", lambda _e: self._toast_copy_btn.configure(bg="#F5F5F7"))

        self._toast_cancel_btn = tk.Label(
            outer,
            text="Cancel",
            fg="#C8C8D0",
            bg="#26262E",
            font=(FONT_FAMILY, 10, "bold"),
            padx=10,
            pady=5,
            cursor="hand2",
        )
        self._toast_cancel_btn.bind("<Button-1>", lambda _e: self._hide_copy_toast_ui())

        toast.update_idletasks()
        hwnd = _u32.GetParent(toast.winfo_id()) or toast.winfo_id()
        if hwnd:
            ex = _u32.GetWindowLongW(hwnd, GWL_EXSTYLE)
            _u32.SetWindowLongW(hwnd, GWL_EXSTYLE, ex | WS_EX_NOACTIVATE | WS_EX_TOOLWINDOW | WS_EX_TOPMOST)
        toast.withdraw()

    def _position_and_show_toast(self, timeout_ms: int = 7000) -> None:
        self._toast.update_idletasks()
        hwnd = _u32.GetParent(self._toast.winfo_id()) or self._toast.winfo_id()
        rect = _RECT()
        if _u32.GetWindowRect(hwnd, ctypes.byref(rect)) and (rect.right - rect.left) > 0:
            w, h = rect.right - rect.left, rect.bottom - rect.top
        else:
            w, h = self._toast.winfo_reqwidth(), self._toast.winfo_reqheight()

        left, top, right, bottom = _get_active_work_area()
        x = left + (right - left - w) // 2
        y = bottom - h - 24
        self._toast.deiconify()
        _u32.SetWindowPos(hwnd, HWND_TOPMOST, x, y, 0, 0, SWP_NOSIZE | SWP_NOACTIVATE)

        if self._toast_hide_timer:
            self.root.after_cancel(self._toast_hide_timer)
        self._toast_hide_timer = self.root.after(timeout_ms, self._hide_copy_toast_ui)

    def _show_copy_toast_ui(self, text: str) -> None:
        self._toast_confirm_cb = None
        self._toast_text = text
        snippet = text if len(text) <= 42 else text[:41].rstrip() + "…"
        self._toast_title_lbl.configure(text="No text box selected")
        self._toast_snippet.configure(text=snippet)
        self._toast_cancel_btn.pack_forget()
        self._toast_copy_btn.configure(text="Copy", fg="#0C0C0F", bg="#F5F5F7")
        self._toast_copy_btn.pack(side=tk.LEFT)
        self._position_and_show_toast(7000)

    def _show_action_toast_ui(
        self,
        title: str,
        detail: str,
        copy_text: Optional[str] = None,
        confirm_cb: Optional[Callable[[], None]] = None,
    ) -> None:
        self._toast_text = copy_text or ""
        self._toast_confirm_cb = confirm_cb
        self._toast_title_lbl.configure(text=title)
        shown = detail if len(detail) <= 44 else detail[:43].rstrip() + "…"
        self._toast_snippet.configure(text=shown)
        self._toast_copy_btn.pack_forget()
        self._toast_cancel_btn.pack_forget()

        if confirm_cb is not None:
            self._toast_copy_btn.configure(text="Confirm", fg="#FFFFFF", bg=RED)
            self._toast_copy_btn.pack(side=tk.LEFT, padx=(0, 6))
            self._toast_cancel_btn.pack(side=tk.LEFT)
            self._position_and_show_toast(10000)
        elif copy_text:
            self._toast_copy_btn.configure(text="Copy", fg="#0C0C0F", bg="#F5F5F7")
            self._toast_copy_btn.pack(side=tk.LEFT)
            self._position_and_show_toast(6000)
        else:
            self._position_and_show_toast(3200)

    def _on_toast_primary(self, _event=None) -> None:
        if self._toast_confirm_cb is not None:
            cb = self._toast_confirm_cb
            self._toast_confirm_cb = None
            self._hide_copy_toast_ui()
            cb()
            return
        if self._toast_text:
            pyperclip.copy(self._toast_text)
        self._toast_copy_btn.configure(text="Copied ✓", fg="#FFFFFF", bg=GREEN)
        if self._toast_hide_timer:
            self.root.after_cancel(self._toast_hide_timer)
        self._toast_hide_timer = self.root.after(1000, self._hide_copy_toast_ui)

    def _hide_copy_toast_ui(self) -> None:
        self._toast_hide_timer = None
        self._toast_confirm_cb = None
        self._toast.withdraw()

    # ------------------------------------------------------------------
    # Main Window Layout
    # ------------------------------------------------------------------
    def _center_window(self) -> None:
        self.root.update_idletasks()
        w, h = 492, 718
        sw = self.root.winfo_screenwidth()
        sh = self.root.winfo_screenheight()
        self.root.geometry(f"{w}x{h}+{(sw - w) // 2}+{(sh - h) // 2}")

    def _section_label(self, parent: ctk.CTkBaseClass, text: str, top_pad: int = 10) -> None:
        ctk.CTkLabel(
            parent,
            text=text.upper(),
            text_color=MUTED,
            font=(FONT_FAMILY, 10, "bold"),
        ).pack(anchor="w", padx=4, pady=(top_pad, 5))

    def _card(self, parent: ctk.CTkBaseClass, border_color: str = BORDER) -> ctk.CTkFrame:
        frame = ctk.CTkFrame(
            parent,
            fg_color=SURFACE,
            border_color=border_color,
            border_width=1,
            corner_radius=13,
        )
        frame.pack(fill="x", pady=(0, 6))
        return frame

    def _divider(self, parent: ctk.CTkFrame) -> None:
        ctk.CTkFrame(parent, fg_color=DIVIDER, height=1).pack(fill="x", padx=14)

    def _row(self, parent: ctk.CTkFrame, label: str, sub: str = "", pady: int = 10) -> ctk.CTkFrame:
        row = ctk.CTkFrame(parent, fg_color="transparent")
        row.pack(fill="x", padx=14, pady=pady)
        left = ctk.CTkFrame(row, fg_color="transparent")
        left.pack(side="left", fill="x", expand=True, padx=(0, 10))
        ctk.CTkLabel(left, text=label, text_color=TEXT, font=(FONT_FAMILY, 13)).pack(anchor="w")
        if sub:
            ctk.CTkLabel(left, text=sub, text_color=MUTED, font=(FONT_FAMILY, 11)).pack(anchor="w")
        return row

    def _build_main_window(self) -> None:
        shell = ctk.CTkFrame(self.root, fg_color=BG)
        shell.pack(fill="both", expand=True, padx=20, pady=(16, 14))

        # --- Brand Header ---
        header = ctk.CTkFrame(shell, fg_color="transparent")
        header.pack(fill="x", pady=(0, 14))

        left = ctk.CTkFrame(header, fg_color="transparent")
        left.pack(side="left")

        if LOGO_PNG.exists():
            self._header_logo_img = ctk.CTkImage(
                light_image=Image.open(LOGO_PNG),
                dark_image=Image.open(LOGO_PNG),
                size=(38, 38),
            )
            ctk.CTkLabel(left, text="", image=self._header_logo_img).pack(side="left", padx=(0, 11))
        else:
            logo = tk.Canvas(left, width=34, height=34, bg=BG, highlightthickness=0)
            logo.pack(side="left", padx=(0, 11))
            _draw_logo_mark(logo)

        title_col = ctk.CTkFrame(left, fg_color="transparent")
        title_col.pack(side="left")
        title_row = ctk.CTkFrame(title_col, fg_color="transparent")
        title_row.pack(anchor="w")
        ctk.CTkLabel(title_row, text="Echo Client", text_color=TEXT, font=(FONT_FAMILY, 19, "bold")).pack(side="left")
        ctk.CTkLabel(
            title_row,
            text="LOCAL",
            text_color=TEXT_SOFT,
            fg_color=CONTROL_HOVER,
            corner_radius=5,
            font=(FONT_FAMILY, 9, "bold"),
            padx=6,
            pady=1,
        ).pack(side="left", padx=(8, 0))
        ctk.CTkLabel(
            title_col,
            text="Private offline voice dictation",
            text_color=MUTED,
            font=(FONT_FAMILY, 11),
        ).pack(anchor="w")

        self._model_badge = ctk.CTkLabel(
            header,
            text="loading…",
            text_color=TEXT_SOFT,
            fg_color=SURFACE,
            corner_radius=8,
            font=(FONT_FAMILY, 10, "bold"),
            padx=10,
            pady=5,
        )
        self._model_badge.pack(side="right")

        # --- Hero Status Card ---
        self._hero_card = self._card(shell, border_color=BORDER)
        hero_inner = ctk.CTkFrame(self._hero_card, fg_color="transparent")
        hero_inner.pack(fill="x", padx=15, pady=13)

        top_status = ctk.CTkFrame(hero_inner, fg_color="transparent")
        top_status.pack(fill="x")

        self._status_canvas = tk.Canvas(top_status, width=18, height=18, bg=SURFACE, highlightthickness=0)
        self._status_canvas.pack(side="left", padx=(0, 8))
        self._status_halo = self._status_canvas.create_oval(1, 1, 17, 17, fill=AMBER_SOFT, outline="")
        self._status_dot = self._status_canvas.create_oval(5, 5, 13, 13, fill=AMBER, outline="")

        self._status_title = ctk.CTkLabel(
            top_status,
            text="Loading Whisper model…",
            text_color=TEXT,
            font=(FONT_FAMILY, 14, "bold"),
        )
        self._status_title.pack(side="left")

        self._hero_wave = tk.Canvas(top_status, width=36, height=26, bg=SURFACE, highlightthickness=0)
        self._hero_wave.pack(side="right")
        self._hero_bars = [
            self._hero_wave.create_line(6 + i * 6, 10, 6 + i * 6, 16, fill="#D4D4DC", width=2.8, capstyle="round")
            for i in range(5)
        ]

        self._keycap_row = ctk.CTkFrame(hero_inner, fg_color="transparent")
        self._keycap_row.pack(fill="x", pady=(9, 0))
        self._render_hotkey_keycaps()

        # --- Segmented Tab Bar (macOS/Linear style raised white pill) ---
        tab_bar = ctk.CTkFrame(
            shell,
            fg_color="#EAEAEF",
            border_color="#E1E1E7",
            border_width=1,
            corner_radius=10,
        )
        tab_bar.pack(fill="x", pady=(10, 8))

        self._tab_settings_btn = ctk.CTkButton(
            tab_bar,
            text="Settings",
            height=30,
            corner_radius=7,
            fg_color=SURFACE,
            hover_color=SURFACE,
            border_width=1,
            border_color="#DCDCE3",
            text_color=TEXT,
            font=(FONT_FAMILY, 12, "bold"),
            command=lambda: self._switch_tab("settings"),
        )
        self._tab_settings_btn.pack(side="left", fill="x", expand=True, padx=(3, 2), pady=3)

        self._tab_history_btn = ctk.CTkButton(
            tab_bar,
            text=self._history_tab_label(),
            height=30,
            corner_radius=7,
            fg_color="transparent",
            hover_color="#F3F3F6",
            border_width=0,
            text_color=MUTED,
            font=(FONT_FAMILY, 12, "bold"),
            command=lambda: self._switch_tab("history"),
        )
        self._tab_history_btn.pack(side="left", fill="x", expand=True, padx=2, pady=3)

        self._tab_insights_btn = ctk.CTkButton(
            tab_bar,
            text="Insights",
            height=30,
            corner_radius=7,
            fg_color="transparent",
            hover_color="#F3F3F6",
            border_width=0,
            text_color=MUTED,
            font=(FONT_FAMILY, 12, "bold"),
            command=lambda: self._switch_tab("insights"),
        )
        self._tab_insights_btn.pack(side="left", fill="x", expand=True, padx=(2, 3), pady=3)

        # --- Content Area ---
        self._content_frame = ctk.CTkFrame(shell, fg_color="transparent")
        self._content_frame.pack(fill="both", expand=True)

        self._settings_view = ctk.CTkScrollableFrame(self._content_frame, fg_color="transparent")
        self._history_view = ctk.CTkFrame(self._content_frame, fg_color="transparent")
        self._insights_view = ctk.CTkScrollableFrame(self._content_frame, fg_color="transparent")

        self._build_settings_view()
        self._build_history_view()
        self._build_insights_view()
        self._switch_tab("settings")

        # --- Footer ---
        ctk.CTkFrame(shell, fg_color=BORDER, height=1).pack(fill="x", pady=(10, 9))
        footer = ctk.CTkFrame(shell, fg_color="transparent")
        footer.pack(fill="x")

        self._saved_label = ctk.CTkLabel(
            footer,
            text="●  Auto-saved locally",
            text_color=MUTED,
            font=(FONT_FAMILY, 11),
        )
        self._saved_label.pack(side="left")

        btns = ctk.CTkFrame(footer, fg_color="transparent")
        btns.pack(side="right")

        ctk.CTkButton(
            btns,
            text="Hide to Tray",
            width=96,
            height=30,
            fg_color=SURFACE,
            hover_color=SURFACE_HOVER,
            border_color=BORDER_STRONG,
            border_width=1,
            text_color=TEXT,
            font=(FONT_FAMILY, 11, "bold"),
            corner_radius=8,
            command=self.hide_window,
        ).pack(side="left", padx=(0, 8))

        ctk.CTkButton(
            btns,
            text="Quit",
            width=58,
            height=30,
            fg_color=RED_SOFT,
            hover_color="#FCDADA",
            border_color="#F5C2C2",
            border_width=1,
            text_color=RED,
            font=(FONT_FAMILY, 11, "bold"),
            corner_radius=8,
            command=self._on_quit,
        ).pack(side="left")

    def _history_tab_label(self) -> str:
        n = len(self._history)
        return f"History ({n})" if n > 0 else "History"

    def _update_tab_labels(self) -> None:
        self._tab_history_btn.configure(text=self._history_tab_label())

    def _switch_tab(self, tab: str) -> None:
        self._active_tab = tab
        self._settings_view.pack_forget()
        self._history_view.pack_forget()
        self._insights_view.pack_forget()
        for btn in (self._tab_settings_btn, self._tab_history_btn, self._tab_insights_btn):
            btn.configure(fg_color="transparent", border_width=0, text_color=MUTED)

        if tab == "settings":
            self._settings_view.pack(fill="both", expand=True)
            self._tab_settings_btn.configure(fg_color=SURFACE, border_width=1, border_color="#DCDCE3", text_color=TEXT)
        elif tab == "history":
            self._history_view.pack(fill="both", expand=True)
            self._tab_history_btn.configure(fg_color=SURFACE, border_width=1, border_color="#DCDCE3", text_color=TEXT)
        else:
            self._render_insights()
            self._insights_view.pack(fill="both", expand=True)
            self._tab_insights_btn.configure(fg_color=SURFACE, border_width=1, border_color="#DCDCE3", text_color=TEXT)

    def _render_hotkey_keycaps(self) -> None:
        for child in self._keycap_row.winfo_children():
            child.destroy()

        ctk.CTkLabel(self._keycap_row, text="Hold", text_color=MUTED, font=(FONT_FAMILY, 11)).pack(side="left", padx=(0, 6))
        hk = self._config.get("hotkey", "Alt + Caps Lock")
        parts = [p.strip() for p in hk.split("+")]
        for idx, part in enumerate(parts):
            cap = ctk.CTkFrame(
                self._keycap_row,
                fg_color="#FAFAFB",
                border_color=BORDER_STRONG,
                border_width=1,
                corner_radius=6,
            )
            cap.pack(side="left")
            ctk.CTkLabel(
                cap,
                text=part,
                text_color=TEXT,
                font=(FONT_FAMILY, 10, "bold"),
                padx=7,
                pady=1,
            ).pack()
            if idx < len(parts) - 1:
                ctk.CTkLabel(self._keycap_row, text="+", text_color=MUTED, font=(FONT_FAMILY, 11)).pack(side="left", padx=4)

        tail = " to speak · release to paste"
        if self._config.get("assistant_mode", False):
            tail = " · Assistant Mode ON (say 'turn off voice assistant' to exit)"
        elif hk == "Alt + Caps Lock":
            tail = " to speak · Caps Lock stays normal"
        elif hk == "Caps Lock":
            tail = " to speak · Shift+Caps toggles normally"
        ctk.CTkLabel(self._keycap_row, text=tail, text_color=MUTED, font=(FONT_FAMILY, 11)).pack(side="left", padx=(6, 0))

    def _build_option_menu(
        self,
        parent: ctk.CTkFrame,
        values: list[str],
        variable: ctk.StringVar,
        width: int,
        reload_model: bool = False,
    ) -> ctk.CTkOptionMenu:
        return ctk.CTkOptionMenu(
            parent,
            values=values,
            variable=variable,
            width=width,
            height=30,
            fg_color=CONTROL,
            button_color=CONTROL,
            button_hover_color=CONTROL_HOVER,
            dropdown_fg_color=SURFACE,
            dropdown_hover_color=CONTROL,
            dropdown_text_color=TEXT,
            text_color=TEXT,
            font=(FONT_FAMILY, 12),
            corner_radius=8,
            command=lambda _: self._emit_change(reload_model=reload_model),
        )

    def _build_settings_view(self) -> None:
        s = self._settings_view

        self._section_label(s, "Input & Trigger", top_pad=4)
        c1 = self._card(s)

        r_hk = self._row(c1, "Hold Hotkey", "Trigger voice dictation anywhere")
        self._hotkey_var = ctk.StringVar(value=self._config["hotkey"])
        self._build_option_menu(r_hk, list(HOTKEY_MAP.keys()), self._hotkey_var, 152).pack(side="right")

        self._divider(c1)
        r_delay = self._row(c1, "Hold Delay", "Ignore accidental quick taps (ms)")
        self._delay_var = ctk.StringVar(value=str(self._config.get("hold_delay_ms", 180)))
        self._build_option_menu(r_delay, HOLD_DELAY_OPTIONS, self._delay_var, 92).pack(side="right")

        self._divider(c1)
        r_mic = self._row(c1, "Microphone")
        mic_val = self._config["microphone"]
        if mic_val not in self._mic_options:
            mic_val = "Default"
        self._mic_var = ctk.StringVar(value=mic_val)
        self._build_option_menu(r_mic, self._mic_options, self._mic_var, 192).pack(side="right")

        self._divider(c1)
        r_lang = self._row(c1, "Language", "Use 'auto' for English + Manglish")
        self._lang_var = ctk.StringVar(value=self._config["language"])
        self._build_option_menu(r_lang, LANGUAGE_OPTIONS, self._lang_var, 98).pack(side="right")

        self._section_label(s, "Engine", top_pad=12)
        c2 = self._card(s)

        r_eng = self._row(c2, "Speech Engine", "TinyASR uses ~34 MB CPU (0 GB VRAM)")
        cur_eng = "TinyASR" if self._config.get("engine", "whisper") == "tinyasr" else "Whisper"
        self._engine_var = ctk.StringVar(value=cur_eng)
        self._engine_seg = ctk.CTkSegmentedButton(
            r_eng,
            values=["Whisper", "TinyASR"],
            variable=self._engine_var,
            width=152,
            height=29,
            fg_color="#EAEAEF",
            selected_color=ACCENT,
            selected_hover_color=ACCENT_HOVER,
            unselected_color="#EAEAEF",
            unselected_hover_color="#DFDFE6",
            text_color=TEXT,
            font=(FONT_FAMILY, 11, "bold"),
            corner_radius=8,
            command=lambda _: self._emit_change(reload_model=True),
        )
        self._engine_seg.pack(side="right")

        self._divider(c2)
        r_mod = self._row(c2, "Whisper Model", "Auto-reloads when changed")
        self._model_var = ctk.StringVar(value=self._config["model"])
        self._build_option_menu(r_mod, MODEL_OPTIONS, self._model_var, 152, reload_model=True).pack(side="right")

        self._divider(c2)
        r_dev = self._row(c2, "Processor", "GPU recommended for Whisper")
        self._device_var = ctk.StringVar(value="GPU" if self._config["device"] == "cuda" else "CPU")
        self._device_seg = ctk.CTkSegmentedButton(
            r_dev,
            values=["GPU", "CPU"],
            variable=self._device_var,
            width=120,
            height=29,
            fg_color="#EAEAEF",
            selected_color=ACCENT,
            selected_hover_color=ACCENT_HOVER,
            unselected_color="#EAEAEF",
            unselected_hover_color="#DFDFE6",
            text_color=TEXT,
            font=(FONT_FAMILY, 11, "bold"),
            corner_radius=8,
            command=lambda _: self._emit_change(reload_model=True),
        )
        self._device_seg.pack(side="right")
        self._sync_device_btn_colors()

        self._section_label(s, "Behavior", top_pad=12)
        c3 = self._card(s)

        self._punct_var = ctk.BooleanVar(value=bool(self._config["smart_punctuation"]))
        self._manglish_var = ctk.BooleanVar(value=bool(self._config.get("manglish_mode", True)))
        self._toggle_var = ctk.BooleanVar(value=bool(self._config.get("tap_to_toggle", True)))
        self._assistant_var = ctk.BooleanVar(value=bool(self._config.get("assistant_mode", False)))
        self._restore_var = ctk.BooleanVar(value=bool(self._config["restore_clipboard"]))
        self._pill_var = ctk.BooleanVar(value=bool(self._config["show_pill"]))
        self._preview_var = ctk.BooleanVar(value=bool(self._config.get("live_preview", True)))
        self._duck_var = ctk.BooleanVar(value=bool(self._config.get("auto_duck_media", True)))
        self._sound_var = ctk.BooleanVar(value=bool(self._config.get("sound_effects", True)))
        self._startup_var = ctk.BooleanVar(value=bool(self._config["start_with_windows"]))

        self._add_switch(c3, "Voice Assistant", "Offline llama3.2:3b · 0 GB VRAM when off", self._assistant_var)
        self._divider(c3)
        self._add_switch(c3, "Tap to toggle", "Quick tap starts/stops (great for 2.4GHz mouse)", self._toggle_var)
        self._divider(c3)
        self._add_switch(c3, "Smart punctuation", "Capitalization, commas & periods", self._punct_var)
        self._divider(c3)
        self._add_switch(c3, "Manglish mode", "Keep Malayalam words in English letters", self._manglish_var)
        self._divider(c3)
        self._add_switch(c3, "Live preview", "Show partial words above pill while speaking", self._preview_var)
        self._divider(c3)
        self._add_switch(c3, "Duck media volume", "Lower music & video while holding hotkey", self._duck_var)
        self._divider(c3)
        self._add_switch(c3, "Restore clipboard", "Preserve copied text after pasting", self._restore_var)
        self._divider(c3)
        self._add_switch(c3, "Floating status pill", "Show compact overlay while speaking", self._pill_var)
        self._divider(c3)
        self._add_switch(c3, "Sound effects", "Play soft chimes on start & stop", self._sound_var)
        self._divider(c3)
        self._add_switch(c3, "Start with Windows", "Launch silently in tray on boot", self._startup_var)

        self._section_label(s, "Custom Dictionary", top_pad=12)
        c4 = self._card(s)
        inner = ctk.CTkFrame(c4, fg_color="transparent")
        inner.pack(fill="x", padx=14, pady=12)
        ctk.CTkLabel(
            inner,
            text="Extra names, jargon, or slang (added on top of built-in Manglish words)",
            text_color=MUTED,
            font=(FONT_FAMILY, 11),
        ).pack(anchor="w", pady=(0, 7))
        self._words_entry = ctk.CTkEntry(
            inner,
            placeholder_text="e.g. Justin, Kubernetes, RTX 4060",
            fg_color=CONTROL,
            border_color=BORDER,
            text_color=TEXT,
            placeholder_text_color="#9A9AA6",
            font=(FONT_FAMILY, 12),
            height=36,
            corner_radius=9,
        )
        self._words_entry.pack(fill="x")
        if self._config.get("custom_words"):
            self._words_entry.insert(0, self._config["custom_words"])
        self._words_entry.bind("<KeyRelease>", self._on_words_typed)

    def _sync_device_btn_colors(self) -> None:
        try:
            for seg, var in ((getattr(self, "_device_seg", None), self._device_var), (getattr(self, "_engine_seg", None), self._engine_var)):
                if seg is not None:
                    sel = var.get()
                    for val, btn in seg._buttons_dict.items():
                        btn.configure(text_color="#FFFFFF" if val == sel else TEXT_SOFT)
        except Exception:
            pass

    def _add_switch(self, parent: ctk.CTkFrame, label: str, sub: str, var: ctk.BooleanVar) -> None:
        row = self._row(parent, label, sub, pady=9)
        _CrispToggle(
            row,
            variable=var,
            command=lambda: self._emit_change(reload_model=False),
            bg=SURFACE,
        ).pack(side="right", pady=2)

    # ------------------------------------------------------------------
    # History View
    # ------------------------------------------------------------------
    def _build_history_view(self) -> None:
        bar = ctk.CTkFrame(self._history_view, fg_color="transparent")
        bar.pack(fill="x", pady=(4, 8))

        self._history_stats = ctk.CTkLabel(bar, text="", text_color=MUTED, font=(FONT_FAMILY, 11))
        self._history_stats.pack(side="left", padx=2)

        ctk.CTkButton(
            bar,
            text="Clear All",
            width=72,
            height=26,
            fg_color=SURFACE,
            hover_color=RED_SOFT,
            border_color=BORDER_STRONG,
            border_width=1,
            text_color=TEXT_SOFT,
            font=(FONT_FAMILY, 11),
            corner_radius=7,
            command=self._on_clear_history,
        ).pack(side="right")

        self._history_scroll = ctk.CTkScrollableFrame(self._history_view, fg_color="transparent")
        self._history_scroll.pack(fill="both", expand=True)
        self._render_history()

    def _copy_with_feedback(self, text: str, btn: ctk.CTkButton) -> None:
        pyperclip.copy(text)
        btn.configure(text="Copied ✓", fg_color=GREEN_SOFT, text_color=GREEN, border_color="#BBF7D0")
        self.root.after(
            1200,
            lambda: btn.winfo_exists() and btn.configure(text="Copy", fg_color=CONTROL, text_color=TEXT, border_color=BORDER),
        )

    def _render_history(self) -> None:
        for child in self._history_scroll.winfo_children():
            child.destroy()

        total_words = sum(len(item.get("text", "").split()) for item in self._history)
        count = len(self._history)
        self._history_stats.configure(
            text=f"{count} dictation{'s' if count != 1 else ''} · {total_words} words" if count else "No dictations yet"
        )

        if not self._history:
            empty = self._card(self._history_scroll)
            ctk.CTkLabel(
                empty,
                text="Hold your hotkey and speak.\nRecent transcripts will appear here.",
                text_color=MUTED,
                font=(FONT_FAMILY, 12),
                justify="center",
            ).pack(pady=40)
            return

        for item in self._history:
            card = self._card(self._history_scroll)
            inner = ctk.CTkFrame(card, fg_color="transparent")
            inner.pack(fill="x", padx=14, pady=11)

            top = ctk.CTkFrame(inner, fg_color="transparent")
            top.pack(fill="x")
            ctk.CTkLabel(
                top,
                text=item.get("time", ""),
                text_color=MUTED,
                fg_color=CONTROL,
                corner_radius=6,
                font=(FONT_FAMILY, 10),
                padx=7,
                pady=1,
            ).pack(side="left")

            text = item.get("text", "")
            btn = ctk.CTkButton(
                top,
                text="Copy",
                width=64,
                height=24,
                fg_color=CONTROL,
                hover_color=CONTROL_HOVER,
                border_color=BORDER,
                border_width=1,
                text_color=TEXT,
                font=(FONT_FAMILY, 10, "bold"),
                corner_radius=6,
            )
            btn.configure(command=lambda t=text, b=btn: self._copy_with_feedback(t, b))
            btn.pack(side="right")

            ctk.CTkLabel(
                inner,
                text=text,
                text_color=TEXT,
                font=(FONT_FAMILY, 12),
                justify="left",
                wraplength=396,
            ).pack(anchor="w", pady=(7, 0))

    # ------------------------------------------------------------------
    # Insights View
    # ------------------------------------------------------------------
    def _build_insights_view(self) -> None:
        self._render_insights()

    def _kpi_tile(self, parent: ctk.CTkFrame, col: int, row: int, label: str, value: str, sub: str, accent: str = TEXT) -> None:
        tile = ctk.CTkFrame(parent, fg_color=SURFACE, border_color=BORDER, border_width=1, corner_radius=13)
        tile.grid(row=row, column=col, sticky="nsew", padx=(0 if col == 0 else 5, 5 if col == 0 else 0), pady=(0, 8))
        inner = ctk.CTkFrame(tile, fg_color="transparent")
        inner.pack(fill="both", expand=True, padx=14, pady=12)
        ctk.CTkLabel(inner, text=label.upper(), text_color=MUTED, font=(FONT_FAMILY, 10, "bold")).pack(anchor="w")
        ctk.CTkLabel(inner, text=value, text_color=accent, font=(FONT_FAMILY, 24, "bold")).pack(anchor="w", pady=(2, 0))
        ctk.CTkLabel(inner, text=sub, text_color=MUTED, font=(FONT_FAMILY, 11)).pack(anchor="w")

    def _set_chart_range(self, rng: str) -> None:
        self._chart_range = rng
        self._render_insights()

    def _export_csv(self) -> None:
        path = filedialog.asksaveasfilename(
            parent=self.root,
            title="Export Echo Client Insights",
            defaultextension=".csv",
            initialfile=f"echo-client-insights-{datetime.now().strftime('%Y-%m-%d')}.csv",
            filetypes=[("CSV files", "*.csv"), ("All files", "*.*")],
        )
        if not path:
            return
        try:
            export_stats_csv(self._stats, Path(path))
            self._saved_label.configure(text="✓  Exported CSV", text_color=GREEN)
            if self._saved_label_timer:
                self.root.after_cancel(self._saved_label_timer)
            self._saved_label_timer = self.root.after(
                2200,
                lambda: self._saved_label.configure(text="●  Auto-saved locally", text_color=MUTED),
            )
        except Exception:
            pass

    def _render_insights(self) -> None:
        for child in self._insights_view.winfo_children():
            child.destroy()

        st = self._stats or default_stats()
        total_words = int(st.get("total_words", 0))
        total_chars = int(st.get("total_chars", 0))
        total_dict = int(st.get("total_dictations", 0))
        total_sec = float(st.get("total_audio_sec", 0.0))
        total_ms = int(st.get("total_transcribe_ms", 0))
        daily: dict[str, int] = st.get("daily_words", {}) if isinstance(st.get("daily_words"), dict) else {}
        hourly: dict[str, int] = st.get("hourly_words", {}) if isinstance(st.get("hourly_words"), dict) else {}
        apps: dict[str, int] = st.get("app_words", {}) if isinstance(st.get("app_words"), dict) else {}
        top_words: dict[str, int] = st.get("top_words", {}) if isinstance(st.get("top_words"), dict) else {}
        manglish_cnt = int(st.get("manglish_dictations", 0))
        longest = int(st.get("longest_dictation_words", 0))
        fastest_wpm = int(st.get("fastest_wpm", 0))
        best_streak = max(int(st.get("best_streak", 0)), compute_streak(daily))

        today_key = datetime.now().strftime("%Y-%m-%d")
        today_words = int(daily.get(today_key, 0))
        streak = compute_streak(daily)

        typing_min = total_words / 40.0
        speaking_min = total_sec / 60.0
        saved_min = max(0.0, typing_min - speaking_min)
        if saved_min >= 60:
            saved_str = f"{saved_min / 60.0:.1f} hr"
        elif saved_min >= 1:
            saved_str = f"{saved_min:.1f} min"
        else:
            saved_str = f"{int(saved_min * 60)} s"

        avg_wpm = int(round((total_words / total_sec) * 60.0)) if total_sec >= 2.0 else 0
        avg_lat = int(round(total_ms / total_dict)) if total_dict > 0 and total_ms > 0 else 0
        avg_words_per = round(total_words / total_dict, 1) if total_dict > 0 else 0
        manglish_pct = int(round((manglish_cnt / total_dict) * 100)) if total_dict > 0 else 0

        # --- Overview 2x2 KPI Grid ---
        self._section_label(self._insights_view, "Overview", top_pad=4)
        grid = ctk.CTkFrame(self._insights_view, fg_color="transparent")
        grid.pack(fill="x")
        grid.grid_columnconfigure(0, weight=1, uniform="kpi")
        grid.grid_columnconfigure(1, weight=1, uniform="kpi")

        self._kpi_tile(grid, 0, 0, "Total Words", f"{total_words:,}", f"+{today_words:,} today · {total_chars:,} chars", TEXT)
        self._kpi_tile(grid, 1, 0, "Dictations", f"{total_dict:,}", f"Avg {avg_words_per} words each", TEXT)
        self._kpi_tile(grid, 0, 1, "Time Saved", saved_str, "vs typing at 40 WPM", GREEN)
        self._kpi_tile(
            grid, 1, 1,
            "Speaking Speed",
            f"{avg_wpm} WPM" if avg_wpm else "—",
            f"Avg latency {avg_lat} ms" if avg_lat else "Local GPU Whisper",
            TEXT,
        )

        # --- #6 Speed Comparison Bar (Speaking vs 40 WPM typing) ---
        if avg_wpm > 0:
            ratio = avg_wpm / 40.0
            cmp_card = self._card(self._insights_view)
            cmp_in = ctk.CTkFrame(cmp_card, fg_color="transparent")
            cmp_in.pack(fill="x", padx=14, pady=12)

            top_cmp = ctk.CTkFrame(cmp_in, fg_color="transparent")
            top_cmp.pack(fill="x", pady=(0, 8))
            ctk.CTkLabel(top_cmp, text="Speed vs Typing", text_color=TEXT, font=(FONT_FAMILY, 12, "bold")).pack(side="left")
            ctk.CTkLabel(
                top_cmp,
                text=f"{ratio:.1f}× faster" if ratio >= 1.0 else f"{ratio:.1f}×",
                text_color=GREEN if ratio >= 1.2 else TEXT_SOFT,
                fg_color=GREEN_SOFT if ratio >= 1.2 else CONTROL,
                corner_radius=6,
                font=(FONT_FAMILY, 10, "bold"),
                padx=7,
                pady=2,
            ).pack(side="right")

            max_wpm = max(avg_wpm, 80)
            bcv = tk.Canvas(cmp_in, width=400, height=40, bg=SURFACE, highlightthickness=0)
            bcv.pack(fill="x")
            # Typing bar (40 WPM)
            t_w = max(24, int((40 / max_wpm) * 280))
            bcv.create_text(0, 9, text="Typing (40 WPM)", fill=MUTED, anchor="w", font=(FONT_FAMILY, 9))
            bcv.create_rectangle(108, 4, 108 + t_w, 14, fill="#D4D4DC", outline="")
            # Speaking bar
            s_w = max(24, int((avg_wpm / max_wpm) * 280))
            bcv.create_text(0, 30, text=f"You ({avg_wpm} WPM)", fill=TEXT, anchor="w", font=(FONT_FAMILY, 9, "bold"))
            bcv.create_rectangle(108, 25, 108 + s_w, 35, fill=TEXT, outline="")

        # --- #5 Activity Chart (7D / 30D Toggle + Export CSV) ---
        hdr = ctk.CTkFrame(self._insights_view, fg_color="transparent")
        hdr.pack(fill="x", padx=4, pady=(10, 5))
        ctk.CTkLabel(hdr, text="ACTIVITY", text_color=MUTED, font=(FONT_FAMILY, 10, "bold")).pack(side="left")

        right_hdr = ctk.CTkFrame(hdr, fg_color="transparent")
        right_hdr.pack(side="right")
        for rng in ("7D", "30D"):
            active = self._chart_range == rng
            ctk.CTkButton(
                right_hdr,
                text=rng,
                width=38,
                height=22,
                corner_radius=6,
                fg_color=TEXT if active else CONTROL,
                hover_color=ACCENT_HOVER if active else CONTROL_HOVER,
                text_color="#FFFFFF" if active else MUTED,
                font=(FONT_FAMILY, 9, "bold"),
                command=lambda r=rng: self._set_chart_range(r),
            ).pack(side="left", padx=(0, 4))

        ctk.CTkButton(
            right_hdr,
            text="Export CSV",
            width=74,
            height=22,
            corner_radius=6,
            fg_color=SURFACE,
            hover_color=SURFACE_HOVER,
            border_color=BORDER_STRONG,
            border_width=1,
            text_color=TEXT_SOFT,
            font=(FONT_FAMILY, 9, "bold"),
            command=self._export_csv,
        ).pack(side="left", padx=(4, 0))

        chart_card = self._card(self._insights_view)
        chart_wrap = ctk.CTkFrame(chart_card, fg_color="transparent")
        chart_wrap.pack(fill="x", padx=12, pady=12)

        num_days = 7 if self._chart_range == "7D" else 30
        days = [datetime.now().date() - timedelta(days=i) for i in range(num_days - 1, -1, -1)]
        vals = [int(daily.get(d.strftime("%Y-%m-%d"), 0)) for d in days]
        max_val = max(vals) if any(vals) else 1

        cw, ch = 404, 126
        cv = tk.Canvas(chart_wrap, width=cw, height=ch, bg=SURFACE, highlightthickness=0)
        cv.pack(fill="x")
        base_y = 98
        cv.create_line(8, base_y, cw - 8, base_y, fill=DIVIDER, width=1)

        slot = (cw - 16) / float(num_days)
        bar_w = 24 if num_days == 7 else max(5, slot * 0.68)
        for i, (d, val) in enumerate(zip(days, vals)):
            cx = 8 + slot * i + slot / 2.0
            bar_h = max(4, int((val / max_val) * 68)) if val > 0 else 3
            y0 = base_y - bar_h
            is_today = i == num_days - 1
            fill = "#111114" if is_today else ("#9E9EA8" if val > 0 else "#E7E7EC")
            cv.create_rectangle(cx - bar_w / 2, y0 + 2, cx + bar_w / 2, base_y, fill=fill, outline="")
            if num_days == 7:
                cv.create_oval(cx - bar_w / 2, y0, cx + bar_w / 2, y0 + 6, fill=fill, outline="")
                if val > 0:
                    cv.create_text(cx, y0 - 9, text=str(val), fill=TEXT if is_today else MUTED, font=(FONT_FAMILY, 9, "bold"))
                cv.create_text(cx, base_y + 15, text="Today" if is_today else d.strftime("%a"), fill=TEXT if is_today else MUTED, font=(FONT_FAMILY, 9))
            elif i in (0, 14, 29):
                cv.create_text(cx, base_y + 15, text="Today" if is_today else d.strftime("%b %d"), fill=TEXT if is_today else MUTED, font=(FONT_FAMILY, 8))

        # --- #1 Top Apps Used ---
        self._section_label(self._insights_view, "Top Apps", top_pad=10)
        apps_card = self._card(self._insights_view)
        if not apps:
            ctk.CTkLabel(apps_card, text="App breakdown appears after your next dictation.", text_color=MUTED, font=(FONT_FAMILY, 11)).pack(pady=14)
        else:
            sorted_apps = sorted(apps.items(), key=lambda kv: kv[1], reverse=True)[:5]
            max_app = sorted_apps[0][1] or 1
            for idx, (app_name, cnt) in enumerate(sorted_apps):
                if idx > 0:
                    self._divider(apps_card)
                ar = ctk.CTkFrame(apps_card, fg_color="transparent")
                ar.pack(fill="x", padx=14, pady=8)
                top_ar = ctk.CTkFrame(ar, fg_color="transparent")
                top_ar.pack(fill="x")
                ctk.CTkLabel(top_ar, text=app_name, text_color=TEXT, font=(FONT_FAMILY, 12, "bold")).pack(side="left")
                pct = int(round((cnt / max(total_words, 1)) * 100))
                ctk.CTkLabel(top_ar, text=f"{cnt:,} words · {pct}%", text_color=MUTED, font=(FONT_FAMILY, 11)).pack(side="right")
                prog = ctk.CTkProgressBar(ar, height=5, fg_color=CONTROL, progress_color=TEXT if idx == 0 else "#9E9EA8", corner_radius=3)
                prog.pack(fill="x", pady=(4, 0))
                prog.set(min(1.0, cnt / max_app))

        # --- #3 Peak Hours (24h mini chart) ---
        self._section_label(self._insights_view, "Peak Hours", top_pad=10)
        hr_card = self._card(self._insights_view)
        hr_wrap = ctk.CTkFrame(hr_card, fg_color="transparent")
        hr_wrap.pack(fill="x", padx=12, pady=10)
        h_vals = [int(hourly.get(str(h), 0)) for h in range(24)]
        h_max = max(h_vals) if any(h_vals) else 1
        peak_h = h_vals.index(max(h_vals)) if any(h_vals) else None
        if peak_h is not None:
            peak_lbl = datetime.strptime(str(peak_h), "%H").strftime("%I %p").lstrip("0")
            ctk.CTkLabel(hr_wrap, text=f"Most active around {peak_lbl}", text_color=TEXT_SOFT, font=(FONT_FAMILY, 11, "bold")).pack(anchor="w", pady=(0, 6))
        hcv = tk.Canvas(hr_wrap, width=404, height=62, bg=SURFACE, highlightthickness=0)
        hcv.pack(fill="x")
        h_slot = (404 - 16) / 24.0
        for h, hv in enumerate(h_vals):
            cx = 8 + h_slot * h + h_slot / 2.0
            bh = max(3, int((hv / h_max) * 34)) if hv > 0 else 2
            is_pk = peak_h == h and hv > 0
            hcv.create_rectangle(cx - 5, 40 - bh, cx + 5, 40, fill=TEXT if is_pk else ("#A1A1AA" if hv > 0 else "#E9E9EE"), outline="")
            if h in (0, 6, 12, 18, 23):
                lbl = "12a" if h == 0 else ("6a" if h == 6 else ("12p" if h == 12 else ("6p" if h == 18 else "11p")))
                hcv.create_text(cx, 52, text=lbl, fill=MUTED, font=(FONT_FAMILY, 8))

        # --- #2 Top Words & Manglish Count ---
        self._section_label(self._insights_view, "Most Used Words & Manglish", top_pad=10)
        w_card = self._card(self._insights_view)
        w_in = ctk.CTkFrame(w_card, fg_color="transparent")
        w_in.pack(fill="x", padx=14, pady=11)

        m_row = ctk.CTkFrame(w_in, fg_color="transparent")
        m_row.pack(fill="x", pady=(0, 8))
        ctk.CTkLabel(m_row, text="Manglish dictations", text_color=TEXT, font=(FONT_FAMILY, 12)).pack(side="left")
        ctk.CTkLabel(
            m_row,
            text=f"{manglish_cnt} ({manglish_pct}%)",
            text_color=TEXT_SOFT,
            fg_color=CONTROL,
            corner_radius=6,
            font=(FONT_FAMILY, 10, "bold"),
            padx=8,
            pady=2,
        ).pack(side="right")

        if top_words:
            sorted_w = sorted(top_words.items(), key=lambda kv: kv[1], reverse=True)[:10]
            chips_row = ctk.CTkFrame(w_in, fg_color="transparent")
            chips_row.pack(fill="x")
            row_f = ctk.CTkFrame(chips_row, fg_color="transparent")
            row_f.pack(fill="x", pady=2)
            for idx, (word, cnt) in enumerate(sorted_w):
                if idx == 5:
                    row_f = ctk.CTkFrame(chips_row, fg_color="transparent")
                    row_f.pack(fill="x", pady=2)
                ctk.CTkLabel(
                    row_f,
                    text=f"{word} · {cnt}",
                    text_color=TEXT_SOFT,
                    fg_color=CONTROL,
                    corner_radius=6,
                    font=(FONT_FAMILY, 10),
                    padx=7,
                    pady=2,
                ).pack(side="left", padx=(0, 5))
        else:
            ctk.CTkLabel(w_in, text="Top words will appear as you dictate.", text_color=MUTED, font=(FONT_FAMILY, 11)).pack(anchor="w")

        # --- #4 Personal Records & Summary ---
        self._section_label(self._insights_view, "Personal Records", top_pad=10)
        strip = self._card(self._insights_view)
        mins = int(total_sec // 60)
        secs = int(total_sec % 60)
        dur_str = f"{mins}m {secs}s" if mins else f"{secs}s"

        def _stat_row(label: str, sub: str, val: str, badge_fg: str = CONTROL, badge_tc: str = TEXT_SOFT, top_div: bool = True) -> None:
            if top_div:
                self._divider(strip)
            r = self._row(strip, label, sub, pady=8)
            ctk.CTkLabel(
                r, text=val, text_color=badge_tc, fg_color=badge_fg,
                corner_radius=7, font=(FONT_FAMILY, 11, "bold"), padx=9, pady=3,
            ).pack(side="right")

        _stat_row("Longest Dictation", "Most words in a single hold", f"{longest} words", top_div=False)
        _stat_row("Fastest Burst", "Peak speaking pace", f"{fastest_wpm} WPM" if fastest_wpm else "—")
        _stat_row("Current Streak", "Consecutive active days", f"{streak} day{'s' if streak != 1 else ''}", AMBER_SOFT if streak else CONTROL, AMBER if streak else MUTED)
        _stat_row("Best Streak", "All-time longest streak", f"{best_streak} day{'s' if best_streak != 1 else ''}")
        _stat_row("Total Audio Spoken", "Recorded across all dictations", dur_str)

        self._divider(strip)
        r_rst = self._row(strip, "Reset Insights", "Clear all stats, apps, and charts", pady=8)
        ctk.CTkButton(
            r_rst, text="Reset", width=66, height=26, fg_color=SURFACE, hover_color=RED_SOFT,
            border_color=BORDER_STRONG, border_width=1, text_color=RED,
            font=(FONT_FAMILY, 11), corner_radius=7, command=self._on_reset_stats,
        ).pack(side="right")

    # ------------------------------------------------------------------
    # State updates & auto-save
    # ------------------------------------------------------------------
    def _update_status_ui(self, state: str, device_label: Optional[str]) -> None:
        self._last_state = state
        if device_label is not None:
            self._last_device_label = device_label
            self._model_badge.configure(text=device_label)

        dot_color, soft_color, title = STATUS_META.get(state, (GREEN, GREEN_SOFT, "Ready"))
        self._status_canvas.itemconfig(self._status_halo, fill=soft_color)
        self._status_canvas.itemconfig(self._status_dot, fill=dot_color)
        self._status_title.configure(text=title)
        self._hero_card.configure(border_color=dot_color if state in ("recording", "transcribing") else BORDER)
        self._render_hotkey_keycaps()

    def _on_words_typed(self, _event=None) -> None:
        if self._save_timer:
            self.root.after_cancel(self._save_timer)
        self._save_timer = self.root.after(450, lambda: self._emit_change(reload_model=False))

    def _emit_change(self, reload_model: bool = False) -> None:
        self._sync_device_btn_colors()
        new_cfg = {
            "hotkey": self._hotkey_var.get(),
            "hold_delay_ms": int(self._delay_var.get()),
            "engine": "tinyasr" if self._engine_var.get() == "TinyASR" else "whisper",
            "model": self._model_var.get(),
            "device": "cuda" if self._device_var.get() == "GPU" else "cpu",
            "language": self._lang_var.get(),
            "microphone": self._mic_var.get(),
            "smart_punctuation": bool(self._punct_var.get()),
            "manglish_mode": bool(self._manglish_var.get()),
            "tap_to_toggle": bool(self._toggle_var.get()),
            "assistant_mode": bool(self._assistant_var.get()),
            "assistant_model": self._config.get("assistant_model", "llama3.2:3b"),
            "restore_clipboard": bool(self._restore_var.get()),
            "show_pill": bool(self._pill_var.get()),
            "live_preview": bool(self._preview_var.get()),
            "auto_duck_media": bool(self._duck_var.get()),
            "sound_effects": bool(self._sound_var.get()),
            "start_with_windows": bool(self._startup_var.get()),
            "custom_words": self._words_entry.get().strip(),
        }
        self._config = new_cfg
        self._render_hotkey_keycaps()
        self._on_config_change(new_cfg, reload_model)

        self._saved_label.configure(text="✓  Saved", text_color=GREEN)
        if self._saved_label_timer:
            self.root.after_cancel(self._saved_label_timer)
        self._saved_label_timer = self.root.after(
            1800,
            lambda: self._saved_label.configure(text="●  Auto-saved locally", text_color=MUTED),
        )
