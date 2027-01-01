<p align="center">
  <img src="assets/logo.png" width="84" alt="Echo Client Logo" />
</p>

<h1 align="center">Echo Client</h1>

<p align="center">
  Fast, private, 100% offline voice dictation for Windows powered by <strong>faster-whisper</strong> on GPU.
</p>

---

## Features

- **Hold-to-Talk Anywhere:** Default **`Alt + Caps Lock`** (plain `Caps Lock` stays normal!) with configurable hold delay (`0–500 ms`) and Chrome `Alt` menu-bar suppression (`0xE8` mask key). Also supports `Caps Lock`, `Right Ctrl`, `Right Alt`, `F8`, and `F9`.
- **Fast Local Transcription:** Switch between **`faster-whisper`** (`large-v3-turbo`, `medium`, `small`, `base` on GPU/CPU) and **Telegram's `TinyASR`** (`~34 MB` CPU-only, `0 GB VRAM` via `tinyasr-kit`) right from **Settings → Engine**.
- **Offline Manglish Mode:** Built-in prompt vocabulary (~180+ common Malayalam/Manglish words in [`MANGLISH_WORDS.md`](MANGLISH_WORDS.md)) plus a zero-latency offline Malayalam → Latin transliterator (~140+ exact overrides) so Malayalam script never slips into your text box.
- **Live Streaming Preview:** Shows partial words in a floating bubble right above the capsule pill while you speak.
- **Wispr-Style Floating Capsule:** Anti-aliased horizontal dark pill with a live 10-bar waveform and 8-spoke radial spinner (non-focus-stealing Win32 layered window).
- **Smart Copy Toast:** If no text box is focused (Desktop, empty webpage background, File Explorer), Echo Client skips `Ctrl+V` and shows a clickable bottom **Copy** toast instead.
- **Auto-Duck Media Volume:** Temporarily lowers other apps' audio volume via Windows Core Audio (`pycaw`) while speaking and restores their exact levels on release.
- **Soft Start / End Chimes:** Subtle synthesized audio cues (`sounds.py`) with zero extra dependencies.
- **Minimal White-Theme UI:** Crisp alabaster/white interface with custom 4× supersampled iOS-style toggle switches, native light title bar, white logo, and system tray support.
- **History & Insights Dashboard:**
  - Recent dictation history with one-click copy
  - **2×2 KPI Overview:** Total Words, Dictations, Time Saved (vs 40 WPM typing), Speaking Speed & latency
  - **Speed vs Typing** comparison bar
  - **7D / 30D Activity Chart** with **Export CSV**
  - **Top Apps** breakdown (Chrome, VS Code, WhatsApp, etc.)
  - **Peak Hours** 24-hour activity chart
  - **Most Used Words & Manglish Share**
  - **Personal Records:** Longest dictation, fastest WPM burst, current & best streak, total speaking time
- **Persistent Settings & Startup:** Auto-saves to `config.json` (and `stats.json` / `history.json`), with a **Start with Windows** toggle that launches silently to the system tray (`--minimized`).

---

## Setup

### Requirements
- Windows 10 / 11
- Python 3.10+ (3.11 recommended)
- NVIDIA GPU recommended (automatically falls back to CPU `small`/`int8` if CUDA is unavailable)

### Install
```powershell
git clone https://github.com/justinsaju21/wispr_client.git
cd wispr_client
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
```

### Run
Double-click **`start.bat`** (launches silently via `pythonw.exe` with no terminal window), or run:
```powershell
.venv\Scripts\pythonw.exe app.py
```

---

## Project Structure

| File | Purpose |
| :--- | :--- |
| `app.py` | Global hotkey hook, mic capture, Whisper engine, live preview, focus check, tray icon |
| `ui.py` | White-theme `CustomTkinter` UI, anti-aliased toggles, layered pill, Copy toast, Insights |
| `config.py` | Persistent `config.json`, `history.json`, `stats.json`, CSV export, Windows startup |
| `manglish.py` | Common Manglish vocabulary, prompt bias, and Malayalam → Latin transliterator |
| `media.py` | Thread-safe Windows per-app volume ducker (`pycaw`) |
| `sounds.py` | Soft in-memory start/end chimes (`numpy` + `winsound`) |
| `MANGLISH_WORDS.md` | Reference list of built-in Manglish words & overrides |
| `assets/` | Monochrome white logo (`logo.png` & multi-size `logo.ico`) |
