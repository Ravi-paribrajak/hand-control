"""Generates the default gesture sounds (handcontrol/assets/sounds/*.wav). Standard library only.

Run:  python tools/make_sounds.py
"""
from __future__ import annotations

import math
import random
import struct
import wave
from pathlib import Path

RATE = 44100
OUT = Path(__file__).resolve().parent.parent / "handcontrol" / "assets" / "sounds"


def tone(f0: float, f1: float, dur: float, decay: float, attack: float = 0.004, amp: float = 0.6) -> list[float]:
    """Sine that glides from f0 to f1 with an exponential decay."""
    n = int(RATE * dur)
    out, phase = [], 0.0
    for i in range(n):
        t = i / RATE
        f = f0 + (f1 - f0) * (i / n)
        phase += 2 * math.pi * f / RATE
        env = min(1.0, t / attack) * math.exp(-t / decay)
        out.append(amp * env * math.sin(phase))
    return out


def noise(dur: float, decay: float, cutoff0: float, cutoff1: float, attack: float = 0.002,
          amp: float = 0.5, rise: float = 0.0, seed: int = 1) -> list[float]:
    """Low-passed noise with a moving cutoff (whoosh / dust)."""
    rnd = random.Random(seed)
    n = int(RATE * dur)
    out, y = [], 0.0
    for i in range(n):
        t = i / RATE
        cutoff = cutoff0 + (cutoff1 - cutoff0) * (i / n)
        a = 1 - math.exp(-2 * math.pi * cutoff / RATE)
        y += a * (rnd.uniform(-1, 1) - y)
        if rise:
            env = math.sin(math.pi * min(t / dur, 1)) ** rise
        else:
            env = min(1.0, t / attack) * math.exp(-t / decay)
        out.append(amp * env * y * 3)
    return out


def mix(*parts: tuple[float, list[float]]) -> list[float]:
    end = max(int(start * RATE) + len(s) for start, s in parts)
    out = [0.0] * end
    for start, s in parts:
        o = int(start * RATE)
        for i, v in enumerate(s):
            out[o + i] += v
    return out


def write(name: str, samples: list[float]) -> None:
    peak = max(1e-9, max(abs(v) for v in samples))
    gain = min(1.0, 0.89 / peak)
    fade = int(RATE * 0.005)   # no click at the end
    data = bytearray()
    for i, v in enumerate(samples):
        if i >= len(samples) - fade:
            v *= (len(samples) - i) / fade
        data += struct.pack("<h", int(max(-1, min(1, v * gain)) * 32767))
    OUT.mkdir(parents=True, exist_ok=True)
    with wave.open(str(OUT / f"{name}.wav"), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(RATE)
        w.writeframes(bytes(data))


def main() -> None:
    write("grab", mix((0, tone(2300, 1900, 0.06, 0.012, amp=0.45)), (0, noise(0.02, 0.003, 6000, 3000, amp=0.15))))
    write("click", tone(1100, 320, 0.09, 0.025, amp=0.7))
    write("whoosh", noise(0.42, 0, 300, 2600, rise=1.6, amp=0.7, seed=3))
    write("next", mix((0, tone(660, 680, 0.09, 0.05)), (0.075, tone(990, 1010, 0.16, 0.07))))
    write("previous", mix((0, tone(990, 970, 0.09, 0.05)), (0.075, tone(660, 640, 0.16, 0.07))))
    write("scroll", tone(560, 500, 0.06, 0.02, amp=0.35))
    write("zoom", mix((0, tone(500, 1300, 0.12, 0.05, amp=0.5)), (0.05, tone(1300, 1500, 0.1, 0.04, amp=0.25))))
    write("stop", mix((0, tone(170, 70, 0.25, 0.07, amp=0.9)), (0, noise(0.05, 0.01, 2500, 800, amp=0.3, seed=5))))
    write("snap", mix((0, noise(0.03, 0.004, 9000, 5000, amp=0.9, seed=7)),
                      (0.01, tone(2600, 2400, 0.5, 0.12, amp=0.12)),
                      (0.04, noise(1.4, 0, 2000, 500, rise=0.7, amp=0.35, seed=9))))
    write("done", mix((0, tone(880, 880, 0.7, 0.22, amp=0.4)), (0.09, tone(1320, 1320, 0.7, 0.2, amp=0.35))))
    print("wrote", ", ".join(sorted(p.name for p in OUT.glob("*.wav"))))


if __name__ == "__main__":
    main()
