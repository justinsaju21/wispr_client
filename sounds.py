"""Subtle Wispr Flow-style start/end audio chimes using pure numpy + winsound."""

from __future__ import annotations

import io
import wave
import winsound

import numpy as np

_SR = 44100


def _synth_chime(freqs: list[tuple[float, float, float]], gain: float = 0.22) -> bytes:
    """Synthesize a soft, click-free chime as in-memory 16-bit PCM WAV bytes."""
    chunks: list[np.ndarray] = []
    for freq, duration_sec, gap_sec in freqs:
        n = int(_SR * duration_sec)
        t = np.linspace(0.0, duration_sec, n, endpoint=False)
        # Warm sine + subtle harmonic
        sig = 0.85 * np.sin(2.0 * np.pi * freq * t) + 0.15 * np.sin(4.0 * np.pi * freq * t)
        # Smooth attack + exponential release envelope (zero pops/clicks)
        attack = np.minimum(t / 0.008, 1.0)
        release = np.exp(-t / max(duration_sec * 0.45, 0.01))
        env = attack * release
        tail = np.linspace(1.0, 0.0, min(int(_SR * 0.012), n))
        env[-len(tail):] *= tail
        chunks.append(sig * env)
        if gap_sec > 0:
            chunks.append(np.zeros(int(_SR * gap_sec), dtype=np.float64))

    audio = np.concatenate(chunks) * gain
    pcm = np.clip(audio * 32767.0, -32768, 32767).astype(np.int16)

    buf = io.BytesIO()
    with wave.open(buf, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(_SR)
        wf.writeframes(pcm.tobytes())
    return buf.getvalue()


# Rising soft double-note for listening start
_START_WAV = _synth_chime([(523.25, 0.055, 0.012), (783.99, 0.085, 0.0)], gain=0.22)
# Falling soft double-note for listening stop
_END_WAV = _synth_chime([(739.99, 0.05, 0.012), (493.88, 0.085, 0.0)], gain=0.20)


def play_start() -> None:
    try:
        winsound.PlaySound(_START_WAV, winsound.SND_MEMORY | winsound.SND_ASYNC)
    except Exception:
        pass


def play_end() -> None:
    try:
        winsound.PlaySound(_END_WAV, winsound.SND_MEMORY | winsound.SND_ASYNC)
    except Exception:
        pass
