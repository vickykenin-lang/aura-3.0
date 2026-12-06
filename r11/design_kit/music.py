#!/usr/bin/env python3
"""Original Indian film-song style music for R11 reels, composed and synthesised in code.

Founder, 6 Dec 2026: "indian songs ki tune par reel music add karo, copy right avoid karte huye".
A real film song's tune is protected (the composition, not only the recording) and Instagram mutes
or removes reels that use one, so no existing song is copied, even replayed. Every reel gets a new,
original tune made from what Indian songs are built from: a raga (its notes, ascending and
descending rules, resting notes and signature phrase), a taal (keherwa or dadra on tabla or
dholak) and the classic instruments (bansuri, sitar, santoor, sarangi-style strings, harmonium,
tanpura, swarmandal, manjira). Ragas and taals are traditional forms that belong to nobody.

Every tune follows a film-song plan: a swarmandal glissando and a short alaap over the tanpura,
then the mukhda (a call phrase and an answer phrase that lands on Sa), the mukhda again, an antara
in the upper register, the mukhda once more and a tihai on the drums that lands on Sa.

The raga rotates by date through twelve ragas and the lead instrument through five, so reels on
consecutive days never share either; key, tempo, taal, arrangement and the melody itself come from
the kit id. Same kit id -> same audio.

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

# notes as semitones above Sa: aroha (ascending), avaroha (descending), resting notes (nyas, Sa
# excluded) and the signature phrase (pakad) used for the alaap
RAGAS = {
    "yaman": ([0, 2, 4, 6, 7, 9, 11], [0, 2, 4, 6, 7, 9, 11], (4, 7, 11), [-1, 2, 4, 2, 0, 7, 6, 4, 2, 0]),
    "bhairav": ([0, 1, 4, 5, 7, 8, 11], [0, 1, 4, 5, 7, 8, 11], (8, 7, 4), [4, 5, 8, 8, 7, 4, 5, 1, 1, 0]),
    "kafi": ([0, 2, 3, 5, 7, 9, 10], [0, 2, 3, 5, 7, 9, 10], (7, 3, 5), [0, 2, 3, 5, 7, 5, 3, 2, -2, 0]),
    "khamaj": ([0, 4, 5, 7, 9, 11], [0, 2, 4, 5, 7, 9, 10], (4, 7, 9), [4, 5, 7, 9, 10, 9, 7, 5, 4, 2, 0]),
    "bhupali": ([0, 2, 4, 7, 9], [0, 2, 4, 7, 9], (4, 7, 9), [4, 2, 0, -3, 0, 2, 4, 7, 4, 2, 0]),
    "desh": ([0, 2, 5, 7, 11], [0, 2, 4, 5, 7, 9, 10], (2, 7, 5), [2, 5, 7, 11, 12, 10, 9, 7, 5, 4, 2, 0]),
    "kirwani": ([0, 2, 3, 5, 7, 8, 11], [0, 2, 3, 5, 7, 8, 11], (3, 7, 8), [0, 2, 3, 5, 7, 8, 7, 3, 2, 0]),
    "bhimpalasi": ([0, 3, 5, 7, 10], [0, 2, 3, 5, 7, 9, 10], (5, 3, 7), [-2, 0, 3, 5, 7, 5, 3, 2, 0]),
    "charukesi": ([0, 2, 4, 5, 7, 8, 10], [0, 2, 4, 5, 7, 8, 10], (7, 4, 8), [0, 2, 4, 5, 7, 8, 7, 5, 4, 2, 0]),
    "ahir_bhairav": ([0, 1, 4, 5, 7, 9, 10], [0, 1, 4, 5, 7, 9, 10], (5, 7, 4), [0, 1, 4, 5, 7, 9, 10, 9, 7, 5, 4, 1, 0]),
    "shivranjani": ([0, 2, 3, 7, 9], [0, 2, 3, 7, 9], (7, 3, 9), [0, 2, 3, 7, 9, 12, 9, 7, 3, 2, 0]),
    "durga": ([0, 2, 5, 7, 9], [0, 2, 5, 7, 9], (5, 7, 9), [0, 2, 5, 7, 9, 12, 9, 7, 5, 2, 0]),
}
RAGA_ORDER = ("yaman", "bhairav", "kafi", "bhupali", "kirwani", "khamaj", "desh", "charukesi",
              "bhimpalasi", "ahir_bhairav", "shivranjani", "durga")
LEADS = ("bansuri", "sitar", "santoor", "strings", "harmonium")
ECHO = {"bansuri": "santoor", "sitar": "bansuri", "santoor": "bansuri", "strings": "santoor", "harmonium": "bansuri"}
GENRES = RAGA_ORDER   # kept for callers that log the "genre" of a reel
SA_KEYS = (60, 61, 62, 63, 64, 65)   # Sa of the lead's middle octave: C4 .. F4
TEMPO = {"keherwa": (150, 190), "dadra": (165, 215)}   # matras per minute
TAAL = {"keherwa": 8, "dadra": 6}
# melody rhythms, in matras, for one phrase (keherwa: one cycle of 8; dadra: two cycles of 6); each
# splits into two halves (4 + 4, 6 + 6) and ends on a long note
RHYTHMS = {
    "keherwa": [(1, 1, 2, 1, 1, 2), (2, 1, 1, 2, 2), (1, 1, 1, 1, 2, 2), (3, 1, 2, 2), (2, 2, 1, 1, 2),
                (1, 1, 2, 4), (2, 1, 1, 4), (1, 1, 1, 1, 4), (1, 1, 2, 2, 2)],
    "dadra": [(2, 1, 2, 1, 2, 1, 3), (3, 3, 2, 1, 3), (1, 1, 1, 3, 2, 1, 3), (2, 1, 3, 2, 1, 3),
              (3, 2, 1, 3, 3), (2, 1, 3, 3, 3)],
}
LO, HI = -5, 17   # melody range: mandra Pa .. taar Ma (semitones from Sa)


def hz(midi):
    return 440.0 * 2 ** ((np.asarray(midi, dtype=float) - 69) / 12)


def _day_index(seed_text: str) -> int | None:
    m = re.search(r"(\d{4})(\d{2})(\d{2})$", seed_text)
    if m:
        try:
            return (date(int(m[1]), int(m[2]), int(m[3])) - date(2026, 1, 1)).days
        except ValueError:      # not a real date: fall back to the hash
            pass
    return None


def raga_for(seed_text: str) -> str:
    n = _day_index(seed_text)
    if n is None:
        n = hashlib.sha256(seed_text.encode()).digest()[9]
    return RAGA_ORDER[n % len(RAGA_ORDER)]


genre_for = raga_for


def params(seed_text: str) -> dict:
    h = hashlib.sha256(seed_text.encode()).digest()
    n = _day_index(seed_text)
    lead = LEADS[(n if n is not None else h[10]) % len(LEADS)]
    taal = "dadra" if h[2] % 10 < 3 else "keherwa"
    lo, hi = TEMPO[taal]
    return {"genre": raga_for(seed_text), "raga": raga_for(seed_text), "lead": lead, "taal": taal,
            "drums": "dholak" if taal == "keherwa" and h[3] % 3 == 0 else "tabla",
            "arrangement": "filmi" if h[4] % 2 == 0 else "classical",
            "sa": SA_KEYS[h[0] % len(SA_KEYS)], "tempo": lo + h[1] % (hi - lo + 1),
            "seed": int.from_bytes(h[5:9], "big")}


# ---------------- signal helpers ----------------
def t_axis(dur):
    return np.arange(max(1, int(dur * SR))) / SR


def env(n, attack, release):
    e = np.ones(n)
    a, r = min(n, int(attack * SR)), min(n, int(release * SR))
    if a:
        e[:a] = np.linspace(0, 1, a)
    if r:
        e[-r:] *= np.linspace(1, 0, r)
    return e


def add(buf, start, sig):
    start = int(start)
    if start < 0:
        sig, start = sig[-start:], 0
    end = min(len(buf), start + len(sig))
    if end > start:
        buf[start:end] += sig[:end - start]


def lowpass(x, cutoff):
    """One-pole low-pass, applied in the frequency domain (fast for long signals)."""
    n = len(x)
    pad = n + int(0.1 * SR)
    a = 1 - np.exp(-2 * np.pi * cutoff / SR)
    w = 2 * np.pi * np.fft.rfftfreq(pad)
    h = a / (1 - (1 - a) * np.exp(-1j * w))
    return np.fft.irfft(np.fft.rfft(x, pad) * h, pad)[:n]


def band(x, lo, hi):
    return lowpass(x, hi) - lowpass(x, lo)


def unit_noise(rng, n):
    return rng.standard_normal(n)


def norm(x):
    return x / (np.abs(x).max() + 1e-9)


def phase(f):
    return 2 * np.pi * np.cumsum(f) / SR


# ---------------- instruments ----------------
def bansuri(f, rng):
    """Bamboo flute: soft near-sine tone, breath noise, a little flutter."""
    n = len(f)
    t = np.arange(n) / SR
    ph = phase(f)
    tone = np.sin(ph) + 0.30 * np.sin(2 * ph + 0.4) + 0.12 * np.sin(3 * ph + 1.1) + 0.04 * np.sin(4 * ph + 0.3)
    flutter = lowpass(unit_noise(rng, n), 9)
    flutter = 1 + 0.06 * flutter / (flutter.std() + 1e-9)
    breath = band(unit_noise(rng, n), 1200, 5200)
    breath = breath / (breath.std() + 1e-9)
    chiff = np.exp(-t * 45)
    return (0.85 * tone * flutter + breath * (0.05 + 0.22 * chiff)) * env(n, 0.05, 0.12)


def sitar(f, rng):
    """Plucked sitar: bright attack and the jawari 'zing' (a band of overtones sweeping down)."""
    n = len(f)
    t = np.arange(n) / SR
    ph = phase(f)
    centre = 3 + 11 * np.exp(-2.4 * t)
    out = np.zeros(n)
    for k in range(1, 19):
        w = 1 + 1.7 * np.exp(-((k - centre) / 2.2) ** 2)
        out += w / k ** 0.85 * np.exp(-t * (1.0 + 0.3 * k)) * np.sin(k * ph + 0.7 * k)
    pluck = band(unit_noise(rng, n), 1800, 9000) * np.exp(-t * 300)
    return (0.33 * out + 0.25 * norm(pluck)) * env(n, 0.002, 0.08)


def santoor_note(f0, dur, rng, roll=False):
    """Hammered santoor course (two strings slightly apart); a roll repeats the strike."""
    t = t_axis(dur)
    tone = np.zeros_like(t)
    for det in (-4, 4):
        ff = f0 * 2 ** (det / 1200)
        for k in range(1, 9):
            tone += 0.78 ** k * np.sin(2 * np.pi * ff * k * (1 + 0.0007 * k) * t + k) * np.exp(-t * (1.5 + 0.7 * k))
    click = band(unit_noise(rng, len(t)), 2000, 8000) * np.exp(-t * 400) * 0.6
    note = (0.5 * tone + click) * env(len(t), 0.001, 0.06)
    if roll and dur > 0.3:
        step = 0.085
        for i, s in enumerate(np.arange(step, dur - 0.1, step)):
            add(note, s * SR, santoor_note(f0, min(0.6, dur - s), rng) * (0.55 - 0.04 * i if i < 10 else 0.15))
    return note


def strings(f, rng):
    """Sarangi / film-violin section: three bowed voices with their own vibrato."""
    n = len(f)
    t = np.arange(n) / SR
    out = np.zeros(n)
    fm = float(np.mean(f))
    for det, rate in ((-7, 5.1), (0, 5.6), (7, 6.1)):
        ramp = np.minimum(1, t / 0.35)
        vib = 1 + 0.0045 * ramp * np.sin(2 * np.pi * rate * t + det)
        ph = phase(f * 2 ** (det / 1200) * vib)
        for k in range(1, 11):
            formant = 1 + 0.9 * np.exp(-((k * fm - 2600) / 1400) ** 2)
            out += formant / k * np.sin(k * ph + det)
    return lowpass(out, 5200) * 0.16 * env(n, 0.10, 0.18)


def harmonium(f, rng):
    """Two-reed harmonium with a slight bellows sway."""
    n = len(f)
    t = np.arange(n) / SR
    out = np.zeros(n)
    for det in (0, 3):
        ph = phase(f * 2 ** (det / 1200))
        for k in range(1, 15):
            out += (1.0 if k % 2 else 0.55) / k * np.sin(k * ph + k)
    out *= 1 + 0.05 * np.sin(2 * np.pi * 3.3 * t)
    return lowpass(out, 4200) * 0.22 * env(n, 0.03, 0.08)


SUSTAINED = {"bansuri": bansuri, "sitar": sitar, "strings": strings, "harmonium": harmonium}


def swarmandal(f0, dur, rng):
    t = t_axis(dur)
    out = np.zeros_like(t)
    for k in range(1, 7):
        out += 0.7 ** k * np.sin(2 * np.pi * f0 * k * t + rng.uniform(0, 6)) * np.exp(-t * (1.2 + 0.9 * k))
    return out * env(len(t), 0.001, 0.2)


def tanpura(f, dur):
    """Drone string with a buzzing, shimmering bridge (jawari)."""
    t = t_axis(dur)
    out = np.zeros_like(t)
    for k in range(1, 13):
        out += np.sin(2 * np.pi * f * k * t + 0.4 * np.sin(2 * np.pi * 0.6 * k * t)) / k ** 0.8
    return out * np.exp(-t * 0.45) * env(len(t), 0.01, 0.5)


# drums ---------------------------------------------------------------
def _modes(f, modes, dur):
    t = t_axis(dur)
    return sum(a * np.sin(2 * np.pi * f * m * t) * np.exp(-t * d) for m, a, d in modes)


def dayan(f, stroke, rng):
    """Tabla treble drum tuned to Sa."""
    t = t_axis(0.7)
    click = band(unit_noise(rng, len(t)), 1500, 7000) * np.exp(-t * 260)
    if stroke == "na":
        body = _modes(f, ((1, 1.0, 7), (2, 0.55, 9), (3, 0.35, 12), (4, 0.2, 15), (5, 0.12, 18)), 0.7)
        return 0.55 * body + 0.35 * norm(click)
    if stroke == "tin":
        return 0.5 * _modes(f, ((1, 0.45, 5), (2, 0.8, 6), (3, 0.2, 10)), 0.7) + 0.15 * norm(click)
    if stroke == "tun":
        return 0.6 * _modes(f, ((1, 1.0, 3), (2, 0.25, 6)), 0.7) + 0.1 * norm(click)
    dry = band(unit_noise(rng, len(t)), 900, 4000) * np.exp(-t * 70)       # ti, ra, ki, ta
    return 0.25 * _modes(f, ((1, 0.4, 40), (2.7, 0.2, 55)), 0.7) + 0.4 * norm(dry)


def bayan(f, stroke, rng, bend=0.18):
    """Bass drum: 'ge' with the wrist glide, 'ka' a flat slap."""
    t = t_axis(0.8)
    if stroke == "ka":
        thump = np.sin(2 * np.pi * 75 * t) * np.exp(-t * 35)
        return 0.5 * thump + 0.25 * norm(lowpass(unit_noise(rng, len(t)), 900)) * np.exp(-t * 60)
    ff = f * (1 + bend * (1 - np.exp(-t * 10)))
    ph = phase(ff)
    return (np.sin(ph) + 0.3 * np.sin(2 * ph)) * np.exp(-t * 4.2) * 0.8


BOLS = {"dha": ("na", "ge"), "dhi": ("tin", "ge"), "dhin": ("tin", "ge"), "na": ("na", None), "ta": ("na", None),
        "tin": ("tin", None), "tun": ("tun", None), "ti": ("ti", None), "ra": ("ti", None), "ki": ("ti", None),
        "te": ("ti", None), "ge": (None, "ge"), "ka": (None, "ka"), "ke": (None, "ka")}
# keherwa and dadra thekas on a half-matra grid
THEKA = {"keherwa": {0: "dha", 2: "ge", 4: "na", 6: "ti", 8: "na", 10: "ka", 12: "dhi", 14: "na"},
         "dadra": {0: "dha", 2: "dhi", 4: "na", 6: "dha", 8: "ti", 10: "na"}}
GHOST = {"keherwa": {3: "ge", 11: "ge", 15: "ti"}, "dadra": {5: "ge", 11: "ti"}}
FILL = {"keherwa": {0: "dha", 2: "ge", 4: "ti", 5: "ra", 6: "ki", 7: "ta", 8: "dha", 10: "ge", 11: "ti", 12: "ra",
                    13: "ki", 14: "ta", 15: "ti"},
        "dadra": {0: "dha", 2: "ti", 3: "ra", 4: "ki", 5: "ta", 6: "dha", 8: "ti", 9: "ra", 10: "ki", 11: "ta"}}
TIHAI = (-12, "dha"), (-11, "ti"), (-10, "dha"), (-7, "dha"), (-6, "ti"), (-5, "dha"), (-2, "dha"), (-1, "ti"), (0, "dha")


def dholak(stroke, f, rng):
    t = t_axis(0.6)
    if stroke == "ghe":
        ff = 88 * (1 + 0.25 * (1 - np.exp(-t * 8)))
        return np.sin(phase(ff)) * np.exp(-t * 3.5) * 0.9
    crack = band(unit_noise(rng, len(t)), 1200, 6000) * np.exp(-t * 90)
    return 0.3 * _modes(f * 1.5, ((1, 1.0, 22), (1.6, 0.5, 30)), 0.6) + 0.5 * norm(crack)


def manjira(rng, ring=True):
    t = t_axis(0.9 if ring else 0.08)
    out = sum(np.sin(2 * np.pi * fr * t + rng.uniform(0, 6)) * np.exp(-t * ((3 + 1.5 * i) if ring else 70))
              for i, fr in enumerate((2630, 3870, 5150, 6920, 8410)))
    return out / 5 * env(len(t), 0.001, 0.05)


def bass_note(f, dur):
    t = t_axis(dur)
    tone = np.sin(2 * np.pi * f * t) + 0.25 * np.sin(2 * np.pi * 2 * f * t)
    return tone * np.exp(-t * 1.6) * env(len(t), 0.01, 0.06)


def reverb(x, rng, seconds=1.7, wet=1.0):
    """Hall reverb: convolution with decaying noise that darkens as it fades."""
    n_ir = int(seconds * SR)
    t = np.arange(n_ir) / SR
    ir = unit_noise(rng, n_ir) * np.exp(-t * 6.9 / seconds)
    ir = 0.6 * lowpass(ir, 2500) + 0.4 * lowpass(ir, 7000) * np.exp(-t * 4)
    ir[: int(0.012 * SR)] = 0                       # pre-delay
    ir /= np.sqrt((ir ** 2).sum()) + 1e-9
    size = 1 << int(np.ceil(np.log2(len(x) + n_ir)))
    y = np.fft.irfft(np.fft.rfft(x, size) * np.fft.rfft(ir, size), size)[: len(x)]
    return wet * y


# ---------------- composition ----------------
def ladder(notes):
    return sorted({p + 12 * o for p in notes for o in (-1, 0, 1, 2) if LO <= p + 12 * o <= HI})


def step_to(prev, want, up, down):
    """The raga note nearest to want, moving from prev by the raga's ascending or descending notes."""
    if want > prev + 0.5:
        cands = [x for x in up if prev < x <= want + 2]
    elif want < prev - 0.5:
        cands = [x for x in down if want - 2 <= x < prev]
    else:
        return prev
    return min(cands, key=lambda x: abs(x - want)) if cands else prev


def contour(rng, start, peak, end, n, up, down, line=False):
    """n pitches from start, up to peak and down to end (or straight to end), along the raga's notes."""
    out = [start]
    for i in range(1, n):
        f = i / max(1, n - 1)
        if end is None:                                       # a rising half phrase
            plan = start + (peak - start) * f
        elif line:
            plan = start + (end - start) * f
        else:
            plan = start + (peak - start) * (f / 0.5) if f <= 0.5 else peak + (end - peak) * ((f - 0.5) / 0.5)
        want = plan + (0 if i >= n - 2 else rng.choice([-1.5, 0, 0, 1.5]))   # no detour into the cadence
        nxt = step_to(out[-1], want, up, down)
        if len(out) >= 2 and nxt == out[-1] == out[-2]:      # no three repeats in a row
            nxt = step_to(out[-1], out[-1] + (2 if plan >= out[-1] else -2), up, down)
        out.append(nxt)
    if end is not None:
        out[-1] = end
        if len(out) > 1 and abs(out[-2] - end) > 7:           # no wild leap into the last note
            out[-2] = step_to(end, end + (3 if out[-2] > end else -3), up, down)
    return out


def nearest(notes, target):
    return min(notes, key=lambda x: abs(x - target))


def compose(p: dict, rng, seconds: float) -> dict:
    aroha, avaroha, nyas, pakad = RAGAS[p["raga"]]
    up, down = ladder(aroha), ladder(avaroha)
    allowed = sorted(set(up) | set(down))
    taal, hold = p["taal"], 1.8
    per_phrase = 8 if taal == "keherwa" else 12
    # fit a whole number of phrase pairs plus a one-phrase alaap into the reel, tempo near p["tempo"]
    best = None
    for pairs in range(1, 6):
        phrase_sec = (seconds - hold) / (2 * pairs + 1)
        tempo = 60 * per_phrase / phrase_sec
        score = abs(tempo - p["tempo"])
        if best is None or score < best[0]:
            best = (score, pairs, tempo)
    _, pairs, tempo = best
    matra = 60 / tempo
    if seconds < 6 or not 0.8 * TEMPO[taal][0] <= tempo <= 1.25 * TEMPO[taal][1]:
        pairs, matra = 0, max(0.2, (seconds - hold) / per_phrase)       # too short for a song: alaap only
    phrase_sec = per_phrase * matra
    open_ends = [x for x in allowed if (x % 12) in nyas and 2 <= x <= 16] or [7]

    def phrase(rhythm, start, peak, end, first_half=None):
        half = per_phrase // 2
        k, acc = 0, 0
        while acc < half:
            acc += rhythm[k]
            k += 1
        n = len(rhythm)
        if first_half is None:
            first_half = contour(rng, start, peak, None, k, up, down)
        last = first_half[-1]
        if end == "sa":          # the answer lands on Sa, the nearer one
            end = 12 if last >= 9 else 0
        else:                    # the call rests on one of the raga's resting notes near where it is
            end = nearest(open_ends, last - rng.choice([0, 2, 3]))
        rest = contour(rng, last, last, end, n - k + 1, up, down, line=True)[1:]
        return list(zip(rhythm, first_half + rest)), first_half

    rhythms = RHYTHMS[taal]
    r1, r2 = rng.choice(len(rhythms), 2, replace=False)
    mid = nearest(allowed, rng.choice([0, 2, 4]))
    q, motif = phrase(rhythms[r1], mid, nearest(allowed, mid + rng.integers(4, 8)), "open")
    a, _ = phrase(rhythms[r1], mid, None, "sa", motif)
    high = nearest(allowed, rng.choice([7, 9, 12]))
    q2, motif2 = phrase(rhythms[r2], high, nearest(allowed, 14), "open")
    a2, _ = phrase(rhythms[r2], high, None, "sa", motif2)
    mukhda, antara = [q, a], [q2, a2]
    plan = {1: [mukhda], 2: [mukhda, mukhda], 3: [mukhda, antara, mukhda], 4: [mukhda, mukhda, antara, mukhda],
            5: [mukhda, mukhda, antara, antara, mukhda]}.get(pairs, [])
    phrases = [ph for pair in plan for ph in pair]
    # alaap: the raga's pakad, slow and free, ending on Sa
    pk = [x for x in pakad if LO <= x <= HI][-min(len(pakad), 6):]
    alaap_sec = phrase_sec if pairs else seconds - hold
    weights = rng.uniform(0.8, 1.4, len(pk))
    weights[-1] += 1.2
    alaap = [(alaap_sec * w / weights.sum(), x) for w, x in zip(weights, pk)]
    return {"matra": matra, "phrase_sec": phrase_sec, "per_phrase": per_phrase, "alaap": alaap,
            "phrases": phrases, "antara_at": [i for i, ph in enumerate(phrases) if ph is q2],
            "song_start": alaap_sec, "end": alaap_sec + len(phrases) * phrase_sec, "allowed": allowed}


# ---------------- performance ----------------
def pitch_track(n, p_now, glide_from=None, glide_t=0.14, kan=None, vibrato=0.0, andolan=False):
    t = np.arange(n) / SR
    semis = np.full(n, float(p_now))
    if glide_from is not None:
        g = np.clip(t / glide_t, 0, 1)
        semis = glide_from + (p_now - glide_from) * (3 * g ** 2 - 2 * g ** 3)
    if kan is not None:
        k = t < 0.05
        semis[k] = kan + (semis[k] - kan) * np.clip((t[k] - 0.035) / 0.015, 0, 1)
    if vibrato:
        semis += vibrato * np.clip((t - 0.25) / 0.3, 0, 1) * np.sin(2 * np.pi * 5.4 * t)
    if andolan:      # slow oscillation on a komal note (Bhairav's re and dha)
        semis -= 0.25 * np.clip((t - 0.15) / 0.3, 0, 1) * (1 - np.cos(2 * np.pi * 1.4 * t)) / 2
    return semis


def perform(song: dict, p: dict, rng, seconds: float):
    n = int(seconds * SR) + SR
    lead, echo_bus, drone, drums, harm, swar, low = (np.zeros(n) for _ in range(7))
    sa, matra, lead_name = p["sa"], song["matra"], p["lead"]
    off = -12 if lead_name == "sitar" else 0
    komal_andolan = p["raga"] in ("bhairav", "ahir_bhairav")

    def play(buf, inst, at, dur, semis, vel, prev=None):
        m = int((dur + 0.15) * SR)
        if inst == "santoor":
            add(buf, at * SR, santoor_note(hz(sa + off + semis), dur + 0.4, rng, roll=dur >= 4 * matra) * vel)
            return
        long = dur >= 2 * matra
        glide = prev if prev is not None and abs(prev - semis) <= 5 and long and rng.random() < 0.45 else None
        kan = None
        if glide is None and long and rng.random() < 0.25:
            kan = min((x for x in song["allowed"] if x > semis), default=None)
        track = pitch_track(m, semis, glide, kan=kan, vibrato=0.18 if inst in ("bansuri", "strings") and long else 0,
                            andolan=komal_andolan and semis % 12 in (1, 8) and long)
        f = hz(sa + off + track)
        add(buf, at * SR, SUSTAINED[inst](f, rng) * vel)

    # tanpura: Pa Sa Sa Sa (low Sa) all the way through
    beat = max(0.9, 4 * matra / 2)
    for k in range(int(seconds / beat) + 2):
        m = sa - 17 if k % 4 == 0 else (sa - 12 if k % 4 in (1, 2) else sa - 24)
        add(drone, k * beat * SR, tanpura(hz(m), beat * 4) * (0.10 if k % 4 != 3 else 0.12))
    # swarmandal glissando at the start and into the antara
    gl_notes = [x for x in song["allowed"] if 0 <= x <= 14]

    def gliss(at):
        for i, x in enumerate(gl_notes):
            add(swar, (at + i * 0.028) * SR, swarmandal(hz(sa + 12 + x), 1.6, rng) * 0.07)

    gliss(0.05)
    # alaap
    t0, prev = 0.35, None
    for dur, x in song["alaap"]:
        dur = max(0.25, dur - (0.35 if prev is None else 0))
        play(lead, lead_name, t0, dur, x, 0.75, prev)
        t0, prev = t0 + dur, x
    start = song["song_start"]
    pps = song["phrase_sec"]
    # mukhda / antara phrases
    for i, ph in enumerate(song["phrases"]):
        at = start + i * pps
        if i in song["antara_at"]:
            gliss(at - 0.35)
        t, last = at, None
        for j, (units, x) in enumerate(ph):
            dur = units * matra
            vel = 0.95 if j == 0 else 0.8 + 0.1 * rng.random()
            play(lead, lead_name, t + rng.uniform(-0.006, 0.006), dur * 0.96, x, vel, prev)
            prev, last = x, (t, dur, ph[max(0, j - 3):j + 1])
            t += dur
        lt, ldur, tail = last
        if ldur >= 2 * matra and len(tail) >= 3:        # call and response: the echo answers on the long note
            step = ldur / (len(tail) + 1)
            for k, (_, x) in enumerate(tail):
                play(echo_bus, ECHO[lead_name], lt + (k + 0.6) * step, step * 0.95, x + 12, 0.32)
    end = song["end"]
    if song["phrases"]:
        play(lead, lead_name, end, 1.6, 0, 0.85, prev)      # final Sa on the sam
    # drums
    half = matra / 2
    cyc = TAAL[p["taal"]] * 2                                # half-matras per cycle
    f_dayan, f_bayan = hz(sa), hz(sa - 26)

    def hit(at, bol, vel):
        if p["drums"] == "dholak":
            stroke = "ghe" if bol in ("dha", "dhi", "ge") else "na"
            add(drums, at * SR, dholak(stroke, f_dayan, rng) * vel * 0.8)
            if bol in ("dha", "dhi"):
                add(drums, at * SR, dholak("na", f_dayan, rng) * vel * 0.5)
            return
        d, b = BOLS[bol]
        if d:
            add(drums, at * SR, dayan(f_dayan, d, rng) * vel)
        if b:
            add(drums, at * SR, bayan(f_bayan, b, rng, bend=rng.uniform(0.1, 0.25)) * vel * 0.9)

    if song["phrases"]:
        for k, bol in ((-4, "ti"), (-3, "ra"), (-2, "ki"), (-1, "ta")):   # pickup into the mukhda
            hit(start + k * half, bol, 0.35)
        n_cycles = int(round((end - start) / (cyc * half)))
        antara_cycles = {int(round(i * pps / (cyc * half))) for i in song["antara_at"]}
        for c in range(n_cycles):
            c0 = start + c * cyc * half
            last = c == n_cycles - 1
            if c + 1 in antara_cycles:
                pattern = FILL[p["taal"]]
            else:
                pattern = dict(THEKA[p["taal"]])
                if c % 2:
                    pattern.update(GHOST[p["taal"]])
            for pos, bol in pattern.items():
                if last and pos >= cyc - 12:
                    continue                                 # the tihai takes the end of the last cycle
                accent = 1.0 if pos == 0 else 0.62 + 0.1 * rng.random()
                hit(c0 + pos * half + rng.uniform(-0.004, 0.004), bol, accent * 0.55)
            # manjira on the claps
            for pos in ((0, 8) if p["taal"] == "keherwa" else (0, 6)):
                add(drums, (c0 + pos * half) * SR, manjira(rng) * 0.10)
            for pos in range(2, cyc, 4):
                add(drums, (c0 + pos * half) * SR, manjira(rng, ring=False) * 0.05)
        for pos, bol in TIHAI:
            hit(end + pos * half, bol, 0.7 if pos else 1.0)
        add(drums, end * SR, manjira(rng) * 0.14)
    # filmi arrangement: soft chord pad and bass under the phrases
    if p["arrangement"] == "filmi" and song["phrases"]:
        aroha, avaroha, _, _ = RAGAS[p["raga"]]
        notes = set(aroha) | set(avaroha)
        pad = "strings" if lead_name != "strings" else "harmonium"
        for i, ph in enumerate(song["phrases"]):
            at = start + i * pps
            target = ph[-1][1] % 12
            root = next((r for r in (0, 5, 7, 10, 8, 3, 9) if r in notes and (target - r) % 12 in (0, 3, 4, 7)), 0)
            third = 4 if (root + 4) % 12 in notes else 3
            fifth = 7 if (root + 7) % 12 in notes else (6 if (root + 6) % 12 in notes else 7)
            for iv in (0, third, fifth):
                f = np.full(int((pps + 0.3) * SR), hz(sa - 12 + root + iv))
                add(harm, at * SR, SUSTAINED[pad](f, rng) * 0.22)
            per_half = song["per_phrase"] // 2
            for k in (0, per_half):
                add(low, (at + k * matra) * SR, bass_note(hz(sa - 24 + root), per_half * matra * 0.9) * 0.30)
    return lead, echo_bus, drone, drums, harm, swar, low


# RMS (dB) of each part before the master: lead, echo, tanpura, drums, chord pad, swarmandal, bass
MIX_DB = (-12, -23, -21, -17, -25, -31, -24)


def render(seed_text: str, seconds: float = 8.0, fade_out: float = 1.4) -> np.ndarray:
    """Return a float32 stereo array (n, 2) in -1..1."""
    p = params(seed_text)
    rng = np.random.default_rng(p["seed"])
    n = int(seconds * SR)
    song = compose(p, rng, seconds)
    stems = perform(song, p, rng, seconds)
    # level every part to its place in the mix, whatever the instrument's own loudness
    lead, echo_bus, drone, drums, harm, swar, low = (
        x * 10 ** ((target - 20 * np.log10(np.sqrt((x ** 2).mean()) + 1e-12)) / 20) if np.abs(x).max() > 0 else x
        for x, target in zip(stems, MIX_DB))
    send = 0.30 * lead + 0.5 * echo_bus + 0.6 * swar + 0.08 * drums + 0.3 * harm
    rev_l, rev_r = reverb(send, rng), reverb(send, np.random.default_rng(p["seed"] + 1))
    L = 0.95 * lead + 0.55 * echo_bus + drone + drums + harm * 0.9 + 0.8 * swar + low + 0.55 * rev_l
    R = (0.95 * np.roll(lead, int(0.004 * SR)) + 0.75 * echo_bus + np.roll(drone, int(0.015 * SR)) + drums
         + np.roll(harm, int(0.009 * SR)) + 0.8 * np.roll(swar, int(0.011 * SR)) + low + 0.55 * rev_r)
    mix = np.stack([L[:n], R[:n]], axis=1)
    mix = np.tanh(1.3 * mix / (np.abs(mix).max() + 1e-9) * 1.2) / np.tanh(1.3 * 1.2)   # gentle glue
    mix /= max(1e-9, np.abs(mix).max()) / 0.85
    fade_in = np.minimum(1, np.arange(n) / (0.05 * SR))
    fade_end = np.clip((n - np.arange(n)) / (fade_out * SR), 0, 1)
    return (mix * (fade_in * fade_end)[:, None]).astype(np.float32)


def describe(seed_text: str) -> str:
    p = params(seed_text)
    return f"raga {p['raga']}, {p['lead']}, {p['taal']} on {p['drums']}, {p['arrangement']}"


def write_wav(path: Path, audio: np.ndarray) -> None:
    pcm = (np.clip(audio, -1, 1) * 32767).astype("<i2")
    with wave.open(str(path), "wb") as w:
        w.setnchannels(2)
        w.setsampwidth(2)
        w.setframerate(SR)
        w.writeframes(pcm.tobytes())


if __name__ == "__main__":
    import sys
    seed = sys.argv[1] if len(sys.argv) > 1 else "demo"
    secs = float(sys.argv[3]) if len(sys.argv) > 3 else 18.0
    write_wav(Path(sys.argv[2] if len(sys.argv) > 2 else "music.wav"), render(seed, secs))
    print(describe(seed))
