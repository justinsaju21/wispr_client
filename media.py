"""Thread-safe Windows media/audio session ducker using pycaw."""

from __future__ import annotations

import os
import threading
from typing import Optional

try:
    import comtypes
    from pycaw.pycaw import AudioUtilities, ISimpleAudioVolume
    _PYCAW_OK = True
except Exception:
    _PYCAW_OK = False


class MediaDucker:
    """Temporarily lowers other apps' audio volume while speaking and restores it cleanly."""

    def __init__(self, duck_factor: float = 0.18) -> None:
        self._duck_factor = duck_factor
        self._lock = threading.Lock()
        self._saved: list[tuple[int, float]] = []  # (pid, original_volume)
        self._ducked = False
        self._self_pid = os.getpid()

    def duck(self) -> None:
        if not _PYCAW_OK:
            return
        threading.Thread(target=self._duck_worker, daemon=True).start()

    def restore(self) -> None:
        if not _PYCAW_OK:
            return
        threading.Thread(target=self._restore_worker, daemon=True).start()

    def _duck_worker(self) -> None:
        with self._lock:
            if self._ducked:
                return
            try:
                comtypes.CoInitialize()
                saved: list[tuple[int, float]] = []
                for session in AudioUtilities.GetAllSessions():
                    proc = session.Process
                    if proc is None or proc.pid == self._self_pid:
                        continue
                    try:
                        vol = session._ctl.QueryInterface(ISimpleAudioVolume)
                        cur = float(vol.GetMasterVolume())
                        muted = bool(vol.GetMute())
                        if not muted and cur > self._duck_factor:
                            target = max(0.05, cur * self._duck_factor)
                            vol.SetMasterVolume(target, None)
                            saved.append((proc.pid, cur))
                    except Exception:
                        continue
                self._saved = saved
                self._ducked = True
            except Exception:
                pass
            finally:
                try:
                    comtypes.CoUninitialize()
                except Exception:
                    pass

    def _restore_worker(self) -> None:
        with self._lock:
            if not self._ducked:
                return
            saved = list(self._saved)
            self._saved = []
            self._ducked = False
            if not saved:
                return
            saved_map = dict(saved)
            try:
                comtypes.CoInitialize()
                for session in AudioUtilities.GetAllSessions():
                    proc = session.Process
                    if proc is None or proc.pid not in saved_map:
                        continue
                    try:
                        vol = session._ctl.QueryInterface(ISimpleAudioVolume)
                        vol.SetMasterVolume(saved_map[proc.pid], None)
                    except Exception:
                        continue
            except Exception:
                pass
            finally:
                try:
                    comtypes.CoUninitialize()
                except Exception:
                    pass
