"""Studio-grade dark-mode UI for Whisper Flow (inspired by Wispr Flow / Linear)."""

from __future__ import annotations

import ctypes
from ctypes import wintypes
from datetime import datetime, timedelta
import math
import queue
import time
import tkinter as tk
from typing import Any, Callable, Optional

import customtkinter as ctk
import pyperclip

from config import (
    HOLD_DELAY_OPTIONS,
    HOTKEY_MAP,
    LANGUAGE_OPTIONS,
    MODEL_OPTIONS,
    compute_streak,
    default_stats,
)

# ---------------------------------------------------------------------------
# Color Palette (Obsidian / Slate / Violet accent)
# ---------------------------------------------------------------------------
BG = "#0A0A0D"
SURFACE = "#131318"
SURFACE_HOVER = "#181820"
CONTROL = "#1C1C25"
CONTROL_HOVER = "#262633"
BORDER = "#24242F"
DIVIDER = "#1D1D26"
TEXT = "#F4F4F7"
TEXT_SOFT = "#C9C9D4"
MUTED = "#7F7F8E"
ACCENT = "#7C6AF7"
ACCENT_HOVER = "#6B58EA"
ACCENT_SOFT = "#1E1A36"
GREEN = "#22C55E"
GREEN_SOFT = "#102819"
RED = "#EF4444"
RED_SOFT = "#2B1416"
BLUE = "#3B82F6"
BLUE_SOFT = "#12213B"
AMBER = "#EAB308"
AMBER_SOFT = "#2A230D"

FONT_FAMILY = "Segoe UI"

# ---------------------------------------------------------------------------
# Win32 helpers (dark title bar, non-activating pill, multi-monitor work area)
# ---------------------------------------------------------------------------
GWL_EXSTYLE = -20
WS_EX_LAYERED = 0x00080000
WS_EX_TOOLWINDOW = 0x00000080
WS_EX_TOPMOST = 0x00000008
WS_EX_NOACTIVATE = 0x08000000

DWMWA_USE_IMMUTABLE_DARK_MODE = 20
DWMWA_CAPTION_COLOR = 35
HWND_TOPMOST = wintypes.HWND(-1)
SWP_NOSIZE = 0x0001
SWP_NOACTIVATE = 0x0010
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


def _enable_dark_titlebar(window: tk.Wm) -> None:
    """Apply native Windows 11 dark titlebar matching our #0A0A0D canvas."""
    try:
        window.update_idletasks()
        hwnd = ctypes.windll.user32.GetParent(window.winfo_id()) or window.winfo_id()
        dark = ctypes.c_int(1)
        ctypes.windll.dwmapi.DwmSetWindowAttribute(
            hwnd, DWMWA_USE_IMMUTABLE_DARK_MODE, ctypes.byref(dark), ctypes.sizeof(dark)
        )
        # COLORREF is 0x00BBGGRR -> #0A0A0D
        caption = ctypes.c_int(0x000D0A0A)
        ctypes.windll.dwmapi.DwmSetWindowAttribute(
            hwnd, DWMWA_CAPTION_COLOR, ctypes.byref(caption), ctypes.sizeof(caption)
        )
    except Exception:
        pass


def _get_active_work_area() -> tuple[int, int, int, int]:
    """Return (left, top, right, bottom) of the active monitor excluding taskbar."""
    user32 = ctypes.windll.user32
    hwnd = user32.GetForegroundWindow()
    hmon = user32.MonitorFromWindow(hwnd, MONITOR_DEFAULTTONEAREST)
    info = _MONITORINFO()
    info.cbSize = ctypes.sizeof(_MONITORINFO)
    if user32.GetMonitorInfoW(hmon, ctypes.byref(info)):
        r = info.rcWork
        return r.left, r.top, r.right, r.bottom
    return 0, 0, user32.GetSystemMetrics(0), user32.GetSystemMetrics(1) - 48


def _apply_no_activate(widget: tk.Toplevel) -> None:
    try:
        widget.update_idletasks()
        hwnd = ctypes.windll.user32.GetParent(widget.winfo_id())
        if hwnd:
            ex_style = ctypes.windll.user32.GetWindowLongW(hwnd, GWL_EXSTYLE)
            ctypes.windll.user32.SetWindowLongW(
                hwnd,
                GWL_EXSTYLE,
                ex_style | WS_EX_NOACTIVATE | WS_EX_TOOLWINDOW | WS_EX_TOPMOST | WS_EX_LAYERED,
            )
    except Exception:
        pass


def _draw_logo_mark(canvas: tk.Canvas) -> None:
    """Minimal 5-bar rounded soundwave brand icon inside a violet badge."""
    w, h = 34, 34
    cx, cy = w / 2, h / 2
    bars = [(-9, 5), (-4.5, 11), (0, 16), (4.5, 10), (9, 5)]
    canvas.create_oval(0, 0, w, h, fill=ACCENT, outline="")
    for dx, bh in bars:
        x = cx + dx
        y0 = cy - bh / 2
        y1 = cy + bh / 2
        canvas.create_line(x, y0, x, y1, fill="#FFFFFF", width=2.4, capstyle="round")


# ---------------------------------------------------------------------------
# Main UI class
# ---------------------------------------------------------------------------
class FlowUI:
    """Single Tk/CTk event loop hosting both the polished Settings window and floating pill."""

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
        self._pill_visible = False
        self._audio_level = 0.0
        self._pill_level_smooth = 0.0

        ctk.set_appearance_mode("dark")
        ctk.set_default_color_theme("dark-blue")

        self.root = ctk.CTk()
        self.root.title("Whisper Flow")
        self.root.geometry("486x706")
        self.root.minsize(452, 620)
        self.root.configure(fg_color=BG)
        self.root.protocol("WM_DELETE_WINDOW", self.hide_window)
        _enable_dark_titlebar(self.root)

        self._build_pill()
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
        """Update live normalized mic level (0.0 .. 1.0) for the pill waveform."""
        self._audio_level = max(0.0, min(1.0, level))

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
    # Queue & lightweight animation loop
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
                    self._pill.withdraw()
                elif cmd == "win_show":
                    self.root.deiconify()
                    self.root.lift()
                    self.root.focus_force()
                    _enable_dark_titlebar(self.root)
                elif cmd == "history":
                    self._history = payload
                    self._update_tab_labels()
                    self._render_history()
                elif cmd == "stats":
                    self._stats = payload
                    self._render_insights()
                elif cmd == "quit":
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
            heights = [4, 7, 10, 7, 4]
            for i, line_id in enumerate(self._hero_bars):
                x = 6 + i * 6
                h = heights[i]
                self._hero_wave.coords(line_id, x, 13 - h / 2, x, 13 + h / 2)
                self._hero_wave.itemconfig(line_id, fill="#343442")

        # Floating horizontal Wispr-style capsule pill (10 vertical bars + 8-spoke spinner)
        if self._pill_visible:
            is_recording = self._pill_color == RED
            is_transcribing = self._pill_color == BLUE
            is_loading = self._pill_color == AMBER

            # Smooth live mic level with fast attack & gentle decay
            target_lvl = self._audio_level if is_recording else 0.0
            alpha = 0.55 if target_lvl > self._pill_level_smooth else 0.22
            self._pill_level_smooth += alpha * (target_lvl - self._pill_level_smooth)
            lvl = self._pill_level_smooth

            # Teardrop base profile matching the capsule horizontally
            profile = [0.42, 0.62, 0.84, 1.00, 0.88, 0.72, 0.56, 0.44, 0.34, 0.24]
            cy = self._pill_h / 2.0
            max_half_h = 11.0
            for i, line_id in enumerate(self._pill_bars):
                x = 22 + i * 6.5
                if is_recording:
                    wave = 0.65 + 0.35 * math.sin(t * 10.0 - i * 0.75)
                    energy = 0.28 + 0.72 * min(1.0, lvl * 2.8)
                    half_h = max(2.2, max_half_h * profile[i] * wave * energy)
                    shade = int(125 + 125 * min(1.0, energy * profile[i]))
                    color = f"#{shade:02x}{shade:02x}{min(255, shade + 6):02x}"
                else:
                    half_h = max(2.2, max_half_h * profile[i] * 0.55)
                    color = "#3A3A42"
                self._pill_canvas.coords(line_id, x, cy - half_h, x, cy + half_h)
                self._pill_canvas.itemconfig(line_id, fill=color)

            # Right-side 8-spoke radial spinner
            spin_cx, spin_cy = 99.0, cy
            r_in, r_out = 3.2, 7.6
            spin_phase = t * 9.0 if (is_transcribing or is_loading) else 0.0
            for i, spoke_id in enumerate(self._pill_spokes):
                angle = (i * math.pi / 4.0) + spin_phase
                x0 = spin_cx + math.cos(angle) * r_in
                y0 = spin_cy + math.sin(angle) * r_in
                x1 = spin_cx + math.cos(angle) * r_out
                y1 = spin_cy + math.sin(angle) * r_out
                self._pill_canvas.coords(spoke_id, x0, y0, x1, y1)
                if is_transcribing or is_loading:
                    brightness = 0.3 + 0.7 * ((i % 8) / 7.0)
                    base_c = (240, 240, 248) if is_transcribing else (234, 179, 8)
                    sc = "#{:02x}{:02x}{:02x}".format(
                        int(base_c[0] * brightness),
                        int(base_c[1] * brightness),
                        int(base_c[2] * brightness),
                    )
                    self._pill_canvas.itemconfig(spoke_id, fill=sc)
                else:
                    self._pill_canvas.itemconfig(spoke_id, fill="#222228")

        self.root.after(45 if (self._last_state in ("recording", "transcribing") or self._pill_visible) else 250, self._animate_waveforms)

    # ------------------------------------------------------------------
    # Floating non-focus-stealing horizontal capsule pill (Wispr Flow style)
    # ------------------------------------------------------------------
    def _build_pill(self) -> None:
        self._pill_color = RED
        self._pill_w = 118
        self._pill_h = 40
        chroma = "#010101"

        pill = tk.Toplevel(self.root)
        self._pill = pill
        pill.overrideredirect(True)
        pill.attributes("-topmost", True)
        pill.attributes("-transparentcolor", chroma)
        pill.configure(bg=chroma)

        c = tk.Canvas(
            pill,
            width=self._pill_w,
            height=self._pill_h,
            bg=chroma,
            highlightthickness=0,
            bd=0,
        )
        c.pack()
        self._pill_canvas = c

        # True rounded black horizontal capsule body (left circle + rect + right circle)
        w, h = self._pill_w, self._pill_h
        r = h / 2.0
        cap_fill = "#070709"
        cap_border = "#23232C"
        c.create_oval(1, 1, h - 1, h - 1, fill=cap_fill, outline=cap_border, width=1)
        c.create_oval(w - h + 1, 1, w - 1, h - 1, fill=cap_fill, outline=cap_border, width=1)
        c.create_rectangle(r, 1, w - r, h - 1, fill=cap_fill, outline=cap_border, width=1)
        # Clean inner fill to hide vertical seams between circles and rectangle
        c.create_rectangle(r - 1, 2, w - r + 1, h - 2, fill=cap_fill, outline="")

        # 10 vertical waveform bars arranged left-to-right
        cy = h / 2.0
        self._pill_bars = [
            c.create_line(22 + i * 6.5, cy - 5, 22 + i * 6.5, cy + 5, fill="#9CA3AF", width=2.4, capstyle="round")
            for i in range(10)
        ]

        # 8-spoke radial spinner on the right side of the capsule
        self._pill_spokes = [
            c.create_line(99, cy, 99, cy, fill="#26262E", width=2.0, capstyle="round")
            for _ in range(8)
        ]

        _apply_no_activate(pill)
        self._position_pill()
        pill.withdraw()

    def _pill_show_ui(self, text: str, color: str) -> None:
        self._pill_color = color
        self._pill_visible = True
        self._pill.update_idletasks()
        self._position_pill()
        self._pill.deiconify()
        self._pill.lift()

    def _position_pill(self) -> None:
        self._pill.update_idletasks()
        user32 = ctypes.windll.user32
        hwnd = user32.GetParent(self._pill.winfo_id()) or self._pill.winfo_id()

        rect = _RECT()
        if user32.GetWindowRect(hwnd, ctypes.byref(rect)) and (rect.right - rect.left) > 0:
            w = rect.right - rect.left
            h = rect.bottom - rect.top
        else:
            w = self._pill.winfo_reqwidth()
            h = self._pill.winfo_reqheight()

        left, top, right, bottom = _get_active_work_area()
        x = left + (right - left - w) // 2
        y = bottom - h - 22
        user32.SetWindowPos(hwnd, HWND_TOPMOST, x, y, 0, 0, SWP_NOSIZE | SWP_NOACTIVATE)

    # ------------------------------------------------------------------
    # Main Window Layout
    # ------------------------------------------------------------------
    def _center_window(self) -> None:
        self.root.update_idletasks()
        w, h = 486, 706
        sw = self.root.winfo_screenwidth()
        sh = self.root.winfo_screenheight()
        self.root.geometry(f"{w}x{h}+{(sw - w) // 2}+{(sh - h) // 2}")

    def _section_label(self, parent: ctk.CTkBaseClass, text: str, top_pad: int = 8) -> None:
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
            corner_radius=14,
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
        shell.pack(fill="both", expand=True, padx=18, pady=(16, 14))

        # --- Brand Header ---
        header = ctk.CTkFrame(shell, fg_color="transparent")
        header.pack(fill="x", pady=(0, 14))

        left = ctk.CTkFrame(header, fg_color="transparent")
        left.pack(side="left")

        logo = tk.Canvas(left, width=34, height=34, bg=BG, highlightthickness=0)
        logo.pack(side="left", padx=(0, 11))
        _draw_logo_mark(logo)

        title_col = ctk.CTkFrame(left, fg_color="transparent")
        title_col.pack(side="left")
        title_row = ctk.CTkFrame(title_col, fg_color="transparent")
        title_row.pack(anchor="w")
        ctk.CTkLabel(title_row, text="Whisper Flow", text_color=TEXT, font=(FONT_FAMILY, 18, "bold")).pack(side="left")
        ctk.CTkLabel(
            title_row,
            text="LOCAL",
            text_color="#B4A9FB",
            fg_color=ACCENT_SOFT,
            corner_radius=6,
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
            fg_color=CONTROL,
            corner_radius=9,
            font=(FONT_FAMILY, 10, "bold"),
            padx=10,
            pady=5,
        )
        self._model_badge.pack(side="right")

        # --- Hero Status Card ---
        self._hero_card = self._card(shell, border_color="#2B2B39")
        hero_inner = ctk.CTkFrame(self._hero_card, fg_color="transparent")
        hero_inner.pack(fill="x", padx=15, pady=13)

        top_status = ctk.CTkFrame(hero_inner, fg_color="transparent")
        top_status.pack(fill="x")

        # Status dot with subtle halo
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

        # Animated mini waveform on the right
        self._hero_wave = tk.Canvas(top_status, width=36, height=26, bg=SURFACE, highlightthickness=0)
        self._hero_wave.pack(side="right")
        self._hero_bars = [
            self._hero_wave.create_line(6 + i * 6, 10, 6 + i * 6, 16, fill="#343442", width=2.8, capstyle="round")
            for i in range(5)
        ]

        # Keycap hotkey hint row
        self._keycap_row = ctk.CTkFrame(hero_inner, fg_color="transparent")
        self._keycap_row.pack(fill="x", pady=(8, 0))
        self._render_hotkey_keycaps()

        # --- Custom Segmented Tab Switcher ---
        tab_bar = ctk.CTkFrame(
            shell,
            fg_color=SURFACE,
            border_color=BORDER,
            border_width=1,
            corner_radius=11,
        )
        tab_bar.pack(fill="x", pady=(10, 8))

        self._tab_settings_btn = ctk.CTkButton(
            tab_bar,
            text="Settings",
            height=30,
            corner_radius=8,
            fg_color=CONTROL_HOVER,
            hover_color=CONTROL_HOVER,
            text_color=TEXT,
            font=(FONT_FAMILY, 12, "bold"),
            command=lambda: self._switch_tab("settings"),
        )
        self._tab_settings_btn.pack(side="left", fill="x", expand=True, padx=(4, 2), pady=4)

        self._tab_history_btn = ctk.CTkButton(
            tab_bar,
            text=self._history_tab_label(),
            height=30,
            corner_radius=8,
            fg_color="transparent",
            hover_color=SURFACE_HOVER,
            text_color=MUTED,
            font=(FONT_FAMILY, 12, "bold"),
            command=lambda: self._switch_tab("history"),
        )
        self._tab_history_btn.pack(side="left", fill="x", expand=True, padx=2, pady=4)

        self._tab_insights_btn = ctk.CTkButton(
            tab_bar,
            text="Insights",
            height=30,
            corner_radius=8,
            fg_color="transparent",
            hover_color=SURFACE_HOVER,
            text_color=MUTED,
            font=(FONT_FAMILY, 12, "bold"),
            command=lambda: self._switch_tab("insights"),
        )
        self._tab_insights_btn.pack(side="left", fill="x", expand=True, padx=(2, 4), pady=4)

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
        ctk.CTkFrame(shell, fg_color=DIVIDER, height=1).pack(fill="x", pady=(10, 9))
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
            width=94,
            height=30,
            fg_color=CONTROL,
            hover_color=CONTROL_HOVER,
            border_color=BORDER,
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
            hover_color="#3B1A1D",
            border_color="#492024",
            border_width=1,
            text_color="#FCA5A5",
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
        self._tab_settings_btn.configure(fg_color="transparent", text_color=MUTED)
        self._tab_history_btn.configure(fg_color="transparent", text_color=MUTED)
        self._tab_insights_btn.configure(fg_color="transparent", text_color=MUTED)

        if tab == "settings":
            self._settings_view.pack(fill="both", expand=True)
            self._tab_settings_btn.configure(fg_color=CONTROL_HOVER, text_color=TEXT)
        elif tab == "history":
            self._history_view.pack(fill="both", expand=True)
            self._tab_history_btn.configure(fg_color=CONTROL_HOVER, text_color=TEXT)
        else:
            self._render_insights()
            self._insights_view.pack(fill="both", expand=True)
            self._tab_insights_btn.configure(fg_color=CONTROL_HOVER, text_color=TEXT)

    def _render_hotkey_keycaps(self) -> None:
        for child in self._keycap_row.winfo_children():
            child.destroy()

        ctk.CTkLabel(self._keycap_row, text="Hold", text_color=MUTED, font=(FONT_FAMILY, 11)).pack(side="left", padx=(0, 6))
        hk = self._config.get("hotkey", "Alt + Caps Lock")
        parts = [p.strip() for p in hk.split("+")]
        for idx, part in enumerate(parts):
            ctk.CTkLabel(
                self._keycap_row,
                text=part,
                text_color=TEXT,
                fg_color=CONTROL,
                corner_radius=6,
                font=(FONT_FAMILY, 10, "bold"),
                padx=8,
                pady=2,
            ).pack(side="left")
            if idx < len(parts) - 1:
                ctk.CTkLabel(self._keycap_row, text="+", text_color=MUTED, font=(FONT_FAMILY, 11)).pack(side="left", padx=4)

        tail = " to speak · release to paste"
        if hk == "Alt + Caps Lock":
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
            dropdown_hover_color=CONTROL_HOVER,
            dropdown_text_color=TEXT,
            text_color=TEXT,
            font=(FONT_FAMILY, 12),
            corner_radius=8,
            command=lambda _: self._emit_change(reload_model=reload_model),
        )

    def _build_settings_view(self) -> None:
        s = self._settings_view

        # --- INPUT & TRIGGER ---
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

        # --- ENGINE ---
        self._section_label(s, "Engine", top_pad=12)
        c2 = self._card(s)

        r_mod = self._row(c2, "Whisper Model", "Auto-reloads when changed")
        self._model_var = ctk.StringVar(value=self._config["model"])
        self._build_option_menu(r_mod, MODEL_OPTIONS, self._model_var, 152, reload_model=True).pack(side="right")

        self._divider(c2)
        r_dev = self._row(c2, "Processor", "GPU recommended for low latency")
        self._device_var = ctk.StringVar(value="GPU" if self._config["device"] == "cuda" else "CPU")
        ctk.CTkSegmentedButton(
            r_dev,
            values=["GPU", "CPU"],
            variable=self._device_var,
            width=120,
            height=29,
            fg_color=CONTROL,
            selected_color=ACCENT,
            selected_hover_color=ACCENT_HOVER,
            unselected_color=CONTROL,
            unselected_hover_color=CONTROL_HOVER,
            font=(FONT_FAMILY, 11, "bold"),
            corner_radius=8,
            command=lambda _: self._emit_change(reload_model=True),
        ).pack(side="right")

        # --- BEHAVIOR ---
        self._section_label(s, "Behavior", top_pad=12)
        c3 = self._card(s)

        self._punct_var = ctk.BooleanVar(value=bool(self._config["smart_punctuation"]))
        self._manglish_var = ctk.BooleanVar(value=bool(self._config.get("manglish_mode", True)))
        self._restore_var = ctk.BooleanVar(value=bool(self._config["restore_clipboard"]))
        self._pill_var = ctk.BooleanVar(value=bool(self._config["show_pill"]))
        self._sound_var = ctk.BooleanVar(value=bool(self._config.get("sound_effects", True)))
        self._startup_var = ctk.BooleanVar(value=bool(self._config["start_with_windows"]))

        self._add_switch(c3, "Smart punctuation", "Capitalization, commas & periods", self._punct_var)
        self._divider(c3)
        self._add_switch(c3, "Manglish mode", "Keep Malayalam words in English letters", self._manglish_var)
        self._divider(c3)
        self._add_switch(c3, "Restore clipboard", "Preserve copied text after pasting", self._restore_var)
        self._divider(c3)
        self._add_switch(c3, "Floating status pill", "Show compact overlay while speaking", self._pill_var)
        self._divider(c3)
        self._add_switch(c3, "Sound effects", "Play soft chimes on start & stop", self._sound_var)
        self._divider(c3)
        self._add_switch(c3, "Start with Windows", "Launch silently in tray on boot", self._startup_var)

        # --- DICTIONARY ---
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
            placeholder_text="e.g. Justin, Wispr, Kubernetes, RTX 4060",
            fg_color=CONTROL,
            border_color=BORDER,
            text_color=TEXT,
            placeholder_text_color="#5C5C6C",
            font=(FONT_FAMILY, 12),
            height=36,
            corner_radius=9,
        )
        self._words_entry.pack(fill="x")
        if self._config.get("custom_words"):
            self._words_entry.insert(0, self._config["custom_words"])
        self._words_entry.bind("<KeyRelease>", self._on_words_typed)

    def _add_switch(self, parent: ctk.CTkFrame, label: str, sub: str, var: ctk.BooleanVar) -> None:
        row = self._row(parent, label, sub, pady=9)
        ctk.CTkSwitch(
            row,
            text="",
            variable=var,
            width=44,
            switch_width=40,
            switch_height=22,
            progress_color=ACCENT,
            fg_color="#2A2A36",
            button_color="#FFFFFF",
            button_hover_color="#E4E4EA",
            command=lambda: self._emit_change(reload_model=False),
        ).pack(side="right")

    def _build_history_view(self) -> None:
        bar = ctk.CTkFrame(self._history_view, fg_color="transparent")
        bar.pack(fill="x", pady=(4, 8))

        self._history_stats = ctk.CTkLabel(
            bar,
            text="",
            text_color=MUTED,
            font=(FONT_FAMILY, 11),
        )
        self._history_stats.pack(side="left", padx=2)

        ctk.CTkButton(
            bar,
            text="Clear All",
            width=72,
            height=26,
            fg_color=CONTROL,
            hover_color=RED_SOFT,
            border_color=BORDER,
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
        btn.configure(text="Copied ✓", fg_color=GREEN_SOFT, text_color=GREEN)
        self.root.after(1200, lambda: btn.winfo_exists() and btn.configure(text="Copy", fg_color=CONTROL, text_color=TEXT))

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
            ).pack(pady=38)
            return

        for item in self._history:
            card = self._card(self._history_scroll)
            inner = ctk.CTkFrame(card, fg_color="transparent")
            inner.pack(fill="x", padx=13, pady=11)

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
                width=62,
                height=23,
                fg_color=CONTROL,
                hover_color=ACCENT,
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
                wraplength=390,
            ).pack(anchor="w", pady=(7, 0))

    # ------------------------------------------------------------------
    # Insights View
    # ------------------------------------------------------------------
    def _build_insights_view(self) -> None:
        self._render_insights()

    def _kpi_tile(self, parent: ctk.CTkFrame, col: int, row: int, label: str, value: str, sub: str, accent: str = TEXT) -> None:
        tile = ctk.CTkFrame(
            parent,
            fg_color=SURFACE,
            border_color=BORDER,
            border_width=1,
            corner_radius=14,
        )
        tile.grid(row=row, column=col, sticky="nsew", padx=(0 if col == 0 else 5, 5 if col == 0 else 0), pady=(0, 8))
        inner = ctk.CTkFrame(tile, fg_color="transparent")
        inner.pack(fill="both", expand=True, padx=14, pady=12)
        ctk.CTkLabel(inner, text=label.upper(), text_color=MUTED, font=(FONT_FAMILY, 10, "bold")).pack(anchor="w")
        ctk.CTkLabel(inner, text=value, text_color=accent, font=(FONT_FAMILY, 24, "bold")).pack(anchor="w", pady=(2, 0))
        ctk.CTkLabel(inner, text=sub, text_color=MUTED, font=(FONT_FAMILY, 11)).pack(anchor="w")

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

        today_key = datetime.now().strftime("%Y-%m-%d")
        today_words = int(daily.get(today_key, 0))
        streak = compute_streak(daily)

        # Estimate time saved vs typing at ~40 WPM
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

        # KPI 2x2 Grid
        self._section_label(self._insights_view, "Overview", top_pad=4)
        grid = ctk.CTkFrame(self._insights_view, fg_color="transparent")
        grid.pack(fill="x")
        grid.grid_columnconfigure(0, weight=1, uniform="kpi")
        grid.grid_columnconfigure(1, weight=1, uniform="kpi")

        self._kpi_tile(
            grid, 0, 0,
            "Total Words",
            f"{total_words:,}",
            f"+{today_words:,} today · {total_chars:,} chars",
            accent="#B4A9FB",
        )
        self._kpi_tile(
            grid, 1, 0,
            "Dictations",
            f"{total_dict:,}",
            f"Avg {avg_words_per} words each",
        )
        self._kpi_tile(
            grid, 0, 1,
            "Time Saved",
            saved_str,
            "vs typing at 40 WPM",
            accent=GREEN,
        )
        self._kpi_tile(
            grid, 1, 1,
            "Speaking Speed",
            f"{avg_wpm} WPM" if avg_wpm else "—",
            f"Avg latency {avg_lat} ms" if avg_lat else "Local GPU Whisper",
        )

        # 7-Day Activity Chart
        self._section_label(self._insights_view, "Last 7 Days", top_pad=10)
        chart_card = self._card(self._insights_view)
        chart_wrap = ctk.CTkFrame(chart_card, fg_color="transparent")
        chart_wrap.pack(fill="x", padx=12, pady=12)

        days = [datetime.now().date() - timedelta(days=i) for i in range(6, -1, -1)]
        vals = [int(daily.get(d.strftime("%Y-%m-%d"), 0)) for d in days]
        max_val = max(vals) if any(vals) else 1

        cw, ch = 398, 128
        cv = tk.Canvas(chart_wrap, width=cw, height=ch, bg=SURFACE, highlightthickness=0)
        cv.pack(fill="x")

        # Subtle baseline
        base_y = 98
        cv.create_line(10, base_y, cw - 10, base_y, fill=DIVIDER, width=1)

        slot = (cw - 20) / 7.0
        for i, (d, val) in enumerate(zip(days, vals)):
            cx = 10 + slot * i + slot / 2.0
            bar_w = 24
            bar_h = max(4, int((val / max_val) * 70)) if val > 0 else 3
            y0 = base_y - bar_h
            is_today = i == 6
            fill = ACCENT if is_today else ("#3F396E" if val > 0 else "#22222C")
            # Rounded top bar
            cv.create_rectangle(cx - bar_w / 2, y0 + 4, cx + bar_w / 2, base_y, fill=fill, outline="")
            cv.create_oval(cx - bar_w / 2, y0, cx + bar_w / 2, y0 + 8, fill=fill, outline="")
            if val > 0:
                cv.create_text(cx, y0 - 9, text=str(val), fill=TEXT_SOFT if is_today else MUTED, font=(FONT_FAMILY, 9, "bold"))
            day_lbl = "Today" if is_today else d.strftime("%a")
            cv.create_text(cx, base_y + 15, text=day_lbl, fill=TEXT if is_today else MUTED, font=(FONT_FAMILY, 9))

        # Streak & speaking time summary strip
        self._section_label(self._insights_view, "Summary", top_pad=10)
        strip = self._card(self._insights_view)
        mins = int(total_sec // 60)
        secs = int(total_sec % 60)
        dur_str = f"{mins}m {secs}s" if mins else f"{secs}s"

        r1 = self._row(strip, "Current Streak", "Consecutive days using Whisper Flow", pady=9)
        ctk.CTkLabel(
            r1,
            text=f"{streak} day{'s' if streak != 1 else ''}",
            text_color=AMBER if streak > 0 else MUTED,
            fg_color=AMBER_SOFT if streak > 0 else CONTROL,
            corner_radius=7,
            font=(FONT_FAMILY, 11, "bold"),
            padx=9,
            pady=3,
        ).pack(side="right")

        self._divider(strip)
        r2 = self._row(strip, "Total Audio Spoken", "Recorded across all dictations", pady=9)
        ctk.CTkLabel(r2, text=dur_str, text_color=TEXT_SOFT, font=(FONT_FAMILY, 12, "bold")).pack(side="right")

        self._divider(strip)
        r3 = self._row(strip, "Reset Insights", "Clear all word counts & daily history", pady=9)
        ctk.CTkButton(
            r3,
            text="Reset",
            width=66,
            height=26,
            fg_color=CONTROL,
            hover_color=RED_SOFT,
            border_color=BORDER,
            border_width=1,
            text_color="#FCA5A5",
            font=(FONT_FAMILY, 11),
            corner_radius=7,
            command=self._on_reset_stats,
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
        self._hero_card.configure(border_color=dot_color if state in ("recording", "transcribing") else "#2B2B39")
        self._render_hotkey_keycaps()

    def _on_words_typed(self, _event=None) -> None:
        if self._save_timer:
            self.root.after_cancel(self._save_timer)
        self._save_timer = self.root.after(450, lambda: self._emit_change(reload_model=False))

    def _emit_change(self, reload_model: bool = False) -> None:
        new_cfg = {
            "hotkey": self._hotkey_var.get(),
            "hold_delay_ms": int(self._delay_var.get()),
            "model": self._model_var.get(),
            "device": "cuda" if self._device_var.get() == "GPU" else "cpu",
            "language": self._lang_var.get(),
            "microphone": self._mic_var.get(),
            "smart_punctuation": bool(self._punct_var.get()),
            "manglish_mode": bool(self._manglish_var.get()),
            "restore_clipboard": bool(self._restore_var.get()),
            "show_pill": bool(self._pill_var.get()),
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
