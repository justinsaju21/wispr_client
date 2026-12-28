"""Wispr Flow-inspired dark-mode settings window and floating status pill."""

from __future__ import annotations

import ctypes
from ctypes import wintypes
import queue
import tkinter as tk
from typing import Any, Callable, Optional

import customtkinter as ctk
import pyperclip

from config import DEVICE_OPTIONS, HOLD_DELAY_OPTIONS, HOTKEY_MAP, LANGUAGE_OPTIONS, MODEL_OPTIONS

# Palette inspired by Wispr Flow's calm dark UI
BG = "#0E0E11"
CARD = "#16161C"
CARD_ALT = "#1E1E26"
BORDER = "#26262F"
TEXT = "#F4F4F6"
MUTED = "#8E8E98"
ACCENT = "#7C6AF7"
ACCENT_HOVER = "#6A58E8"
GREEN = "#22C55E"
RED = "#EF4444"
BLUE = "#3B82F6"
AMBER = "#EAB308"

GWL_EXSTYLE = -20
WS_EX_LAYERED = 0x00080000
WS_EX_TOOLWINDOW = 0x00000080
WS_EX_TOPMOST = 0x00000008
WS_EX_NOACTIVATE = 0x08000000

STATUS_COLORS = {
    "loading": AMBER,
    "ready": GREEN,
    "recording": RED,
    "transcribing": BLUE,
    "error": RED,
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


HWND_TOPMOST = wintypes.HWND(-1)
SWP_NOSIZE = 0x0001
SWP_NOACTIVATE = 0x0010
MONITOR_DEFAULTTONEAREST = 0x00000002


def _get_active_work_area() -> tuple[int, int, int, int]:
    """Return (left, top, right, bottom) of the active monitor excluding the taskbar."""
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


class FlowUI:
    """Single Tk/CTk event loop hosting both the Settings window and floating pill."""

    def __init__(
        self,
        config: dict[str, Any],
        mic_options: list[str],
        history: list[dict[str, str]],
        on_config_change: Callable[[dict[str, Any], bool], None],
        on_clear_history: Callable[[], None],
        on_quit: Callable[[], None],
        start_minimized: bool = False,
    ) -> None:
        self._config = dict(config)
        self._mic_options = mic_options
        self._history = list(history)
        self._on_config_change = on_config_change
        self._on_clear_history = on_clear_history
        self._on_quit = on_quit
        self._start_minimized = start_minimized

        self._queue: queue.Queue[tuple[str, Any]] = queue.Queue()
        self._save_timer: Optional[str] = None
        self._saved_label_timer: Optional[str] = None
        self._last_state = "loading"
        self._last_device_label = "loading..."

        ctk.set_appearance_mode("dark")
        ctk.set_default_color_theme("dark-blue")

        self.root = ctk.CTk()
        self.root.title("Whisper Flow")
        self.root.geometry("448x658")
        self.root.minsize(420, 580)
        self.root.configure(fg_color=BG)
        self.root.protocol("WM_DELETE_WINDOW", self.hide_window)

        self._build_pill()
        self._build_main_window()

        if start_minimized:
            self.root.withdraw()
        else:
            self._center_window()

        self.root.after(25, self._poll_queue)

    # ------------------------------------------------------------------
    # Thread-safe external calls
    # ------------------------------------------------------------------
    def set_status(self, state: str, device_label: Optional[str] = None) -> None:
        self._queue.put(("status", (state, device_label)))

    def show_pill(self, text: str, color: str = RED) -> None:
        self._queue.put(("pill_show", (text, color)))

    def hide_pill(self) -> None:
        self._queue.put(("pill_hide", None))

    def show_window(self) -> None:
        self._queue.put(("win_show", None))

    def hide_window(self) -> None:
        self.root.withdraw()

    def push_history(self, items: list[dict[str, str]]) -> None:
        self._queue.put(("history", list(items)))

    def shutdown(self) -> None:
        self._queue.put(("quit", None))

    def run(self) -> None:
        self.root.mainloop()

    # ------------------------------------------------------------------
    # Queue pump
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
                    self._pill.withdraw()
                elif cmd == "win_show":
                    self.root.deiconify()
                    self.root.lift()
                    self.root.focus_force()
                elif cmd == "history":
                    self._history = payload
                    self._render_history()
                elif cmd == "quit":
                    self.root.destroy()
                    return
        except queue.Empty:
            pass
        self.root.after(25, self._poll_queue)

    # ------------------------------------------------------------------
    # Floating non-focus-stealing status pill
    # ------------------------------------------------------------------
    def _build_pill(self) -> None:
        pill = tk.Toplevel(self.root)
        self._pill = pill
        pill.overrideredirect(True)
        pill.attributes("-topmost", True)
        pill.attributes("-alpha", 0.95)
        pill.configure(bg=CARD)

        frame = tk.Frame(pill, bg=CARD, padx=14, pady=8, highlightthickness=1, highlightbackground=BORDER)
        frame.pack()

        self._pill_canvas = tk.Canvas(frame, width=12, height=12, bg=CARD, highlightthickness=0)
        self._pill_canvas.pack(side=tk.LEFT, padx=(0, 8))
        self._pill_dot = self._pill_canvas.create_oval(1, 1, 11, 11, fill=RED, outline="")

        self._pill_label = tk.Label(
            frame,
            text="Listening...",
            fg=TEXT,
            bg=CARD,
            font=("Segoe UI", 10, "bold"),
        )
        self._pill_label.pack(side=tk.LEFT)

        _apply_no_activate(pill)
        self._position_pill()
        pill.withdraw()

    def _pill_show_ui(self, text: str, color: str) -> None:
        self._pill_canvas.itemconfig(self._pill_dot, fill=color)
        self._pill_label.config(text=text)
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
        y = bottom - h - 24
        user32.SetWindowPos(hwnd, HWND_TOPMOST, x, y, 0, 0, SWP_NOSIZE | SWP_NOACTIVATE)

    # ------------------------------------------------------------------
    # Main Settings Window
    # ------------------------------------------------------------------
    def _center_window(self) -> None:
        self.root.update_idletasks()
        w, h = 448, 658
        sw = self.root.winfo_screenwidth()
        sh = self.root.winfo_screenheight()
        self.root.geometry(f"{w}x{h}+{(sw - w) // 2}+{(sh - h) // 2}")

    def _card(self, parent: ctk.CTkBaseClass) -> ctk.CTkFrame:
        frame = ctk.CTkFrame(parent, fg_color=CARD, border_color=BORDER, border_width=1, corner_radius=14)
        frame.pack(fill="x", pady=(0, 10))
        return frame

    def _row(self, parent: ctk.CTkFrame, label: str, sub: str = "") -> ctk.CTkFrame:
        row = ctk.CTkFrame(parent, fg_color="transparent")
        row.pack(fill="x", padx=14, pady=7)
        left = ctk.CTkFrame(row, fg_color="transparent")
        left.pack(side="left", fill="x", expand=True)
        ctk.CTkLabel(left, text=label, text_color=TEXT, font=("Segoe UI", 13)).pack(anchor="w")
        if sub:
            ctk.CTkLabel(left, text=sub, text_color=MUTED, font=("Segoe UI", 11)).pack(anchor="w")
        return row

    def _build_main_window(self) -> None:
        container = ctk.CTkFrame(self.root, fg_color=BG)
        container.pack(fill="both", expand=True, padx=16, pady=(14, 12))

        # Header
        header = ctk.CTkFrame(container, fg_color="transparent")
        header.pack(fill="x", pady=(0, 12))

        brand = ctk.CTkFrame(header, fg_color="transparent")
        brand.pack(side="left")
        ctk.CTkLabel(brand, text="Whisper Flow", text_color=TEXT, font=("Segoe UI Semibold", 20)).pack(anchor="w")
        ctk.CTkLabel(brand, text="Local offline voice dictation", text_color=MUTED, font=("Segoe UI", 11)).pack(anchor="w")

        self._model_badge = ctk.CTkLabel(
            header,
            text="loading...",
            text_color=MUTED,
            fg_color=CARD_ALT,
            corner_radius=10,
            font=("Segoe UI", 11),
            padx=10,
            pady=4,
        )
        self._model_badge.pack(side="right", pady=4)

        # Live status banner
        banner = self._card(container)
        banner_inner = ctk.CTkFrame(banner, fg_color="transparent")
        banner_inner.pack(fill="x", padx=14, pady=12)

        self._status_canvas = tk.Canvas(banner_inner, width=14, height=14, bg=CARD, highlightthickness=0)
        self._status_canvas.pack(side="left", padx=(0, 10))
        self._status_dot = self._status_canvas.create_oval(2, 2, 12, 12, fill=AMBER, outline="")

        status_text = ctk.CTkFrame(banner_inner, fg_color="transparent")
        status_text.pack(side="left", fill="x", expand=True)
        self._status_title = ctk.CTkLabel(
            status_text,
            text="Loading Whisper model...",
            text_color=TEXT,
            font=("Segoe UI Semibold", 14),
        )
        self._status_title.pack(anchor="w")
        self._status_hint = ctk.CTkLabel(
            status_text,
            text=self._hotkey_hint_text(),
            text_color=MUTED,
            font=("Segoe UI", 11),
        )
        self._status_hint.pack(anchor="w")

        # Tabs: Controls / History
        self._tabs = ctk.CTkTabview(
            container,
            fg_color=BG,
            segmented_button_fg_color=CARD,
            segmented_button_selected_color=ACCENT,
            segmented_button_selected_hover_color=ACCENT_HOVER,
            segmented_button_unselected_color=CARD,
            segmented_button_unselected_hover_color=CARD_ALT,
            text_color=TEXT,
            corner_radius=12,
        )
        self._tabs.pack(fill="both", expand=True)
        self._controls_tab = self._tabs.add("Controls")
        self._history_tab = self._tabs.add("History")

        self._build_controls_tab()
        self._build_history_tab()

        # Footer
        footer = ctk.CTkFrame(container, fg_color="transparent")
        footer.pack(fill="x", pady=(8, 0))

        self._saved_label = ctk.CTkLabel(
            footer,
            text="Settings auto-save across restarts",
            text_color=MUTED,
            font=("Segoe UI", 11),
        )
        self._saved_label.pack(side="left")

        btn_box = ctk.CTkFrame(footer, fg_color="transparent")
        btn_box.pack(side="right")

        ctk.CTkButton(
            btn_box,
            text="Hide to Tray",
            width=96,
            height=28,
            fg_color=CARD_ALT,
            hover_color="#2A2A35",
            text_color=TEXT,
            font=("Segoe UI", 11),
            corner_radius=8,
            command=self.hide_window,
        ).pack(side="left", padx=(0, 6))

        ctk.CTkButton(
            btn_box,
            text="Quit",
            width=58,
            height=28,
            fg_color="#2B181A",
            hover_color="#402024",
            text_color="#FCA5A5",
            font=("Segoe UI", 11),
            corner_radius=8,
            command=self._on_quit,
        ).pack(side="left")

    def _build_controls_tab(self) -> None:
        scroll = ctk.CTkScrollableFrame(self._controls_tab, fg_color="transparent")
        scroll.pack(fill="both", expand=True)

        # Card 1: Input & Hotkey
        c1 = self._card(scroll)
        r_hk = self._row(c1, "Hold Hotkey", "Hold to speak, release to paste")
        self._hotkey_var = ctk.StringVar(value=self._config["hotkey"])
        ctk.CTkOptionMenu(
            r_hk,
            values=list(HOTKEY_MAP.keys()),
            variable=self._hotkey_var,
            width=155,
            height=30,
            fg_color=CARD_ALT,
            button_color=CARD_ALT,
            button_hover_color="#2C2C38",
            dropdown_fg_color=CARD,
            text_color=TEXT,
            corner_radius=8,
            command=lambda _: self._emit_change(reload_model=False),
        ).pack(side="right")

        r_delay = self._row(c1, "Hold Delay (ms)", "Prevents accidental quick-tap triggers")
        self._delay_var = ctk.StringVar(value=str(self._config.get("hold_delay_ms", 180)))
        ctk.CTkOptionMenu(
            r_delay,
            values=HOLD_DELAY_OPTIONS,
            variable=self._delay_var,
            width=96,
            height=30,
            fg_color=CARD_ALT,
            button_color=CARD_ALT,
            button_hover_color="#2C2C38",
            dropdown_fg_color=CARD,
            text_color=TEXT,
            corner_radius=8,
            command=lambda _: self._emit_change(reload_model=False),
        ).pack(side="right")

        r_mic = self._row(c1, "Microphone")
        mic_val = self._config["microphone"]
        if mic_val not in self._mic_options:
            mic_val = "Default"
        self._mic_var = ctk.StringVar(value=mic_val)
        ctk.CTkOptionMenu(
            r_mic,
            values=self._mic_options,
            variable=self._mic_var,
            width=185,
            height=30,
            fg_color=CARD_ALT,
            button_color=CARD_ALT,
            button_hover_color="#2C2C38",
            dropdown_fg_color=CARD,
            text_color=TEXT,
            corner_radius=8,
            command=lambda _: self._emit_change(reload_model=False),
        ).pack(side="right")

        r_lang = self._row(c1, "Language", "Use 'auto' to detect automatically")
        self._lang_var = ctk.StringVar(value=self._config["language"])
        ctk.CTkOptionMenu(
            r_lang,
            values=LANGUAGE_OPTIONS,
            variable=self._lang_var,
            width=110,
            height=30,
            fg_color=CARD_ALT,
            button_color=CARD_ALT,
            button_hover_color="#2C2C38",
            dropdown_fg_color=CARD,
            text_color=TEXT,
            corner_radius=8,
            command=lambda _: self._emit_change(reload_model=False),
        ).pack(side="right")

        # Card 2: Model & Compute
        c2 = self._card(scroll)
        r_mod = self._row(c2, "Whisper Model", "Reloads automatically on change")
        self._model_var = ctk.StringVar(value=self._config["model"])
        ctk.CTkOptionMenu(
            r_mod,
            values=MODEL_OPTIONS,
            variable=self._model_var,
            width=148,
            height=30,
            fg_color=CARD_ALT,
            button_color=CARD_ALT,
            button_hover_color="#2C2C38",
            dropdown_fg_color=CARD,
            text_color=TEXT,
            corner_radius=8,
            command=lambda _: self._emit_change(reload_model=True),
        ).pack(side="right")

        r_dev = self._row(c2, "Processor", "GPU (RTX) is much faster")
        self._device_var = ctk.StringVar(value="GPU" if self._config["device"] == "cuda" else "CPU")
        ctk.CTkSegmentedButton(
            r_dev,
            values=["GPU", "CPU"],
            variable=self._device_var,
            width=120,
            height=28,
            fg_color=CARD_ALT,
            selected_color=ACCENT,
            selected_hover_color=ACCENT_HOVER,
            unselected_color=CARD_ALT,
            unselected_hover_color="#2C2C38",
            corner_radius=8,
            command=lambda _: self._emit_change(reload_model=True),
        ).pack(side="right")

        # Card 3: Toggles
        c3 = self._card(scroll)
        self._punct_var = ctk.BooleanVar(value=bool(self._config["smart_punctuation"]))
        self._manglish_var = ctk.BooleanVar(value=bool(self._config.get("manglish_mode", True)))
        self._restore_var = ctk.BooleanVar(value=bool(self._config["restore_clipboard"]))
        self._pill_var = ctk.BooleanVar(value=bool(self._config["show_pill"]))
        self._startup_var = ctk.BooleanVar(value=bool(self._config["start_with_windows"]))

        self._add_switch(c3, "Smart punctuation", "Proper periods, commas & capitalization", self._punct_var)
        self._add_switch(c3, "Manglish mode", "Keep Malayalam words in English letters", self._manglish_var)
        self._add_switch(c3, "Restore clipboard", "Keep what you copied before dictating", self._restore_var)
        self._add_switch(c3, "Floating status pill", "Show subtle indicator while speaking", self._pill_var)
        self._add_switch(c3, "Start with Windows", "Launch silently in tray on boot", self._startup_var)

        # Card 4: Custom dictionary
        c4 = self._card(scroll)
        inner = ctk.CTkFrame(c4, fg_color="transparent")
        inner.pack(fill="x", padx=14, pady=10)
        ctk.CTkLabel(inner, text="Custom Words / Spelling", text_color=TEXT, font=("Segoe UI", 13)).pack(anchor="w")
        ctk.CTkLabel(
            inner,
            text="Comma-separated names or terms to help Whisper spell them right",
            text_color=MUTED,
            font=("Segoe UI", 11),
        ).pack(anchor="w", pady=(0, 6))
        self._words_entry = ctk.CTkEntry(
            inner,
            placeholder_text="e.g. Wispr, Kubernetes, RTX 4060",
            fg_color=CARD_ALT,
            border_color=BORDER,
            text_color=TEXT,
            height=34,
            corner_radius=8,
        )
        self._words_entry.pack(fill="x")
        if self._config.get("custom_words"):
            self._words_entry.insert(0, self._config["custom_words"])
        self._words_entry.bind("<KeyRelease>", self._on_words_typed)

    def _add_switch(
        self,
        parent: ctk.CTkFrame,
        label: str,
        sub: str,
        var: ctk.BooleanVar,
    ) -> None:
        row = self._row(parent, label, sub)
        ctk.CTkSwitch(
            row,
            text="",
            variable=var,
            width=44,
            switch_width=40,
            switch_height=22,
            progress_color=ACCENT,
            fg_color="#2D2D38",
            button_color="#FFFFFF",
            button_hover_color="#E4E4E7",
            command=lambda: self._emit_change(reload_model=False),
        ).pack(side="right")

    def _build_history_tab(self) -> None:
        top = ctk.CTkFrame(self._history_tab, fg_color="transparent")
        top.pack(fill="x", pady=(4, 8))
        ctk.CTkLabel(top, text="Recent Dictations", text_color=TEXT, font=("Segoe UI Semibold", 13)).pack(side="left")
        ctk.CTkButton(
            top,
            text="Clear",
            width=64,
            height=26,
            fg_color=CARD_ALT,
            hover_color="#2A2A35",
            text_color=MUTED,
            font=("Segoe UI", 11),
            corner_radius=8,
            command=self._on_clear_history,
        ).pack(side="right")

        self._history_scroll = ctk.CTkScrollableFrame(self._history_tab, fg_color="transparent")
        self._history_scroll.pack(fill="both", expand=True)
        self._render_history()

    def _render_history(self) -> None:
        for child in self._history_scroll.winfo_children():
            child.destroy()

        if not self._history:
            ctk.CTkLabel(
                self._history_scroll,
                text="Your recent dictations will appear here.",
                text_color=MUTED,
                font=("Segoe UI", 12),
            ).pack(pady=32)
            return

        for item in self._history:
            card = self._card(self._history_scroll)
            inner = ctk.CTkFrame(card, fg_color="transparent")
            inner.pack(fill="x", padx=12, pady=10)

            top = ctk.CTkFrame(inner, fg_color="transparent")
            top.pack(fill="x")
            ctk.CTkLabel(top, text=item.get("time", ""), text_color=MUTED, font=("Segoe UI", 10)).pack(side="left")
            text = item.get("text", "")
            ctk.CTkButton(
                top,
                text="Copy",
                width=50,
                height=22,
                fg_color=CARD_ALT,
                hover_color=ACCENT,
                text_color=TEXT,
                font=("Segoe UI", 10),
                corner_radius=6,
                command=lambda t=text: pyperclip.copy(t),
            ).pack(side="right")

            ctk.CTkLabel(
                inner,
                text=text,
                text_color=TEXT,
                font=("Segoe UI", 12),
                justify="left",
                wraplength=360,
            ).pack(anchor="w", pady=(4, 0))

    # ------------------------------------------------------------------
    # State helpers
    # ------------------------------------------------------------------
    def _hotkey_hint_text(self) -> str:
        hk = self._config.get("hotkey", "Alt + Caps Lock")
        if hk == "Alt + Caps Lock":
            return "Hold Alt + Caps Lock to speak  ·  Plain Caps Lock works normally"
        if hk == "Caps Lock":
            return "Hold Caps Lock to speak  ·  Shift + Caps Lock toggles normally"
        return f"Hold {hk} anywhere to speak and paste"

    def _update_status_ui(self, state: str, device_label: Optional[str]) -> None:
        self._last_state = state
        if device_label is not None:
            self._last_device_label = device_label
            self._model_badge.configure(text=device_label)

        titles = {
            "loading": "Loading Whisper model...",
            "ready": "Ready to dictate",
            "recording": "Listening...",
            "transcribing": "Transcribing...",
            "error": "Check microphone or model",
        }
        self._status_canvas.itemconfig(self._status_dot, fill=STATUS_COLORS.get(state, GREEN))
        self._status_title.configure(text=titles.get(state, "Ready"))
        self._status_hint.configure(text=self._hotkey_hint_text())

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
            "start_with_windows": bool(self._startup_var.get()),
            "custom_words": self._words_entry.get().strip(),
        }
        self._config = new_cfg
        self._status_hint.configure(text=self._hotkey_hint_text())
        self._on_config_change(new_cfg, reload_model)

        self._saved_label.configure(text="Saved ✓", text_color=GREEN)
        if self._saved_label_timer:
            self.root.after_cancel(self._saved_label_timer)
        self._saved_label_timer = self.root.after(
            1800,
            lambda: self._saved_label.configure(text="Settings auto-save across restarts", text_color=MUTED),
        )
