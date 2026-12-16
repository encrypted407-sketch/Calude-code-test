"""Synthesise the sound-effects track (engine rumble, voxel blips, whooshes,
impact booms, glass crack, victory jingle) with numpy.  python make_audio.py <out.wav>"""
import sys, wave
import numpy as np

SR, FPS, DUR = 48000, 24, 456 / 24
N = int(SR * DUR)
mix = np.zeros(N, np.float32)
rng = np.random.default_rng(5)
T = lambda f: int((f - 1) / FPS * SR)


def lowpass(x, a):
    y = np.empty_like(x); acc = 0.0
    for i, v in enumerate(x):
        acc += a * (v - acc); y[i] = acc
    return y


def add(sig, f0, gain=1.0):
    s = T(f0); e = min(N, s + len(sig)); mix[s:e] += gain * sig[:e - s]


def env(n, attack=0.005, release=None):
    t = np.arange(n) / SR
    a = np.clip(t / attack, 0, 1)
    r = np.exp(-t / release) if release else 1
    return a * r


def engine(f0, f1, p0, p1, gain):
    n = T(f1) - T(f0); t = np.arange(n) / SR
    pitch = np.linspace(p0, p1, n)
    ph = 2 * np.pi * np.cumsum(pitch) / SR
    sig = (np.sign(np.sin(ph)) * 0.4 + np.sin(ph * 0.5) * 0.6) * (1 + 0.3 * np.sin(2 * np.pi * 9 * t))
    sig = lowpass(sig.astype(np.float32), 0.08)
    fade = np.minimum(1, np.minimum(t / 0.15, (n / SR - t) / 0.3))
    add(sig * fade, f0, gain)


def boom(f, gain=1.0, length=1.2, glass=False):
    n = int(SR * length); t = np.arange(n) / SR
    sweep = np.sin(2 * np.pi * np.cumsum(np.linspace(140, 35, n)) / SR) * np.exp(-t / 0.35)
    noise = lowpass(rng.normal(0, 1, n).astype(np.float32), 0.15) * np.exp(-t / 0.12)
    sig = sweep + noise * 0.8
    if glass:
        hi = rng.normal(0, 1, n) * np.exp(-t / 0.25)
        crackle = (rng.random(n) > 0.997) * rng.normal(0, 3, n) * np.exp(-t / 0.6)
        sig = sig + (hi - lowpass(hi.astype(np.float32), 0.3)) * 0.6 + crackle
    add(np.tanh(sig * 1.5).astype(np.float32), f, gain)


def whoosh(f0, frames, gain=0.5, rising=True):
    n = int(frames / FPS * SR); t = np.linspace(0, 1, n)
    x = rng.normal(0, 1, n).astype(np.float32)
    shape = np.sin(np.pi * t) ** 2
    a = 0.03 + 0.25 * (t if rising else 1 - t)
    y = np.empty(n, np.float32); acc = 0.0
    for i in range(n):
        acc += a[i] * (x[i] - acc); y[i] = acc
    add(y * shape * 3, f0, gain)


def blip(f, freq, gain=0.12):
    n = int(SR * 0.05); t = np.arange(n) / SR
    add((np.sin(2 * np.pi * freq * t * (1 + 2 * t)) * env(n, 0.002, 0.015)).astype(np.float32), f, gain)


def tone(f, freq, dur, gain=0.15):
    n = int(SR * dur); t = np.arange(n) / SR
    sig = (np.sign(np.sin(2 * np.pi * freq * t)) * 0.5 + np.sin(2 * np.pi * freq * t)) * env(n, 0.005, dur * 0.6)
    add(sig.astype(np.float32), f, gain)


# bus drives in, then idles
engine(1, 70, 55, 38, 0.35)
engine(70, 316, 38, 40, 0.12)
# cloning: bus shudder + voxel blips + landing ticks
engine(84, 146, 60, 80, 0.15)
for i in range(70):
    f = 84 + i * 50 / 70
    blip(f, 500 + (i * 37) % 700, 0.10)
    blip(f + 13, 1400 + (i * 53) % 900, 0.05)
# flash shimmer when the minibus pops in
for k, fr in enumerate([1046, 1318, 1568, 2093]):
    tone(152 + k, fr, 0.5, 0.06)
# stickman falls + lands
whoosh(169, 14, 0.6)
boom(183, 0.6, 0.8)
# minibus revs + charge, stickman flip, kick, minibus tumbles & lands
engine(217, 258, 80, 160, 0.25)
whoosh(240, 18, 0.5)
boom(267, 0.9)
whoosh(269, 22, 0.45, rising=False)
boom(292, 0.45, 0.6)
# bus revenge charge, punch, flight, screen crash, landing
engine(305, 339, 45, 120, 0.4)
boom(338, 1.0, 1.6)
whoosh(341, 21, 0.6)
boom(362, 1.0, 1.8, glass=True)
boom(376, 0.5, 0.7); boom(384, 0.25, 0.5)
# victory jingle
for k, fr in enumerate([523, 659, 784, 1047, 784, 1047]):
    tone(397 + k * 4, fr, 0.25 if k < 5 else 0.9, 0.12)

mix /= max(1e-6, np.abs(mix).max()) / 0.9
out = (mix * 32767).astype(np.int16)
with wave.open(sys.argv[1], "wb") as w:
    w.setnchannels(1); w.setsampwidth(2); w.setframerate(SR); w.writeframes(out.tobytes())
print("audio written", len(out) / SR, "s")
