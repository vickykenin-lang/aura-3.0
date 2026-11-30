#!/usr/bin/env python3
"""Original background music for R11 reels, synthesised in code (no samples, no licences).

Six genres, so reels do not all sound alike (founder, 30 Nov 2026: "reel same hi music par chal
rhi hai"): lounge house, felt piano, lo-fi, cinematic strings, tropical mallets and Indian fusion
(tanpura, santoor, tabla). Auto kits (auto-YYYYMMDD) rotate the genre by date, so two days in a
row never share one; key, chords, tempo and groove come from the kit id. Same id -> same audio.

Licence class (aura music policy): AURA3_ORIGINAL_PROCEDURAL, commercial use allowed.
"""
from __future__ import annotations

import hashlib
import re
import wave
from datetime import date
from pathlib import Path

import numpy as np

SR = 44100
KEYS = [48, 50, 51, 53, 55, 57, 58]          # C, D, Eb, F, G, A, Bb (MIDI, octave 3)
# scale-degree progressions; (semitones from key root, chord quality)
PROGRESSIONS = [
    [(0, "maj7"), (9, "m7"), (5, "maj7"), (7, "dom7")],      # I  vi IV V
    [(9, "m7"), (5, "maj7"), (0, "maj7"), (7, "dom7")],      # vi IV I  V
    [(2, "m7"), (7, "dom7"), (0, "maj7"), (9, "m7")],        # ii V  I  vi
    [(0, "maj7"), (4, "m7"), (5, "maj7"), (7, "sus")],       # I  iii IV Vsus
    [(5, "maj7"), (7, "dom7"), (4, "m7"), (9, "m7")],        # IV V  iii vi
]
QUALITY = {"maj7": [0, 4, 7, 11], "m7": [0, 3, 7, 10], "dom7": [0, 4, 7, 10], "sus": [0, 5, 7, 10]}


def hz(midi):
    return 440.0 * 2 ** ((np.asarray(midi, dtype=float) - 69) / 12)


GENRES = ("lounge", "piano", "lofi", "cinematic", "tropical", "indian")
BPM = {"lounge": (88, 104), "piano": (68, 82), "lofi": (72, 86), "cinematic": (62, 74),
       "tropical": (100, 114), "indian": (84, 98)}
PENTA = [0, 2, 4, 7, 9]                     # major pentatonic (Bhupali-like), used for melodies


def genre_for(seed_text: str) -> str:
    m = re.search(r"(\d{4})(\d{2})(\d{2})$", seed_text)
    if m:
        try:
            n = (date(int(m[1]), int(m[2]), int(m[3])) - date(2026, 1, 1)).days
            return GENRES[n % len(GENRES)]
        except ValueError:      # not a real date: fall back to the hash
            pass
    return GENRES[hashlib.sha256(seed_text.encode()).digest()[9] % len(GENRES)]


def params(seed_text: str) -> dict:
    h = hashlib.sha256(seed_text.encode()).digest()
    g = genre_for(seed_text)
    lo, hi = BPM[g]
    return {"genre": g, "key": KEYS[h[0] % len(KEYS)], "prog": PROGRESSIONS[h[1] % len(PROGRESSIONS)],
            "bpm": lo + h[2] % (hi - lo + 1), "arp_up": h[3] % 2 == 0, "hat_16th": h[4] % 3 == 0,
            "seed": int.from_bytes(h[5:9], "big")}


def env(n, attack, release, sr=SR):
    e = np.ones(n)
    a, r = min(n, int(attack * sr)), min(n, int(release * sr))
    if a:
        e[:a] = np.linspace(0, 1, a)
    if r:
        e[-r:] *= np.linspace(1, 0, r)
    return e


def lowpass(x, cutoff, sr=SR):
    """One-pole low-pass, vectorised in blocks via exponential smoothing."""
    a = 1 - np.exp(-2 * np.pi * cutoff / sr)
    y = np.empty_like(x)
    acc = 0.0
    for i in range(len(x)):          # ~0.1 s per 8 s stereo channel; fine for a reel
        acc += a * (x[i] - acc)
        y[i] = acc
    return y


def add(buf, start, sig):
    end = min(len(buf), start + len(sig))
    if end > start:
        buf[start:end] += sig[:end - start]


def pad_note(f, dur, detune_cents):
    t = np.arange(int(dur * SR)) / SR
    out = np.zeros_like(t)
    for k, amp in ((1, 1.0), (2, 0.35), (3, 0.18), (4, 0.08)):
        ff = f * k * 2 ** (detune_cents / 1200)
        out += amp * np.sin(2 * np.pi * ff * t + k)
    return out * env(len(t), 0.35, 0.5)


def ep_note(f, dur):
    t = np.arange(int(dur * SR)) / SR
    tone = (np.sin(2 * np.pi * f * t) * np.exp(-t * 3.2)
            + 0.45 * np.sin(2 * np.pi * 2 * f * t) * np.exp(-t * 5.5)
            + 0.12 * np.sin(2 * np.pi * 3 * f * t) * np.exp(-t * 9))
    tone *= 1 + 0.06 * np.sin(2 * np.pi * 5.5 * t)          # gentle tremolo
    return tone * env(len(t), 0.004, 0.08)


def bass_note(f, dur):
    t = np.arange(int(dur * SR)) / SR
    tone = np.sin(2 * np.pi * f * t) + 0.25 * np.sin(2 * np.pi * 2 * f * t)
    return tone * np.exp(-t * 1.6) * env(len(t), 0.01, 0.06)


def kick(dur=0.35):
    t = np.arange(int(dur * SR)) / SR
    f = 45 + 85 * np.exp(-t * 28)
    phase = 2 * np.pi * np.cumsum(f) / SR
    return np.sin(phase) * np.exp(-t * 11)


def noise_hit(rng, dur, decay, bright):
    n = rng.standard_normal(int(dur * SR))
    if bright:
        n = np.diff(n, prepend=0.0)                              # tilt towards highs
    t = np.arange(len(n)) / SR
    return n * np.exp(-t * decay)


def t_axis(dur):
    return np.arange(int(dur * SR)) / SR


def piano_note(f, dur):
    """Soft felt piano: slightly stretched partials, upper ones die first."""
    t = t_axis(dur)
    out = np.zeros_like(t)
    for k, amp in ((1, 1.0), (2, 0.45), (3, 0.22), (4, 0.1), (5, 0.05)):
        out += amp * np.sin(2 * np.pi * f * k * np.sqrt(1 + 0.0004 * k * k) * t) * np.exp(-t * (0.9 + 0.8 * k))
    return out * env(len(t), 0.004, 0.3)


def string_note(f, dur, detune_cents):
    """Bowed-string pad: saw-like spectrum, slow swell, light vibrato."""
    t = t_axis(dur)
    depth, rate = 0.003, 5.0                                   # +-0.3 % pitch, 5 Hz
    warp = t - depth / (2 * np.pi * rate) * np.cos(2 * np.pi * rate * t)   # integral of 1 + depth*sin
    out = np.zeros_like(t)
    for k in range(1, 8):
        out += np.sin(2 * np.pi * f * k * 2 ** (detune_cents / 1200) * warp + k) / k
    return out * env(len(t), min(1.3, dur * 0.45), min(0.9, dur * 0.3))


def mallet(f, dur):
    """Marimba-like strike."""
    t = t_axis(dur)
    tone = (np.sin(2 * np.pi * f * t) * np.exp(-t * 7) + 0.35 * np.sin(2 * np.pi * 3.99 * f * t) * np.exp(-t * 18)
            + 0.12 * np.sin(2 * np.pi * 9.8 * f * t) * np.exp(-t * 40))
    return tone * env(len(t), 0.002, 0.05)


def pluck(f, dur):
    """Bright hammered string (santoor-like)."""
    t = t_axis(dur)
    out = np.zeros_like(t)
    for k in range(1, 9):
        out += 0.85 ** k * np.sin(2 * np.pi * f * k * t) * np.exp(-t * (2.2 + 0.9 * k))
    return out * env(len(t), 0.002, 0.08)


def tanpura(f, dur):
    """Drone string with a buzzing, shimmering bridge (jawari)."""
    t = t_axis(dur)
    out = np.zeros_like(t)
    for k in range(1, 13):
        out += np.sin(2 * np.pi * f * k * t + 0.4 * np.sin(2 * np.pi * 0.6 * k * t)) / k ** 0.8
    return out * np.exp(-t * 0.45) * env(len(t), 0.01, 0.5)


def drum_tone(f0, f1, decay, dur=0.5):
    t = t_axis(dur)
    f = f1 + (f0 - f1) * np.exp(-t * 30)
    return np.sin(2 * np.pi * np.cumsum(f) / SR) * np.exp(-t * decay)


def tabla_na(rng, f=420):
    t = t_axis(0.35)
    ring = np.sin(2 * np.pi * f * t) * np.exp(-t * 13) + 0.4 * np.sin(2 * np.pi * 2.7 * f * t) * np.exp(-t * 26)
    click = rng.standard_normal(len(t)) * np.exp(-t * 300) * 0.3
    return ring + click


def snare(rng):
    t = t_axis(0.25)
    return 0.5 * np.sin(2 * np.pi * 190 * t) * np.exp(-t * 30) + rng.standard_normal(len(t)) * np.exp(-t * 18) * 0.6


def shaker(rng):
    n = rng.standard_normal(int(0.07 * SR))
    n = np.diff(np.diff(n, prepend=0.0), prepend=0.0)
    t = np.arange(len(n)) / SR
    return n * np.exp(-t * 55) * np.minimum(1, t / 0.008)


def space(x, gain=0.35):
    """Small-room ambience from a few early reflections."""
    y = x.copy()
    for d, g in ((0.029, 1.0), (0.043, 0.85), (0.067, 0.7), (0.101, 0.55), (0.149, 0.4), (0.211, 0.3)):
        k = int(d * SR)
        y[k:] += gain * g * x[:-k]
    return y


def chord_notes(p, b, octave=12):
    deg, q = p["prog"][b % len(p["prog"])]
    root = p["key"] + deg
    return deg, [root + octave + iv for iv in QUALITY[q]]


def _lounge(p, rng, seconds):
    """Warm lounge / ambient house: pads, electric-piano arpeggio, round bass, soft four-beat groove."""
    beat = 60.0 / p["bpm"]
    bar = 4 * beat
    n = int(seconds * SR)
    L, R = np.zeros(n + SR), np.zeros(n + SR)
    pad_l, pad_r, keys, bass, drums = (np.zeros(n + SR) for _ in range(5))
    duck = np.ones(n + SR)
    bars = int(np.ceil(seconds / bar)) + 1
    for b in range(bars):
        deg, q = p["prog"][b % len(p["prog"])]
        root = p["key"] + deg
        chord = [root + 12 + iv for iv in QUALITY[q]]            # pad voicing in octave 4
        start = int(b * bar * SR)
        for m in chord:
            add(pad_l, start, pad_note(hz(m), bar + 0.5, -5) * 0.11)
            add(pad_r, start, pad_note(hz(m), bar + 0.5, +5) * 0.11)
        # electric-piano arpeggio in 8ths across two octaves
        arp = chord + [m + 12 for m in chord[:2]]
        if not p["arp_up"]:
            arp = arp[::-1]
        for k in range(8):
            m = arp[k % len(arp)]
            vel = 0.20 if k % 2 == 0 else 0.13
            add(keys, start + int(k * beat / 2 * SR), ep_note(hz(m), beat * 1.6) * vel)
        # bass: root on 1, fifth/root on the "and" of 2, root on 3
        bass_root = p["key"] - 12 + deg
        for when, m, d in ((0, bass_root, 1.4 * beat), (1.5, bass_root + 7, 0.5 * beat), (2, bass_root, 1.8 * beat)):
            add(bass, start + int(when * beat * SR), bass_note(hz(m), d) * 0.34)
        # drums: soft kick 1 & 3 (plus a ghost on 4-and), clap 2 & 4, hats
        for k in (0, 2):
            s = start + int(k * beat * SR)
            add(drums, s, kick() * 0.55)
            dl = min(len(duck) - s, int(0.32 * SR))
            if dl > 0:
                duck[s:s + dl] = np.minimum(duck[s:s + dl], 1 - 0.45 * np.exp(-np.arange(dl) / SR * 9))
        add(drums, start + int(3.5 * beat * SR), kick() * 0.25)
        for k in (1, 3):
            add(drums, start + int(k * beat * SR), lowpass(noise_hit(rng, 0.18, 22, False), 3500) * 0.16)
        step = 0.25 if p["hat_16th"] else 0.5
        for k in range(int(4 / step)):
            v = 0.022 if (k * step) % 1 else 0.014
            add(drums, start + int(k * step * beat * SR), noise_hit(rng, 0.05, 70, True) * v)
    pad_l, pad_r = lowpass(pad_l, 2200) * duck, lowpass(pad_r, 2200) * duck
    # ping-pong delay on the keys (3/8 note)
    d = int(0.75 * beat * SR)
    keys_l, keys_r = keys.copy(), keys.copy()
    keys_r[d:] += 0.32 * keys[:-d]
    keys_l[2 * d:] += 0.20 * keys[:-2 * d]
    L = pad_l + 0.9 * keys_l + bass + drums
    R = pad_r + 0.9 * keys_r + bass + drums
    return L, R


def _grid(p, seconds):
    beat = 60.0 / p["bpm"]
    n = int(seconds * SR)
    return beat, 4 * beat, n, int(np.ceil(seconds / (4 * beat))) + 1


def _piano(p, rng, seconds):
    """Felt piano: broken chords and a pentatonic melody in a small room, no drums."""
    beat, bar, n, bars = _grid(p, seconds)
    L, R = np.zeros(n + SR), np.zeros(n + SR)
    for b in range(bars):
        start = int(b * bar * SR)
        deg, chord = chord_notes(p, b, 0)
        for k, m in enumerate([chord[0], chord[2], chord[1] + 12, chord[3]] * 2):
            pan = 0.35 + 0.3 * (k % 2)
            note = piano_note(hz(m), beat * 2.2) * (0.16 if k % 4 == 0 else 0.11)
            add(L, start + int(k * beat / 2 * SR), note * (1 - pan))
            add(R, start + int(k * beat / 2 * SR), note * pan)
        for k in range(3):                                     # melody: three notes a bar
            m = p["key"] + 24 + PENTA[int(rng.integers(0, 5))]
            note = piano_note(hz(m), beat * 2.5) * 0.17
            add(L, start + int((k * 1.5 + 0.5) * beat * SR), note)
            add(R, start + int((k * 1.5 + 0.5) * beat * SR), note)
    return space(L, 0.45), space(R, 0.42)


def _lofi(p, rng, seconds):
    """Lo-fi: dusty muted keys, lazy swung drums, vinyl crackle."""
    beat, bar, n, bars = _grid(p, seconds)
    keys, bass, drums = np.zeros(n + SR), np.zeros(n + SR), np.zeros(n + SR)
    swing = 0.58
    for b in range(bars):
        start = int(b * bar * SR)
        deg, chord = chord_notes(p, b)
        for when, vel in ((0, 0.16), (1.5 + (swing - 0.5), 0.1), (2.5 + (swing - 0.5), 0.12)):
            for m in chord:
                add(keys, start + int(when * beat * SR), ep_note(hz(m), beat * 1.4) * vel)
        add(bass, start, bass_note(hz(p["key"] - 12 + deg), 2.5 * beat) * 0.36)
        for k in (0, 2.5):
            add(drums, start + int(k * beat * SR), kick() * 0.5)
        for k in (1, 3):
            add(drums, start + int(k * beat * SR), lowpass(snare(rng), 4200) * 0.22)
        for k in range(8):
            off = (swing - 0.5) * beat if k % 2 else 0
            add(drums, start + int((k * beat / 2 + off) * SR), noise_hit(rng, 0.04, 80, True) * (0.012 if k % 2 else 0.02))
    keys = lowpass(keys, 1300)
    crackle = np.zeros(n + SR)
    pops = rng.integers(0, n, size=int(seconds * 14))
    crackle[pops] = rng.uniform(-0.25, 0.25, size=len(pops))
    hiss = lowpass(rng.standard_normal(n + SR) * 0.006, 3000)
    L = keys + bass + drums + crackle + hiss
    R = np.roll(keys, int(0.012 * SR)) + bass + drums + crackle + hiss
    return L, R


def _cinematic(p, rng, seconds):
    """Cinematic: slow string swells, deep hits on the bar, a high shimmer."""
    beat, bar, n, bars = _grid(p, seconds)
    sl, sr_, high, hits = (np.zeros(n + SR) for _ in range(4))
    for b in range(bars):
        start = int(b * bar * SR)
        deg, chord = chord_notes(p, b)
        for m in chord[:3] + [chord[0] - 12]:
            add(sl, start, string_note(hz(m), bar + 0.8, -6) * 0.07)
            add(sr_, start, string_note(hz(m), bar + 0.8, +6) * 0.07)
        add(hits, start, drum_tone(70, 42, 3.5, 1.2) * 0.55)
        add(hits, start, lowpass(lowpass(noise_hit(rng, 0.6, 6, False), 300), 300) * 0.4)
        for k in range(4):
            m = chord[k % 4] + 24
            add(high, start + int(k * beat * SR), np.sin(2 * np.pi * hz(m) * t_axis(beat * 1.5)) * np.exp(-t_axis(beat * 1.5) * 2.5) * 0.06)
    sl, sr_ = lowpass(sl, 1900), lowpass(sr_, 1900)
    swell = np.minimum(1, np.arange(n + SR) / (seconds * SR * 0.7)) * 0.5 + 0.5     # builds through the reel
    return space((sl + high) * swell + hits, 0.4), space((sr_ + np.roll(high, int(0.02 * SR))) * swell + hits, 0.4)


def _tropical(p, rng, seconds):
    """Tropical: marimba hooks in a 3-3-2 rhythm, offbeat bass, four-on-the-floor, shaker."""
    beat, bar, n, bars = _grid(p, seconds)
    mal, bass, drums = np.zeros(n + SR), np.zeros(n + SR), np.zeros(n + SR)
    duck = np.ones(n + SR)
    for b in range(bars):
        start = int(b * bar * SR)
        deg, chord = chord_notes(p, b, 12)
        for k, when in enumerate((0, 0.75, 1.5, 2, 2.75, 3.5)):
            m = chord[(k * 2) % 4] + (12 if k in (2, 5) else 0)
            add(mal, start + int(when * beat * SR), mallet(hz(m), beat) * 0.2)
        for k in range(4):
            s0 = start + int(k * beat * SR)
            add(drums, s0, kick() * 0.5)
            dl = min(len(duck) - s0, int(0.25 * SR))
            if dl > 0:
                duck[s0:s0 + dl] = np.minimum(duck[s0:s0 + dl], 1 - 0.5 * np.exp(-np.arange(dl) / SR * 12))
            add(bass, s0 + int(0.5 * beat * SR), bass_note(hz(p["key"] - 12 + deg), 0.45 * beat) * 0.38)
        for k in range(16):
            add(drums, start + int(k * beat / 4 * SR), shaker(rng) * (0.05 if k % 4 == 2 else 0.028))
        add(drums, start + int(3 * beat * SR), lowpass(snare(rng), 6000) * 0.12)
    mal = mal * duck
    return mal + bass * duck + drums, np.roll(mal, int(0.011 * SR)) + bass * duck + drums


def _indian(p, rng, seconds):
    """Indian fusion: tanpura drone, santoor phrases on a pentatonic raga scale, tabla keherwa."""
    beat, bar, n, bars = _grid(p, seconds)
    drone, sant, tabla = np.zeros(n + SR), np.zeros(n + SR), np.zeros(n + SR)
    sa = p["key"]
    for k in range(int(seconds / (beat * 2)) + 2):              # tanpura cycle: Pa Sa Sa Sa (low)
        m = sa - 5 if k % 4 == 0 else sa
        add(drone, int(k * beat * 2 * SR), tanpura(hz(m), beat * 4) * 0.12)
    phrase = [PENTA[int(rng.integers(0, 5))] for _ in range(6)]
    for b in range(bars):
        start = int(b * bar * SR)
        for k, deg in enumerate(phrase):                       # santoor: a phrase, last note tremolo
            when = (0, 0.5, 1, 1.5, 2, 3)[k]
            add(sant, start + int(when * beat * SR), pluck(hz(sa + 24 + deg), beat * 1.5) * 0.15)
        for r in range(4):
            add(sant, start + int((3 + r * 0.125) * beat * SR), pluck(hz(sa + 24 + phrase[-1]), beat * 0.5) * 0.06)
        if b % 2:
            phrase = phrase[1:] + phrase[:1]
        # keherwa: dha ge na ti | na ka dhi na  (8 strokes in a bar)
        for k, bol in enumerate(("dha", "ge", "na", "ti", "na", "ka", "dhi", "na")):
            s0 = start + int(k * beat / 2 * SR)
            if bol in ("dha", "ge", "dhi"):
                add(tabla, s0, drum_tone(115, 72, 6, 0.6) * (0.5 if bol != "ge" else 0.35))
            if bol in ("dha", "na", "dhi"):
                add(tabla, s0, tabla_na(rng, hz(sa + 24) if hz(sa + 24) > 300 else 2 * hz(sa + 24)) * 0.14)
            if bol in ("ti", "ka"):
                add(tabla, s0, lowpass(noise_hit(rng, 0.06, 60, True), 5000) * 0.08)
    L = drone + space(sant, 0.35) + tabla
    R = np.roll(drone, int(0.015 * SR)) + space(np.roll(sant, int(0.008 * SR)), 0.35) + tabla
    return L, R


RENDERERS = {"lounge": _lounge, "piano": _piano, "lofi": _lofi, "cinematic": _cinematic,
             "tropical": _tropical, "indian": _indian}


def render(seed_text: str, seconds: float = 8.0, fade_out: float = 1.4) -> np.ndarray:
    """Return a float32 stereo array (n, 2) in -1..1."""
    p = params(seed_text)
    rng = np.random.default_rng(p["seed"])
    n = int(seconds * SR)
    L, R = RENDERERS[p["genre"]](p, rng, seconds)
    mix = np.stack([L[:n], R[:n]], axis=1)
    mix = np.tanh(1.3 * mix) / np.tanh(1.3)                     # gentle glue
    mix /= max(1e-9, np.abs(mix).max()) / 0.85
    fade_in = np.minimum(1, np.arange(n) / (0.25 * SR))
    fade_end = np.clip((n - np.arange(n)) / (fade_out * SR), 0, 1)
    return (mix * (fade_in * fade_end)[:, None]).astype(np.float32)


def write_wav(path: Path, audio: np.ndarray) -> None:
    pcm = (np.clip(audio, -1, 1) * 32767).astype("<i2")
    with wave.open(str(path), "wb") as w:
        w.setnchannels(2)
        w.setsampwidth(2)
        w.setframerate(SR)
        w.writeframes(pcm.tobytes())


if __name__ == "__main__":
    import sys
    write_wav(Path(sys.argv[2] if len(sys.argv) > 2 else "music.wav"), render(sys.argv[1] if len(sys.argv) > 1 else "demo"))
