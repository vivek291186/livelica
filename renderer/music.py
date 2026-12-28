"""Original synthesized music for the daily Reel. No samples, no copyrighted audio.

Every day gets a different track:
  * GENRE rotates daily through 9 styles (funk, house, trap, breakbeat, synthwave, afrobeat,
    lofi, garage, disco), so two days in a row never share a style. Each genre has its own
    drum kit, groove, bass instrument, lead instrument, chord sound, scale and tempo range.
  * KEY rotates through all 12 keys on a different cycle, so a genre comes back in a new key
    (the same genre + key pair returns only after 36 days).
  * TEMPO, drum pattern, bass line, chord progression and the melody hook are composed fresh
    from the date seed, so the exact track never repeats.

  music_for(day) -> {"genre", "key", "bpm", "seed"}
  render(m, dur) -> float32 mono at SR
"""
import random

import numpy as np
from scipy.signal import lfilter

SR = 44100
KEYS = ["C", "C#", "D", "D#", "E", "F", "F#", "G", "G#", "A", "A#", "B"]

SCALES = {
    "minor_pent": [0, 3, 5, 7, 10],
    "dorian": [0, 2, 3, 5, 7, 9, 10],
    "minor": [0, 2, 3, 5, 7, 8, 10],
    "major": [0, 2, 4, 5, 7, 9, 11],
    "mixolydian": [0, 2, 4, 5, 7, 9, 10],
    "major_pent": [0, 2, 4, 7, 9],
    "phrygian": [0, 1, 3, 5, 7, 8, 10],
}

# Chord progressions as scale-degree roots (0-based, in the genre's scale).
PROGS = {
    "minor": [[0, 5, 2, 6], [0, 3, 4, 0], [0, 6, 5, 6], [0, 2, 3, 4], [0, 0, 5, 4]],
    "major": [[0, 4, 5, 3], [0, 5, 3, 4], [0, 3, 0, 4], [5, 3, 0, 4], [0, 1, 3, 4]],
}

GENRES = {
    "funk": dict(bpm=(100, 112), swing=.12, scale="dorian", prog="minor", kick=[[0, 7, 10], [0, 3, 10], [0, 6, 8, 14]],
                 snare=[4, 12], hats="16", kit="tight", bass="slap", lead="clav", chord="brass", half=False),
    "house": dict(bpm=(120, 126), swing=.04, scale="minor", prog="minor", kick=[[0, 4, 8, 12]],
                  snare=[4, 12], hats="off", kit="house", bass="sub_off", lead="pluck", chord="organ", half=False),
    "trap": dict(bpm=(136, 148), swing=0, scale="phrygian", prog="minor", kick=[[0, 7, 11], [0, 3, 10], [0, 10, 11]],
                 snare=[8], hats="roll", kit="808", bass="808", lead="bell", chord="pad", half=True),
    "breakbeat": dict(bpm=(160, 172), swing=0, scale="minor", prog="minor", kick=[[0, 10], [0, 6, 10]],
                      snare=[4, 12], hats="8", kit="break", bass="reese", lead="square", chord="pad", half=False),
    "synthwave": dict(bpm=(96, 110), swing=0, scale="minor", prog="minor", kick=[[0, 8], [0, 4, 8, 12]],
                      snare=[4, 12], hats="8", kit="gated", bass="arp8", lead="square", chord="supersaw", half=False),
    "afrobeat": dict(bpm=(100, 108), swing=.06, scale="major_pent", prog="major", kick=[[0, 6, 8], [0, 3, 8, 11]],
                     snare=[7, 15], hats="shaker", kit="rim", bass="sub", lead="marimba", chord="epiano", half=False),
    "lofi": dict(bpm=(80, 90), swing=.18, scale="dorian", prog="minor", kick=[[0, 7, 10], [0, 9]],
                 snare=[4, 12], hats="8", kit="dusty", bass="sub", lead="epiano", chord="epiano7", half=False),
    "garage": dict(bpm=(130, 134), swing=.16, scale="minor", prog="minor", kick=[[0, 10], [0, 7, 10]],
                   snare=[4, 12], hats="shuffle", kit="tight", bass="square", lead="pluck", chord="stab", half=False),
    "disco": dict(bpm=(114, 120), swing=0, scale="mixolydian", prog="major", kick=[[0, 4, 8, 12]],
                  snare=[4, 12], hats="open_off", kit="house", bass="octave", lead="strings", chord="strings", half=False),
}
GENRE_ORDER = ["funk", "house", "trap", "synthwave", "afrobeat", "breakbeat", "disco", "lofi", "garage"]


def music_for(day):
    o = day.toordinal()
    genre = GENRE_ORDER[o % len(GENRE_ORDER)]
    key = (o * 7) % 12
    lo, hi = GENRES[genre]["bpm"]
    bpm = random.Random(o * 31 + 7).randrange(lo, hi + 1, 2)
    return {"genre": genre, "key": KEYS[key], "key_i": key, "bpm": bpm, "seed": o}


# ---------------------------------------------------------------- dsp helpers
def hz(m):
    return 440.0 * 2 ** ((m - 69) / 12)


def _lp1(x, cutoff):
    a = np.exp(-2 * np.pi * min(float(cutoff), SR * .45) / SR)
    y = lfilter([1 - a], [1, -a], x)
    return lfilter([1 - a], [1, -a], y)  # two poles for a warmer slope


def lp(x, cutoff):
    """Low pass. cutoff may be a number or an array (a filter sweep), blended between its extremes."""
    if np.ndim(cutoff) == 0:
        return _lp1(x, cutoff)
    c = np.broadcast_to(cutoff, x.shape)
    lo, hi = float(c.min()), float(c.max())
    if hi - lo < 1:
        return _lp1(x, lo)
    w = (c - lo) / (hi - lo)
    return _lp1(x, lo) * (1 - w) + _lp1(x, hi) * w


def hp(x, cutoff):
    return x - lp(x, cutoff)


def env(n, a=.002, d=.2, s=0.0, r=.05, hold=None):
    t = np.arange(n) / SR
    e = np.where(t < a, t / max(a, 1e-4), s + (1 - s) * np.exp(-(t - a) / max(d, 1e-4)))
    if hold is not None:
        rel = t > hold
        e[rel] *= np.exp(-(t[rel] - hold) / max(r, 1e-4))
    return e


def saw(f, t):
    return 2 * ((t * f) % 1) - 1


def sq(f, t, pw=.5):
    return np.where((t * f) % 1 < pw, 1.0, -1.0)


# ---------------------------------------------------------------- drums
def make_kit(kind, rng):
    nz = np.random.default_rng(rng.randrange(1 << 30))
    t = np.arange(int(SR * 1.2)) / SR
    noise = nz.standard_normal(len(t))
    k = {}
    if kind == "808":
        f = 42 + 90 * np.exp(-t * 35)
        k["kick"] = np.tanh(2.2 * np.sin(2 * np.pi * np.cumsum(f) / SR) * np.exp(-t * 2.2))
    elif kind in ("house", "gated"):
        f = 48 + 140 * np.exp(-t * 40)
        k["kick"] = np.tanh(1.8 * np.sin(2 * np.pi * np.cumsum(f) / SR) * np.exp(-t * 6))[: int(SR * .45)]
    elif kind == "dusty":
        f = 50 + 80 * np.exp(-t * 25)
        k["kick"] = lp(np.sin(2 * np.pi * np.cumsum(f) / SR) * np.exp(-t * 8), 900)[: int(SR * .4)]
    else:
        f = 55 + 120 * np.exp(-t * 30)
        k["kick"] = (np.sin(2 * np.pi * np.cumsum(f) / SR) * np.exp(-t * 9))[: int(SR * .35)]
    click = hp(noise[:400], 3000) * np.exp(-np.arange(400) / 60) * .3
    k["kick"][:400] += click

    body = np.sin(2 * np.pi * rng.choice([180, 200, 220]) * t) * np.exp(-t * 25)
    if kind == "gated":
        sn = (hp(noise, 800) * .7 + body * .5) * (t < .22) * np.exp(-t * 3)
    elif kind == "rim":
        sn = (np.sin(2 * np.pi * 820 * t) * .6 + hp(noise, 3000) * .3) * np.exp(-t * 60)
    elif kind == "dusty":
        sn = lp(hp(noise, 400) * .6 + body * .5, 4500) * np.exp(-t * 18)
    elif kind in ("house", "808"):
        sn = np.zeros(len(t))
        for off in (0, .011, .022):  # clap: three quick bursts
            i = int(off * SR)
            sn[i:] += hp(noise[: len(t) - i], 1200) * np.exp(-t[: len(t) - i] * 40) * .5
        sn += hp(noise, 1200) * np.exp(-t * 12) * .25
    else:
        sn = hp(noise, 900) * .6 * np.exp(-t * 20) + body * .5
    k["snare"] = sn[: int(SR * .4)]
    hat = hp(noise, 7000)
    k["hat"] = hat[: int(SR * .05)] * np.exp(-t[: int(SR * .05)] * 120) * .35
    k["ohat"] = hat[: int(SR * .3)] * np.exp(-t[: int(SR * .3)] * 12) * .25
    k["shaker"] = hp(noise, 5000)[: int(SR * .08)] * env(int(SR * .08), a=.02, d=.02) * .25
    if kind == "dusty":
        for x in ("hat", "ohat", "shaker"):
            k[x] = lp(k[x], 6000)
    k["tom"] = np.sin(2 * np.pi * np.cumsum(140 + 60 * np.exp(-t * 20)) / SR)[: int(SR * .3)] * np.exp(-t[: int(SR * .3)] * 10)
    return k


# ---------------------------------------------------------------- instruments
def voice(kind, m, dur, rng_n):
    n = max(1, int(SR * dur))
    t = np.arange(n) / SR
    f = hz(m)
    if kind == "sub" or kind == "sub_off":
        return np.sin(2 * np.pi * f * t) * env(n, a=.005, d=dur * .8, s=.6, hold=dur * .85, r=.03)
    if kind == "808":
        return np.tanh(1.6 * np.sin(2 * np.pi * f * t)) * env(n, a=.003, d=.9, s=.3, hold=dur * .9, r=.05)
    if kind == "slap":
        e = env(n, a=.002, d=.12, s=.25, hold=dur * .8, r=.03)
        return lp(saw(f, t) * .7 + np.sin(2 * np.pi * f * t), 300 + 2500 * np.exp(-t * 18)) * e
    if kind == "reese":
        x = saw(f, t) + saw(f * 1.007, t) + saw(f * .993, t)
        return lp(x / 3, 500 + 300 * np.sin(2 * np.pi * 2 * t)) * env(n, a=.01, d=1, s=.8, hold=dur * .9, r=.04)
    if kind in ("square", "arp8"):
        return lp(sq(f, t, .4), 900 + 2000 * np.exp(-t * 12)) * env(n, a=.003, d=.15, s=.4, hold=dur * .85, r=.03) * .7
    if kind == "octave":
        return lp(saw(f, t), 1400 * np.exp(-t * 6) + 300) * env(n, a=.003, d=.12, s=.2, hold=dur * .8, r=.03)
    if kind == "pluck":  # Karplus-Strong
        p = max(2, int(SR / f))
        buf = rng_n.uniform(-1, 1, p)
        out = np.empty(n)
        for i in range(n):
            out[i] = buf[i % p]
            buf[i % p] = .5 * (buf[i % p] + buf[(i + 1) % p]) * .996
        return out * env(n, a=.001, d=dur, s=1, hold=dur * .9, r=.02)
    if kind == "bell":
        mod = np.sin(2 * np.pi * f * 3.5 * t) * 2.5 * np.exp(-t * 4)
        return np.sin(2 * np.pi * f * t + mod) * np.exp(-t * 3.5) * .6
    if kind == "marimba":
        return (np.sin(2 * np.pi * f * t) + .3 * np.sin(2 * np.pi * f * 4 * t) * np.exp(-t * 30)) * np.exp(-t * 9) * .7
    if kind in ("epiano", "epiano7"):
        mod = np.sin(2 * np.pi * f * t) * 1.2 * np.exp(-t * 6)
        return np.sin(2 * np.pi * f * t + mod) * env(n, a=.003, d=.6, s=.3, hold=dur * .9, r=.08) * .55
    if kind == "clav":
        return hp(lp(sq(f, t, .25), 3500), 200) * np.exp(-t * 14) * .5
    if kind == "organ":
        x = sum(np.sin(2 * np.pi * f * h * t) * a for h, a in ((1, 1), (2, .6), (3, .4), (4, .2)))
        return x / 2.2 * env(n, a=.004, d=.3, s=.7, hold=dur * .85, r=.04)
    if kind == "brass":
        return lp(saw(f, t), 600 + 3000 * env(n, a=.03, d=.12)) * env(n, a=.02, d=.2, s=.6, hold=dur * .8, r=.06) * .6
    if kind in ("pad", "supersaw", "strings"):
        det = (.994, 1.0, 1.006) if kind != "pad" else (.997, 1.003)
        x = sum(saw(f * d, t + rng_n.uniform(0, 1)) for d in det) / len(det)
        cut = 1800 if kind == "supersaw" else (1200 if kind == "strings" else 700)
        return lp(x, cut) * env(n, a=.08 if kind != "strings" else .04, d=1, s=.9, hold=dur * .8, r=.15) * .45
    if kind == "stab":
        x = saw(f, t) + saw(f * 1.005, t)
        return lp(x / 2, 2500 * np.exp(-t * 10) + 300) * np.exp(-t * 8) * .6
    return np.sin(2 * np.pi * f * t) * np.exp(-t * 4)


# ---------------------------------------------------------------- composition
def render(m, dur=10.0):
    G = GENRES[m["genre"]]
    rng = random.Random(m["seed"] * 977 + 13)
    rng_n = np.random.default_rng(m["seed"])
    bpm = m["bpm"]
    beat = 60.0 / bpm
    step = beat / 4 * (2 if G["half"] else 1)  # half time: 16 steps span two beats each
    bar_len = step * 16
    n = int(SR * dur)
    tracks = {x: np.zeros(n) for x in ("drums", "bass", "chords", "lead")}

    def add(tr, sig, at, gain=1.0):
        i = int(at * SR)
        if i >= n or i < 0:
            return
        j = min(n, i + len(sig))
        tracks[tr][i:j] += sig[: j - i] * gain

    scale = SCALES[G["scale"]]
    root = 36 + m["key_i"]  # bass octave
    if root > 41:
        root -= 12
    root += 12  # C2..B2 region

    def note(deg, octave=0):
        k = len(scale)
        return root + scale[deg % k] + 12 * (deg // k + octave)

    kit = make_kit(G["kit"], rng)
    kick_pat = rng.choice(G["kick"])
    snare_pat = G["snare"]
    prog = rng.choice(PROGS[G["prog"]])
    # bass rhythm: a fresh 16 step pattern, always hitting step 0
    bass_steps = sorted({0} | {s for s in range(1, 16) if rng.random() < (.32 if G["bass"] not in ("sub_off", "arp8") else 0)})
    if G["bass"] == "sub_off":
        bass_steps = [2, 6, 10, 14]
    if G["bass"] == "arp8":
        bass_steps = list(range(0, 16, 2))
    if G["bass"] == "808":
        bass_steps = sorted(set(kick_pat))
    bass_degs = {s: rng.choice([0, 0, 0, 2, 4, 7 if len(scale) > 5 else 5]) for s in bass_steps}
    # melody hook: 2 bars of 16 steps, motif in bar 1, variation answer in bar 2
    density = rng.choice([.28, .35, .42])
    motif = [(s, rng.choice([0, 1, 2, 3, 4, 2, 4, 5])) for s in range(16) if s == 0 or rng.random() < density]
    answer = [(s, d + rng.choice([0, 0, 1, -1, 2])) for s, d in motif]
    if answer:
        answer[-1] = (answer[-1][0], 0)
    hook = [(s, d) for s, d in motif] + [(s + 16, d) for s, d in answer]
    lead_oct = 2 if G["lead"] not in ("bell", "marimba") else 3
    chord_steps = {"organ": [2, 6, 10, 14], "brass": rng.choice([[6, 14], [3, 11], [7, 15]]),
                   "stab": rng.choice([[3, 10], [6, 14]]), "epiano": [0, 10], "epiano7": [0, 7]}.get(G["chord"], [0])
    hat_mode = G["hats"]
    swing = G["swing"]

    bars = int(dur / bar_len) + 2
    intro_end = min(1.0, bar_len / 2)  # a short pickup: the full groove lands within a second
    fill_bar = int(6.2 / bar_len)
    for bar in range(bars):
        t0 = bar * bar_len
        if t0 > dur:
            break
        deg_root = prog[bar % len(prog)]
        for s in range(16):
            tt = t0 + s * step + (swing * step if s % 2 else 0)
            if tt > dur - .35:
                continue
            intro = tt < intro_end
            # drums
            fill = bar == fill_bar and s >= 12
            if s in kick_pat and not (intro and s):
                add("drums", kit["kick"], tt, .95)
            if s in snare_pat and not intro:
                add("drums", kit["snare"], tt, .7)
            if fill:
                add("drums", kit["tom"], tt, .5 + .1 * (s - 12))
            if hat_mode == "16" or (hat_mode == "8" and s % 2 == 0):
                add("drums", kit["hat"], tt, 1.0 if s % 4 == 2 else .55)
            elif hat_mode == "off" and s % 4 == 2:
                add("drums", kit["ohat"], tt, .8)
            elif hat_mode == "open_off":
                add("drums", kit["ohat"] if s % 4 == 2 else kit["hat"], tt, .8 if s % 4 == 2 else .4)
            elif hat_mode == "shaker":
                add("drums", kit["shaker"], tt, 1.0 if s % 4 in (2, 3) else .5)
            elif hat_mode == "shuffle" and s % 4 != 0:
                add("drums", kit["hat"], tt, .8)
            elif hat_mode == "roll":
                add("drums", kit["hat"], tt, .7)
                if rng.random() < .18 and not intro:  # trap hat rolls
                    for r in range(1, 3):
                        add("drums", kit["hat"], tt + r * step / 3, .45)
            # bass
            if s in bass_steps and not intro:
                deg = deg_root + bass_degs[s]
                ln = step * (1.8 if G["bass"] not in ("808", "reese") else 3.5)
                mm = note(deg)
                if G["bass"] == "octave" and s % 4 == 2:
                    mm += 12
                if G["bass"] == "arp8":
                    mm = note(deg_root + [0, 2, 4, 2][(s // 2) % 4])
                add("bass", voice(G["bass"], mm, ln, rng_n), tt, .55)
            # chords
            if s in chord_steps:  # chords also carry the intro
                ch = [note(deg_root + i, 1) for i in (0, 2, 4)] + ([note(deg_root + 6, 1)] if G["chord"] == "epiano7" else [])
                ln = step * (14 if G["chord"] in ("pad", "supersaw", "strings") and s == 0 else 2)
                sig = sum(voice(G["chord"], c, ln, rng_n) for c in ch) / len(ch)
                add("chords", sig, tt, .45)
        # lead hook: right after the intro, skipping the fill bar
        if bar != fill_bar:
            half = bar % 2
            for s, d in hook:
                if s // 16 != half:
                    continue
                tt = t0 + (s % 16) * step + (swing * step if s % 2 else 0)
                if tt > dur - .6 or tt < intro_end:
                    continue
                add("lead", voice(G["lead"], note(d + deg_root % 2, lead_oct), step * 1.7, rng_n), tt, .32)

    # riser into the outro
    rl = int(SR * 1.3)
    tr = np.arange(rl) / SR
    riser = hp(rng_n.standard_normal(rl), 1500) * (tr / tr[-1]) ** 2 * .12
    add("drums", riser, dur - 3.0)

    # mix: sidechain duck chords and bass on kicks for pump (house, disco, synthwave, garage)
    duck = np.ones(n)
    if m["genre"] in ("house", "disco", "synthwave", "garage", "funk"):
        kl = int(SR * beat * .5)
        shape = 1 - .55 * np.exp(-np.arange(kl) / (SR * .06))
        for bar in range(bars):
            for s in kick_pat:
                i = int((bar * bar_len + s * step) * SR)
                if i < n:
                    j = min(n, i + kl)
                    duck[i:j] = np.minimum(duck[i:j], shape[: j - i])
    # level each stem to a target so the melody and chords (what makes each day's track its own)
    # sit clearly on top of the drums instead of being buried under them
    target = {"drums": .15, "bass": .11, "chords": .065, "lead": .085}
    if G["chord"] in ("pad", "supersaw", "strings"):
        target["chords"] = .055
    for k, v in tracks.items():
        r = np.sqrt((v ** 2).mean())
        if r > 1e-6:
            tracks[k] = v * (target[k] / r)
    if m.get("_stems") is not None:
        m["_stems"].update({k: float(np.sqrt((v ** 2).mean())) for k, v in tracks.items()})
    mix = tracks["drums"] + (tracks["bass"] + tracks["chords"]) * duck + tracks["lead"]
    if m["genre"] == "lofi":
        mix = lp(mix, 5200) + rng_n.standard_normal(n) * .006 * (rng_n.random(n) < .002) * 40  # crackle
    mix = np.tanh(mix * 1.3)
    fade = np.ones(n)
    fl = int(SR * .8)
    fade[-fl:] = np.linspace(1, 0, fl)
    fade[: int(SR * .02)] = np.linspace(0, 1, int(SR * .02))
    mix *= fade
    return (mix / max(1e-6, np.abs(mix).max()) * .89).astype(np.float32)


if __name__ == "__main__":
    import datetime as dt
    import sys

    import soundfile as sf

    d = dt.date.fromisoformat(sys.argv[1]) if len(sys.argv) > 1 else dt.date.today()
    m = music_for(d)
    out = sys.argv[2] if len(sys.argv) > 2 else f"music-{d}.wav"
    sf.write(out, render(m), SR)
    print(d, m["genre"], m["key"], m["bpm"], "->", out)
